/* Espace Joseph — front logic */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];

const TITLES = { accueil: "Accueil", today: "Emploi du temps", hw: "Devoirs", disc: "Communication", chat: "Assistant" };
const COLORS = ["#5e5ce6", "#0a84ff", "#30d158", "#ff9f0a", "#ff453a", "#bf5af2", "#64d2ff", "#ffd60a", "#ff6482", "#6ac4dc", "#98989d"];
function subjColor(name) {
  let h = 0;
  for (const c of name) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return COLORS[h % COLORS.length];
}
const escapeText = value => String(value ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;", "<":"&lt;", ">":"&gt;", "\"":"&quot;", "'":"&#39;"})[c]);
const fmtDay = iso => new Date(iso + "T12:00:00").toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long" });

/* ---------- Sheen: specular highlight follows pointer ---------- */
function bindSheen(el) {
  el.addEventListener("pointermove", e => {
    const r = el.getBoundingClientRect();
    el.style.setProperty("--mx", ((e.clientX - r.left) / r.width * 100) + "%");
    el.style.setProperty("--my", ((e.clientY - r.top) / r.height * 100) + "%");
  }, { passive: true });
  el.addEventListener("pointerleave", () => {
    el.style.setProperty("--my", "-10%");
  }, { passive: true });
}
new MutationObserver(() => $$(".glass").forEach(el => { if (!el._sheen) { el._sheen = 1; bindSheen(el); } }))
  .observe(document.body, { childList: true, subtree: true });
$$(".glass").forEach(el => { el._sheen = 1; bindSheen(el); });

/* ---------- Scroll: collapse title + sheen drift on scroll ---------- */
let lastY = 0;
addEventListener("scroll", () => {
  document.body.classList.toggle("scrolled", scrollY > 30);
  const d = Math.min(100, Math.abs(scrollY - lastY));
  lastY = scrollY;
  document.querySelectorAll(".card").forEach(c => {
    const r = c.getBoundingClientRect();
    c.style.setProperty("--my", Math.max(-10, Math.min(110, (innerHeight / 2 - r.top) / r.height * 50)) + "%");
  });
}, { passive: true });

/* ---------- Tabs ---------- */
const tabs = $$(".tab");
const views = { accueil: $("#view-accueil"), today: $("#view-today"), hw: $("#view-hw"), disc: $("#view-disc"), chat: $("#view-chat") };
function moveIndicator(btn) {
  const ind = $("#tab-ind");
  ind.style.left = btn.offsetLeft + "px";
  ind.style.width = btn.offsetWidth + "px";
}
tabs.forEach(t => t.addEventListener("click", () => {
  tabs.forEach(x => x.classList.remove("on"));
  t.classList.add("on");
  moveIndicator(t);
  Object.values(views).forEach(v => v.classList.remove("active"));
  views[t.dataset.view].classList.add("active");
  $("#title").textContent = t.dataset.view === "today" ? "Emploi du temps" : TITLES[t.dataset.view];
  $("#chatbar").classList.toggle("show", t.dataset.view === "chat");
  scrollTo({ top: 0, behavior: "smooth" });
}));
function initIndicator() { moveIndicator($(".tab.on")); }
addEventListener("load", () => { initIndicator(); requestAnimationFrame(initIndicator); });
addEventListener("resize", initIndicator);
if (document.fonts && document.fonts.ready) document.fonts.ready.then(initIndicator);
initIndicator();

/* ---------- Data ---------- */
async function api(path, opts) {
  const r = await fetch(path, opts);
  if (r.status === 401) { location.href = "/login"; throw new Error("auth"); }
  return r.json();
}

function lessonCard(l) {
  const c = subjColor(l.subject);
  const el = document.createElement("div");
  el.className = "card glass pressable row" + (l.canceled ? " canceled" : "");
  el.innerHTML = `
    <div class="pill" style="background:linear-gradient(160deg, ${c}e6, ${c}99)">${l.start}<small>${l.end}</small></div>
    <div class="l-info">
      <div class="l-subject">${escapeText(l.subject)}</div>
      <div class="l-meta">${escapeText([l.teacher, l.room].filter(Boolean).join(" · "))}</div>
    </div>
    ${l.canceled ? '<span class="badge-cancel">ANNULÉ</span>' : ""}
    ${l.is_eval && !l.canceled ? '<span class="badge-eval">ÉVAL</span>' : ""}`;
  return el;
}

async function loadEDT(offset) {
  const box = $("#lessons-list");
  box.innerHTML = '<div class="empty">Chargement…</div>';
  if (offset === 2) {
    const { lessons } = await api("/api/edt");
    if (!lessons.length) { box.innerHTML = '<div class="empty"><span class="big">🎉</span>Aucun cours trouvé</div>'; return; }
    box.innerHTML = "";
    let lastDay = "";
    const todayIso = new Date().toLocaleDateString("sv");
    lessons.forEach(l => {
      if (l.day < todayIso) return;
      if (l.day !== lastDay) {
        lastDay = l.day;
        const h = document.createElement("div");
        h.className = "hw-date";
        h.textContent = fmtDay(l.day);
        box.appendChild(h);
      }
      box.appendChild(lessonCard(l));
    });
    if (!box.children.length) box.innerHTML = '<div class="empty"><span class="big">🎉</span>Aucun cours à venir</div>';
    return;
  }
  const d = new Date(); d.setDate(d.getDate() + offset);
  const { lessons } = await api("/api/edt?date=" + d.toLocaleDateString("sv"));
  box.innerHTML = "";
  if (!lessons.length) {
    box.innerHTML = '<div class="empty"><span class="big">🎉</span>Pas de cours ' + (offset ? "demain" : "aujourd'hui") + "</div>";
    return;
  }
  lessons.forEach(l => box.appendChild(lessonCard(l)));
}

$("#edt-seg").addEventListener("click", e => {
  const b = e.target.closest("button");
  if (!b) return;
  $$("#edt-seg button").forEach(x => x.classList.remove("on"));
  b.classList.add("on");
  loadEDT(+b.dataset.d);
});

async function loadHW() {
  const box = $("#hw-list");
  box.innerHTML = '<div class="empty">Chargement…</div>';
  const { homework } = await api("/api/homework");
  box.innerHTML = "";
  if (!homework.length) { box.innerHTML = '<div class="empty"><span class="big">✅</span>Aucun devoir. Profite !</div>'; return; }
  let lastDue = "";
  homework.forEach(h => {
    if (h.due !== lastDue) {
      lastDue = h.due;
      const el = document.createElement("div");
      el.className = "hw-date";
      el.textContent = "Pour le " + fmtDay(h.due);
      box.appendChild(el);
    }
    const el = document.createElement("div");
    el.className = "card glass pressable row hw" + (h.done ? " done" : "");
    el.innerHTML = `
      <div class="check ${h.done ? "done" : ""}">✓</div>
      <div class="l-info">
        <div class="l-subject" style="color:${subjColor(h.subject)}">${escapeText(h.subject)}</div>
        <div class="hw-desc">${escapeText(h.description)}</div>
      </div>`;
    el.querySelector(".check").addEventListener("click", async ev => {
      ev.stopPropagation();
      const done = !el.classList.contains("done");
      el.classList.toggle("done", done);
      el.querySelector(".check").classList.toggle("done", done);
      api("/api/homework/done", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: h.id, done }) }).catch(() => {});
    });
    box.appendChild(el);
  });
}

/* ---------- Communication : sous-onglets ---------- */
$$("#comm-seg button").forEach(b => b.addEventListener("click", () => {
  $$("#comm-seg button").forEach(x => x.classList.toggle("on", x === b));
  $("#info-list").hidden = b.dataset.c !== "info";
  $("#disc-list").hidden = b.dataset.c !== "disc";
}));

async function loadInfo() {
  const box = $("#info-list");
  box.innerHTML = '<div class="empty">Chargement…</div>';
  let infos = [];
  try { infos = (await api("/api/info")).infos || []; } catch {}
  box.innerHTML = "";
  if (!infos.length) { box.innerHTML = '<div class="empty"><span class="big">📰</span>Aucune information</div>'; return; }
  infos.forEach(i => {
    const el = document.createElement(i.content ? "details" : "div");
    el.className = "card glass disc info";
    const head = `
        <div class="avatar" style="background:linear-gradient(160deg, #0a84ffe6, #0a84ff99)">i</div>
        <div class="l-info">
          <div class="l-subject">${escapeText(i.title)}</div>
          <div class="l-meta">${escapeText([i.author, i.date].filter(Boolean).join(" · "))}</div>
        </div>
        ${i.survey ? '<span class="badge-info badge-survey">Sondage</span>' : (i.category ? `<span class="badge-info">${escapeText(i.category)}</span>` : "")}
        ${!i.read ? '<div class="dot"></div>' : ""}`;
    if (i.content) {
      el.innerHTML = `
      <summary class="d-top">${head}
        <div class="chevron" aria-hidden="true">▾</div>
      </summary>
      <div class="msgs"><div class="d-msg"><div class="msg-body">${escapeText(i.content)}</div></div></div>`;
    } else {
      el.innerHTML = `<div class="d-top">${head}</div>`;
    }
    box.appendChild(el);
  });
}

async function loadDisc() {
  const box = $("#disc-list");
  box.innerHTML = '<div class="empty">Chargement…</div>';
  const { discussions } = await api("/api/discussions");
  box.innerHTML = "";
  if (!discussions.length) { box.innerHTML = '<div class="empty"><span class="big">📭</span>Aucune discussion</div>'; return; }
  discussions.forEach(d => {
    const name = d.author || d.subject;
    const initials = name.split(/\s+/).map(w => w[0] || "").join("").slice(0, 2).toUpperCase() || "?";
    const last = d.messages.at(-1);
    const el = document.createElement("details");
    el.className = "card glass disc";
    el.innerHTML = `
      <summary class="d-top">
        <div class="avatar" style="background:linear-gradient(160deg, ${subjColor(name)}e6, ${subjColor(name)}99)">${escapeText(initials)}</div>
        <div class="l-info">
          <div class="l-subject">${escapeText(d.subject)}</div>
          <div class="l-meta">${last ? escapeText(last.author + (last.date ? " · " + last.date : "")) : ""}</div>
        </div>
        ${d.unread ? '<div class="dot"></div>' : ""}
        <div class="chevron" aria-hidden="true">▾</div>
      </summary>
      <div class="msgs">${d.messages.map(m => `
        <div class="d-msg"><div class="who">${escapeText(m.author + (m.date ? " · " + m.date : ""))}</div><div class="msg-body">${escapeText(m.content || "Aucun texte dans ce message.")}</div></div>`).join("") || '<div class="d-msg">Contenu indisponible. Réessaie après la prochaine synchronisation.</div>'}
      </div>`;
    box.appendChild(el);
  });
}

/* ---------- Accueil ---------- */
function switchTab(name) {
  const t = tabs.find(x => x.dataset.view === name);
  if (t) t.click();
}

async function loadAccueil() {
  const [edt, hwj, discj] = await Promise.all([
    api("/api/edt"), api("/api/homework"), api("/api/discussions")
  ]);
  const now = new Date();
  const todayIso = now.toLocaleDateString("sv");
  const nowHM = now.toTimeString().slice(0, 5);

  const upcoming = edt.lessons.filter(l => !l.canceled && (l.day > todayIso || (l.day === todayIso && l.end > nowHM)));
  const next = upcoming[0];
  const box = $("#acc-next");
  box.innerHTML = "";
  if (next) {
    const dayLabel = next.day === todayIso ? "aujourd'hui" :
      next.day === new Date(Date.now() + 864e5).toLocaleDateString("sv") ? "demain" : fmtDay(next.day);
    const el = document.createElement("div");
    el.className = "card glass pressable row";
    el.style.padding = "18px 16px";
    el.innerHTML = `
      <div class="pill" style="background:linear-gradient(160deg, ${subjColor(next.subject)}e6, ${subjColor(next.subject)}99)">${next.start}<small>${next.end}</small></div>
      <div class="l-info">
        <div class="l-meta" style="text-transform:uppercase;font-size:11px;letter-spacing:.06em">Prochain cours · ${dayLabel}</div>
        <div class="l-subject" style="font-size:19px">${escapeText(next.subject)}</div>
        <div class="l-meta">${escapeText([next.teacher, next.room].filter(Boolean).join(" · "))}</div>
      </div>`;
    el.addEventListener("click", () => switchTab("today"));
    box.appendChild(el);
  }

  const open = hwj.homework.filter(h => !h.done);
  $("#acc-hw-count").textContent = open.length || "";
  const hwBox = $("#acc-hw");
  hwBox.innerHTML = "";
  if (!open.length) hwBox.innerHTML = '<div class="empty" style="padding:16px">Rien à rendre, bien joué ✅</div>';
  open.slice(0, 3).forEach(h => {
    const el = document.createElement("div");
    el.className = "card glass pressable row hw";
    el.innerHTML = `
      <div class="l-info">
        <div class="l-subject" style="color:${subjColor(h.subject)}">${escapeText(h.subject)}</div>
        <div class="hw-desc">${escapeText(h.description.slice(0, 90))}${h.description.length > 90 ? "…" : ""}</div>
        <div class="l-meta">pour le ${fmtDay(h.due)}</div>
      </div>`;
    el.addEventListener("click", () => switchTab("hw"));
    hwBox.appendChild(el);
  });

  const week = [];
  for (let i = 0; i < 7; i++) week.push(new Date(Date.now() + i * 864e5).toLocaleDateString("sv"));
  const evals = edt.lessons.filter(l => l.is_eval && !l.canceled && week.includes(l.day));
  const evBox = $("#acc-evals");
  evBox.innerHTML = "";
  if (!evals.length) evBox.innerHTML = '<div class="empty" style="padding:16px">Aucune éval cette semaine 🎉</div>';
  const fmtShort = iso => new Date(iso + "T12:00:00").toLocaleDateString("fr-FR", { weekday: "short", day: "numeric" });
  let evTarget = evBox;
  let extra = null;
  evals.forEach((l, i) => {
    if (i === 4) {
      extra = document.createElement("details");
      const summary = document.createElement("summary");
      summary.textContent = `Voir les ${evals.length - i} autres`;
      extra.className = "eval-extra";
      extra.append(summary);
      evBox.append(extra);
      evTarget = extra;
    }
    const el = document.createElement("div");
    el.className = "card glass eval-mini";
    el.innerHTML = `
      <div class="ev-day">${fmtShort(l.day)}</div>
      <div class="l-info">
        <div class="l-subject">${escapeText(l.subject)}</div>
        <div class="l-meta">${l.start}–${l.end}${l.room ? " · " + escapeText(l.room) : ""}</div>
      </div>
      <span class="badge-eval">ÉVAL</span>`;
    evTarget.appendChild(el);
  });

  const unread = discj.discussions.filter(d => d.unread);
  $("#acc-unread-count").textContent = unread.length || "";
  const unBox = $("#acc-unread");
  unBox.innerHTML = "";
  if (!unread.length) unBox.innerHTML = '<div class="empty" style="padding:16px">Aucun message non lu</div>';
  unread.slice(0, 3).forEach(d => {
    const el = document.createElement("div");
    el.className = "card glass pressable row";
    el.innerHTML = `<div class="dot"></div><div class="l-info"><div class="l-subject">${escapeText(d.subject)}</div><div class="l-meta">${escapeText(d.author || "")}</div></div>`;
    el.addEventListener("click", () => switchTab("disc"));
    unBox.appendChild(el);
  });
}

/* ---------- Chat ---------- */
const history = [];
function addBubble(text, me) {
  const b = document.createElement("div");
  b.className = "bubble " + (me ? "me" : "bot glass");
  b.textContent = text;
  $("#chat-scroll").appendChild(b);
  views.chat.scrollIntoView(false);
  return b;
}
async function sendChat(text) {
  if (!text.trim()) return;
  addBubble(text, true);
  history.push({ role: "user", content: text });
  const tp = document.createElement("div");
  tp.className = "bubble bot glass typing";
  tp.innerHTML = "<i></i><i></i><i></i>";
  $("#chat-scroll").appendChild(tp);
  try {
    const { reply } = await api("/api/chat", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: text, history })
    });
    tp.remove();
    addBubble(reply, false);
    history.push({ role: "assistant", content: reply });
  } catch {
    tp.remove();
    addBubble("Oups, erreur de connexion. Réessaie.", false);
  }
}
$("#chat-send").addEventListener("click", () => { const i = $("#chat-input"); sendChat(i.value); i.value = ""; });
$("#chat-input").addEventListener("keydown", e => { if (e.key === "Enter") { sendChat(e.target.value); e.target.value = ""; } });
["Cours de demain ?", "Quoi réviser ?", "Devoirs à faire", "Messages non lus", "Mes évals de la semaine", "Menu cantine ?"].forEach(s => {
  const c = document.createElement("button");
  c.className = "chip glass pressable";
  c.textContent = s;
  c.addEventListener("click", () => sendChat(s));
  $("#chips").appendChild(c);
});

/* ---------- Pull to refresh ---------- */
let touchStartY = null;
addEventListener("touchstart", e => { if (scrollY === 0) touchStartY = e.touches[0].clientY; }, { passive: true });
addEventListener("touchend", async e => {
  if (touchStartY === null) return;
  const dy = e.changedTouches[0].clientY - touchStartY;
  touchStartY = null;
  if (dy > 90 && scrollY === 0) refreshScreen();
}, { passive: true });

/* ---------- Greeting & boot ---------- */
function greet() {
  const h = new Date().getHours();
  $("#greeting").textContent = (h < 18 ? "Bonjour" : "Bonsoir") + " Joseph — " +
    new Date().toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long" });
}
async function boot() {
  greet();
  try {
    const s = await api("/api/summary");
    const dt = new Date(s.fetched_at + "Z");
    $("#sync").textContent = "Synchronisé à " + dt.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
  } catch { $("#sync").textContent = ""; }
  const qp = new URLSearchParams(location.search);
  let d0 = 0;
  if (qp.has("d")) d0 = +qp.get("d");
  else {
    try {
      const chk = await api("/api/edt?date=" + new Date().toLocaleDateString("sv"));
      if (!chk.lessons.length) d0 = 1;
    } catch {}
  }
  $$("#edt-seg button").forEach(x => x.classList.toggle("on", +x.dataset.d === d0));
  loadEDT(d0);
  loadHW();
  loadInfo();
  loadDisc();
  loadAccueil();
  if (qp.get("tab") && views[qp.get("tab")]) {
    tabs.forEach(x => x.classList.toggle("on", x.dataset.view === qp.get("tab")));
    moveIndicator($(".tab.on"));
    Object.values(views).forEach(v => v.classList.remove("active"));
    views[qp.get("tab")].classList.add("active");
    $("#title").textContent = TITLES[qp.get("tab")];
    $("#chatbar").classList.toggle("show", qp.get("tab") === "chat");
  }
}
boot();

/* ---------- Manual refresh ---------- */
const refBtn = $("#refresh");
async function refreshScreen() {
  if (refBtn.disabled) return;
  refBtn.disabled = true;
  refBtn.classList.add("spin");
  $("#sync").textContent = "Actualisation…";
  try {
    const r = await api("/api/refresh", { method: "POST" });
    if (!r.ok) throw new Error("sync unavailable");
    const d = +($("#edt-seg .on")?.dataset.d || 0);
    await Promise.all([loadAccueil(), loadEDT(d), loadHW(), loadInfo(), loadDisc()]);
    const dt = new Date(r.fetched_at + "Z");
    $("#sync").textContent = "Dernière synchro : " + dt.toLocaleTimeString("fr-FR", { timeZone: "Europe/Paris", hour: "2-digit", minute: "2-digit" });
  } catch { $("#sync").textContent = "Synchro Pronote indisponible pour le moment"; }
  finally {
    refBtn.disabled = false;
    refBtn.classList.remove("spin");
  }
}
refBtn.addEventListener("click", refreshScreen);

if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
