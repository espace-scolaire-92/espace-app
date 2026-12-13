"""Pronote client wrapper: login, token-chain persistence, caching, refresh."""
import datetime
import html
import json
import os
import re
import threading
import time

import pronotepy
import requests

CREDS_FILE = os.environ.get("CREDS_FILE", "/tmp/pronote_credentials.json")
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")
CREDS_REPO = os.environ.get("CREDS_REPO", "")  # "owner/repo"
CREDS_PATH = os.environ.get("CREDS_PATH", "pronote_credentials.json")

_lock = threading.Lock()
_client = None
_cache = {"ts": 0.0, "data": None}
CACHE_TTL = 3600
_refresh_lock = threading.RLock()
_last_sync_attempt = None


def _load_creds_local():
    if os.path.exists(CREDS_FILE):
        with open(CREDS_FILE) as f:
            return json.load(f)
    return None


def _load_creds_github():
    if not (GITHUB_TOKEN and CREDS_REPO):
        return None
    try:
        r = requests.get(
            f"https://api.github.com/repos/{CREDS_REPO}/contents/{CREDS_PATH}",
            headers={"Authorization": f"Bearer {GITHUB_TOKEN}",
                     "Accept": "application/vnd.github+json"},
            timeout=15)
        if r.ok:
            import base64
            return json.loads(base64.b64decode(r.json()["content"]))
    except Exception as e:
        print("github creds load failed:", e)
    return None


def _save_creds(creds):
    try:
        with open(CREDS_FILE, "w") as f:
            json.dump(creds, f)
    except Exception as e:
        print("local creds save failed:", e)
    if GITHUB_TOKEN and CREDS_REPO:
        try:
            import base64
            headers = {"Authorization": f"Bearer {GITHUB_TOKEN}",
                       "Accept": "application/vnd.github+json"}
            url = f"https://api.github.com/repos/{CREDS_REPO}/contents/{CREDS_PATH}"
            sha = None
            r = requests.get(url, headers=headers, timeout=15)
            if r.ok:
                sha = r.json().get("sha")
            body = {
                "message": "rotate pronote credentials",
                "content": base64.b64encode(json.dumps(creds).encode()).decode(),
            }
            if sha:
                body["sha"] = sha
            requests.put(url, headers=headers, json=body, timeout=15)
        except Exception as e:
            print("github creds save failed:", e)


_backoff_until = 0.0
last_error = ""


def _gh_read_json(path):
    """Read a JSON file from the private creds repo. Returns (obj, sha)."""
    if not (GITHUB_TOKEN and CREDS_REPO):
        return None, None
    try:
        r = requests.get(
            f"https://api.github.com/repos/{CREDS_REPO}/contents/{path}",
            headers={"Authorization": f"Bearer {GITHUB_TOKEN}",
                     "Accept": "application/vnd.github+json"}, timeout=15)
        if r.ok:
            import base64
            return json.loads(base64.b64decode(r.json()["content"])), r.json().get("sha")
    except Exception as e:
        print("gh read failed:", path, e)
    return None, None


def _gh_write_json(path, obj, sha=None):
    if not (GITHUB_TOKEN and CREDS_REPO):
        return
    try:
        import base64
        body = {"message": f"update {path}",
                "content": base64.b64encode(json.dumps(obj).encode()).decode()}
        if sha:
            body["sha"] = sha
        requests.put(
            f"https://api.github.com/repos/{CREDS_REPO}/contents/{path}",
            headers={"Authorization": f"Bearer {GITHUB_TOKEN}",
                     "Accept": "application/vnd.github+json"}, json=body, timeout=15)
    except Exception as e:
        print("gh write failed:", path, e)


_INSTANCE_ID = os.environ.get("RENDER_INSTANCE_ID", "") or os.urandom(4).hex()
_LOCK_TTL = 180  # seconds


def _login_lock_acquire():
    """Cross-instance mutex via the creds repo: the contents API's sha-gated
    write is our compare-and-swap, so two instances can't login at once."""
    if not (GITHUB_TOKEN and CREDS_REPO):
        return None  # single-instance dev: no lock needed
    deadline = time.time() + 150
    while time.time() < deadline:
        lock, sha = _gh_read_json("login_lock.json")
        now = time.time()
        if lock and lock.get("owner") and now - lock.get("ts", 0) < _LOCK_TTL and lock.get("owner") != _INSTANCE_ID:
            time.sleep(4)
            continue
        try:
            import base64
            body = {"message": "login lock",
                    "content": base64.b64encode(json.dumps({"owner": _INSTANCE_ID, "ts": now}).encode()).decode()}
            if sha:
                body["sha"] = sha
            r = requests.put(
                f"https://api.github.com/repos/{CREDS_REPO}/contents/login_lock.json",
                headers={"Authorization": f"Bearer {GITHUB_TOKEN}",
                         "Accept": "application/vnd.github+json"}, json=body, timeout=15)
            if r.ok:
                return True
            # 409/422 = another instance won the CAS; loop and re-check
        except Exception as e:
            print("lock write failed:", e)
        time.sleep(3)
    print("login lock not acquired; proceeding without it")
    return False


def _login_lock_release():
    if not (GITHUB_TOKEN and CREDS_REPO):
        return
    try:
        _, sha = _gh_read_json("login_lock.json")
        import base64
        body = {"message": "login lock release",
                "content": base64.b64encode(json.dumps({"owner": None, "ts": time.time()}).encode()).decode()}
        if sha:
            body["sha"] = sha
        requests.put(
            f"https://api.github.com/repos/{CREDS_REPO}/contents/login_lock.json",
            headers={"Authorization": f"Bearer {GITHUB_TOKEN}",
                     "Accept": "application/vnd.github+json"}, json=body, timeout=15)
    except Exception as e:
        print("lock release failed:", e)


_vapid = {}


def get_vapid():
    """VAPID keypair, generated once and kept in the private repo (never in the public one)."""
    if _vapid:
        return _vapid
    obj, _ = _gh_read_json("vapid.json")
    if obj and obj.get("private") and obj.get("public"):
        _vapid.update(obj)
        return _vapid
    from py_vapid import Vapid, b64urlencode
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    v = Vapid()
    v.generate_keys()
    priv = v.private_pem()
    _vapid["private"] = priv.decode() if isinstance(priv, bytes) else priv
    pub = b64urlencode(v.public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint))
    _vapid["public"] = pub.decode() if isinstance(pub, bytes) else pub
    _gh_write_json("vapid.json", _vapid)
    return _vapid


_subs_file = os.environ.get("SUBS_FILE", "/tmp/push_subs.json")


def load_subs():
    try:
        with open(_subs_file) as f:
            return json.load(f)
    except Exception:
        pass
    obj, _ = _gh_read_json("push_subs.json")
    return obj or []


def save_subs(subs):
    try:
        with open(_subs_file, "w") as f:
            json.dump(subs, f)
    except Exception as e:
        print("subs save failed:", e)
    _, sha = _gh_read_json("push_subs.json")
    _gh_write_json("push_subs.json", subs, sha)


def _login():
    """Login and persist the rotated credentials (token chain discipline).
    Backs off after failures so a suspended IP is never hammered."""
    global _backoff_until
    wait = _backoff_until - time.time()
    if wait > 0:
        raise RuntimeError(f"pronote login backoff, retry in {int(wait)}s")
    global last_error
    locked = _login_lock_acquire()
    try:
        # Fresh read INSIDE the lock: another instance may have just rotated.
        creds = _load_creds_github() or _load_creds_local()
        if not creds:
            raise RuntimeError("no credentials available")
        try:
            client = pronotepy.Client.token_login(**creds)
            if not client.logged_in:
                raise RuntimeError("pronote login failed (credentials rejected)")
        except Exception as e:
            # One retry with re-read creds: covers a concurrent rotation finishing
            # just after our first read.
            print("pronote login error, retrying with fresh creds:", e)
            time.sleep(5)
            creds = _load_creds_github() or creds
            try:
                client = pronotepy.Client.token_login(**creds)
                if not client.logged_in:
                    raise RuntimeError("pronote login failed (credentials rejected)")
            except Exception as e2:
                last_error = f"{type(e2).__name__}: {e2}"
                print("pronote login error:", last_error)
                _backoff_until = time.time() + 600  # 10 min cooldown after a failed login
                raise
        _backoff_until = 0.0
        last_error = ""
        _save_creds(client.export_credentials())
        return client
    finally:
        if locked:
            _login_lock_release()


def bootstrap(qr_json, pin):
    """One-shot recovery: convert a fresh mobile QR code into a token chain."""
    global _client, _backoff_until, last_error
    import uuid as _uuid
    locked = _login_lock_acquire()
    try:
        with _lock:
            client = pronotepy.Client.qrcode_login(qr_json, str(pin), str(_uuid.uuid4()))
            if not client.logged_in:
                last_error = "bootstrap: qrcode_login rejected"
                raise RuntimeError(last_error)
            creds = client.export_credentials()
            _save_creds(creds)
            _client = client
            _backoff_until = 0.0
            last_error = ""
        return True
    finally:
        if locked:
            _login_lock_release()


def get_client():
    global _client
    with _lock:
        if _client is None:
            _client = _login()
        else:
            try:
                if _client.session_check():
                    _save_creds(_client.export_credentials())
            except Exception:
                _client = _login()
        return _client


def _strip_html(s):
    if not s:
        return ""
    s = re.sub(r"<br\s*/?>", "\n", s)
    s = re.sub(r"</(p|div|li)>", "\n", s)
    s = re.sub(r"<[^>]+>", "", s)
    return html.unescape(s).strip()


def _lesson_json(l):
    return {
        "start": l.start.strftime("%H:%M"),
        "end": l.end.strftime("%H:%M"),
        "day": l.start.strftime("%Y-%m-%d"),
        "subject": l.subject.name if l.subject else "Cours",
        "teacher": l.teacher_name or "",
        "room": getattr(l, "classroom", "") or "",
        "canceled": bool(l.canceled),
        "status": getattr(l, "status", "") or "",
        "is_eval": bool(l.subject and "valuation" in l.subject.name.lower()),
    }


def fetch_all():
    """Share one upstream sync between scheduled, manual, and page loads."""
    global _last_sync_attempt
    with _refresh_lock:
        now = time.monotonic()
        if _last_sync_attempt is not None and now - _last_sync_attempt < CACHE_TTL:
            if _cache["data"]:
                return _cache["data"]
            raise RuntimeError("Pronote sync temporarily unavailable")
        _last_sync_attempt = now
        return _fetch_all()


def _fetch_all():
    global _cache
    now = time.time()
    try:
        client = get_client()
    except Exception as e:
        print("pronote unavailable:", e)
        if _cache["data"]:
            stale = dict(_cache["data"])
            stale["stale"] = True
            _cache["data"] = stale
            return stale
        raise
    today = datetime.date.today()
    monday = today - datetime.timedelta(days=today.weekday())
    week_end = monday + datetime.timedelta(days=6)

    data = {"fetched_at": datetime.datetime.now().isoformat(timespec="seconds")}

    # Lessons: this week + next week (week-range fetch; single-day ranges are unreliable)
    lessons = []
    for d0, d1 in ((monday, week_end), (monday + datetime.timedelta(days=7),
                                        week_end + datetime.timedelta(days=7))):
        try:
            lessons += client.lessons(d0, d1)
        except Exception as e:
            print("lessons fetch error:", e)
    seen = set()
    lessons_json = []
    for l in sorted(lessons, key=lambda x: x.start):
        key = (l.start, l.end, l.subject.name if l.subject else "", bool(l.canceled))
        if key in seen:
            continue
        seen.add(key)
        lessons_json.append(_lesson_json(l))
    # Dedupe replacements: drop a canceled lesson when a non-canceled one overlaps its slot
    active = [l for l in lessons_json if not l["canceled"]]
    def overlapped_by_active(l):
        return any(a["day"] == l["day"] and a["start"] < l["end"] and a["end"] > l["start"]
                   for a in active)
    lessons_json = [l for l in lessons_json if not l["canceled"] or not overlapped_by_active(l)]
    data["lessons"] = lessons_json

    # Homework: today -> +14 days
    hw = []
    try:
        hw = client.homework(today, today + datetime.timedelta(days=14))
    except Exception as e:
        print("homework fetch error:", e)
    data["homework"] = [
        {
            "id": str(h.id),
            "subject": h.subject.name if h.subject else "?",
            "description": _strip_html(h.description),
            "due": h.date.strftime("%Y-%m-%d"),
            "done": bool(h.done),
        }
        for h in sorted(hw, key=lambda x: x.date)
    ]

    # Discussions (read-only in v1)
    discs = []
    try:
        for d in list(client.discussions())[:15]:
            item = {
                "subject": getattr(d, "subject", "") or "(sans objet)",
                "unread": bool(getattr(d, "unread", False)),
                "messages": [],
            }
            try:
                # `messages` is a property (makes a request per access)
                msgs = d.messages
                for m in msgs:
                    created = getattr(m, "created", None) or getattr(m, "date", None)
                    author = getattr(m, "author", None) or "Moi"
                    item["messages"].append({
                        "author": author,
                        "date": created.strftime("%d/%m %H:%M") if created else "",
                        "content": _strip_html(getattr(m, "content", "") or ""),
                    })
            except Exception as e:
                item["messages_unavailable"] = True
                print("discussion messages fetch error:", type(e).__name__)
            try:
                item["author"] = item["messages"][-1]["author"] if item["messages"] else ""
            except Exception:
                item["author"] = ""
            discs.append(item)
    except Exception as e:
        print("discussions fetch error:", e)
    data["discussions"] = discs[:15]

    # Vie scolaire: absences, retards, sanctions (read-only)
    viesco = {"absences": [], "delays": [], "punishments": []}
    try:
        period = client.current_period
        for a in period.absences:
            viesco["absences"].append({
                "from": a.from_date.strftime("%d/%m %H:%M") if getattr(a, "from_date", None) else "",
                "to": a.to_date.strftime("%H:%M") if getattr(a, "to_date", None) else "",
                "hours": getattr(a, "hours", "") or "",
                "justified": bool(getattr(a, "justified", False)),
                "reasons": ", ".join(getattr(a, "reasons", []) or []),
            })
        for d in period.delays:
            viesco["delays"].append({
                "date": d.date.strftime("%d/%m") if getattr(d, "date", None) else "",
                "minutes": getattr(d, "minutes", "") or "",
                "justified": bool(getattr(d, "justified", False)),
                "reason": getattr(d, "justification", "") or "",
            })
        for pu in period.punishments:
            given = getattr(pu, "given", None)
            viesco["punishments"].append({
                "date": given.strftime("%d/%m") if given else "",
                "nature": getattr(pu, "nature", "") or "",
                "reasons": ", ".join(getattr(pu, "reasons", []) or []),
                "giver": getattr(pu, "giver", "") or "",
                "duration": str(getattr(pu, "duration", "") or ""),
                "exclusion": bool(getattr(pu, "exclusion", False)),
            })
    except Exception as e:
        print("viesco fetch error:", e)
    data["viesco"] = viesco

    # Informations et sondages (read-only in v1)
    infos = []
    try:
        for i in list(client.information_and_surveys())[:10]:
            item = {
                "id": str(i.id),
                "title": i.title or "(sans titre)",
                "author": getattr(i, "author", "") or "",
                "date": i.creation_date.strftime("%d/%m") if getattr(i, "creation_date", None) else "",
                "category": getattr(i, "category", "") or "",
                "survey": bool(getattr(i, "survey", False)),
                "read": bool(getattr(i, "read", True)),
                "content": "",
            }
            try:
                item["content"] = _strip_html(i.content() or "")
            except Exception as e:
                print("info content fetch error:", type(e).__name__)
            infos.append(item)
    except Exception as e:
        print("infos fetch error:", e)
    data["infos"] = infos

    # Grades for current period (best effort)
    grades = []
    try:
        for p in client.periods:
            for g in p.grades:
                grades.append({
                    "subject": g.subject.name if g.subject else "?",
                    "grade": g.grade,
                    "out_of": g.out_of,
                    "date": g.date.strftime("%d/%m") if g.date else "",
                    "comment": _strip_html(getattr(g, "comment", "") or ""),
                })
    except Exception as e:
        print("grades fetch error:", e)
    data["grades"] = sorted(grades, key=lambda x: x["date"])[-40:]

    # Canteen menu (best effort)
    menus = []
    try:
        for m in client.menus(today, today + datetime.timedelta(days=7)):
            menus.append({
                "date": m.date.strftime("%Y-%m-%d"),
                "is_lunch": bool(getattr(m, "is_lunch", True)),
                "name": getattr(m, "name", "") or "",
            })
    except Exception as e:
        print("menus fetch error:", e)
    data["menus"] = menus

    with _lock:
        _cache = {"ts": now, "data": data}
    try:
        with open(os.environ.get("SNAPSHOT_FILE", "/tmp/pronote_snapshot.json"), "w") as f:
            json.dump(data, f)
    except Exception:
        pass
    return data


def _restore_snapshot():
    global _cache
    try:
        with open(os.environ.get("SNAPSHOT_FILE", "/tmp/pronote_snapshot.json")) as f:
            data = json.load(f)
        data["stale"] = True
        _cache = {"ts": 0.0, "data": data}
    except Exception:
        pass


_restore_snapshot()


def force_refresh():
    return fetch_all()


def set_homework_done(hw_id, done):
    with _refresh_lock:
        client = get_client()
        today = datetime.date.today()
        for h in client.homework(today, today + datetime.timedelta(days=14)):
            if str(h.id) == str(hw_id):
                h.set_done(done)
                if _cache["data"]:
                    for item in _cache["data"]["homework"]:
                        if str(item["id"]) == str(hw_id):
                            item["done"] = done
                return True
        return False


def _refresh_loop(interval=3600):
    while True:
        time.sleep(interval)
        try:
            force_refresh()
            print("hourly refresh done")
        except Exception as e:
            print("hourly refresh failed:", e)


def start_background():
    t = threading.Thread(target=_refresh_loop, daemon=True)
    t.start()
