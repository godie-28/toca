"use strict";
/* Expanded view: the same floating modules as the widget, plus everything that edits (tasks, detail,
   candidates, settings). Projects ⇄ Tasks is a reconfiguration of the same modules (FLIP), not a page.
   Tasks never touch project progress or the pulse (AGENTS.md rule 8). */
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const EVENT_LABEL = {
  progress: "Progreso", scope_increase: "Aumentó el alcance", scope_reduction: "Se redujo el alcance",
  decision: "Decisión", blocker: "Bloqueo", milestone_signal: "Posible hito alcanzado", activity: "Actividad",
};
const CERTAINTY = { confirmed: "confirmado", probable: "probable", provisional: "provisional" };
let state = { day: null, today: null, projects: [], data: null, panel: null, view: "projects", prefs: null, tasks: null, candidates: null, demo: null, cands: null, depOffset: 0 };

/* ---------------- helpers ---------------- */
async function api(path, opts = {}) {
  if (state.demo) {                                   // demo mode: fictitious data in memory, nothing reaches the backend
    const r = Demo.route(path, opts);
    if (r !== undefined) return JSON.parse(JSON.stringify(r));
  }
  const init = { method: opts.method || "GET", headers: {} };
  if (init.method !== "GET") init.headers["X-Pulso"] = "1";
  if (opts.json !== undefined) { init.body = JSON.stringify(opts.json); init.headers["Content-Type"] = "application/json"; }
  if (opts.body !== undefined) init.body = opts.body;
  const r = await fetch(path, init);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) { alert(data.error || r.statusText); throw new Error(data.error || r.statusText); }
  return data;
}
const post = (path, json) => api(path, { method: "POST", json: json || {} });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const reducedMotion = () => document.documentElement.classList.contains("rm");

function el(tag, attrs = {}, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null && v !== false) e.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) if (c !== null && c !== undefined && c !== false) e.append(c);
  return e;
}
const btn = (label, fn, cls = "btn") => el("button", { class: cls, onclick: async (e) => { e.stopPropagation(); await fn(e); } }, label);
const icon = (d) => { const s = document.createElementNS("http://www.w3.org/2000/svg", "svg"); s.setAttribute("viewBox", "0 0 14 14"); s.innerHTML = `<path d="${d}"/>`; return s; };

function fmtDay(day) {
  const d = new Date(day + "T12:00:00");
  const s = d.toLocaleDateString("es", { weekday: "short", day: "numeric", month: "short" }).replace(/\./g, "").toUpperCase();
  return day === state.today ? `HOY · ${s}` : s;
}
function shift(day, n) {
  const d = new Date(day + "T12:00:00"); d.setDate(d.getDate() + n);
  return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
}
const liveProjects = () => state.projects.filter((p) => ["active", "waiting", "paused", "closed"].includes(p.status));
const allProjectEntries = () => [...state.data.pulse, ...state.data.others];
const pulseOf = (pid) => state.data && state.data.pulse.find((p) => p.project_id === pid);
const emblemFor = (pid, px) => Emblems.of(pulseOf(pid), px);

/* FLIP: capture positions, change the layout, animate from the old place (reconfiguration, never a jump) */
function flipCapture(nodes) { const m = new Map(); for (const n of nodes) m.set(n, n.getBoundingClientRect()); return m; }
function flipPlay(before, ms = 420) {
  if (reducedMotion()) return;
  for (const [n, b] of before) {
    if (!n.isConnected) continue;
    const a = n.getBoundingClientRect();
    if (!a.width || !a.height) continue;
    const dx = b.left - a.left, dy = b.top - a.top, sx = b.width / a.width, sy = b.height / a.height;
    if (Math.abs(dx) < 1 && Math.abs(dy) < 1 && Math.abs(sx - 1) < 0.01 && Math.abs(sy - 1) < 0.01) continue;
    n.animate([{ transformOrigin: "top left", transform: `translate(${dx}px, ${dy}px) scale(${sx}, ${sy})` },
               { transformOrigin: "top left", transform: "none" }], { duration: ms, easing: "cubic-bezier(.2,.8,.2,1)" });
  }
}

/* ---------------- main screen ---------------- */
async function loadDay() {
  const data = await api("/api/day" + (state.day ? `?date=${state.day}` : ""));
  const prevCandidates = state.candidates;
  state.data = data; state.today = data.today; state.day = data.day;
  $("#dayLabel").textContent = fmtDay(data.day);
  $("#nextDay").disabled = data.day >= data.today;
  $("#todayBtn").hidden = data.day === data.today;
  try { state.cands = await api("/api/candidates" + (state.depOffset ? `?offset=${state.depOffset}` : "")); }
  catch (e) { state.cands = { capture: [], depuracion: {} }; }
  const cap = state.cands.capture || [], dep = state.cands.depuracion || {};
  const n = cap.length + (dep.total || 0);
  $("#candidatesPill").hidden = n === 0;
  $("#candidatesPill").textContent = n === 1 ? "1 posible proyecto" : `${n} posibles proyectos`;
  renderProjects(); renderOther(); renderDayModule();
  if (state.panel) renderPanel();
  // New signal: a project candidate from your conversations appeared during this session → detection, ending in the
  // proposal (never activation)
  state.candidates = new Set(cap.map((c) => c.key));
  if (prevCandidates && [...state.candidates].some((k) => !prevCandidates.has(k))) {
    proposeCandidates(cap.filter((c) => !prevCandidates.has(c.key)));
  }
}

async function proposeCandidates(fresh) {
  const convs = fresh.reduce((s, c) => s + (c.corroboration || 1), 0);
  await FX.detect({ signals: Math.max(3, convs), conversations: convs || fresh.length });
  $("#candidatesPill").classList.add("signal");
  setTimeout(() => $("#candidatesPill").classList.remove("signal"), 2600);
  openPanel({ type: "candidates" });
}

/* Web Capture delivered a message in the last 3 days: ChatGPT is live (it feeds context; the pulse reads the import). */
const liveCapture = (data) => !!(data && data.live_capture && Date.now() / 1000 - data.live_capture < 3 * 86400);

function renderProjects() {
  const data = state.data;
  const ul = $("#projects"); ul.textContent = "";
  $("#projectsEmpty").hidden = data.pulse.length > 0;
  $("#projCount").textContent = String(data.pulse.length).padStart(2, "0");
  const compact = state.view === "tasks";
  for (const p of data.pulse) {
    const b = p.progress;
    const inst = institutionLabel(p);
    ul.append(el("li", { class: `project s-${p.status}${p.stale ? " stale" : ""}`, "data-id": p.project_id, tabindex: "0", role: "button",
        title: `${p.name} · ${inst}. Pulso: ${pulseInfo(p).label}. Progreso: ${b.label}`,
        onclick: () => openPanel({ type: "project", id: p.project_id }),
        onkeydown: (e) => { if (e.key === "Enter") openPanel({ type: "project", id: p.project_id }); } },
      Emblems.of(p, compact ? 16 : 44, inst),
      el("span", { class: "names" }, el("span", { class: "inst" }, inst), el("span", { class: "pname" }, p.name)),
      pulseReading(p),
      p.subtitle ? el("span", { class: "psub" }, p.subtitle.text) : null,
      progressBar(b)));
  }
  const hint = $("#projectsHint"); hint.textContent = "";
  const parked = data.others.length;
  const fr = data.freshness || {};
  if (data.has_chatgpt && (fr.state === "delayed" || fr.state === "stale")) {
    hint.append(liveCapture(data) ? `Pulso con el historial de ChatGPT hasta ${fr.coverage_text}; lo nuevo llega por la captura en vivo al contexto de cada proyecto. `
                                  : `Datos de ChatGPT ${fr.label} (hasta ${fr.coverage_text}). `);
  }
  if (!data.has_chatgpt) {
    hint.append("Barrerapp reconstruirá tus proyectos con tu historial de ChatGPT. ",
      btn("Importar", () => openPanel({ type: "settings" }), "link"));
  } else if (parked) {
    hint.append(btn(parked === 1 ? "1 proyecto en espera o pausa" : `${parked} proyectos en espera o pausa`, () => openPanel({ type: "settings" }), "link"));
  }
  hint.hidden = !hint.childNodes.length;
  FX.restamp(ul);
  requestAnimationFrame(() => snapBars(ul));
}

function renderDayModule() {
  const d = new Date(state.data.day + "T12:00:00");
  $("#dayNum").textContent = String(d.getDate()).padStart(2, "0");
  $("#dayName").textContent = d.toLocaleDateString("es", { weekday: "long", month: "short" }).replace(/\./g, "");
  const jan1 = new Date(d.getFullYear(), 0, 1);
  $("#dayWeek").textContent = "Semana " + Math.ceil(((d - jan1) / 864e5 + jan1.getDay() + 1) / 7);
  const pulse = state.data.pulse;
  const greens = pulse.filter((p) => p.status === "GREEN").length;
  const blocked = pulse.filter((p) => pulseInfo(p).key === "blocker").length;
  const t = state.tasks || { pending: [], history: [] };
  const start = new Date(state.data.today + "T00:00:00").getTime() / 1000;
  const doneToday = t.history.filter((h) => h.status === "done" && h.closed_at >= start).length;
  const dl = $("#dayStats"); dl.textContent = "";
  for (const [k, v, c] of [["Proyectos activos", pulse.length, ""], ["Con progreso reciente", greens, greens ? "g" : ""],
                           ["Bloqueados", blocked, blocked ? "o" : ""], ["Tareas", `${doneToday} / ${doneToday + t.pending.length}`, ""]]) {
    dl.append(el("dt", {}, k), el("dd", { class: c }, String(v)));
  }
  const fr = state.data.freshness || {};
  const f = $("#dayFresh");
  const live = liveCapture(state.data) && fr.state !== "fresh";
  f.textContent = !state.data.has_chatgpt ? "ChatGPT · sin datos importados"
    : live ? `ChatGPT · en vivo · pulso hasta ${fr.coverage_day}`
    : `ChatGPT · ${fr.label || "estado desconocido"}${fr.coverage_text ? " · hasta " + fr.coverage_text : ""}`;
  f.classList.toggle("late", state.data.has_chatgpt && !live && (fr.state === "delayed" || fr.state === "stale"));
}

function renderOther() {
  const list = state.data.other.filter((o) => o.kind !== "unlabeled" || state.data.other.length > 1);
  $("#otherBox").hidden = list.length === 0;
  const ul = $("#other"); ul.textContent = "";
  for (const o of list) {
    ul.append(el("li", { class: "kind-" + o.kind, title: o.kind_label || "" },
      el("span", { class: "title" }, o.title),
      o.percent ? el("span", { class: "pct" }, `${o.percent}%`) : null));
  }
}

/* ---------------- panel (detail, candidates, settings) ---------------- */
function openPanel(panel) { state.panel = panel; $("#overlay").hidden = false; document.body.classList.add("panel-open"); renderPanel(); }
function closePanel() { state.panel = null; $("#overlay").hidden = true; document.body.classList.remove("panel-open"); $("#panelBody").textContent = ""; }
async function refreshAll() { await loadView(); await loadProjects(); await loadTasks(); await loadDay(); }

function renderPanel() {
  const body = $("#panelBody"); const pnl = state.panel;
  const scroll = body.parentNode.scrollTop;
  body.textContent = "";
  if (pnl.type === "project") {
    const p = allProjectEntries().find((x) => x.project_id === pnl.id);
    if (!p) return closePanel();
    body.append(p.demo ? Demo.detail(p) : projectDetail(p));
  } else if (pnl.type === "demo-candidate") {
    body.append(Demo.candidate());
  } else if (pnl.type === "candidates") {
    body.append(candidatesView());
  } else if (pnl.type === "new-project") {
    body.append(newProjectView());
  } else {
    body.append(settingsView());
  }
  body.parentNode.scrollTop = scroll;
}

/* Candidates (V1): explicit project phrases from your conversations, and the Depuración review of the ChatGPT export
   (last 120 days), a few at a time. Nothing is activated without your answer. */
function candidatesView() {
  const cands = state.cands || { capture: [], depuracion: {} };
  const box = el("div", {}, el("h3", {}, "Posibles proyectos"),
    el("p", { class: "quiet" }, "Nada se activa solo: decide qué son. Puedes cambiarlo después."));
  const cap = cands.capture || [];
  if (cap.length) {
    box.append(el("h4", {}, "De tus conversaciones"));
    for (const c of cap) {
      const act = (action) => post("/api/proposals", { key: c.key, action }).then(refreshAll);
      box.append(el("div", { class: "candidate", "data-key": c.key },
        el("div", {}, el("strong", {}, c.title)),
        el("div", { class: "small quiet" }, (c.detail && c.detail.why) || "", " · ", sourceNames(c.sources)),
        el("div", { class: "fix" }, btn("Crear", () => act("create"), "btn primary"), btn("En espera", () => act("waiting")),
          btn("Algún día", () => act("someday")), btn("No es proyecto", () => act("not_project")))));
    }
  }
  box.append(depuracionView(cands.depuracion || {}));
  return box;
}

const SOURCE_NAME = { chatgpt_web: "ChatGPT", claude_web: "Claude web", claude_code_hook: "Claude Code", git: "git", recurring: "varias sesiones", zip: "ZIP" };
const sourceNames = (list) => (list || []).map((x) => SOURCE_NAME[x] || x).join(" + ");
const fmtWhen = (ts) => ts ? new Date(ts * 1000).toLocaleString("es", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "—";

function depuracionView(dep) {
  const box = el("div", { class: "depuracion" }, el("h4", {}, "Depuración · últimos 120 días de ChatGPT"));
  if (!dep.scanned) {
    const out = el("span", { class: "small quiet" });
    box.append(el("p", { class: "small quiet" }, dep.available ? "Encontré tu exportación de ChatGPT. Solo leo los metadatos y las conversaciones de los últimos 120 días (nunca adjuntos ni imágenes) y te propongo candidatos; nada se activa." : "No encuentro la exportación de ChatGPT (data\\imports)."),
      dep.available ? btn("Analizar últimos 120 días", async () => { out.textContent = " Analizando… (puede tardar un minuto)"; await post("/api/depuracion", { action: "scan" }); await refreshAll(); }, "btn primary") : "", out);
    return box;
  }
  box.append(el("p", { class: "small quiet" }, `${dep.conversations} conversaciones analizadas · ${dep.total} candidatos por revisar · ${dep.decided} decididos.`));
  for (const c of dep.batch || []) {
    const decide = (decision) => post("/api/depuracion", { id: c.id, decision }).then(refreshAll);
    box.append(el("div", { class: "candidate" },
      el("div", {}, el("strong", {}, c.name), " ", el("span", { class: "quiet small" }, c.probable_label)),
      el("div", { class: "small quiet" }, c.last ? `Última actividad: ${new Date(c.last * 1000).toLocaleDateString("es")} · ` : "", c.why),
      (c.evidence || []).length ? el("div", { class: "small quiet" }, "Evidencia: ", c.evidence.join(" · ")) : "",
      el("div", { class: "fix" }, btn("Activar", () => decide("activate"), "btn primary"), btn("En espera", () => decide("waiting")),
        btn("Algún día", () => decide("someday")), btn("Cerrado", () => decide("closed")), btn("Descartar", () => decide("discard")),
        btn("No era proyecto", () => decide("not_project")))));
  }
  if (dep.total > (dep.batch || []).length) {
    box.append(el("div", { class: "fix" }, btn("Siguiente tanda", async () => { state.depOffset += 5; await loadDay(); }, "link"),
      state.depOffset ? btn("Volver al principio", async () => { state.depOffset = 0; await loadDay(); }, "link") : ""));
  }
  return box;
}

function contextField(p, field, label) {
  const f = p.context[field];
  const base = `/api/projects/${p.project_id}`;
  const box = el("div", { class: "ctx" }, el("div", { class: "ctx-label" }, label));
  const val = el("div", { class: "ctx-value" });
  const edit = () => {
    const input = el("input", { value: f.value || "", class: "ctx-input" });
    const save = async () => {
      const value = input.value.trim(); if (!value) return;
      await post(`${base}/edit`, { field, value, milestone: p.context.milestone.value });
      await refreshAll();
    };
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") save(); if (e.key === "Escape") renderPanel(); });
    val.replaceChildren(input, btn("Guardar", save, "btn primary"), btn("Cancelar", () => renderPanel(), "link"));
    input.focus();
  };
  if (f.status === "proposed") {
    val.append(el("span", { class: "badge" }, "propuesta"), " ", f.value,
      f.source ? el("div", { class: "small quiet" }, `de «${f.source.title}» (${f.source.day})`) : null,
      el("div", { class: "fix" },
        btn("Aceptar", async () => { await post(`${base}/accept`, { field, value: f.value, milestone: p.context.milestone.value }); await refreshAll(); }, "btn primary"),
        btn("Corregir", edit),
        btn("No es correcto", async () => { await post(`${base}/dismiss`, { field, value: f.source.text }); await refreshAll(); })));
  } else if (f.status === "confirmed") {
    val.append(f.value, " ", btn("Corregir", edit, "link"));
  } else {
    const gtKnows = p.ground_truth && p.ground_truth.sections.some((s) => s.kind === (field === "milestone" ? "milestone_current" : field));
    val.append(el("span", { class: "quiet" }, gtKnows ? "Sin inferencia de ChatGPT todavía (lo conocido está arriba). " : "Por reconstruir desde ChatGPT. "),
      btn("Escribir", edit, "link"));
  }
  box.append(val);
  return box;
}

/* The owner registers a milestone → the «Sello de hito» plays on the project row (real trigger). */
async function reachMilestone(p, body) {
  const before = p.progress && p.progress.inputs ? p.progress.inputs : { milestones_reached: 0, milestones_open: 0 };
  await post(`/api/projects/${p.project_id}/reach`, body);
  closePanel();
  await refreshAll();
  const fresh = pulseOf(p.project_id);
  const row = document.querySelector(`#projects .project[data-id="${p.project_id}"]`);
  const inputs = fresh && fresh.progress && fresh.progress.inputs ? fresh.progress.inputs : before;
  const n = Math.max(before.milestones_reached + 1, inputs.milestones_reached);
  await FX.seal({ row, emblem: p.institution && p.institution.key, badge: (fresh || p).badge, name: p.name, n, total: n + (inputs.milestones_open || 0), title: body.title });
  // FIN DE FASE (level 3 strong): this milestone closed the last open one → the phase opening follows
  if (before.milestones_open > 0 && inputs.milestones_open === 0) {
    const secs = (fresh && fresh.ground_truth && fresh.ground_truth.sections) || [];
    const gtReached = (secs.find((s) => s.kind === "milestone_reached") || { items: [] }).items.map((i) => i.text);
    const owner = ((fresh && fresh.context && fresh.context.milestones_reached) || []).map((m) => m.title);
    await sleep(250);
    FX.phase({ n, labels: [...gtReached, ...owner], title: body.title });
  }
}

function projectDetail(p) {
  const base = `/api/projects/${p.project_id}`;
  const ctx = p.context;
  const det = el("div", { class: "detail", "data-id": p.project_id });
  const isActive = p.project_status === "active";
  det.append(el("h3", {}, Emblems.of(p, 48, institutionLabel(p)), p.name),
    el("div", { class: "inst-line" }, institutionLabel(p), p.institution && p.institution.confirmed ? ` · ${p.institution.source}` : ""),
    p.subtitle ? el("div", { class: "subtitle" }, p.subtitle.text, p.subtitle.certainty !== "confirmed"
      ? el("span", { class: "badge" }, CERTAINTY[p.subtitle.certainty]) : null) : "",
    isActive ? pulseReading(p) : el("div", { class: "quiet" }, p.status_label));
  if (isActive) det.append(el("p", { class: "why-line" }, p.reason));
  det.append(progressBlock(p.progress), unitsBlock(p), contextBlock(p), badgeBlock(p));
  for (const ev of (p.evidence || []).filter((e) => e.text)) {
    det.append(el("div", { class: "ev" }, el("strong", {}, `${EVENT_LABEL[ev.type] || ev.type}: `), `“${ev.text}”`,
      el("span", { class: "quiet small" }, ` — ${ev.title} (${ev.day})`)));
  }
  if (p.has_evidence) det.append(el("div", { class: "small quiet" }, ctx.situation));
  if (state.data.chatgpt_until && state.data.chatgpt_until < state.data.day) {
    det.append(el("div", { class: "small quiet" }, `Datos de ChatGPT hasta el ${state.data.chatgpt_until}.`));
  }
  if (p.ground_truth) det.append(groundTruthBlock(p.ground_truth));
  else if (p.hint) det.append(el("div", { class: "ctx" }, el("div", { class: "ctx-label" }, "Descripción inicial"), el("div", { class: "small" }, p.hint)));
  det.append(el("h4", { class: "layer" }, "Inferido de ChatGPT", el("span", { class: "quiet" }, " · propuestas automáticas, a confirmar")),
    contextField(p, "objective", "Objetivo"), contextField(p, "milestone", "Hito actual"),
    contextField(p, "criterion", "Criterio de progreso"));
  for (const r of ctx.reached_proposals || []) {
    det.append(el("div", { class: "proposal" }, "¿Alcanzaste el hito? ", el("em", {}, `“${r.text}”`), ` (${r.day})`,
      el("div", { class: "fix" },
        btn("Sí, hito alcanzado", () => reachMilestone(p, { title: ctx.milestone.value, evidence: r }), "btn primary"),
        btn("No", async () => { await post(`${base}/dismiss`, { field: "reached", value: r.text }); await refreshAll(); }))));
  }
  const today = (p.today_events || []).filter((e) => e.type !== "decision");
  if (today.length) {
    det.append(el("div", { class: "ctx" }, el("div", { class: "ctx-label" }, "Este día"),
      el("ul", { class: "events plainlist" }, ...today.map((e) => el("li", { class: "ev-" + e.type }, el("strong", {}, EVENT_LABEL[e.type] + ": "), e.text)))));
  }
  if (ctx.decisions.length) {
    det.append(el("div", { class: "ctx" }, el("div", { class: "ctx-label" }, "Últimas decisiones"),
      el("ul", { class: "plainlist small" }, ...ctx.decisions.map((d) => el("li", {}, `“${d.text}” `, el("span", { class: "quiet" }, d.day))))));
  }
  if (ctx.milestones_reached.length) {
    det.append(el("div", { class: "ctx" }, el("div", { class: "ctx-label" }, "Hitos alcanzados"),
      el("ul", { class: "plainlist small" }, ...ctx.milestones_reached.map((m) => el("li", {}, "✓ " + m.title)))));
  }
  const eps = state.data.episodes.filter((e) => e.project_id === p.project_id);
  if (eps.length) {
    det.append(el("div", { class: "ctx-label" }, "Conversaciones de este día"));
    for (const ep of eps) for (const c of ep.details.conversations) det.append(convBlock(c, isActive));
  }
  const setStatus = (status) => post(`${base}/status`, { status }).then(refreshAll);
  const actions = el("div", { class: "fix actions-row" });
  if (p.project_status !== "active") actions.append(btn("Activar", () => setStatus("active"), "btn primary"));
  if (p.project_status !== "paused") actions.append(btn("Pausar", () => setStatus("paused")));
  if (p.project_status !== "waiting") actions.append(btn("En espera", () => setStatus("waiting")));
  if (p.project_status !== "someday") actions.append(btn("Algún día", () => setStatus("someday")));
  if (p.project_status !== "closed") actions.append(btn("Cerrado", () => setStatus("closed")));
  actions.append(
    btn("Hito alcanzado", async () => {
      const title = ctx.milestone.value || prompt("¿Qué hito alcanzaste?");
      if (!title || !confirm(`¿Registrar como alcanzado el hito «${title}»?`)) return;
      await reachMilestone(p, { title });
    }),
    btn("Renombrar", async () => {
      const name = prompt("Nuevo nombre", p.name); if (!name || name === p.name) return;
      await post(`${base}/rename`, { name }); await refreshAll();
    }),
    btn("Descartar", () => setStatus("discarded")),
    btn("Eliminar", async () => {
      if (!confirm(`¿Eliminar «${p.name}»? Desaparece de Barrerapp; la evidencia y el historial se conservan.`)) return;
      await post(`${base}/delete`); await refreshAll();
    }, "btn danger"));
  det.append(actions);
  if (p.history && p.history.length) {
    det.append(el("details", { class: "small" }, el("summary", {}, "Historial"),
      el("ul", { class: "plainlist" }, ...p.history.map((h) =>
        el("li", { class: "quiet" }, new Date(h.created_at * 1000).toLocaleDateString("es"), " · ", h.action, h.detail ? ` · ${h.detail}` : "")))));
  }
  return det;
}

/* Work units (V1): PROJECT → WORK UNITS → TODAY. Committed units are the current scope; «Hacer hoy» adds a reference
   to Today (never a copy); proposals from your conversations wait for your answer; resolved ones stay as history. */
function unitsBlock(p) {
  const units = p.units || [];
  const box = el("div", { class: "ctx units" }, el("div", { class: "ctx-label" }, "Unidades de trabajo"));
  const act = async (w, action, body) => { await post(`/api/work_units/${w.id}/${action}`, body); await refreshAll(); };
  const open = units.filter((w) => w.state === "committed" || w.state === "in_progress");
  const proposed = units.filter((w) => w.state === "proposed");
  const resolved = units.filter((w) => w.state === "done" || w.state === "verified");
  const ul = el("ul", { class: "plainlist unit-list" });
  for (const w of open) {
    const li = el("li", { class: "unit s-" + w.state + (w.in_today ? " in-today" : ""), "data-id": w.id },
      el("button", { class: "check", title: "Marcar hecha", "aria-label": "Marcar hecha", onclick: async (e) => {
        const rect = li.getBoundingClientRect();
        li.classList.add("is-completing");
        await sleep(reducedMotion() ? 150 : 420);
        await act(w, "complete");
        const proj = pulseOf(p.project_id) || p;
        FX.taskReward({ rect, emblem: (proj.institution && proj.institution.key) || "none", badge: proj.badge,
                        label: `UNIDAD RESUELTA · ${p.name.toUpperCase()}` });
      } }),
      el("span", { class: "unit-title", title: "Clic para renombrar", onclick: async () => {
        const title = prompt("¿Qué hay que resolver?", w.title); if (title && title.trim() !== w.title) await act(w, "rename", { title });
      } }, w.title),
      w.state === "in_progress" ? el("span", { class: "badge" }, "en curso") : "",
      el("span", { class: "unit-actions" },
        w.in_today ? el("span", { class: "today-tag" }, "En Hoy") : "",
        w.in_today ? btn("Quitar de hoy", () => act(w, "untoday"), "link") : btn("Hacer hoy", () => act(w, "today"), "btn today-btn"),
        btn("Descartar", () => confirm(`¿Descartar «${w.title}»? Sale del alcance; queda en el historial.`) && act(w, "discard"), "link quiet")));
    ul.append(li);
  }
  box.append(open.length ? ul : el("p", { class: "small quiet" }, "Sin unidades comprometidas todavía."));
  // new work unit: one field
  const input = el("input", { placeholder: "¿Qué hay que resolver?", maxlength: 200, class: "unit-input", "aria-label": "Nueva unidad de trabajo" });
  const onlyProp = el("input", { type: "checkbox" });
  const add = async () => {
    const title = input.value.trim(); if (!title) return;
    await post("/api/work_units", { project_id: p.project_id, title, state: onlyProp.checked ? "proposed" : "committed" });
    await refreshAll();
  };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") add(); });
  box.append(el("div", { class: "unit-new" }, input, btn("+ Unidad de trabajo", add, "btn"),
    el("label", { class: "small quiet unit-prop" }, onlyProp, " solo como propuesta")));
  // proposals: yours (proposed units) and from your conversations (never part of the scope until you accept)
  const props = (p.proposals || []).filter((x) => x.kind === "work_unit");
  if (proposed.length || props.length) {
    const pl = el("ul", { class: "plainlist unit-list proposals" });
    for (const w of proposed) {
      pl.append(el("li", { class: "unit s-proposed" }, el("span", { class: "unit-title" }, w.title),
        el("span", { class: "unit-actions" }, btn("Comprometer", () => act(w, "commit"), "btn"), btn("Descartar", () => act(w, "discard"), "link quiet"))));
    }
    for (const x of props) {
      const decide = (action) => post("/api/proposals", { key: x.key, action }).then(refreshAll);
      pl.append(el("li", { class: "unit s-proposed" }, el("span", { class: "unit-title" }, x.title,
          el("span", { class: "small quiet" }, ` · ${sourceNames(x.sources)}${x.corroboration > 1 ? ` · ${x.corroboration} menciones` : ""}`)),
        el("span", { class: "unit-actions" }, btn("Aceptar", () => decide("accept"), "btn"), btn("Descartar", () => decide("dismiss"), "link quiet"))));
    }
    box.append(el("div", { class: "ctx-label sub" }, "Propuestas"), pl);
  }
  const notes = (p.proposals || []).filter((x) => x.kind !== "work_unit");
  for (const x of notes) {
    const decide = (action) => post("/api/proposals", { key: x.key, action }).then(refreshAll);
    const label = { blocker: "Posible bloqueo", decision: "Posible decisión", verify: "¿Verificar?" }[x.kind] || x.kind;
    box.append(el("div", { class: "proposal small" }, el("strong", {}, label + ": "), x.title,
      el("div", { class: "fix" }, x.kind === "verify" ? btn("Verificar", () => decide("verify"), "btn") : "", btn("Ignorar", () => decide("dismiss"), "link"))));
  }
  if (resolved.length) {
    box.append(el("details", { class: "small resolved" }, el("summary", {}, `Resueltas (${resolved.length})`),
      el("ul", { class: "plainlist" }, ...resolved.map((w) => el("li", { class: "unit s-" + w.state },
        el("span", {}, (w.state === "verified" ? "✓✓ " : "✓ ") + w.title),
        el("span", { class: "quiet" }, ` · ${w.label}${w.done_at ? " " + new Date(w.done_at * 1000).toLocaleDateString("es") : ""} `),
        w.state === "done" ? btn("Verificar", () => act(w, "verify"), "link") : "", btn("Reabrir", () => act(w, "reopen"), "link"))))));
  }
  return box;
}

/* Recent context from capture (ChatGPT web, Claude web, Claude Code, git): activity, never progress. */
function contextBlock(p) {
  const c = p.capture;
  if (!c || !c.recent || !c.recent.length) return "";
  const today = Object.entries(c.today || {}).map(([s, n]) => `${n} ${SOURCE_NAME[s] || s}`).join(" · ");
  return el("div", { class: "ctx recent" }, el("div", { class: "ctx-label" }, "Contexto reciente"),
    el("div", { class: "small quiet" }, `Última actividad: ${fmtWhen(c.last_activity)}${today ? " · hoy: " + today : ""}`),
    el("ul", { class: "plainlist small" }, ...c.recent.map((r) => el("li", {}, el("span", { class: "quiet" }, `${fmtWhen(r.ts)} · ${SOURCE_NAME[r.source] || r.source} · `), r.label || ""))));
}

/* «+ Proyecto»: one question; Barrerapp proposes name, objective, institution (only if clear) and a few work units. */
function newProjectView() {
  const box = el("div", { class: "new-project" }, el("h3", {}, "Nuevo proyecto"));
  const ask = el("textarea", { rows: 3, placeholder: "¿Qué quieres lograr?  Ej.: Necesito crear el sitio web de mi negocio.", class: "np-ask" });
  const out = el("div", {});
  const render = (d, editing) => {
    out.textContent = "";
    if (!editing) {
      out.append(el("dl", { class: "cap-stats" },
        el("dt", {}, "Nombre"), el("dd", {}, d.name), el("dt", {}, "Objetivo"), el("dd", {}, d.objective),
        el("dt", {}, "Institución"), el("dd", {}, d.institution || "no confirmada"),
        el("dt", {}, "Unidades iniciales"), el("dd", {}, d.units.length ? d.units.join(" · ") : "ninguna")),
        el("div", { class: "fix" }, btn("Crear", () => create(d), "btn primary"), btn("Editar", () => render(d, true)), btn("Cancelar", closePanel, "link")));
      return;
    }
    const name = el("input", { value: d.name, maxlength: 120 }), objective = el("input", { value: d.objective, maxlength: 400 });
    const inst = el("input", { value: d.institution || "", placeholder: "Institución (opcional)" });
    const units = el("textarea", { rows: 4 }, d.units.join("\n"));
    out.append(el("div", { class: "np-edit" }, el("label", {}, "Nombre", name), el("label", {}, "Objetivo", objective), el("label", {}, "Institución", inst),
      el("label", {}, "Unidades de trabajo (una por línea)", units)),
      el("div", { class: "fix" }, btn("Crear", () => create({ name: name.value, objective: objective.value, institution: inst.value,
        units: units.value.split("\n").map((x) => x.trim()).filter(Boolean) }), "btn primary"), btn("Cancelar", closePanel, "link")));
  };
  const create = async (d) => {
    const proj = await post("/api/projects", d);
    await refreshAll();
    openPanel({ type: "project", id: proj.id });
  };
  box.append(ask, el("div", { class: "fix" }, btn("Proponer", async () => render(await post("/api/project_draft", { text: ask.value }), false), "btn primary"),
    btn("Cancelar", closePanel, "link")), out);
  setTimeout(() => ask.focus(), 50);
  return box;
}

/* Badge and institution (owner decisions). A badge is copied into Barrerapp's storage when chosen; removing it
   only returns to the placeholder (never touches the project, its history, progress or evidence). An institution
   badge is shared by every project of that institution; a project badge overrides it for one project only.
   Uploading a badge never creates or assigns an institution. */
function badgeBlock(p) {
  const inst = p.institution || {}, own = p.badges && p.badges.own, ib = p.badges && p.badges.institution;
  const box = el("div", { class: "ctx badge-block" }, el("div", { class: "ctx-label" }, "Insignia e institución"));
  const source = own ? "Insignia propia de este proyecto"
    : ib ? `Insignia de la institución ${inst.name} (compartida con sus proyectos)`
    : inst.confirmed ? `Emblema aprobado de ${inst.name}` : "Sin insignia: se muestra la marca neutra";
  box.append(el("div", { class: "badge-row" },
    Emblems.of(p, 48, institutionLabel(p)),
    el("span", { class: "badge-sizes", title: "Tamaños M · S · XS" }, Emblems.of(p, 32), Emblems.of(p, 24), Emblems.of(p, 16)),
    el("div", { class: "badge-src" }, el("div", {}, source),
      own || ib ? el("div", { class: "small quiet" }, `Archivo: ${(own || ib).name} · copia interna de Barrerapp`) : null)));
  const upload = (target, key, ask) => {
    const input = el("input", { type: "file", accept: ".svg,.png,image/svg+xml,image/png", hidden: true });
    input.onchange = async () => {
      const f = input.files[0]; if (!f) return;
      if (!/\.(svg|png)$/i.test(f.name)) return alert("Elige un archivo SVG o PNG.");
      if (ask && !confirm(ask)) return;
      try {
        await api(`/api/badges?target=${target}&key=${encodeURIComponent(key)}&name=${encodeURIComponent(f.name)}`,
                  { method: "POST", body: await f.arrayBuffer() });
      } catch (e) { return; }
      await refreshAll();
    };
    document.body.append(input); input.click(); setTimeout(() => input.remove(), 60000);
  };
  const remove = async (target, key, ask) => {
    if (!confirm(ask)) return;
    await post("/api/badge_remove", { target, key }); await refreshAll();
  };
  const row = el("div", { class: "fix" });
  if (own) row.append(btn("Reemplazar insignia", () => upload("project", p.project_id)),
                      btn("Quitar insignia", () => remove("project", p.project_id,
                        `¿Quitar la insignia de «${p.name}»? Solo vuelve a ${ib || inst.confirmed ? "la marca de su institución" : "la marca neutra"}; el proyecto, su historial y su progreso no cambian.`)));
  else row.append(btn(inst.confirmed ? "Insignia propia para este proyecto" : "Agregar insignia", () => upload("project", p.project_id), inst.confirmed ? "btn" : "btn primary"));
  box.append(row);
  if (inst.confirmed) {
    const shared = el("div", { class: "fix" });
    const others = (n) => n > 1 ? ` La comparten ${n} proyectos de ${inst.name}.` : "";
    api("/api/institutions").then((list) => {
      const me = list.find((i) => i.key === inst.key) || { projects: [] };
      const n = me.projects.length;
      shared.append(btn(ib ? "Reemplazar insignia de la institución" : "Agregar insignia de la institución",
                        () => upload("institution", inst.key, ib && n > 1 ? `¿Reemplazar la insignia de ${inst.name}?${others(n)}` : null)));
      if (ib) shared.append(btn("Quitar insignia de la institución", () => remove("institution", inst.key,
        `¿Quitar la insignia de ${inst.name}?${others(n)} Vuelven al emblema aprobado o a la marca neutra; el archivo se conserva.`)));
    }).catch(() => {});
    box.append(shared);
  }
  // institution: declared by the owner, never inferred from a badge
  const sel = el("select", { class: "inst-select", "aria-label": "Institución del proyecto" });
  sel.append(el("option", { value: "" }, inst.confirmed ? `Institución: ${inst.name}` : "Institución: no confirmada"));
  api("/api/institutions").then((list) => {
    for (const i of list) if (i.key !== inst.key) sel.append(el("option", { value: i.name }, `Pertenece a ${i.name}`));
    if (inst.confirmed) sel.append(el("option", { value: "-" }, "Institución no confirmada"));
    sel.append(el("option", { value: "+" }, "Nueva institución…"));
  }).catch(() => {});
  sel.onchange = async () => {
    let name = sel.value;
    if (!name) return;
    if (name === "+") name = (prompt("Nombre de la institución") || "").trim();
    if (!name) { sel.value = ""; return; }
    await post(`/api/projects/${p.project_id}/institution`, { name: name === "-" ? null : name });
    await refreshAll();
  };
  box.append(el("div", { class: "fix" }, sel));
  return box;
}

function progressBlock(b) {
  const box = el("div", { class: "ctx progress-block" }, el("div", { class: "ctx-label" }, "Progreso actual"),
    progressBar(b, "big"),
    el("div", {}, el("strong", {}, b.percent !== null ? `${b.label} · ${b.percent} %` : b.label)));
  if (b.explain.length) box.append(el("ul", { class: "plainlist small" }, ...b.explain.map((x) => el("li", {}, x))));
  box.append(el("div", { class: "small quiet" }, "Foto del estado actual: lo resuelto frente a todo lo que hoy se considera necesario. ",
    "Si el alcance crece, la barra baja sin que se pierda trabajo. Las tareas no la mueven."));
  requestAnimationFrame(() => snapBars(box));
  return box;
}

function groundTruthBlock(gt) {
  const src = gt.sources.map((s) => `${s.ref} (v${s.version}), cierto al ${s.known_on}`).join("; ");
  const box = el("div", { class: "gt" },
    el("h4", { class: "layer" }, "Lo que ya sabemos", el("span", { class: "quiet" }, " · ground truth")),
    el("div", { class: "small quiet" }, `Fuente: ${src}`, gt.confidence ? ` · confianza: ${gt.confidence}` : ""));
  for (const s of gt.sections) {
    const ordered = s.kind === "milestone_reached";
    box.append(el("div", { class: "ctx" }, el("div", { class: "ctx-label" }, s.label),
      el(ordered ? "ol" : "ul", { class: "plainlist small gt-list" }, ...s.items.map((i) => el("li", {},
        ordered ? "✓ " : "", i.text, i.certainty !== "confirmed" ? el("span", { class: "badge" }, CERTAINTY[i.certainty]) : null)))));
  }
  if (gt.unknown.length) {
    box.append(el("div", { class: "ctx unknown" }, el("div", { class: "ctx-label" }, "Desconocido"),
      el("ul", { class: "plainlist small" }, ...gt.unknown.map((u) => el("li", {}, el("strong", {}, u.label + ": "), el("span", { class: "quiet" }, u.note))))));
  }
  return box;
}

function convBlock(conv, withProgress) {
  const fix = el("div", { class: "fix" });
  const correct = async (kind) => { await post("/api/corrections", { signal_keys: [conv.signal_key], kind }); await refreshAll(); };
  if (withProgress) {
    fix.append(btn("No fue progreso", () => correct("not_progress")), btn("Sí fue progreso", () => correct("confirm_progress")),
      btn("No estaba bloqueado", () => correct("not_blocked")), btn("No cambió el alcance", () => correct("not_scope")));
  }
  fix.append(el("select", {
    onchange: async (e) => {
      if (e.target.value === "keep") return;
      await post("/api/conversations/link", { conversation_id: conv.conversation_id, project_id: e.target.value ? Number(e.target.value) : null });
      await refreshAll();
    } },
    el("option", { value: "keep" }, "Pertenece a…"),
    ...liveProjects().filter((p) => p.id !== conv.project_id).map((p) => el("option", { value: p.id }, p.name)),
    el("option", { value: "" }, "Ningún proyecto")));
  const link = conv.reference && !conv.reference.includes("/c/demo-")
    ? el("a", { href: conv.reference, target: "_blank", rel: "noopener" }, "abrir en ChatGPT ↗") : null;
  return el("div", { class: "conv" },
    el("div", {}, conv.title, " ", link, conv.corrected && conv.corrected.length ? el("span", { class: "badge" }, "corregido") : null),
    fix);
}

function settingsView() {
  const d = state.data;
  const box = el("div", { class: "settings" }, el("h3", {}, "Ajustes"));
  // Display and motion
  const prefs = state.prefs || {};
  const toggle = (title, help, checked, onchange) => el("label", { class: "toggle" },
    el("input", { type: "checkbox", checked: checked ? true : null, onchange: (e) => onchange(e.target.checked) }),
    el("span", { class: "toggle-text" }, el("span", { class: "toggle-title" }, title), el("span", { class: "toggle-help" }, help)));
  box.append(el("h4", {}, "Pantalla y movimiento"),
    el("div", { class: "toggles" },
      toggle("Secuencia de inicio del día", "System wake: la primera vez que abres Barrerapp cada día.", prefs.wake,
             async (v) => { state.prefs = await post("/api/ui", { wake: v }); }),
      toggle("Movimiento reducido", "Sin cámaras, barridos ni rotaciones: cada evento se muestra como una tarjeta fija.",
             prefs.motion === "reduced", async (v) => { state.prefs = await post("/api/ui", { motion: v ? "reduced" : "system" }); applyMotion(); })),
    el("p", { class: "small quiet toggle-note" }, "Si «Mostrar animaciones» está desactivado en Windows, el movimiento reducido se aplica siempre."));
  // V1: sources, last update, backup and start with Windows
  const health = el("div", { class: "capture" }, el("p", { class: "small quiet" }, "Leyendo el estado…"));
  box.append(el("h4", {}, "Fuentes"), health);
  api("/api/health").then((h) => renderHealth(health, h)).catch(() => { health.textContent = "No se pudo leer el estado."; });
  // Claude Capture (shadow mode): what Barrerapp may observe, and its state
  const cap = el("div", { class: "capture" }, el("p", { class: "small quiet" }, "Leyendo el estado…"));
  box.append(el("h4", {}, "Claude Capture"), cap);
  api("/api/claude_capture").then((st) => renderCapture(cap, st)).catch(() => { cap.textContent = "No se pudo leer el estado."; });
  // Web Conversation Capture (shadow mode): chatgpt.com and claude.ai from Chrome, through the local extension
  const web = el("div", { class: "capture", id: "webCapture" }, el("p", { class: "small quiet" }, "Leyendo el estado…"));
  box.append(el("h4", {}, "Web Conversation Capture"), web);
  api("/api/web_capture").then((st) => renderWebCapture(web, st)).catch(() => { web.textContent = "No se pudo leer el estado."; });
  // ChatGPT
  const result = el("p", { class: "small quiet importResult" });
  const file = el("input", { type: "file", accept: ".zip,.json", class: "importFile" });
  file.onchange = () => importFile(file, result);
  const disc = el("span", { class: "small quiet" });
  box.append(el("h4", {}, "ChatGPT"),
    el("p", { class: "small" }, "Pide la exportación en ChatGPT → Configuración → Controles de datos → Exportar datos. ",
      "Cuando llegue el correo, descarga el .zip: Barrerapp lo detecta solo en tu carpeta Descargas. También puedes subirlo aquí:"),
    file, result,
    el("p", { class: "small quiet" }, d.chatgpt_until ? `Datos de ChatGPT hasta el ${d.chatgpt_until}.` : "Aún no hay datos de ChatGPT."),
    el("div", {}, btn("Buscar proyectos de nuevo", async () => {
      const r = await post("/api/discover");
      disc.textContent = ` ${r.new_candidates} posibles proyectos nuevos.`;
      await refreshAll();
    }), disc));
  if (d.candidates.length) box.append(el("p", {}, btn(`Revisar ${d.candidates.length} posibles proyectos nuevos`, () => openPanel({ type: "candidates" }), "link")));
  // Other projects
  box.append(el("h4", {}, "Proyectos en espera, pausados o terminados"));
  const others = el("ul", { class: "plainlist", id: "parked" });
  for (const p of d.others) {
    others.append(el("li", { "data-id": p.project_id }, btn(p.name, () => openPanel({ type: "project", id: p.project_id }), "link"),
      el("span", { class: "quiet small" }, ` ${p.status_label} `),
      btn("Activar", () => post(`/api/projects/${p.project_id}/status`, { status: "active" }).then(refreshAll), "link")));
  }
  box.append(d.others.length ? others : el("p", { class: "small quiet" }, "Ninguno."));
  // Independent activities and discarded
  box.append(el("h4", {}, "Actividades y descartados"));
  const rej = el("ul", { class: "plainlist", id: "rejected" });
  for (const p of d.rejected) {
    rej.append(el("li", { "data-id": p.id }, p.name, " ", el("span", { class: "quiet small" }, `(${p.status_label}) `),
      btn("Es un proyecto", () => post(`/api/projects/${p.id}/status`, { status: "active" }).then(refreshAll), "link"),
      btn("Eliminar", async () => { if (confirm(`¿Eliminar «${p.name}»?`)) { await post(`/api/projects/${p.id}/delete`); await refreshAll(); } }, "link danger")));
  }
  box.append(d.rejected.length ? rej : el("p", { class: "small quiet" }, "Nada."));
  // Manual creation (secondary)
  const form = el("form", { class: "inline-form", id: "manualForm" },
    el("input", { name: "name", placeholder: "Nombre", required: true, maxlength: 120 }),
    el("button", { type: "submit", class: "btn" }, "Crear"));
  form.onsubmit = async (e) => { e.preventDefault(); await post("/api/projects", { name: form.name.value }); form.reset(); await refreshAll(); };
  box.append(el("details", {}, el("summary", { class: "small" }, "Crear proyecto manualmente"),
    el("p", { class: "small quiet" }, "Solo si un proyecto no aparece en ChatGPT."), form));
  // Data
  const exp = el("span", { class: "small quiet" });
  box.append(el("h4", {}, "Datos"), el("p", { class: "small quiet", id: "dataDir" }),
    btn("Exportar a JSON/CSV", async () => { const r = await post("/api/export"); exp.textContent = " Exportado en " + r.folder; }), exp,
    el("details", {}, el("summary", { class: "small" }, "Datos de demostración (desarrollo)"),
      el("p", { class: "small quiet" }, d.has_demo ? "Hay datos de demostración cargados." : "No hay datos de demostración."),
      d.has_demo
        ? btn("Borrar datos demo", async () => { await post("/api/demo/clear"); await refreshAll(); }, "btn danger")
        : btn("Cargar datos demo", async () => { await post("/api/demo/load"); await refreshAll(); })),
    el("details", {}, el("summary", { class: "small" }, "Laboratorio de animación (modo demo · datos ficticios)"),
      el("p", { class: "small quiet" }, "Abre un escritorio de prueba con proyectos «DEMO — Animación 01…06» y un panel para disparar cada animación. ",
        "Todo vive en memoria: no se guarda nada y al salir desaparece. Atajo: Ctrl + Alt + Shift + D."),
      btn("Entrar en modo demo", () => { closePanel(); Demo.enter(); }, "btn primary")));
  api("/api/status").then((s) => { const n = $("#dataDir"); if (n) n.textContent = `Todo se guarda en ${s.data_dir}. Recolector: ${s.collector.running ? "activo" : "detenido"}.`; }).catch(() => {});
  return box;
}

function renderHealth(box, h) {
  const DOT = { ok: "s-shadow", degraded: "s-degraded", waiting: "s-testing", off: "s-disabled" };
  const LABEL = { ok: "activo", degraded: "degradado", waiting: "esperando datos", off: "inactivo" };
  box.textContent = "";
  const ul = el("ul", { class: "plainlist health" });
  for (const s of h.sources) {
    ul.append(el("li", { class: `cap-state ${DOT[s.state] || ""}`, "data-source": s.key }, el("span", { class: "cap-dot", "aria-hidden": "true" }),
      el("strong", {}, s.name), el("span", { class: "quiet" }, ` · ${LABEL[s.state] || s.state} · ${s.detail}`)));
  }
  const sync = h.sync;
  const t = sync && sync.today;
  box.append(ul,
    el("p", { class: "small" }, "Última actualización: ", el("strong", {}, sync ? new Date(sync.at * 1000).toLocaleTimeString("es", { hour: "2-digit", minute: "2-digit" }) : "—"),
      t ? el("span", { class: "quiet" }, ` · hoy: ${t.messages} mensajes nuevos · ${t.claude} eventos Claude · ${t.proposals} propuestas nuevas`) : "",
      " ", btn("Actualizar ahora", async () => { await post("/api/sync"); await refreshAll(); }, "link")),
    sync && sync.error ? el("p", { class: "small danger" }, sync.error) : "",
    el("p", { class: "small quiet" }, `Backup: ${h.backup.latest ? "último " + h.backup.latest : "todavía ninguno"} · ${h.backup.policy} · ${h.backup.folder}`),
    el("p", { class: "small quiet" }, `${h.version} · ${h.build}`));
  const s = window.pywebview && window.pywebview.api;
  if (s && s.set_autostart) {
    s.state().then((st) => {
      box.append(el("div", { class: "toggles" }, webToggle("Iniciar Barrerapp con Windows", "Arranca como widget compacto, sin abrir la ventana grande.",
        st.autostart, async (v) => { await s.set_autostart(v); })));
    }).catch(() => {});
  }
}

function renderCapture(box, st) {
  const when = (ts) => ts ? new Date(ts * 1000).toLocaleString("es", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "—";
  const reload = async (p) => { try { renderCapture(box, await p); } catch (e) { /* the API already showed the error */ } };
  box.textContent = "";
  box.append(
    el("div", { class: `cap-state s-${st.state}` }, el("span", { class: "cap-dot", "aria-hidden": "true" }), "Estado: ", el("strong", {}, st.label)),
    el("p", { class: "small quiet" }, "Modo sombra: Barrerapp guarda en este equipo evidencia mínima de tu trabajo con Claude Code en los repositorios ",
      "autorizados. Todavía no la usa: no cambia el progreso, el pulso, los hitos, el alcance, las tareas ni el estado de ningún proyecto."),
    el("dl", { class: "cap-stats" },
      el("dt", {}, "Sesiones capturadas"), el("dd", {}, String(st.sessions)),
      el("dt", {}, "Última sesión"), el("dd", {}, st.last_session ? `${when(st.last_session.at)} · ${st.last_session.repo || "—"}` : "—"),
      el("dt", {}, "Último evento"), el("dd", {}, when(st.last_event_at))),
    st.error ? el("p", { class: "small danger" }, st.error) : "",
    el("div", { class: "ctx-label" }, "Repositorios autorizados"));
  const ul = el("ul", { class: "plainlist cap-repos" });
  for (const r of st.repos) {
    ul.append(el("li", {}, el("div", {}, el("strong", {}, r.name), " ", el("span", { class: "small quiet" }, r.root)),
      el("div", { class: "small quiet" }, r.tests.length ? `Tests declarados: ${r.tests[0]}${r.tests.length > 1 ? ` (+${r.tests.length - 1})` : ""}` : "Sin tests declarados",
        r.builds.length ? ` · Builds: ${r.builds[0]}${r.builds.length > 1 ? ` (+${r.builds.length - 1})` : ""}` : ""),
      btn("Quitar", () => confirm(`¿Dejar de observar «${r.name}»? La evidencia ya guardada se conserva.`) &&
        reload(post("/api/claude_capture_repo", { action: "remove", id: r.id })), "link danger")));
  }
  box.append(st.repos.length ? ul : el("p", { class: "small quiet" }, "Ninguno: Barrerapp no observa nada."),
    btn("Agregar repositorio", () => {
      const path = (prompt("Ruta de la carpeta del repositorio git que Barrerapp puede observar") || "").trim();
      if (path) reload(post("/api/claude_capture_repo", { action: "add", path }));
    }),
    el("details", { class: "small" }, el("summary", {}, "Qué captura y qué no"),
      el("p", {}, "Captura, solo en repos autorizados: inicio y fin de sesión, tus prompts (con secretos y correos ocultados), qué herramienta usó Claude y sobre qué ",
        "ruta relativa, cuántas líneas cambió, los comandos de test/build declarados con su resultado y conteos, y datos de git (commit, rama, rutas y número de líneas cambiadas)."),
      el("p", {}, "Nunca guarda: contenido de archivos ni de diffs, resultados de Read o Grep, la salida de los comandos, variables de entorno, secretos, ",
        "imágenes, el texto de las respuestas de Claude, ni nada de repositorios no autorizados. Todo queda en este equipo; no se envía nada por red.")));
}

function renderWebCapture(box, st) {
  const when = (ts) => ts ? new Date(ts * 1000).toLocaleString("es", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "—";
  const NAMES = { chatgpt_web: "ChatGPT", claude_web: "Claude web" };
  const HEALTH = { ok: "funcionando", idle: "sin conversación abierta", degraded: "degradado — la página cambió", no_label: "sin etiqueta" };
  const update = async (body) => { try { renderWebCapture(box, await post("/api/web_capture", body)); } catch (e) { /* the API already showed the error */ } };
  box.textContent = "";
  box.append(
    el("div", { class: `cap-state s-${st.state}` }, el("span", { class: "cap-dot", "aria-hidden": "true" }), "Estado: ", el("strong", {}, st.label)),
    el("p", { class: "small quiet" }, "Modo sombra: la extensión de Chrome guarda en este equipo tus mensajes de chatgpt.com y claude.ai para analizarlos más adelante. ",
      "Todavía no se usan: no crean proyectos ni tareas y no cambian el progreso, el pulso ni los hitos."));
  if (!st.host) {
    box.append(el("p", { class: "small" }, "Para activarla: ", el("code", {}, "py -3 -m pulso web-capture install"), " y carga la extensión en cada perfil de Chrome."));
    return;
  }
  const dl = el("dl", { class: "cap-stats" });
  for (const [src, s] of Object.entries(st.sources)) {
    const h = s.health ? ` · ${HEALTH[s.health.state] || s.health.state}` : "";
    dl.append(el("dt", {}, NAMES[src] || src), el("dd", {}, s.enabled ? `activo${h}` : "inactivo"));
  }
  dl.append(el("dt", {}, "Conversaciones capturadas"), el("dd", {}, String(st.conversations)),
    el("dt", {}, "Mensajes capturados"), el("dd", {}, String(st.messages)),
    el("dt", {}, "Último mensaje"), el("dd", {}, st.last_message
      ? `${when(st.last_message.at)} · ${NAMES[st.last_message.source] || st.last_message.source} · ${st.last_message.profile} · ${st.last_message.role === "user" ? "tú" : "respuesta"}` : "—"),
    el("dt", {}, "Modo"), el("dd", {}, "sombra (solo guarda evidencia)"));
  box.append(dl, st.error ? el("p", { class: "small danger" }, st.error) : "", el("div", { class: "ctx-label" }, "Perfiles de Chrome detectados"));
  const ul = el("ul", { class: "plainlist cap-repos" });
  for (const p of st.profiles) {
    const sites = Object.entries(p.sources).map(([src, s]) => `${NAMES[src] || src}: ${s.messages} mensajes${s.health && s.health.state !== "ok" ? ` (${HEALTH[s.health.state] || s.health.state})` : ""}`).join(" · ");
    ul.append(el("li", {}, el("div", {}, el("strong", {}, p.profile), " ", el("span", { class: "small quiet" }, `instalación ${p.install} · último ${when(p.last_at)}`)),
      el("div", { class: "small quiet" }, sites)));
  }
  box.append(st.profiles.length ? ul : el("p", { class: "small quiet" }, "Ninguno todavía: abre ChatGPT o Claude en un perfil con la extensión."));
  box.append(el("div", { class: "toggles" },
    webToggle("Captura web activa", "Al desactivarla la extensión deja de guardar mensajes; lo ya guardado se conserva.", st.enabled, (v) => update({ enabled: v })),
    webToggle("ChatGPT", "chatgpt.com", st.sources.chatgpt_web.enabled, (v) => update({ sources: { chatgpt_web: v } }), !st.enabled),
    webToggle("Claude web", "claude.ai", st.sources.claude_web.enabled, (v) => update({ sources: { claude_web: v } }), !st.enabled)),
    el("details", { class: "small" }, el("summary", {}, "Qué captura y qué no"),
      el("p", {}, "Captura, solo en chatgpt.com y claude.ai: el texto de tus mensajes y de las respuestas, quién lo escribió, la conversación (id y título), ",
        "la hora y la etiqueta del perfil de Chrome. Los secretos, tokens y correos se ocultan antes de guardar."),
      el("p", {}, "Nunca guarda: otras webs, la página completa, adjuntos, imágenes, formularios, teclas, portapapeles, cookies ni contraseñas. ",
        "No envía nada por red ni a ninguna IA, y no importa conversaciones antiguas.")));
}

function webToggle(title, help, checked, onchange, disabled = false) {
  const input = el("input", { type: "checkbox" });
  input.checked = !!checked;
  input.disabled = !!disabled;
  input.onchange = () => onchange(input.checked);
  return el("label", { class: "toggle" }, input,
    el("span", { class: "toggle-text" }, el("span", { class: "toggle-title" }, title), el("span", { class: "toggle-help" }, help)));
}

async function importFile(input, out) {
  const f = input.files[0]; if (!f) return;
  out.textContent = "Importando y reconstruyendo proyectos…";
  try {
    const r = await api("/api/import/chatgpt", { method: "POST", body: await f.arrayBuffer() });
    const dd = r.discovery || {};
    out.textContent = `${r.conversations} conversaciones leídas · ${dd.linked_to_existing || 0} asociadas a proyectos · ${dd.new_candidates || 0} posibles proyectos nuevos.`;
    const msg = out.textContent;
    await refreshAll();
    const again = $(".importResult"); if (again) again.textContent = msg;
  } catch (err) { out.textContent = "Error: " + err.message; }
}

/* ---------------- tasks ----------------
   One motion language: AGREGAR registro · COMPLETAR confirmación · BORRAR purga · MOVER recalibración ·
   EDITAR desbloquear → modificar → confirmar · VINCULAR conexión. Completing never touches project progress. */
function projectOptions(selected) {
  return [el("option", { value: "" }, "Sin proyecto"),
    ...liveProjects().map((p) => el("option", { value: p.id, selected: p.id === selected }, p.name))];
}

async function loadTasks(data, fx = {}) {
  data = data || await api("/api/tasks");
  state.tasks = data;
  const before = fx.flip ? fx.flip : null;
  const ul = $("#tasks"); ul.textContent = "";
  data.pending.forEach((t, i) => ul.append(taskItem(t, i, data.pending, fx)));
  if (!data.pending.length) {
    const done = doneToday(data);
    ul.append(done ? el("li", { class: "day-clear-note" }, `Día despejado · ${done} resuelta${done === 1 ? "" : "s"} hoy · nada pendiente`)
                   : el("li", { class: "quiet" }, "Sin tareas pendientes."));
  }
  $("#taskCount").textContent = String(data.pending.length).padStart(2, "0");
  renderSuggestions(data.suggestions || []);
  const h = $("#history"); h.textContent = "";
  $("#historyCount").textContent = data.history.length ? `(${data.history.length})` : "";
  $("#historyBox").hidden = data.history.length === 0;
  for (const t of data.history) {
    h.append(el("li", { class: t.status },
      el("span", { class: "mark" }, t.status === "done" ? "✓" : "✕"),
      el("span", { class: "t" }, t.title, t.project_name ? el("span", { class: "quiet small" }, ` · ${t.project_name}`) : null),
      el("button", { class: "link", onclick: async () => loadTasks(await post(`/api/tasks/${t.id}/restore`), { newIds: new Set([t.id]) }) }, "Recuperar")));
  }
  if (before) {
    const map = new Map();
    for (const li of $$("#tasks .task")) { const b = before.get(Number(li.dataset.id)); if (b) map.set(li, b); }
    flipPlay(map, 300);
  }
  if (state.data) renderDayModule();
}

/* «Sugerido para hoy»: at most three, never added on its own. */
function renderSuggestions(list) {
  const ul = $("#suggestions"); if (!ul) return;
  ul.textContent = "";
  $("#suggestBox").hidden = !list.length;
  for (const sg of list) {
    const act = async (action) => loadTasks(await post("/api/suggestions", { key: sg.key, action, work_unit_id: sg.work_unit_id, proposal_key: sg.proposal_key }),
                                            action === "today" ? { newIds: new Set() } : {});
    ul.append(el("li", { class: "suggestion", "data-key": sg.key },
      el("div", { class: "text" }, sg.title, el("div", { class: "small quiet" }, el("span", { class: "proj" }, emblemFor(sg.project_id, 12), sg.project), ` · ${sg.why}`)),
      el("span", { class: "actions-inline" }, btn("Hacer hoy", async () => { await act("today"); await loadDay(); }, "btn today-btn"), btn("Ignorar", () => act("ignore"), "link"))));
  }
}

function taskItem(t, index, all, fx) {
  const marks = [fx.newIds && fx.newIds.has(t.id) ? "is-new" : "", fx.moved === t.id ? "is-moved" : "",
                 fx.confirmed === t.id ? "is-confirmed" : "", fx.linked === t.id ? "is-linked" : ""].filter(Boolean).join(" ");
  const li = el("li", { class: "task" + (t.project_name ? " linked" : "") + (t.work_unit_id ? " unit-ref" : "") + (t.important ? " important" : "") + (marks ? " " + marks : ""),
                        draggable: "true", "data-id": t.id });
  const move = async (delta) => {
    const ids = all.map((x) => x.id); const j = index + delta;
    if (j < 0 || j >= ids.length) return;
    [ids[index], ids[j]] = [ids[j], ids[index]];
    const flip = capturePositions();
    loadTasks(await post("/api/tasks/reorder", { ids }), { flip, moved: t.id });
  };
  const text = el("div", { class: "text", title: "Clic para editar" }, t.title,
    t.project_name ? el("div", {}, el("span", { class: "proj" }, emblemFor(t.project_id, 12), t.project_name),
      t.work_unit_id ? el("span", { class: "unit-tag" }, " · unidad de trabajo") : null) : null);
  text.addEventListener("click", () => startEdit(li, t));
  li.append(
    el("span", { class: "handle", title: "Arrastra para reordenar" }, "⋮⋮"),
    el("button", { class: "check", title: t.work_unit_id ? "Completar: la unidad de trabajo queda hecha" : "Completar (no cambia ningún proyecto)", "aria-label": "Completar",
                   onclick: async () => {
                     if (li.classList.contains("is-completing")) return;
                     const rect = li.getBoundingClientRect();
                     li.querySelector(".text").append(el("span", { class: "resolved-tag" },
                       "Resuelta · " + new Date().toLocaleTimeString("es", { hour: "2-digit", minute: "2-digit" })));
                     li.classList.add("is-completing");                       // level 1: confirmation (≈ 520 ms)
                     await sleep(reducedMotion() ? 200 : 520);
                     const data = await post(`/api/tasks/${t.id}/complete`);
                     loadTasks(data);
                     if (t.work_unit_id) loadDay();
                     rewardAfterComplete(t, rect, data);                       // level 2 only with context
                   } }),
    text,
    el("span", { class: "actions" },
      el("button", { class: "ib", title: "Subir", "aria-label": "Subir", onclick: () => move(-1) }, icon("M7 12V2M3 6L7 2L11 6")),
      el("button", { class: "ib", title: "Bajar", "aria-label": "Bajar", onclick: () => move(1) }, icon("M7 2V12M3 8L7 12L11 8")),
      el("button", { class: "ib imp", title: t.important ? "Quitar «importante»" : "Marcar como importante", "aria-label": "Importante",
                     "aria-pressed": String(!!t.important), onclick: async () => {
                       loadTasks(await api(`/api/tasks/${t.id}`, { method: "PUT", json: { important: !t.important } }), { confirmed: t.id });
                     } }, icon("M7 1L13 7L7 13L1 7Z")),
      el("button", { class: "ib", title: "Editar", "aria-label": "Editar", onclick: () => startEdit(li, t) }, icon("M2 12L3 9L10 2L12 4L5 11Z")),
      el("button", { class: "ib del", title: t.work_unit_id ? "Quitar de hoy (sigue en su proyecto)" : "Eliminar", "aria-label": t.work_unit_id ? "Quitar de hoy" : "Eliminar", onclick: async () => {
        li.classList.add("is-purging");
        await sleep(reducedMotion() ? 170 : 440);
        loadTasks(await post(`/api/tasks/${t.id}/${t.work_unit_id ? "unselect" : "delete"}`));
        if (t.work_unit_id && state.panel) loadDay();
      } }, icon("M3 3L11 11M11 3L3 11"))));
  li.addEventListener("dragstart", (e) => { li.classList.add("dragging"); e.dataTransfer.effectAllowed = "move"; });
  li.addEventListener("dragend", async () => {
    li.classList.remove("dragging");
    const flip = capturePositions();
    loadTasks(await post("/api/tasks/reorder", { ids: $$("#tasks .task").map((x) => Number(x.dataset.id)) }), { flip, moved: t.id });
  });
  return li;
}
function capturePositions() { const m = new Map(); for (const li of $$("#tasks .task")) m.set(Number(li.dataset.id), li.getBoundingClientRect()); return m; }

function startEdit(li, t) {
  if (li.querySelector("input.edit")) return;
  li.classList.add("is-unlocked");
  li.draggable = false;
  const input = el("input", { class: "edit", value: t.title, maxlength: 300, "aria-label": "Editar tarea" });
  const sel = el("select", { class: "edit-proj", "aria-label": "Vincular con un proyecto", hidden: t.work_unit_id ? true : null }, ...projectOptions(t.project_id));
  const save = async () => {
    const title = input.value.trim();
    if (!title) return loadTasks();
    const pid = sel.value ? Number(sel.value) : null;
    const data = await api(`/api/tasks/${t.id}`, { method: "PUT", json: t.work_unit_id ? { title } : { title, project_id: pid } });
    loadTasks(data, { confirmed: t.id, linked: pid && pid !== t.project_id ? t.id : null });
  };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") save(); if (e.key === "Escape") loadTasks(); });
  const box = el("div", { class: "text" }, input,
    el("div", { class: "edit-row" }, sel, el("button", { class: "btn primary", onclick: save }, "Guardar"), el("button", { class: "link", onclick: () => loadTasks() }, "Cancelar")));
  li.replaceChild(box, li.querySelector(".text"));
  input.focus();
}

document.addEventListener("dragover", (e) => {
  const dragging = document.querySelector(".task.dragging");
  const over = e.target.closest && e.target.closest(".task");
  if (!dragging || !over || over === dragging) return;
  e.preventDefault();
  const r = over.getBoundingClientRect();
  over.parentNode.insertBefore(dragging, e.clientY < r.top + r.height / 2 ? over : over.nextSibling);
});

async function loadProjects() {
  state.projects = await api("/api/projects");
  const sel = $("#taskProject"); const keep = sel.value;
  sel.textContent = ""; sel.append(...projectOptions(null)); sel.value = keep;
}

/* ---------------- feedback levels (rewards) ----------------
   L1 MICRO      every task action, 150–520 ms, CSS (registro, confirmación, purga, recalibración, desbloqueo, conexión)
   L2 DAILY      only with context and a cooldown: an important or project-linked task, a short run of resolved
                 tasks (every 5th within 15 min), and the strong one — the last pending task of the day (Día despejado),
                 which plays every time the queue empties: it waits for any running event and is never dropped
   L3 CINEMATIC  real events only: milestone (sello), end of phase (apertura de fase), new project signal (detección)
   Ten tasks in a row give ten micro confirmations, never ten cutscenes. No points, streaks, stars or sounds. */
const Reward = { recent: [], lastL2: 0, lastRun: 0 };
const L2_COOLDOWN = 8000, RUN_COOLDOWN = 120000, RUN_WINDOW = 15 * 60000, RUN_EVERY = 5;
function doneToday(data) {
  const start = new Date((state.data ? state.data.today : new Date().toISOString().slice(0, 10)) + "T00:00:00").getTime() / 1000;
  return data.history.filter((h) => h.status === "done" && h.closed_at >= start).length;
}
function rewardAfterComplete(t, rect, data) {
  const now = Date.now();
  Reward.recent = Reward.recent.filter((x) => now - x < RUN_WINDOW);
  Reward.recent.push(now);
  if (data.pending.length === 0) {                                          // L2 strong: the queue of the day is empty
    Reward.lastL2 = now;
    return FX.dayClear({ module: $("#taskMod"), count: Math.max(1, doneToday(data)) });
  }
  if (now - Reward.lastL2 < L2_COOLDOWN) return;                             // too soon: the micro confirmation is enough
  const proj = t.project_id && pulseOf(t.project_id);
  if (t.important || proj) {
    Reward.lastL2 = now;
    return FX.taskReward({ rect, emblem: proj ? (proj.institution && proj.institution.key) || "none" : undefined, badge: proj && proj.badge,
                           label: proj ? `${t.work_unit_id ? "UNIDAD RESUELTA" : "RESUELTA · VINCULADA A"} · ${proj.name.toUpperCase()}`.replace(" · · ", " · ") : "TAREA IMPORTANTE · RESUELTA" });
  }
  if (Reward.recent.length >= RUN_EVERY && Reward.recent.length % RUN_EVERY === 0 && now - Reward.lastRun > RUN_COOLDOWN) {
    Reward.lastL2 = Reward.lastRun = now;
    return FX.taskReward({ rect, label: `${Reward.recent.length} RESUELTAS EN ESTA SESIÓN DE TRABAJO` });
  }
}

/* ---------------- cinematic events: development triggers (simulation, nothing recorded) ---------------- */
function devEvent(kind) {
  if (!state.data || FX.isBusy()) return;
  const p = state.data.pulse[0];
  if (kind === "detect") return FX.detect({ signals: 4, conversations: 4 });
  if (kind === "wake") return FX.wake();
  if (!p) return;
  const row = document.querySelector(`#projects .project[data-id="${p.project_id}"]`);
  const inputs = (p.progress && p.progress.inputs) || { milestones_reached: 0, milestones_open: 0 };
  const secs = (p.ground_truth && p.ground_truth.sections) || [];
  const reached = secs.find((s) => s.kind === "milestone_reached"), cur = secs.find((s) => s.kind === "milestone_current");
  if (kind === "seal") FX.seal({ row, emblem: p.institution && p.institution.key, badge: p.badge, name: p.name, n: inputs.milestones_reached + 1,
                                 total: inputs.milestones_reached + inputs.milestones_open, ephemeral: true });
  if (kind === "phase") FX.phase({ n: inputs.milestones_reached, labels: reached ? reached.items.map((i) => i.text) : [],
                                   title: cur && cur.items[0] ? cur.items[0].text : "" });
}

function bind() {
  $("#prevDay").onclick = () => { state.day = shift(state.day, -1); loadDay(); };
  $("#nextDay").onclick = () => { state.day = shift(state.day, 1); loadDay(); };
  $("#todayBtn").onclick = () => { state.day = null; loadDay(); };
  $("#settingsBtn").onclick = () => openPanel({ type: "settings" });
  $("#viewToggle").onclick = switchView;
  $("#candidatesPill").onclick = () => openPanel({ type: "candidates" });
  $("#newProjectBtn").onclick = () => openPanel({ type: "new-project" });
  $("#closePanel").onclick = closePanel;
  $("#overlay").addEventListener("click", (e) => { if (e.target.id === "overlay") closePanel(); });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && state.panel && !document.querySelector("input.ctx-input")) closePanel();
    if (e.ctrlKey && e.key === ".") { e.preventDefault(); switchView(); }
    if (e.ctrlKey && e.altKey && e.shiftKey && e.key.toLowerCase() === "d") { e.preventDefault(); state.demo ? Demo.exit() : Demo.enter(); return; }
    if (e.ctrlKey && e.altKey && !e.shiftKey) {
      const k = e.key.toLowerCase();
      const map = { h: "seal", f: "phase", d: "detect", w: "wake" };
      if (map[k]) { e.preventDefault(); devEvent(map[k]); }
    }
  });
  $("#taskImportant").onclick = () => $("#taskImportant").setAttribute("aria-pressed", String($("#taskImportant").getAttribute("aria-pressed") !== "true"));
  $("#demoExit").onclick = () => Demo.exit();
  $("#taskForm").onsubmit = async (e) => {
    e.preventDefault();
    const title = $("#taskTitle").value.trim();
    if (!title) return;
    const pid = $("#taskProject").value;
    const known = new Set(((state.tasks && state.tasks.pending) || []).map((t) => t.id));
    const important = $("#taskImportant").getAttribute("aria-pressed") === "true";
    const data = await post("/api/tasks", { title, project_id: pid ? Number(pid) : null, important });
    $("#taskImportant").setAttribute("aria-pressed", "false");
    const added = data.pending.filter((t) => !known.has(t.id)).map((t) => t.id);
    loadTasks(data, { newIds: new Set(added), linked: pid ? added[0] : null });
    $("#taskTitle").value = ""; $("#taskTitle").focus();
  };
}

/* ---------------- view priority (projects / tasks): a reconfiguration of the same modules ---------------- */
function applyView(view, animate) {
  const mods = $$("#main > .mod");
  const before = animate ? flipCapture(mods) : null;
  state.view = view;
  const inTasks = view === "tasks";
  $("#main").classList.toggle("view-tasks", inTasks);
  $("#main").classList.toggle("view-projects", !inTasks);
  for (const s of $("#viewToggle").children) s.classList.toggle("on", s.dataset.v === view);
  $("#viewToggle").setAttribute("aria-label", inTasks ? "Vista tareas activa · cambiar a Vista proyectos" : "Vista proyectos activa · cambiar a Vista tareas");
  if (state.data) renderProjects();
  if (before) {
    flipPlay(before, 420);
    $("#main").classList.add("recal");
    setTimeout(() => $("#main").classList.remove("recal"), 480);
  }
}
async function switchView() {
  const prefs = await post("/api/ui", { view: state.view === "tasks" ? "projects" : "tasks" });
  state.prefs = prefs;
  applyView(prefs.view, true);
}
const rmq = matchMedia("(prefers-reduced-motion: reduce)");
function applyMotion() {
  const test = document.documentElement.classList.contains("rm-test");          // lab toggle
  // The animation lab shows every event in full; its own toggle previews the reduced version.
  document.documentElement.classList.toggle("rm", state.demo ? test : (state.prefs && state.prefs.motion === "reduced") || rmq.matches);
}
rmq.addEventListener("change", applyMotion);
async function loadView() {
  state.prefs = await api("/api/ui");
  applyMotion();
  if (state.prefs.view !== state.view || !$("#viewToggle .on")) applyView(state.prefs.view, false);
}

/* System wake when the expanded view is the first window on screen today (same rule as the widget). */
async function maybeWake() {
  const s = window.pywebview && window.pywebview.api;
  const prefs = state.prefs || {};
  if (!s || state.demo || !prefs.wake || !state.today || prefs.wake_day === state.today) return;
  try { const st = await s.state(); if (!st.visible || st.mode !== "expanded") return; } catch (e) { return; }
  try { state.prefs = await post("/api/ui", { wake_day: state.today }); } catch (e) { return; }
  FX.wake();
}

/* ---------------- desktop shell (only inside Barrerapp.exe) ---------------- */
window.shellRefresh = () => { if (!document.querySelector("input.edit")) refreshAll().then(maybeWake); };
window.shellFocus = async (target) => {
  await refreshAll();
  maybeWake();
  if (target === "demo") { if (!state.demo) Demo.enter(); return; }
  if (target && target.project) openPanel({ type: "project", id: target.project });
  else if (target === "tasks") { closePanel(); $("#taskTitle").focus(); }
  else if (target === "settings") openPanel({ type: "settings" });
};
function bindResize(api) {
  const grip = $("#resizeGrip");
  grip.hidden = false;
  let start = null, pending = null, raf = 0;
  grip.addEventListener("pointerdown", (e) => {
    start = { x: e.screenX, y: e.screenY, w: window.innerWidth, h: window.innerHeight };
    grip.setPointerCapture(e.pointerId);
  });
  grip.addEventListener("pointermove", (e) => {
    if (!start) return;
    pending = [Math.round(start.w + e.screenX - start.x), Math.round(start.h + e.screenY - start.y)];
    if (!raf) raf = requestAnimationFrame(() => { raf = 0; if (pending) api.resize_to(pending[0], pending[1]); });
  });
  const end = () => { start = null; pending = null; };
  grip.addEventListener("pointerup", end);
  grip.addEventListener("pointercancel", end);
}
window.addEventListener("pywebviewready", () => {
  const s = window.pywebview.api;
  setTimeout(maybeWake, 600);
  $("#compactBtn").hidden = false;
  $("#compactBtn").onclick = () => s.compact();
  $("#hideBtn").hidden = false;
  $("#hideBtn").onclick = () => s.hide();
  if (s.resize_to) bindResize(s);
});

bind();
refreshAll();
setInterval(() => { if (!state.panel && !document.querySelector("input.edit")) loadDay(); }, 120000);
