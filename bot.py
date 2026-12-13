"""Q&A bot over live Pronote data. Groq LLM when GROQ_API_KEY is set, intent fallback otherwise."""
import datetime
import os

import requests

GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")
GROQ_MODEL = os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")

SYSTEM = """Tu es l'assistant personnel de Joseph, collégien en 4ème au collège Marianne Picard (Suresnes).
Tu réponds en français, de façon courte, claire et sympa, comme un pote efficace. Tu utilises UNIQUEMENT les données Pronote fournies ci-dessous pour parler de ses cours, devoirs, notes, messages et évaluations. Si une info n'y figure pas, dis-le simplement.
Aujourd'hui on est le {today}. Les données ont été récupérées à {fetched}.
Quand on te demande "quoi prendre/réviser", regarde les évaluations à venir et les devoirs, et propose une priorité concrète.
Réponses courtes : quelques lignes max, listes à puces si utile. Pas de blabla."""

FALLBACK_NOTE = ("Je peux répondre sur tes cours, devoirs, évals, notes, messages et la cantine. "
                 "Essaie : « cours de demain », « devoirs à faire », « mes évals de la semaine ».")


def _context(data):
    today = datetime.date.today()
    lines = []
    lessons = data.get("lessons", [])
    for offset, label in ((0, "aujourd'hui"), (1, "demain"), (2, "après-demain")):
        day = (today + datetime.timedelta(days=offset)).strftime("%Y-%m-%d")
        ls = [l for l in lessons if l["day"] == day and not l["canceled"]]
        canc = [l for l in lessons if l["day"] == day and l["canceled"]]
        lines.append(f"COURS {label.upper()} ({day}) : " + (
            "; ".join(f"{l['start']}-{l['end']} {l['subject']} ({l['teacher']})" for l in ls) or "aucun"))
        if canc:
            lines.append("ANNULÉS : " + "; ".join(f"{l['start']} {l['subject']}" for l in canc))
    week = [(today + datetime.timedelta(days=i)).strftime("%Y-%m-%d") for i in range(7)]
    evals = [l for l in lessons if l.get("is_eval") and l["day"] in week and not l["canceled"]]
    lines.append("ÉVALUATIONS CETTE SEMAINE : " + (
        "; ".join(f"{l['day']} {l['start']} avec {l['teacher']}" for l in evals) or "aucune"))
    hw = [h for h in data.get("homework", []) if not h["done"]]
    lines.append("DEVOIRS À FAIRE : " + (
        " | ".join(f"pour le {h['due']} [{h['subject']}] {h['description'][:120]}" for h in hw) or "aucun"))
    g = data.get("grades", [])[-10:]
    lines.append("DERNIÈRES NOTES : " + (
        " | ".join(f"{x['subject']}: {x['grade']}/{x['out_of']} ({x['date']})" for x in g) or "aucune"))
    unread = [d for d in data.get("discussions", []) if d.get("unread")]
    lines.append("MESSAGES NON LUS : " + (
        " | ".join(f"{d['subject']} ({d.get('author','')})" for d in unread) or "aucun"))
    menus = data.get("menus", [])
    if menus:
        lines.append("CANTINE : " + " | ".join(f"{m['date']} {m['name']}" for m in menus))
    return "\n".join(lines)


DAYS_FR = {"lundi": 0, "mardi": 1, "mercredi": 2, "jeudi": 3,
           "vendredi": 4, "samedi": 5, "dimanche": 6}


def _resolve_day(m, today):
    """Return (date, label) for a day mention in the normalized message."""
    if "apres-demain" in m:
        return today + datetime.timedelta(days=2), "après-demain"
    if "demain" in m:
        return today + datetime.timedelta(days=1), "demain"
    if "aujourd" in m or "ce soir" in m or "ce jour" in m:
        return today, "aujourd'hui"
    for name, idx in DAYS_FR.items():
        if name in m:
            delta = (idx - today.weekday()) % 7 or 7
            return today + datetime.timedelta(days=delta), name
    return None, None


def _eval_lines(evals):
    return "\n".join(
        "- {} · {}-{}{}".format(
            l["subject"],
            l["start"], l["end"],
            f" ({l['teacher']})" if l.get("teacher") else (f" · {l['room']}" if l.get("room") else ""))
        for l in evals)


def _fallback(message, data):
    """Simple intent matching when no LLM key is configured."""
    import unicodedata
    m = unicodedata.normalize("NFD", message.lower())
    m = "".join(c for c in m if unicodedata.category(c) != "Mn")
    today = datetime.date.today()
    day, label = _resolve_day(m, today)

    def day_lessons(d):
        ds = d.strftime("%Y-%m-%d")
        ls = [l for l in data.get("lessons", []) if l["day"] == ds]
        if not ls:
            return "Pas de cours ce jour-là."
        out = []
        for l in ls:
            tag = " (annulé)" if l["canceled"] else ""
            out.append(f"{l['start']}-{l['end']} : {l['subject']}{tag}")
        return "\n".join(out)

    if "eval" in m or "controle" in m or "interro" in m:
        lessons = data.get("lessons", [])
        if day is not None:
            ds = day.strftime("%Y-%m-%d")
            evals = [l for l in lessons if l.get("is_eval") and l["day"] == ds and not l["canceled"]]
            if not evals:
                return f"Pas d'évaluation prévue {label} ({day.strftime('%d/%m')})."
            n = len(evals)
            head = f"{n} éval{'s' if n > 1 else ''} {label} ({day.strftime('%d/%m')}) :"
            return head + "\n" + _eval_lines(evals)
        week = [(today + datetime.timedelta(days=i)).strftime("%Y-%m-%d") for i in range(7)]
        evals = [l for l in lessons if l.get("is_eval") and l["day"] in week and not l["canceled"]]
        if not evals:
            return "Pas d'évaluation prévue cette semaine."
        return "Évals cette semaine :\n" + "\n".join(
            f"- {l['day']} {l['start']}" + (f" ({l['teacher']})" if l.get("teacher") else "") for l in evals)

    if "cours" in m or ("quoi" in m and "prendre" in m) or "journee" in m:
        if day is not None:
            return f"Tes cours {label} :\n" + day_lessons(day)
        return "Tes cours de demain :\n" + day_lessons(today + datetime.timedelta(days=1))
    if "retard" in m or "absence" in m or "sanction" in m or "vie scolaire" in m or "exclu" in m:
        v = data.get("viesco", {})
        out = []
        if "absence" in m or "vie scolaire" in m:
            items = v.get("absences", [])
            out.append("Absences : " + ("aucune" if not items else ""))
            out += [f"- le {a['from']}{' (justifiée)' if a['justified'] else ' (non justifiée)'}" for a in items[:6]]
        if "retard" in m or "vie scolaire" in m:
            items = v.get("delays", [])
            out.append("Retards : " + ("aucun" if not items else ""))
            out += [f"- le {d['date']} · {d['minutes']}" for d in items[:6]]
        if "sanction" in m or "exclu" in m or "vie scolaire" in m:
            items = v.get("punishments", [])
            out.append("Sanctions : " + ("aucune" if not items else ""))
            out += [f"- {pu['nature'] or 'sanction'} le {pu['date']}" for pu in items[:6]]
        return "\n".join(out)
    if "devoir" in m:
        hw = [h for h in data.get("homework", []) if not h["done"]]
        if not hw:
            return "Aucun devoir à faire. Profite !"
        return "Devoirs à faire :\n" + "\n".join(f"- pour le {h['due']} [{h['subject']}] {h['description'][:100]}" for h in hw[:10])
    if "note" in m:
        g = data.get("grades", [])[-8:]
        if not g:
            return "Pas de notes récentes."
        return "Dernières notes :\n" + "\n".join(f"- {x['subject']} : {x['grade']}/{x['out_of']}" for x in g)
    if "message" in m or "prof" in m:
        unread = [d for d in data.get("discussions", []) if d.get("unread")]
        if not unread:
            return "Aucun message non lu."
        return "Messages non lus :\n" + "\n".join(f"- {d['subject']} ({d.get('author','')})" for d in unread)
    if "cantine" in m or "menu" in m or "mange" in m:
        menus = data.get("menus", [])
        if not menus:
            return "Pas de menu de cantine dispo."
        return "Cantine :\n" + "\n".join(f"- {x['date']} : {x['name']}" for x in menus)
    return FALLBACK_NOTE


def chat(message, data, history=None):
    if not GROQ_API_KEY:
        return _fallback(message, data)
    today = datetime.date.today().strftime("%A %d %B %Y")
    sys_prompt = SYSTEM.format(today=today, fetched=data.get("fetched_at", "?"))
    messages = [{"role": "system", "content": sys_prompt + "\n\nDONNÉES PRONOTE :\n" + _context(data)}]
    for h in (history or [])[-6:]:
        messages.append({"role": h["role"], "content": h["content"]})
    messages.append({"role": "user", "content": message})
    try:
        r = requests.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {GROQ_API_KEY}"},
            json={"model": GROQ_MODEL, "messages": messages, "max_tokens": 500,
                  "temperature": 0.4},
            timeout=25)
        if r.ok:
            return r.json()["choices"][0]["message"]["content"].strip()
        print("groq error:", r.status_code, r.text[:200])
    except Exception as e:
        print("groq call failed:", e)
    return _fallback(message, data)
