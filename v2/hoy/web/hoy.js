"use strict";
/* Barrerapp V2 · Hoy. Open → see Hoy → choose a unit → do it → complete → reward → see progress → go on.
   Data: the real store (through V1's domain code) or, with --sandbox, a disposable copy with scenarios.
   Trabajo lives in app.js, Mis proyectos in tree.js. */
const $ = (s, r = document) => r.querySelector(s);
const el = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; };
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
/* 24 h or AM/PM (2026-11-30): clicking the clock switches; remembered on this computer. Every time shown follows it. */
let H12 = false;
try { H12 = localStorage.getItem("barrerapp.reloj") === "12"; } catch (e) { /* no storage: 24 h */ }
const ampm = (h) => (h < 12 ? "AM" : "PM");
const h12 = (h) => (h % 12 || 12);
const hm = (v) => { if (!v || !H12) return v || ""; const h = +v.slice(0, 2); return h12(h) + v.slice(2, 5) + " " + ampm(h); };
const hhmm = (ts) => { const d = new Date(ts * 1000); return hm(String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0")); };
const S = { st: null, mode: "hoy", drawer: null, fresh: {}, rm: false };
/* A copy for someone other than the owner (family / public, 2026-11-30): the server marks the page data-simple.
   Plain words (tarea, proyecto, pendientes), no Trabajo tab, no institutions. The owner's app is unchanged. */
const SIMPLE = document.documentElement.dataset.simple === "1";
const W = (owner, simple) => (SIMPLE ? simple : owner);
const CK = '<svg class="ck" width="14" height="14" viewBox="0 0 14 14"><path d="M2 7.5 5.5 11 12 3" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="square"/></svg>';
const ST_LABEL = { in_progress: "en curso", committed: "comprometida", done: "hecha", verified: "verificada" };

async function api(action, body) {
  const r = await fetch("/api/hoy/" + action, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || r.status);
  if (j.control_sync && typeof onControlSync === "function") onControlSync(j.control_sync);
  return j;
}
const NO_BADGE = (px, ink) => `<svg width="${px}" height="${px}" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9.5" fill="none" stroke="${ink || "var(--rule-2)"}" stroke-width="1.4" stroke-dasharray="2.4 2.6"/><circle cx="12" cy="12" r="2.2" fill="${ink || "var(--rule-2)"}"/></svg>`;
const emb = (key, px, colors) => key && key !== "none" && typeof Emblems !== "undefined"
  ? Emblems.markup(key, px, colors || { ink: "var(--emb-ink)", acc: "var(--emb-acc)" }) : NO_BADGE(px, colors && colors.ink === "#E9EFEA" ? "#5E7266" : null);
const embEl = (key, px) => `<span class="emblem${key && key !== "none" ? "" : " none"}" style="width:${px}px;height:${px}px;display:inline-block" title="${key && key !== "none" ? "" : "Sin insignia"}">${emb(key, px)}</span>`;
/* Hoy's view of a V1 project: its entity in the six mother trees (server: app_api.hoy_context) */
const relOf = (pid) => (S.st && S.st.rel && pid != null ? S.st.rel[String(pid)] : null);
const badgeOf = (t) => { const r = relOf(t.project_id); return r ? r.badge : t.project_id ? t.institution : (S.st.label_badges || {})[t.label] || null; };
function ctxLine(t, px) {
  const r = relOf(t.project_id);
  if (t.project_id) return `${embEl(badgeOf(t), px)}<span class="cx-n">${esc(t.project_name || (r && r.name) || "")}</span>${r && !r.is_mother ? `<span class="cx-m">${esc(r.mother_name)}</span>` : ""}`;
  if (isRoutine(t)) return `<span class="rt-ic" style="width:${px + 2}px;height:${px + 2}px">${routineIcon(t.label.slice(7))}</span><span class="cx-n">Rutina</span>`;
  if (!t.label) return `<span class="cx-n cx-loose">Tarea suelta</span>`;
  return `${embEl(badgeOf(t), px)}<span class="cx-n">${esc(t.label)}</span><span class="cx-m">tarea suelta</span>`;
}
const isRoutine = (t) => !!(t && t.label && t.label.startsWith("rutina:"));
const iconOf = (name, px = 24) => ICON[name] || (typeof icono === "function" ? icono(name, px) : "");
const routineIcon = (k) => { const r = [...((S.st && S.st.routine_catalog) || []), ...((S.st && S.st.routines) || [])].find((x) => x.key === k); return iconOf((r && r.icon) || k); };

/* Icon picker (routines and project emblems): a grid of the library icons, filterable by name. Calls onPick(name)
   or onPick(null) for «none» when allowNone. Closes on Esc, outside click or a choice; focus returns to the opener. */
function openIconPicker(anchor, { current = null, onPick, allowNone = false, noneLabel = "Sin emblema", extra = [] } = {}) {
  closeIconPicker();
  const pop = el("div", "icon-pick plate");
  pop.setAttribute("role", "dialog");
  pop.setAttribute("aria-label", "Elegir icono");
  const items = [...extra, ...Object.entries(typeof ICONOS !== "undefined" ? ICONOS : {}).map(([k, v]) => ({ key: k, label: v[0], svg: icono(k, 22) }))];
  pop.innerHTML = `<input class="field ip-q" placeholder="Buscar: casa, perro, viaje…" aria-label="Buscar icono">
    <div class="ip-grid" role="listbox">${allowNone ? `<button type="button" class="ip-i ip-none${current ? "" : " on"}" data-k="" title="${esc(noneLabel)}" aria-label="${esc(noneLabel)}">∅</button>` : ""}${items.map((i) =>
      `<button type="button" class="ip-i${i.key === current ? " on" : ""}" data-k="${esc(i.key)}" data-l="${esc(i.label.toLowerCase())}" title="${esc(i.label)}" aria-label="${esc(i.label)}">${i.svg}</button>`).join("")}</div>`;
  document.body.append(pop);
  const r = anchor.getBoundingClientRect(), w = Math.min(360, innerWidth - 16);
  pop.style.width = w + "px";
  pop.style.left = Math.max(8, Math.min(r.left, innerWidth - w - 8)) + "px";
  const below = r.bottom + 6, h = Math.min(320, pop.offsetHeight);
  pop.style.top = (below + h < innerHeight - 8 ? below : Math.max(8, r.top - h - 6)) + "px";
  const q = pop.querySelector(".ip-q");
  q.oninput = () => { const v = q.value.trim().toLowerCase(); pop.querySelectorAll(".ip-i[data-l]").forEach((b) => b.hidden = !!v && !b.dataset.l.includes(v) && !b.dataset.k.includes(v)); };
  pop.querySelectorAll(".ip-i").forEach((b) => b.onclick = () => { closeIconPicker(anchor); onPick(b.dataset.k || null); });
  pop.onkeydown = (e) => { if (e.key === "Escape") { e.stopPropagation(); closeIconPicker(anchor); } };
  setTimeout(() => {
    S.ipOutside = (e) => { if (!pop.contains(e.target) && e.target !== anchor) closeIconPicker(); };
    document.addEventListener("pointerdown", S.ipOutside);
  });
  S.ipPop = pop;
  q.focus();
}
/* «Cita con…» (2026-11-30): one field with the sentence already written («Cita con ») and the cursor at the end — finish
   it, or rewrite it entirely; what is written is the task's title. Then to Hoy (or logged as done). */
function fillRoutine(anchor, r, done) {
  closeIconPicker();
  const start = r.title.replace(/…$/, "").trimEnd() + " ";
  const pop = el("form", "icon-pick fill-pick plate");
  pop.setAttribute("autocomplete", "off");
  pop.innerHTML = `<label class="lbl" for="fill-in">${done ? "¿Qué hiciste?" : "Completa la rutina"}</label>
    <input class="field" id="fill-in" maxlength="120" value="${esc(start)}">
    <p class="m-hint">Escribe el resto (por ejemplo «${esc(start)}Ana») o cambia el texto entero.</p>
    ${done ? "" : `<label class="te-f"><span>¿A qué hora? <span class="opt">(opcional)</span></span><input type="time" class="field fp-at"></label>`}
    <div class="fp-row"><button class="key sm go" type="submit">${done ? "Ya lo hice" : "Añadir a Hoy toca"}</button><button type="button" class="lnk fp-x">Cancelar</button></div>`;
  placePop(pop, anchor, 320);
  const inp = pop.querySelector("input");
  pop.onsubmit = async (e) => {
    e.preventDefault();
    const v = inp.value.trim();
    if (!v || v === start.trim()) { inp.focus(); return toast("Complétala primero"); }
    const atI = pop.querySelector(".fp-at");
    closeIconPicker(anchor);
    routine(r.key, done, v, true, atI && atI.value ? atI.value : null);
  };
  pop.querySelector(".fp-x").onclick = () => closeIconPicker(anchor);
  pop.onkeydown = (e) => { if (e.key === "Escape") { e.stopPropagation(); closeIconPicker(anchor); } };
  inp.focus();
  inp.setSelectionRange(inp.value.length, inp.value.length);
}
/* Editing a task already in Hoy (2026-11-30, «¿cómo se edita una tarea?»): name, project and time in one small form.
   Opened by clicking the task's name, its project / «Tarea suelta» line, or ✎. A project task is the project's own
   unit: renaming it renames it there, another project moves it. */
const timeText = (t) => (t.at ? "🕒 " + hm(t.at) + (t.until ? "–" + hm(t.until) : "") : "");
function openTaskEditor(anchor, t, focusOn = "title") {
  closeIconPicker();
  const unit = !!t.work_unit_id;
  const opts = (unit ? "" : `<option value="">Sin proyecto (tarea suelta)</option>`) + projectOptions(t);
  const pop = el("form", "icon-pick task-edit plate");
  pop.setAttribute("autocomplete", "off");
  pop.setAttribute("aria-label", "Editar tarea");
  pop.innerHTML = `<div class="lbl">Editar tarea</div>
    <label class="te-f">Nombre<textarea class="field te-title" rows="2" maxlength="300">${esc(t.title)}</textarea></label>
    <div class="te-f"><label for="te-project-picker">Proyecto</label><select id="te-project" class="sel te-proj" aria-label="Proyecto">${opts}</select></div>
    ${unit ? `<p class="m-hint">Es una tarea de su proyecto: el nombre cambia también allí y, si eliges otro proyecto, se mueve.</p>` : ""}
    <p class="m-hint te-limit" hidden>Tarea Diaria · hasta 4 horas. Si necesitas más tiempo, divídela.</p>
    <div class="te-row"><label class="te-f"><span>Hora <span class="opt">(opcional)</span></span><input type="time" class="field te-at" value="${esc(t.at || "")}"></label>
      <label class="te-f"><span>Hasta <span class="opt">(opcional)</span></span><input type="time" class="field te-until" value="${esc(t.until || "")}"></label></div>
    <div class="fp-row"><button class="key sm go" type="submit">Guardar</button><button type="button" class="lnk te-x">Cancelar</button></div>`;
  placePop(pop, anchor, 360);
  const title = pop.querySelector(".te-title"), proj = pop.querySelector(".te-proj"), at = pop.querySelector(".te-at"), until = pop.querySelector(".te-until");
  title.onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); pop.requestSubmit(); } };
  pop.onsubmit = async (e) => {
    e.preventDefault();
    const body = { task_id: t.id };
    const v = title.value.trim();
    if (!v) return title.focus();
    if (v !== t.title) body.title = v;
    if (proj.value !== String(t.project_id ?? "")) Object.assign(body, projectTarget(proj.value));
    if ((at.value || null) !== (t.at || null) || (until.value || null) !== (t.until || null)) { body.at = at.value || null; body.until = until.value || null; }
    if (Object.keys(body).length === 1) return closeIconPicker(anchor);
    try { S.st = await api("edit_task", body); } catch (err) { return toast(err.message); }
    closeIconPicker();
    toast("Tarea actualizada");
    render();
  };
  pop.querySelector(".te-x").onclick = () => closeIconPicker(anchor);
  pop.onkeydown = (e) => { if (e.key === "Escape") { e.stopPropagation(); closeIconPicker(anchor); } };
  const toggleLimit = () => { const r = relOf(proj.value); pop.querySelector(".te-limit").hidden = !r || r.is_mother; };
  proj.addEventListener("change", toggleLimit);
  toggleLimit();
  const projectButton = projectPicker(proj);
  const f = focusOn === "project" ? projectButton : focusOn === "time" ? at : title;
  f.focus();
  if (f === title) title.setSelectionRange(title.value.length, title.value.length);
}
/* The time of a routine: from (and optionally until); «Quitar hora» takes it away. */
function openTimePicker(anchor, r, onSave) {
  closeIconPicker();
  const pop = el("form", "icon-pick time-pick plate");
  pop.innerHTML = `<div class="lbl">Hora de «${esc(r.title)}»</div>
    <div class="tp-row"><label>Desde <input type="time" class="field tp-at" value="${esc(r.at || "")}" required></label>
      <label>Hasta <input type="time" class="field tp-until" value="${esc(r.until || "")}"></label></div>
    <div class="tp-hint">Mientras sea esa hora, su icono sale en el reloj. Sin «hasta», durante una hora.</div>
    <div class="tp-row"><button class="key sm go" type="submit">Guardar</button>${r.at ? '<button type="button" class="key sm ghost tp-x">Quitar hora</button>' : ""}</div>`;
  placePop(pop, anchor, 300);
  pop.onsubmit = (e) => { e.preventDefault(); const at = pop.querySelector(".tp-at").value, until = pop.querySelector(".tp-until").value; if (!at) return; closeIconPicker(anchor); onSave(at, until || null); };
  const x = pop.querySelector(".tp-x");
  if (x) x.onclick = () => { closeIconPicker(anchor); onSave(null, null); };
  pop.onkeydown = (e) => { if (e.key === "Escape") { e.stopPropagation(); closeIconPicker(anchor); } };
  pop.querySelector(".tp-at").focus();
}
function placePop(pop, anchor, width) {
  document.body.append(pop);
  const r = anchor.getBoundingClientRect(), w = Math.min(width, innerWidth - 16);
  pop.style.width = w + "px";
  pop.style.left = Math.max(8, Math.min(r.left, innerWidth - w - 8)) + "px";
  const h = pop.offsetHeight;
  pop.style.top = (r.bottom + 6 + h < innerHeight - 8 ? r.bottom + 6 : Math.max(8, r.top - h - 6)) + "px";
  setTimeout(() => {
    S.ipOutside = (e) => { if (!pop.contains(e.target) && e.target !== anchor) closeIconPicker(); };
    document.addEventListener("pointerdown", S.ipOutside);
  });
  S.ipPop = pop;
}
function closeIconPicker(back) {
  if (openProjectMenu && S.ipPop?.contains(openProjectMenu.button)) openProjectMenu.close();
  if (S.ipPop) { S.ipPop.remove(); S.ipPop = null; }
  if (S.ipOutside) { document.removeEventListener("pointerdown", S.ipOutside); S.ipOutside = null; }
  if (back && back.focus) back.focus();
}
/* Routine icons: simple line drawings in the current colour (both themes). */
const ICON = {
  ducha: `<svg viewBox="0 0 32 32" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 28V9a5 5 0 0 1 5-5h1a5 5 0 0 1 5 5"/><path d="M11 13h12a6 6 0 0 0-12 0z"/><path d="M13 17v2M17 17v3M21 17v2M15 22v2M19 22v2M13 25v1M21 24v2"/></svg>`,
  cafe: `<svg viewBox="0 0 32 32" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 13h16v7a7 7 0 0 1-7 7h-2a7 7 0 0 1-7-7z"/><path d="M22 15h2a3 3 0 0 1 0 6h-2"/><path d="M11 9c0-2 2-2 2-4M16 9c0-2 2-2 2-4"/><path d="M5 29h19"/></svg>`,
  perro: `<svg viewBox="0 0 32 32" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.5 8.5C7 8 5 11 5 15.5c0 3 1.5 4.5 3.5 3.5l2-3.5"/><path d="M21.5 8.5C25 8 27 11 27 15.5c0 3-1.5 4.5-3.5 3.5l-2-3.5"/><path d="M10.5 8.5C11.5 6 13.5 5 16 5s4.5 1 5.5 3.5c.8 2.2 1 5 1 8 0 5-2.8 9.5-6.5 9.5s-6.5-4.5-6.5-9.5c0-3 .2-5.8 1-8z"/><circle cx="13" cy="13.5" r="1.1" fill="currentColor" stroke="none"/><circle cx="19" cy="13.5" r="1.1" fill="currentColor" stroke="none"/><path d="M14.3 18.2h3.4L16 20z" fill="currentColor"/><path d="M16 20v1.6m0 0c-.8.9-2 .9-2.6.2m2.6-.2c.8.9 2 .9 2.6.2"/></svg>`,
  plantas: `<svg viewBox="0 0 32 32" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 19h14l-2 9H11z"/><path d="M16 19v-7"/><path d="M16 13c-1-4-4-6-8-6 0 4 3 7 8 6z"/><path d="M16 12c1-4 4-6 8-6 0 4-3 7-8 6z"/><path d="M27 15l-1 2m-2-3-1 2"/></svg>`,
};
const wait = (ms) => new Promise((r) => setTimeout(r, S.rm ? 0 : ms));

/* ---------- clock (a clock, not a timer: it records nothing) ---------- */
const Clock = (() => {
  let node, hh, mm, ss, ap, sweep, date, now, timer = 0, day = null, nowKey = "";
  const pad = (n) => String(n).padStart(2, "0");
  function build() {
    node = el("div", "clockw");
    node.setAttribute("role", "timer");
    node.setAttribute("aria-live", "off");
    node.innerHTML = `<button type="button" class="ck-time"><span class="hh"></span><span class="sep">:</span><span class="mm"></span><span class="sep s">:</span><span class="ss"></span><span class="ap"></span></button>
      <div class="ck-sweep"><i></i></div><div class="ck-date"></div><div class="ck-now" aria-live="polite"></div>`;
    [hh, mm, ss, ap] = ["hh", "mm", "ss", "ap"].map((c) => node.querySelector("." + c));
    const btn = node.querySelector(".ck-time");
    const label = () => { btn.title = H12 ? "Pasar a 24 horas" : "Pasar a AM/PM"; btn.setAttribute("aria-label", "Hora actual. " + btn.title); };
    label();
    btn.onclick = () => {
      H12 = !H12;
      try { localStorage.setItem("barrerapp.reloj", H12 ? "12" : "24"); } catch (e) { /* only this session */ }
      label(); nowKey = ""; paint();
      if (S.st) render();                              // the times of tasks and routines follow
    };
    sweep = node.querySelector(".ck-sweep i");
    date = node.querySelector(".ck-date");
    now = node.querySelector(".ck-now");
  }
  /* Routines with a time: while it is that time (until its end, or for an hour), their icon shows on the clock. */
  function nowRoutines(d) {
    const m = d.getHours() * 60 + d.getMinutes(), mins = (t) => +t.slice(0, 2) * 60 + +t.slice(3, 5);
    const live = (x) => x.at && m >= mins(x.at) && m < (x.until ? mins(x.until) : mins(x.at) + 60);
    const rs = ((S.st && S.st.routines) || []).filter(live);
    const ts = ((S.st && S.st.today) || []).filter(live).map((t) => {
      const rk = isRoutine(t) ? t.label.slice(7) : null, rr = rk && [...(S.st.routine_catalog || [])].find((x) => x.key === rk);
      const b = badgeOf(t);
      return { key: "t" + t.id, title: t.title, at: t.at, until: t.until,
               icon: rr ? rr.icon || rk : b && String(b).startsWith("ico:") ? String(b).slice(4) : "calendar-clock" };
    });
    return [...rs, ...ts.filter((x) => !rs.some((r) => r.icon === x.icon))];
  }
  function paintNow(d) {
    const list = nowRoutines(d), key = list.map((r) => r.key + r.icon + r.title).join("|");
    if (key === nowKey) return;
    nowKey = key;
    now.innerHTML = list.map((r) => `<span class="ck-r" title="${esc(r.title)} · ${esc(hm(r.at))}${r.until ? "–" + esc(hm(r.until)) : ""}">${iconOf(r.icon || r.key, 22)}<span class="sr">${esc(r.title)}</span></span>`).join("");
    now.hidden = !list.length;
  }
  function paint() {
    const d = new Date();
    hh.textContent = H12 ? String(h12(d.getHours())) : pad(d.getHours()); ap.textContent = H12 ? ampm(d.getHours()) : ""; mm.textContent = pad(d.getMinutes()); ss.textContent = pad(d.getSeconds());
    sweep.style.transform = `scaleX(${(d.getSeconds() + 1) / 60})`;
    paintNow(d);
    const key = d.toDateString() + (d.getHours() >= 18 ? "-pm" : "-am");
    if (key !== day) {
      const first = day === null;
      day = key;
      date.textContent = d.toLocaleDateString("es", { weekday: "long", day: "numeric", month: "long" });
      node.setAttribute("aria-label", "Hora local");
      if (!first && S.st) api("state").then((st) => { S.st = st; render(); }).catch(err => toast(err.message));
    }
  }
  function run() {
    clearTimeout(timer);
    timer = 0;
    if (document.hidden || !node) return;          // minimised: no work at all
    paint();
    timer = setTimeout(run, 1000 - (Date.now() % 1000) + 8);
  }
  document.addEventListener("visibilitychange", run);
  return { node() { if (!node) build(); return node; }, start: run, refresh() { nowKey = "?"; if (node) paintNow(new Date()); } };
})();

/* ---------- render ---------- */
function render() {
  if (Clock.refresh) Clock.refresh();
  renderFocus(); renderNext(); renderAddProjects(); renderLedger(); renderDay(); renderBacklog(); renderPlan();
  if (S.mode === "proyectos") renderPV();
  if (S.drawer) renderDrawer();
  S.fresh = {};
}

function segs(total, on, cur, fillIdx) {
  const n = Math.min(total, 24);
  let h = "";
  for (let i = 0; i < n; i++) h += `<i class="${i < on ? "on" : ""}${i === cur ? " now" : ""}${i === fillIdx ? " fill" : ""}"></i>`;
  return `<span class="segs">${h}</span>`;
}

function renderFocus() {
  const box = $("#focus");
  const st = S.st, t = st.today[0];
  // half-typed subtasks survive a redraw (checking a subtask in the other lane, a completed task…)
  const drafts = {}, act = document.activeElement;
  box.querySelectorAll(".lane .sb-in").forEach((i) => { if (i.value) drafts[i.closest(".lane").dataset.tid] = i.value; });
  const typing = act && act.classList.contains("sb-in") && box.contains(act) ? act.closest(".lane").dataset.tid : null;
  box.innerHTML = "";
  const clock = Clock.node();
  if (!t) {
    if (st.streak.ready || st.streak.today || (st.stats.done > 0 && !st.proposals.length)) {
      const c = el("section", "plate focus clear", `<div class="f-main"><div class="f-head"><span class="chip k">Hoy toca</span><span class="f-ctx">${st.stats.done} resuelta${st.stats.done === 1 ? "" : "s"}</span></div>
        <h1 class="f-title">${st.streak.today ? "Día cerrado." : "Día despejado."}</h1>
        <div class="mute">${st.streak.today ? "El día ya cuenta para tu racha." : "Si no quedan pendientes, tu racha avanzará a las 6:00 p. m."}</div></div>`);
      c.append(clock);
      box.append(c);
      return;
    }
    const e = el("section", "plate focus empty");
    const main = el("div", "f-main", `<div class="f-head"><span class="chip k">Hoy toca</span><span class="f-ctx">${st.stats.done ? st.stats.done + " resuelta" + (st.stats.done === 1 ? "" : "s") + " ya" : "nada elegido todavía"}</span></div>
      <h1 class="f-title">¿Qué quieres resolver ahora?</h1>
      <div class="mute">${st.proposals.length ? W("Unidades abiertas de tus proyectos. Una basta para empezar.", "Tareas de tus proyectos. Elige una para empezar.")
        : W("Escribe abajo una tarea o elige una unidad en Mis proyectos.", "Escribe abajo lo que quieres hacer hoy y pulsa Intro. Para algo más grande, crea un proyecto en «Mis proyectos».")}</div>`);
    e.append(main, clock);
    if (st.proposals.length) {
      const g = el("div", "props");
      st.proposals.forEach((p, i) => {
        const r = relOf(p.project_id);
        const c = el("article", "prop", `<div class="lbl">${p.state === "in_progress" ? "En curso" : "Comprometida"}</div>
          <div class="p-t">${esc(p.title)}</div>
          <div class="p-p">${embEl(r ? r.badge : null, 18)}<span title="${esc(p.project_name)}">${esc(p.project_name)}</span></div>`);
        const b = el("button", "key go sm", `Hacer hoy <kbd>${i + 1}</kbd>`);
        b.onclick = () => doToday(p.id, b);
        b.dataset.prop = i + 1;
        c.append(b);
        g.append(c);
      });
      e.append(g);
    }
    box.append(e);
    return;
  }
  const par = parTask();
  const f = el("section", "plate focus" + (par ? " two" : ""));
  const main = el("div", "f-main");
  main.append(lane(t, "a", !!par));
  if (par) main.append(lane(par, "b", true));
  f.append(main, clock);
  box.append(f);
  for (const [tid, v] of Object.entries(drafts)) { const i = box.querySelector(`.lane[data-tid="${tid}"] .sb-in`); if (i) i.value = v; }
  const want = S.subFocus || typing;
  if (want) { const i = box.querySelector(`.lane[data-tid="${want}"] .sb-in`); if (i) i.focus(); }
  S.subFocus = null;
}

/* «Ahora» can hold two tasks at once (owner's request 2026-11-25: one runs in Claude or Codex while he does the
   other). Lane a is the first of the list; lane b is the one chosen «A la vez». Each lane has its own subtasks. */
function parTask() { const st = S.st; return st.parallel ? st.today.find((x) => x.id === st.parallel) || null : null; }
function restTasks() { const st = S.st; return st.today.slice(1).filter((x) => x.id !== st.parallel); }

function lane(t, kind, two) {
  const n = t.title.length;
  let size = n <= 34 ? "xl" : n <= 70 ? "l" : n <= 120 ? "m" : "s";
  if (two) size = kind === "a" ? (size === "xl" ? "l" : size) : (n <= 70 ? "m" : "s");
  const L = el("div", "lane " + kind);
  L.dataset.tid = t.id;
  let units = "";
  if (kind === "a" && t.work_unit_id && t.project_scope) {
    units = `<div class="f-units">${segs(t.project_scope, t.project_resolved, t.project_resolved)}<span class="lbl">${W("Unidad", "Tarea")} ${t.project_resolved + 1} de ${t.project_scope} ${W("del alcance", "del proyecto")}</span></div>`;
  }
  const chip = kind === "a" ? `<span class="chip k">Ahora</span>` : `<span class="chip k par">A la vez</span>`;
  L.innerHTML = `<div class="f-head">${chip}<span class="f-ctx">${relOf(t.project_id) && !relOf(t.project_id).is_mother ? "Tarea Diaria" : t.work_unit_id ? "Tarea de proyecto" : ""}</span></div>
    <h1 class="f-title ${size}" title="${esc(t.title)}">${esc(t.title)}</h1>
    <div class="f-proj"><button type="button" class="tp-btn" title="Cambiar el proyecto de la tarea">${ctxLine(t, kind === "a" ? 22 : 18)}<span class="tp-car" aria-hidden="true">▾</span></button>${t.at ? `<span class="r-at">${esc(timeText(t))}</span>` : ""}</div>${units}`;
  L.querySelector(".f-proj .tp-btn").onclick = (e) => openTaskEditor(e.currentTarget, t, "project");
  L.append(subsBlock(t));
  const acts = el("div", "f-actions");
  const done = el("button", "key go " + (kind === "a" ? "big" : ""), `<span class="check"></span> Completar${kind === "a" ? " <kbd>Ctrl ⏎</kbd>" : ""}`);
  done.onclick = () => complete(t.id, L, done);
  acts.append(done, deferButton(t));
  if (kind === "a" && restTasks().length) { const later = el("button", "key", "Después"); later.title = "Pasa a la siguiente; esta queda en la lista"; later.onclick = () => later_(t.id); acts.append(later); }
  if (!(t.subtasks || []).length && !(S.subOpen && S.subOpen[t.id])) {
    const sb = el("button", "key ghost sb-open", "+ Subtareas");
    sb.title = "Partirla en pasos (por ejemplo: QA con GPT → ajustes en Claude → responsive)";
    sb.onclick = () => { S.subOpen = { ...(S.subOpen || {}), [t.id]: true }; S.subFocus = t.id; renderFocus(); };
    acts.append(sb);
  }
  const edit = el("button", "f-del f-edit", "✎ Editar");
  edit.title = "Cambiar nombre, proyecto u hora";
  edit.onclick = (e) => openTaskEditor(e.currentTarget, t, "title");
  acts.append(edit);
  if (kind === "b") {
    const back = el("button", "f-del", "Volver a la lista");
    back.title = "Deja de trabajarla a la vez; sigue en Hoy toca";
    back.onclick = () => setParallel(null);
    acts.append(back);
  } else {
    const rm = el("button", "f-del", t.work_unit_id ? "Quitar de Hoy toca" : "Eliminar");
    rm.title = t.work_unit_id ? "La unidad sigue en su proyecto" : "Borra esta tarea suelta de Hoy toca";
    rm.onclick = () => remove(t.id);
    acts.append(rm);
  }
  L.append(acts);
  return L;
}

/* Subtasks: a short checklist inside the task in «Ahora». Saved at once; a unit's subtasks stay with the unit. */
function subsBlock(t) {
  const subs = t.subtasks || [], open = subs.length || (S.subOpen && S.subOpen[t.id]);
  const box = el("div", "subs");
  if (!open) { box.hidden = true; return box; }
  const nd = subs.filter((x) => x.status === "done").length;
  box.innerHTML = `<div class="sb-h"><span class="lbl">Subtareas${subs.length ? ` · ${nd}/${subs.length}` : ""}</span>${subs.length ? `<span class="sb-bar"><i style="width:${Math.round(100 * nd / subs.length)}%"></i></span>` : ""}</div>`;
  const ul = el("ul", "sb-list");
  for (const s of subs) {
    const li = el("li", "sb" + (s.status === "done" ? " done" : "") + (S.fresh.sub === s.id ? " fresh" : ""), `<button class="sb-ck" aria-label="${s.status === "done" ? "Desmarcar" : "Marcar hecha"}: ${esc(s.title)}">${s.status === "done" ? CK : ""}</button><span class="sb-t">${esc(s.title)}</span><button class="sb-x" title="Quitar subtarea" aria-label="Quitar ${esc(s.title)}">×</button>`);
    li.querySelector(".sb-ck").onclick = () => subSet(s.id, s.status === "done" ? "open" : "done");
    li.querySelector(".sb-x").onclick = () => subSet(s.id, "deleted");
    ul.append(li);
  }
  box.append(ul);
  const f = el("form", "sb-add", `<span class="sb-plus" aria-hidden="true">+</span><input class="sb-in" placeholder="${subs.length ? "Otra subtarea…" : "Primera subtarea… (Enter para añadir)"}" aria-label="Nueva subtarea de ${esc(t.title)}" autocomplete="off">`);
  f.onsubmit = async (e) => {
    e.preventDefault();
    const v = f.querySelector(".sb-in").value.trim();
    if (!v) return;
    try { S.st = await api("sub_add", { task_id: t.id, title: v }); } catch (err) { return toast("No se pudo añadir: " + err.message); }
    f.querySelector(".sb-in").value = "";
    S.subFocus = t.id;
    renderFocus(); renderNext();
  };
  f.querySelector(".sb-in").onkeydown = (e) => { if (e.key === "Escape" && !subs.length) { S.subOpen[t.id] = false; renderFocus(); } };
  box.append(f);
  return box;
}

async function subSet(id, status) {
  try { S.st = await api("sub_set", { id, status }); } catch (err) { return toast("No se pudo: " + err.message); }
  S.fresh = { sub: status === "done" ? id : null };
  renderFocus(); renderNext();
  S.fresh = {};
}

async function setParallel(tid) {
  try { S.st = await api("parallel", { task_id: tid }); } catch (err) { return toast(err.message); }
  toast(tid ? "Ahora llevas dos a la vez" : "De vuelta a la lista");
  render();
}

function renderNext() {
  const box = $("#next");
  const rest = restTasks();
  box.innerHTML = "";
  if (!rest.length) return;
  const wrap = el("section", "next");
  wrap.append(el("div", "next-head", `<span class="lbl">Después · ${rest.length}</span><span class="lbl hint">${rest.length > 1 ? "arrastra para ordenar · " : ""}el cuadro completa</span>`));
  for (const t of rest) {
    const r = el("div", "row");
    r.dataset.tid = t.id;
    r.title = "Arrastra arriba o abajo para ordenar · sobre «Ahora» para empezarla (Alt ↑/↓ con el teclado)";
    r.onkeydown = (e) => {
      if (!e.altKey || !["ArrowUp", "ArrowDown"].includes(e.key)) return;
      e.preventDefault();
      const ids = restTasks().map((x) => x.id), i = ids.indexOf(t.id), j = i + (e.key === "ArrowUp" ? -1 : 1);
      if (j < 0) return focus_(t.id);
      if (j >= ids.length) return;
      ids.splice(i, 1); ids.splice(j, 0, t.id);
      saveOrder(ids, t.id, true);
    };
    const tick = el("button", "tick", "");
    tick.setAttribute("aria-label", "Completar " + t.title);
    tick.onclick = () => complete(t.id, r, tick);
    const subs = t.subtasks || [], nd = subs.filter((x) => x.status === "done").length;
    const sc = subs.length ? `<span class="r-subs" title="Subtareas hechas">☰ ${nd}/${subs.length}</span>` : "";
    const info = el("div", "t", `<button type="button" class="tt te-open" title="Editar la tarea">${esc(t.title)}</button>
      <div class="tp"><button type="button" class="tp-btn" title="Cambiar el proyecto de la tarea">${ctxLine(t, 14)}<span class="tp-car" aria-hidden="true">▾</span></button>${t.at ? `<span class="r-at">${esc(timeText(t))}</span>` : ""}${sc}</div>`);
    info.querySelector(".te-open").onclick = (e) => openTaskEditor(e.currentTarget, t, "title");
    info.querySelector(".tp-btn").onclick = (e) => openTaskEditor(e.currentTarget, t, "project");
    const acts = el("div", "acts");
    const now = el("button", "key sm ghost", "Empezar"); now.onclick = () => focus_(t.id);
    now.title = "Pasa a «Ahora» en lugar de la actual";
    const both = el("button", "key sm ghost", "A la vez"); both.onclick = () => setParallel(t.id);
    both.title = "Trabájala a la vez que la de «Ahora» (por ejemplo mientras Claude o Codex terminan la otra)";
    const rm = el("button", "key sm ghost", t.work_unit_id ? "Quitar" : "Eliminar"); rm.onclick = () => remove(t.id);
    const ed = el("button", "key sm ghost r-edit", "✎"); ed.title = "Editar nombre, proyecto u hora"; ed.setAttribute("aria-label", "Editar " + t.title);
    ed.onclick = (e) => openTaskEditor(e.currentTarget, t, "title");
    acts.append(ed, now, both, deferButton(t), rm);
    r.append(el("span", "r-grip", ""), tick, info, acts);
    wrap.append(r);
  }
  box.append(wrap);
  if (rest.length) sortRows(wrap);
  if (S.fresh.moved) {
    const m = wrap.querySelector(`.row[data-tid="${S.fresh.moved}"]`);
    if (m) { m.classList.add("moved"); if (S.fresh.kbd) m.querySelector(".tick").focus({ preventScroll: true }); }
  }
}

/* Order «Después» by dragging (owner's request 2026-11-25). Pointer-based, not HTML drag-and-drop: that one belongs
   to the backlog → Hoy drop. A row follows the pointer, the others make room; dropping it on the «Ahora» card starts
   it now. Nothing is saved until the drop; the order lives in tasks.position. */
function sortRows(wrap) {
  wrap.addEventListener("pointerdown", (e) => {
    const row = e.target.closest(".row");
    if (!row || e.button !== 0 || e.target.closest("button, a, input, select")) return;
    const rows = [...wrap.querySelectorAll(".row")], idx = rows.indexOf(row);
    const y0 = e.clientY, mids = rows.map((r) => { const b = r.getBoundingClientRect(); return b.top + b.height / 2; });
    const h = row.getBoundingClientRect().height, card = document.querySelector("#focus .focus");
    let on = false, to = idx, onFocus = false;
    const move = (ev) => {
      const dy = ev.clientY - y0;
      if (!on) {
        if (Math.abs(dy) < 5) return;
        on = true;
        try { row.setPointerCapture(e.pointerId); } catch (_) { /* moves are followed on document anyway */ }
        row.classList.add("lift");
        wrap.classList.add("sorting");
        document.body.classList.add("sorting");
      }
      row.style.transform = `translateY(${dy}px)`;
      const fb = card && card.getBoundingClientRect();
      onFocus = !!fb && ev.clientY < fb.bottom && ev.clientY > fb.top;
      if (card) card.classList.toggle("drop-focus", onFocus);
      const c = mids[idx] + dy;
      to = onFocus ? 0 : rows.reduce((n, r, k) => n + (k !== idx && mids[k] < c ? 1 : 0), 0);
      rows.forEach((r, k) => {
        if (k === idx) return;
        r.style.transform = idx < k && k <= to ? `translateY(${-h}px)` : to <= k && k < idx ? `translateY(${h}px)` : "";
      });
    };
    const up = () => {
      document.removeEventListener("pointermove", move);
      document.removeEventListener("pointerup", up);
      document.removeEventListener("pointercancel", up);
      if (!on) return;
      rows.forEach((r) => { r.style.transform = ""; });
      row.classList.remove("lift");
      wrap.classList.remove("sorting");
      document.body.classList.remove("sorting");
      if (card) card.classList.remove("drop-focus");
      const tid = +row.dataset.tid;
      if (onFocus) return focus_(tid);
      if (to === idx) return;
      const ids = rows.map((r) => +r.dataset.tid);
      ids.splice(idx, 1);
      ids.splice(to, 0, tid);
      saveOrder(ids, tid);
    };
    document.addEventListener("pointermove", move);
    document.addEventListener("pointerup", up);
    document.addEventListener("pointercancel", up);
  });
}

async function saveOrder(restIds, moved, kbd) {
  const par = parTask(), top = [S.st.today[0], ...(par ? [par] : [])], byId = Object.fromEntries(S.st.today.map((t) => [t.id, t]));
  const prev = S.st, order = [...top.map((t) => t.id), ...restIds];
  S.st = { ...S.st, today: order.map((i) => byId[i]).filter(Boolean) };   // move at once, then save
  S.fresh = { moved, kbd };
  render();
  try { S.st = await api("reorder", { ids: order }); }
  catch (err) { S.st = prev; render(); return toast("No se pudo guardar el orden: " + err.message); }
  const same = S.st.today.map((t) => t.id).join() === order.join();
  if (!same) render();   // only redraw if the saved order differs from what is already on screen
}

function projectTarget(value) {
  return value.startsWith("mother:") ? { mother_id: value.slice(7) } : { project_id: value ? Number(value) : null };
}
function projectOptions(task = null) {
  const st = S.st, groups = new Map();
  const current = String(task?.project_id ?? "");
  let found = false;
  function section(key, name) {
    if (!groups.has(key)) groups.set(key, { name, root: null, branches: [] });
    return groups.get(key);
  }
  function option(p, root = false) {
    const selected = String(p.id) === current;
    if (selected) found = true;
    return `<option value="${esc(p.id)}"${root ? " data-root" : ""}${selected ? " selected" : ""}>${esc(p.name)}</option>`;
  }
  const pool = st.rel ? [...st.projects, ...st.others] : st.projects;
  for (const p of pool) {
    const r = relOf(p.id);
    if (!st.rel) section(p.id, p.name).root = p;
    else if (r?.is_mother) section(r.cid, p.name).root = p;
    else if (r) section(r.mother, r.mother_name).branches.push(p);
  }
  for (const m of st.unlinked_mothers || []) section(m.cid, m.name).root = { id: "mother:" + m.cid, name: m.name };
  const byName = (a, b) => a.name.localeCompare(b.name, "es");
  let html = [...groups.values()].sort(byName).map(g => {
    const root = g.root ? option(g.root, true) : "";
    return `<optgroup label="${esc(g.name)}">${root}${g.branches.sort(byName).map(p => option(p)).join("")}</optgroup>`;
  }).join("");
  if (current && !found) {
    html += `<optgroup label="Asignación actual">${option({ id: current, name: task.project_name || relOf(current)?.name || "Proyecto actual" })}</optgroup>`;
  }
  return html;
}

// Keep the select as the form value. Its grouped options also supply the visual list.
let openProjectMenu = null;
function projectPicker(select) {
  let button = document.getElementById(select.id + "-picker");
  if (!button) {
    button = el("button", "sel project-trigger");
    button.id = select.id + "-picker";
    button.type = "button";
    button.setAttribute("role", "combobox");
    button.setAttribute("aria-haspopup", "listbox");
    button.setAttribute("aria-expanded", "false");
    select.hidden = true;
    select.after(button);
    button.onclick = () => {
      if (openProjectMenu?.button === button) openProjectMenu.close();
      else showProjectMenu(select, button);
    };
    button.onkeydown = e => {
      if (e.ctrlKey || e.metaKey || (e.altKey && !["ArrowDown", "ArrowUp"].includes(e.key))) {
        if (openProjectMenu?.button === button) e.stopPropagation();
        return;
      }
      if (openProjectMenu?.button === button) {
        openProjectMenu.key(e);
      } else if (["ArrowDown", "ArrowUp", "Home", "End"].includes(e.key) || (e.key.length === 1 && e.key !== " ")) {
        e.preventDefault(); e.stopPropagation();
        showProjectMenu(select, button);
        if (["Home", "End"].includes(e.key) || e.key.length === 1) openProjectMenu.key(e);
      }
    };
  }
  const name = select.selectedOptions[0]?.text || "Sin proyecto";
  button.textContent = name;
  button.setAttribute("aria-label", (select.getAttribute("aria-label") || "Proyecto") + ", " + name);
  return button;
}
function showProjectMenu(select, button) {
  openProjectMenu?.close();
  button.focus({ preventScroll: true });
  const menu = el("div", "project-menu");
  menu.id = button.id + "-list";
  menu.setAttribute("role", "listbox");
  menu.setAttribute("aria-label", "Proyectos y tareas madre");
  for (const child of select.children) {
    let parent = menu;
    if (child.tagName === "OPTGROUP") {
      parent = el("div", "project-section");
      parent.setAttribute("role", "group");
      parent.setAttribute("aria-label", child.label);
      if (!child.querySelector("[data-root]")) {
        const heading = el("div", "project-heading");
        heading.textContent = child.label;
        parent.append(heading);
      }
      menu.append(parent);
    }
    for (const opt of parent === menu ? [child] : child.children) {
      const row = el("div", "project-option" + (opt.hasAttribute("data-root") ? " project-heading" : ""));
      row.id = menu.id + "-" + opt.index;
      row.dataset.index = opt.index;
      row.setAttribute("role", "option");
      row.setAttribute("aria-selected", String(opt.selected));
      row.textContent = opt.text;
      parent.append(row);
    }
  }
  button.after(menu);
  if (menu.showPopover) { menu.setAttribute("popover", "manual"); menu.showPopover(); }
  const rows = [...menu.querySelectorAll("[role=option]")];
  let active = Math.max(0, select.selectedIndex), prefix = "", lastKey = 0;
  function point(n) {
    if (!rows.length) return;
    rows[active]?.classList.remove("active");
    active = Math.max(0, Math.min(n, rows.length - 1));
    rows[active].classList.add("active");
    button.setAttribute("aria-activedescendant", rows[active].id);
    const r = rows[active].getBoundingClientRect(), box = menu.getBoundingClientRect();
    if (r.top < box.top + 5) menu.scrollTop += r.top - box.top - 5;
    else if (r.bottom > box.bottom - 5) menu.scrollTop += r.bottom - box.bottom + 5;
  }
  function place() {
    if (!button.isConnected || !button.getClientRects().length) return close();
    const r = button.getBoundingClientRect();
    const below = innerHeight - r.bottom - 12, above = r.top - 12;
    const down = below >= Math.min(400, menu.scrollHeight + 2) || below >= above;
    const w = Math.min(innerWidth - 16, Math.max(r.width, 254));
    menu.style.width = w + "px";
    menu.style.left = Math.max(8, Math.min(r.left, innerWidth - w - 8)) + "px";
    menu.style.maxHeight = Math.max(0, Math.min(400, down ? below : above)) + "px";
    menu.style.top = (down ? r.bottom + 4 : r.top - 4 - menu.offsetHeight) + "px";
  }
  function close() {
    events.abort();
    menu.remove();
    button.setAttribute("aria-expanded", "false");
    button.removeAttribute("aria-controls");
    button.removeAttribute("aria-activedescendant");
    openProjectMenu = null;
  }
  function choose(n) {
    if (!rows[n]) return;
    select.selectedIndex = Number(rows[n].dataset.index);
    projectPicker(select);
    close();
    button.focus({ preventScroll: true });
    select.dispatchEvent(new Event("change", { bubbles: true }));
  }
  function key(e) {
    if (e.key === "Tab") { close(); return; }
    e.stopPropagation();
    if (e.key === "Escape") close();
    else if (e.key === "Enter" || e.key === " ") choose(active);
    else if (e.key === "ArrowDown") point(active + 1);
    else if (e.key === "ArrowUp") point(active - 1);
    else if (e.key === "Home") point(0);
    else if (e.key === "End") point(rows.length - 1);
    else if (e.key.length === 1) {
      const now = Date.now();
      prefix = (now - lastKey > 800 ? "" : prefix) + e.key;
      lastKey = now;
      const i = rows.findIndex(row => row.textContent.toLocaleLowerCase("es").startsWith(prefix.toLocaleLowerCase("es")));
      if (i >= 0) point(i);
    } else return;
    e.preventDefault();
  }
  const events = new AbortController(), opts = { signal: events.signal };
  function outside(e) { if (e.target !== button && !menu.contains(e.target)) close(); }
  document.addEventListener("pointerdown", outside, opts);
  document.addEventListener("focusin", outside, opts);
  window.addEventListener("resize", place, opts);
  document.addEventListener("scroll", e => { if (e.target !== menu) place(); }, { ...opts, capture: true });
  menu.onmousedown = e => e.preventDefault();
  menu.onclick = e => { const row = e.target.closest("[role=option]"); if (row) choose(Number(row.dataset.index)); };
  openProjectMenu = { button, close, key };
  button.setAttribute("aria-expanded", "true");
  button.setAttribute("aria-controls", menu.id);
  place(); point(active);
}
function renderAddProjects() {
  const sel = $("#add-project"), cur = sel.value;
  if (openProjectMenu?.button.id === "add-project-picker") openProjectMenu.close();
  sel.innerHTML = `<option value="">Sin proyecto</option>` + projectOptions();
  sel.value = [...sel.options].some(o => o.value === cur) ? cur : "";
  projectPicker(sel);
  addSummary();
}
function addSummary() {
  const p = $("#add-project"), l = $("#add-label"), b = $("#add-more");
  const pick = p.value ? p.options[p.selectedIndex].text : l.value || "";
  b.textContent = pick || "Asignar";
  b.classList.toggle("set", !!pick);
  b.title = pick ? `Se asignará a ${pick} (clic para cambiar)` : W("Asignarla a un proyecto o institución (opcional)", "Asignarla a un proyecto (opcional)");
}

function renderLedger() {
  const box = $("#ledger"), done = [...S.st.done].sort((a, b) => (a.closed_at || 0) - (b.closed_at || 0));
  const units = done.filter((t) => t.work_unit_id).length;
  const tab = $("#done-tab");
  tab.innerHTML = `<span class="dt-ok">${CK}</span><span>Hecho hoy</span><b class="dt-n${S.fresh.done ? " bump" : ""}">${done.length}</b><span class="dt-car" aria-hidden="true">${S.ledgerOpen ? "▴" : "▾"}</span>`;
  tab.classList.toggle("empty", !done.length);
  tab.setAttribute("aria-expanded", S.ledgerOpen ? "true" : "false");
  box.hidden = !S.ledgerOpen;
  if (!S.ledgerOpen) { box.innerHTML = ""; return; }
  box.innerHTML = units ? `<div class="lh"><span class="lbl">${units} de proyecto</span></div>` : "";
  if (!done.length) { box.append(el("div", "led-empty", "Lo que completes hoy queda aquí, con su hora.")); return; }
  for (const t of done) {
    const fresh = S.fresh.done === t.id;
    box.append(el("div", "led" + (fresh ? " fresh" : ""), `<span class="tm">${hhmm(t.closed_at)}</span><span class="ok">${CK}</span><span class="tt">${esc(t.title)}</span><span class="pj">${t.project_id || t.label ? ctxLine(t, 14) : ""}</span>`));
  }
}

function renderDay() {
  const st = S.st, done = st.stats.done, pend = st.stats.pending, total = done + pend;
  const msg = st.streak.today ? "Día cerrado" : st.streak.ready ? "Listo para las 6:00 p. m." : total === 0 ? "Elige algo para empezar" : pend === 0 ? (st.streak.today ? "Día cerrado" : "Día despejado") : pend === 1 ? "Queda 1 para despejar el día" : `Quedan ${pend}`;
  let cells = "";
  for (let i = 0; i < Math.max(total, 1); i++) cells += `<i class="${i < done ? "on" : ""}${S.fresh.cell && i === done - 1 ? " fresh" : ""}${i === done && pend ? " next" : ""}"></i>`;
  const sub = [];
  if (st.stats.units_done) sub.push(`${st.stats.units_done} ${st.stats.units_done === 1 ? W("es unidad", "es tarea") : W("son unidades", "son tareas")} de proyecto`);
  if (st.stats.projects_advanced) sub.push(`${st.stats.projects_advanced} proyecto${st.stats.projects_advanced === 1 ? " avanzó" : "s avanzaron"}`);
  const badge = st.streak.badges.find(b => b.name === st.streak.category);
  $("#day").innerHTML = `<div class="d-top"><span class="d-heading"><span class="lbl">Avance de hoy</span>${badge ? badgeImage(badge, true) : ""}</span><span class="d-msg${pend === 0 && done ? " clear" : ""}">${msg}</span></div>
    <div class="d-read"><span class="d-big${S.fresh.cell ? " bump" : ""}">${String(done).padStart(2, "0")}</span><span class="d-of">de ${total} elegida${total === 1 ? "" : "s"} · completada${done === 1 ? "" : "s"}</span></div>
    <div class="d-cells" aria-hidden="true">${cells}</div>
    ${sub.length ? `<div class="d-sub">De las completadas: ${sub.join(" · ")}</div>` : ""}
    ${streakHtml(st.streak)}`;
  $("#day").setAttribute("aria-label", `Hoy: ${done} de ${total} completadas. ${msg}${st.streak ? ". Racha: " + st.streak.days + " días" : ""}`);
}

function badgeImage(badge, mini) {
  const file = badge.icon + (mini ? ".mini" : "");
  const theme = document.documentElement.dataset.theme === "dark" ? "oscuro" : "claro";
  const size = mini ? 28 : 192;
  return `<img class="streak-badge" data-badge-file="${file}" src="/hoy-assets/insignias/${file}.${theme}.png" width="${size}" height="${size}" alt="${mini ? esc(badge.name) : ""}"${mini ? ` title="${esc(badge.name)}"` : ""}>`;
}

function streakGoal(k) {
  const next = k.badges.find(b => b.start > k.days);
  const goal = (next || k.badges[k.badges.length - 1]).start;
  const left = goal - k.days;
  const hint = next ? `${left === 1 ? "Falta 1 día" : `Faltan ${left} días`} para ${next.name}` : "Alcanzaste la categoría más alta";
  return { goal, hint };
}

function badgeProgress(k) {
  const { goal, hint } = streakGoal(k);
  const count = `${k.days} ${k.days === 1 ? "día" : "días"}`;
  return `<span class="badge-progress">
    <span class="badge-readout"><span class="badge-title"><b>${esc(k.category || "Sin insignia")}</b><span>${count}</span></span>
    <progress aria-label="${esc(hint)}" max="${goal}" value="${Math.min(k.days, goal)}"></progress>
    <span class="badge-next">${esc(hint)}</span></span></span>`;
}

function streakHtml(k) {
  const dots = k.week.map((on, i) => `<i class="${on ? "on" : ""}${i === 6 ? " td" : ""}"></i>`).join("");
  const note = k.today ? "Hoy ya cuenta" : k.ready ? "Tu día contará a las 6:00 p. m." : k.evening ? "Termina o pasa a mañana lo pendiente" : "El día se cierra a las 6:00 p. m.";
  return `<button type="button" id="streak-module" class="d-streak${k.today ? " live" : ""}" aria-haspopup="dialog" aria-controls="streak-history">
    <span class="lbl">Racha</span><span class="ds-wk" aria-hidden="true">${dots}</span>${badgeProgress(k)}
    <span class="ds-note">${note}</span><span class="ds-history">Ver historial ↗</span></button>`;
}

const dayLabel = (iso) => new Date(iso + "T12:00:00").toLocaleDateString("es", {
  weekday: "long", day: "numeric", month: "long", year: "numeric"
});

function renderPlan() {
  const k = S.st.streak;
  const date = new Date(k.date + "T12:00:00");
  date.setDate(date.getDate() + 1);
  $("#tomorrow-date").textContent = date.toLocaleDateString("es", { weekday: "long", day: "numeric", month: "long" });
  const list = $("#tomorrow-list");
  list.replaceChildren();
  for (const t of S.st.tomorrow) {
    const row = el("div", "plan-row");
    row.append(el("div", "", `<strong>${esc(t.title)}</strong>${t.project_name || t.at ? `<small>${esc([t.project_name, t.at && hm(t.at)].filter(Boolean).join(" · "))}</small>` : ""}`));
    const back = el("button", "key sm ghost", "Traer a hoy");
    back.onclick = () => scheduleTasks([t.id], false, k.date);
    row.append(back);
    list.append(row);
  }
  if (!list.childElementCount) list.append(el("p", "mute", "Todavía no hay tareas para mañana."));
  $("#streak-module").onclick = openHistory;
  if ($("#streak-history").open) renderHistory(k);
  const due = k.evening && !k.today && S.st.today.some(t => !t.is_demo);
  $("#review-reminder").hidden = !due;
  if ($("#plan-review").open && (!due || S.reviewDate !== k.date)) $("#plan-review").close();
  if (due && !document.hidden && !document.querySelector("dialog[open]") && S.askedOn !== k.date) openReview();
  const advance = k.advance;
  if (advance && !document.hidden && S.shownAdvance !== advance.date) {
    S.shownAdvance = advance.date;
    const box = $("#streak-moment");
    box.innerHTML = `<span class="lbl">Racha lograda · ${esc(advance.category)}</span><strong>${advance.days} ${advance.days === 1 ? "día" : "días"} de racha</strong><small>${dayLabel(advance.date)}</small>`;
    box.hidden = false;
    $("#streak-module").classList.add("advanced");
    clearTimeout(S.momentTimer);
    S.momentTimer = setTimeout(() => { box.hidden = true; }, 5500);
    api("seen_streak", { day: advance.date }).catch(() => {});
  }
}

function historyRequirement(badge, following) {
  if (badge.start === 1) return "Confirma tu primer día de racha.";
  if (following?.start === badge.start + 1) return `Confirma ${badge.start} días seguidos.`;
  return following
    ? `Confirma ${badge.start} días seguidos. La llevas hasta el día ${following.start - 1}.`
    : `Confirma ${badge.start} días seguidos para alcanzar la categoría más alta.`;
}

function renderHistory(k) {
  const current = k.badges.find(badge => badge.name === k.category);
  const featured = current || k.badges[0];
  const following = k.badges[k.badges.indexOf(featured) + 1];
  const { goal, hint } = streakGoal(k);
  const count = `${k.days} ${k.days === 1 ? "día" : "días"} de racha`;
  $("#history-summary").innerHTML = `<article class="history-feature"${current ? ' aria-current="step"' : ""}>
    <div class="feature-art">${badgeImage(featured, false)}</div>
    <div class="feature-copy">
      <span class="feature-status">${current ? "✓ Tu insignia actual" : "Tu primera insignia"}</span>
      <h3>${esc(featured.name)}</h3>
      <p class="feature-requirement">${historyRequirement(featured, following)}</p>
      <div class="feature-progress">
        <span>${count}${current ? "" : " · Sin insignia"}</span>
        <progress max="${goal}" value="${Math.min(k.days, goal)}" aria-label="${esc(hint)}"></progress>
        <strong>${esc(hint)}</strong>
      </div>
    </div></article>`;
  $("#history-tiers").innerHTML = k.badges.map((badge, i) => {
    if (badge === featured) return "";
    return `<li><div class="tier-art">${badgeImage(badge, false)}</div>
      <h4>${esc(badge.name)}</h4><p>${historyRequirement(badge, k.badges[i + 1])}</p></li>`;
  }).join("");
  $("#history-best").textContent = `Mejor racha · ${k.best} ${k.best === 1 ? "día" : "días"}`;
  const months = new Map();
  for (const day of k.history) {
    const month = day.slice(0, 7);
    if (!months.has(month)) months.set(month, []);
    months.get(month).push(day);
  }
  $("#history-days").innerHTML = Array.from(months, ([month, days]) => {
    const heading = new Date(month + "-01T12:00:00").toLocaleDateString("es", {month: "long", year: "numeric"});
    return `<h4>${heading}</h4><ul>${days.map(day => {
      const weekday = new Date(day + "T12:00:00").toLocaleDateString("es", {weekday: "short"});
      return `<li><time datetime="${day}" aria-label="${dayLabel(day)}" title="${dayLabel(day)}"><span>${weekday}</span><b>${Number(day.slice(-2))}</b></time></li>`;
    }).join("")}</ul>`;
  }).join("") || "<p>Tu primer día aparecerá aquí cuando lo confirmes.</p>";
}

function openHistory() {
  renderHistory(S.st.streak);
  $("#streak-history").showModal();
  $("#streak-history").scrollTop = 0;
}

function openReview() {
  const k = S.st.streak;
  S.reviewDate = S.askedOn = k.date;
  $("#review-list").innerHTML = S.st.today.filter(t => !t.is_demo).map(t => `<label><input type="checkbox" value="${t.id}"><span>${esc(t.title)}</span></label>`).join("");
  $("#review-apply").disabled = true;
  $("#review-error").textContent = "";
  $("#plan-review").showModal();
}

async function scheduleTasks(ids, tomorrow, day) {
  try {
    S.st = await api("schedule", { ids, tomorrow, day });
  } catch (error) {
    if ($("#plan-review").open) $("#review-error").textContent = error.message;
    else toast(error.message);
    return;
  }
  if ($("#plan-review").open) $("#plan-review").close();
  render();
  toast(tomorrow ? (ids.length === 1 ? "Tarea guardada para mañana" : `${ids.length} tareas guardadas para mañana`) : "De vuelta en Hoy toca");
}

function deferButton(t) {
  const btn = el("button", "key sm ghost", "Para mañana");
  btn.onclick = () => scheduleTasks([t.id], true, S.st.streak.date);
  return btn;
}

$("#tomorrow-add").onsubmit = async (e) => {
  e.preventDefault();
  const field = $("#tomorrow-title"), title = field.value.trim();
  if (!title) return field.focus();
  try { S.st = await api("add", { title, tomorrow: true }); }
  catch (error) { return toast(error.message); }
  field.value = ""; render(); field.focus();
};
$("#review-open").onclick = openReview;
$("#review-later").onclick = () => $("#plan-review").close();
$("#review-list").onchange = () => { $("#review-apply").disabled = !$("#review-list input:checked"); };
$("#review-form").onsubmit = async (e) => {
  e.preventDefault();
  const ids = Array.from(document.querySelectorAll("#review-list input:checked"), input => Number(input.value));
  if (ids.length) await scheduleTasks(ids, true, S.reviewDate);
};
$("#history-close").onclick = () => $("#streak-history").close();
$("#streak-history").addEventListener("close", () => $("#streak-module")?.focus({preventScroll:true}));

/* Backlog (owner's request 2026-11-23): what waits outside Hoy, always at hand. Routines first (one tap → Hoy, the
   check → already done), then a quick capture into any branch, then the open units of each branch. Everything can be
   dragged onto the left column (Hoy). Nothing here changes data until you tap or drop. */
function branchList() {
  const rel = (S.st && S.st.rel) || {};
  return Object.entries(rel).map(([pid, r]) => ({ pid: +pid, ...r }));
}

/* «Mis rutinas» (2026-11-30, after a heuristic review of the old inline editor): a dialog with room to choose, rename,
   time, re-icon and create routines. «En mi día» = the active ones (editable rows); «Para añadir» = the rest of the
   list (one tap adds); «Crear una rutina» at the bottom. Every change is saved at once; Esc or «Listo» closes. */
function openRoutines(opener) {
  closeIconPicker();
  if ($("#rt-modal")) return;
  const back = el("div", "modal-back");
  back.id = "rt-modal";
  back.innerHTML = `<section class="modal plate" role="dialog" aria-modal="true" aria-labelledby="rtm-t">
    <header class="m-h"><div><h2 id="rtm-t">Mis rutinas</h2><p class="m-sub">Lo que haces casi cada día. En Hoy toca, un toque las pasa a tu lista.</p></div>
      <button type="button" class="m-x" aria-label="Cerrar">×</button></header>
    <div class="m-b"></div>
    <footer class="m-f"><span class="m-hint">Los cambios se guardan al momento.</span><button type="button" class="key go m-ok">Listo</button></footer></section>`;
  document.body.append(back);
  document.body.classList.add("modal-open");
  const close = () => {
    closeIconPicker();
    back.remove();
    document.body.classList.remove("modal-open");
    S.rtm = null;
    render();
    const o = opener && document.contains(opener) ? opener : $(".rt-edit");
    if (o) o.focus();
  };
  back.querySelector(".m-x").onclick = close;
  back.querySelector(".m-ok").onclick = close;
  back.addEventListener("pointerdown", (e) => { if (e.target === back) close(); });
  back.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !S.ipPop) { e.preventDefault(); close(); }
    if (e.key === "Tab") {                                   // keep the keyboard inside the dialog
      const f = [...back.querySelectorAll("button, input, [tabindex='0']")].filter((x) => !x.disabled && x.offsetParent);
      if (!f.length) return;
      const i = f.indexOf(document.activeElement);
      if (e.shiftKey && i <= 0) { e.preventDefault(); f[f.length - 1].focus(); }
      else if (!e.shiftKey && i === f.length - 1) { e.preventDefault(); f[0].focus(); }
    }
  });
  S.rtm = { q: "", timeOpen: null, newIcon: null, fresh: null };
  paintRoutines();
  const q = $("#rtm-q");
  if (q) q.focus();
}
const fmtTime = (r) => (r.at ? hm(r.at) + (r.until ? "–" + hm(r.until) : "") : "");
function paintRoutines(focusSel) {
  const body = $("#rt-modal .m-b");
  if (!body) return;
  const st = S.st, M = S.rtm, all = st.routine_catalog || [];
  const q = M.q.trim().toLowerCase(), hit = (r) => !q || r.title.toLowerCase().includes(q);
  const on = all.filter((r) => r.active), off = all.filter((r) => !r.active);
  const onShown = on.filter(hit), offShown = off.filter(hit);
  const scroll = body.scrollTop;
  const row = (r) => `<li class="rtm-r${M.fresh === r.key ? " fresh" : ""}" data-k="${esc(r.key)}">
      <button type="button" class="rtm-ic" title="Cambiar el icono" aria-label="Cambiar el icono de «${esc(r.title)}»">${iconOf(r.icon || r.key, 22)}</button>
      <input class="rtm-name" value="${esc(r.title)}" maxlength="60" aria-label="Nombre de la rutina" title="Toca para cambiar el nombre">
      <button type="button" class="rtm-time${r.at ? " set" : ""}" aria-expanded="${M.timeOpen === r.key}" title="${r.at ? "Cambiar la hora" : "Ponerle una hora: su icono saldrá en el reloj a esa hora"}">${r.at ? "🕒 " + esc(fmtTime(r)) : "+ Hora"}</button>
      <button type="button" class="rtm-off" title="Quitar de mi día (sigue en la lista para volver a añadirla)">Quitar</button>
      ${r.custom ? `<button type="button" class="rtm-del" title="Eliminar esta rutina tuya" aria-label="Eliminar «${esc(r.title)}»">Eliminar</button>` : `<span class="rtm-del-gap" aria-hidden="true"></span>`}
      ${M.timeOpen === r.key ? `<form class="rtm-tedit" autocomplete="off">
        <label>Desde <input type="time" class="field rtm-at" value="${esc(r.at || "")}" required></label>
        <label><span>Hasta <span class="opt">(opcional)</span></span> <input type="time" class="field rtm-until" value="${esc(r.until || "")}"></label>
        <button class="key sm go" type="submit">Guardar hora</button>${r.at ? '<button type="button" class="key sm ghost rtm-tx">Quitar hora</button>' : ""}
        <button type="button" class="lnk rtm-tc">Cancelar</button>
        <p class="m-hint">Mientras sea esa hora, su icono sale en el reloj de Hoy toca. Sin «hasta», durante una hora.</p></form>` : ""}</li>`;
  body.innerHTML = `<div class="rtm-search"><input class="field" id="rtm-q" type="search" placeholder="Buscar: banco, cita, perro…" value="${esc(M.q)}" aria-label="Buscar rutina"></div>
    <section class="rtm-sec"><h3 class="lbl">En mi día · ${on.length}</h3>
      ${onShown.length ? `<ul class="rtm-list">${onShown.map(row).join("")}</ul>` : `<p class="m-empty">${on.length ? "Ninguna de tus rutinas coincide." : "Aún no tienes rutinas. Añade alguna de las de abajo o crea la tuya."}</p>`}
      <p class="m-hint">Toca un nombre para cambiarlo. Si termina en «…» («Cita con…»), al usarla podrás completarlo.</p></section>
    <section class="rtm-sec"><h3 class="lbl">Para añadir · ${off.length}</h3>
      ${offShown.length ? `<div class="rtm-chips">${offShown.map((r) => `<button type="button" class="rtm-chip" data-k="${esc(r.key)}" title="Añadir «${esc(r.title)}» a mi día">
        ${iconOf(r.icon || r.key, 20)}<span>${esc(r.title)}</span><b aria-hidden="true">+</b></button>`).join("")}</div>`
      : `<p class="m-empty">${off.length ? "Nada coincide con la búsqueda." : "Ya tienes todas las de la lista."}</p>`}</section>
    <section class="rtm-sec"><h3 class="lbl">Crear una rutina</h3>
      <form class="rtm-new" autocomplete="off">
        <button type="button" class="rtm-ic rtm-pick" title="Elegir icono" aria-label="Elegir icono">${iconOf(M.newIcon || "star", 22)}<span>Icono</span></button>
        <input class="field rtm-nn" maxlength="60" placeholder="Nombre, p. ej. «Clase de inglés» o «Cita con…»" aria-label="Nombre de la nueva rutina" value="${esc(M.newName || "")}">
        <label class="rtm-nt"><span>Hora <span class="opt">(opcional)</span></span><input type="time" class="field rtm-nat" value="${esc(M.newAt || "")}"></label>
        <button class="key sm go" type="submit">Crear</button></form></section>`;
  body.scrollTop = scroll;

  const call = async (action, payload, msg, then) => {
    try { S.st = await api(action, payload); } catch (e) { toast(e.message); return false; }
    if (msg) toast(msg);
    if (then) then();
    render();                                 // the tiles behind follow
    paintRoutines(focusAfter);
    return true;
  };
  let focusAfter = null;
  const qi = $("#rtm-q");
  qi.oninput = () => { M.q = qi.value; paintRoutines("#rtm-q"); };
  body.querySelectorAll(".rtm-r").forEach((li) => {
    const k = li.dataset.k, r = all.find((x) => x.key === k), sel = (c) => `.rtm-r[data-k="${CSS.escape(k)}"] ${c}`;
    const name = li.querySelector(".rtm-name");
    const saveName = () => {
      const v = name.value.trim();
      if (!v) { name.value = r.title; return; }
      if (v === r.title) return;
      focusAfter = null;
      call("routine_edit", { key: k, title: v }, "Nombre cambiado");
    };
    name.onkeydown = (e) => {
      if (e.key === "Enter") { e.preventDefault(); name.blur(); }
      if (e.key === "Escape") { e.stopPropagation(); name.value = r.title; name.blur(); }
    };
    name.onchange = saveName;
    li.querySelector(".rtm-ic").onclick = (e) => openIconPicker(e.currentTarget, { current: r.icon, onPick: (ic) => {
      if (ic) { focusAfter = sel(".rtm-ic"); call("routine_edit", { key: k, icon: ic }, "Icono cambiado"); } } });
    li.querySelector(".rtm-time").onclick = () => { M.timeOpen = M.timeOpen === k ? null : k; paintRoutines(M.timeOpen ? sel(".rtm-at") : sel(".rtm-time")); };
    li.querySelector(".rtm-off").onclick = () => { focusAfter = "#rtm-q"; call("routine_set", { key: k, on: false }, `«${r.title}» quitada de tu día`); };
    const del = li.querySelector(".rtm-del");
    if (del) del.onclick = () => {
      if (!del.dataset.sure) { del.dataset.sure = "1"; del.textContent = "¿Seguro?"; del.classList.add("sure"); return; }
      focusAfter = "#rtm-q";
      call("routine_remove", { key: k }, "Rutina eliminada");
    };
    const tf = li.querySelector(".rtm-tedit");
    if (tf) {
      tf.onsubmit = (e) => {
        e.preventDefault();
        const at = tf.querySelector(".rtm-at").value, until = tf.querySelector(".rtm-until").value;
        if (!at) return tf.querySelector(".rtm-at").focus();
        focusAfter = sel(".rtm-time");
        call("routine_time", { key: k, at, until: until || null }, `«${r.title}» a las ${at}${until ? "–" + until : ""}`, () => { M.timeOpen = null; });
      };
      const tx = tf.querySelector(".rtm-tx");
      if (tx) tx.onclick = () => { focusAfter = sel(".rtm-time"); call("routine_time", { key: k, at: null, until: null }, "Hora quitada", () => { M.timeOpen = null; }); };
      tf.querySelector(".rtm-tc").onclick = () => { M.timeOpen = null; paintRoutines(sel(".rtm-time")); };
      tf.onkeydown = (e) => { if (e.key === "Escape") { e.stopPropagation(); M.timeOpen = null; paintRoutines(sel(".rtm-time")); } };
    }
  });
  body.querySelectorAll(".rtm-chip").forEach((b) => b.onclick = () => {
    const k = b.dataset.k, r = all.find((x) => x.key === k);
    focusAfter = `.rtm-r[data-k="${CSS.escape(k)}"] .rtm-name`;
    call("routine_set", { key: k, on: true }, `«${r.title}» añadida a tu día`, () => { M.fresh = k; });
  });
  const nf = body.querySelector(".rtm-new"), nn = nf.querySelector(".rtm-nn"), nat = nf.querySelector(".rtm-nat");
  nn.oninput = () => { M.newName = nn.value; };
  nat.oninput = () => { M.newAt = nat.value; };
  nf.querySelector(".rtm-pick").onclick = (e) => openIconPicker(e.currentTarget, { current: M.newIcon, onPick: (ic) => {
    if (ic) { M.newIcon = ic; paintRoutines(".rtm-pick"); } } });
  nf.onsubmit = (e) => {
    e.preventDefault();
    const title = nn.value.trim();
    if (!title) return nn.focus();
    focusAfter = ".rtm-nn";
    call("routine_add", { title, icon: M.newIcon || "star", at: nat.value || null }, `Rutina «${title}» creada`, () => {
      const made = (S.st.routine_catalog || []).find((x) => x.title === title);
      M.fresh = made && made.key; M.newName = ""; M.newAt = ""; M.newIcon = null;
    });
  };
  if (focusSel) { const f = $(focusSel); if (f) { f.focus(); if (f.id === "rtm-q") f.setSelectionRange(f.value.length, f.value.length); } }
  if (M.fresh) { const fr = body.querySelector(`.rtm-r[data-k="${CSS.escape(M.fresh)}"]`); if (fr) fr.scrollIntoView({ block: "nearest" }); M.fresh = null; }
}

function renderBacklog() {
  const box = $("#backlog"), st = S.st;
  if (!box) return;
  if (openProjectMenu?.button.id === "bl-branch-picker") openProjectMenu.close();
  const expanded = new Set([...box.querySelectorAll("details[open][data-owner]")].map(d => d.dataset.owner));
  const captureOpen = !!box.querySelector(".bl-capture[open]");
  const keep = box.querySelector("#bl-title");
  const draft = keep ? keep.value : "", hadFocus = keep && document.activeElement === keep;
  box.replaceChildren();

  // 1 · routines (each person chooses which ones to keep and adds their own)
  const has = (st.routines || []).length;
  const rhead = el("div", "rt-head", `<span class="lbl">Rutinas</span><button type="button" class="key sm ghost rt-edit" aria-haspopup="dialog">${has ? "✎ Editar" : "+ Elegir rutinas"}</button>`);
  rhead.querySelector(".rt-edit").onclick = (e) => openRoutines(e.currentTarget);
  box.append(rhead);
  if (!has) box.append(el("p", "rt-empty", "Elige las cosas que haces cada día (ducha, comer, ir al banco…) y pásalas a Hoy toca con un toque."));
  const grid = el("div", "rt-grid");
  for (const r of st.routines || []) {
    const n = st.today.filter((t) => t.label === "rutina:" + r.key).length;
    const d = st.done.filter((t) => t.label === "rutina:" + r.key).length;
    const b = el("div", "rt" + (S.fresh.routine === r.key ? " fresh" : ""), `<button class="rt-go" title="Añadir «${esc(r.title)}» a Hoy toca"><span class="rt-ic">${routineIcon(r.key)}</span><span class="rt-t">${esc(r.title)}</span>${n ? `<span class="rt-c on">en Hoy toca</span>` : d ? `<span class="rt-c">${d}× hoy</span>` : ""}</button><button class="rt-done" title="Ya lo hice: registrarlo ahora" aria-label="Ya hice «${esc(r.title)}»">${CK}</button>`);
    b.draggable = true;
    b.dataset.drag = "r:" + r.key;
    if (r.at) {                                      // short on the tile, complete in its tooltip
      b.querySelector(".rt-go").insertAdjacentHTML("beforeend", `<span class="rt-at">🕒 ${esc(hm(r.at))}</span>`);
      b.querySelector(".rt-go").title += ` · ${fmtTime(r)}`;
    }
    const ask = r.title.endsWith("…");                 // «Reunión con…»: who? before it goes to Hoy
    b.querySelector(".rt-go").onclick = (e) => ask ? fillRoutine(e.currentTarget, r, false) : routine(r.key, false);
    b.querySelector(".rt-done").onclick = (e) => { e.stopPropagation(); ask ? fillRoutine(e.currentTarget, r, true) : routine(r.key, true); };
    grid.append(b);
  }
  box.append(grid);

  // 2 · quick capture into a branch
  box.append(el("div", "bl-h", '<h2 class="lbl">Mis proyectos</h2>'));
  const opts = projectOptions();
  if (opts) {
    const f = el("form", "bl-add", `<input id="bl-title" class="bl-in" placeholder="Anotar una tarea de un proyecto…" aria-label="Nueva tarea de proyecto" autocomplete="off">
      <div class="bl-row"><select id="bl-branch" class="sel" aria-label="Proyecto o tarea madre">${opts}</select>
      <button type="submit" class="key sm ghost" title="${"Guardar para más adelante"}">Guardar</button>
      <button type="button" class="key sm go" id="bl-today" title="${W("Guardarla y ponerla en Hoy toca", "Guardarla en ese proyecto y ponerla en Hoy toca")}">Hoy</button></div>`);
    const capture = el("details", "bl-capture", "<summary>＋ Anotar tarea</summary>");
    capture.open = captureOpen || !!draft;
    capture.append(f);
    box.append(capture);
    const sel = f.querySelector("#bl-branch");
    // default branch: the last one used, else the project of the task in focus, else the busiest branch
    const has = (v) => v && [...sel.options].some((o) => o.value === String(v));
    const focusPid = st.today[0] && st.today[0].project_id;
    const busiest = Object.entries((st.backlog || []).reduce((a, u) => (a[u.project_id] = (a[u.project_id] || 0) + 1, a), {}))
      .filter(([pid]) => has(pid)).sort((a, b) => b[1] - a[1])[0];
    const pick = [S.blBranch, focusPid, busiest && busiest[0]].find(has);
    if (pick) sel.value = String(pick);
    projectPicker(sel);
    const updatePlaceholder = () => {
      const daily = relOf(sel.value) && !relOf(sel.value).is_mother;
      f.querySelector("#bl-title").placeholder = daily ? "Nueva Tarea Diaria · hasta 4 h" : "Nueva tarea del proyecto";
    };
    sel.onchange = () => { S.blBranch = sel.value; updatePlaceholder(); };
    updatePlaceholder();
    f.querySelector("#bl-title").value = draft;
    if (hadFocus) f.querySelector("#bl-title").focus();
    const save = async (today) => {
      const title = f.querySelector("#bl-title").value.trim();
      if (!title) return f.querySelector("#bl-title").focus();
      S.blBranch = sel.value;
      const name = sel.options[sel.selectedIndex].text;
      try { S.st = await api("new_unit", { ...projectTarget(sel.value), title, today }); } catch (e) { return toast("No se pudo guardar: " + e.message); }
      f.querySelector("#bl-title").value = "";
      if (sel.value.startsWith("mother:")) {
        S.blBranch = Object.keys(S.st.rel).find(pid => S.st.rel[pid].cid === sel.value.slice(7));
      }
      S.fresh.branch = Number(S.blBranch);

      toast(today ? "Guardada y en Hoy toca" : "Guardada en " + name);
      render();
      const i = $("#bl-title"); if (i) i.focus();
    };
    f.onsubmit = (e) => { e.preventDefault(); save(false); };
    f.querySelector("#bl-today").onclick = () => save(true);
  }

  const owners = new Map(), roots = [];
  function addOwner(id, name, target, parent = null) {
    if (!owners.has(id)) owners.set(id, { id, name, target, parent, children: [], units: [] });
    return owners.get(id);
  }
  for (const m of st.unlinked_mothers || []) addOwner(m.cid, m.name, "mother:" + m.cid);
  for (const b of branchList()) {
    addOwner(b.mother, b.mother_name, b.is_mother ? String(b.pid) : "mother:" + b.mother);
    const owner = addOwner(b.cid, b.name, String(b.pid), b.parent || (b.is_mother ? null : b.mother));
    owner.target = String(b.pid);
  }
  if (!st.rel) for (const p of st.projects) addOwner(String(p.id), p.name, String(p.id));
  const byPid = new Map([...owners.values()].map(owner => [owner.target, owner]));
  for (const owner of owners.values()) {
    const parent = owners.get(owner.parent);
    if (parent && parent !== owner) parent.children.push(owner);
    else roots.push(owner);
  }
  for (const u of st.backlog || []) byPid.get(String(u.project_id))?.units.push(u);
  for (const [tasks, when] of [[st.today, "En Hoy"], [st.tomorrow, "Mañana"]]) {
    for (const task of tasks || []) byPid.get(String(task.project_id))?.units.push({ title: task.title, when });
  }
  const sortNames = (a, b) => a.name.localeCompare(b.name, "es");
  function accordion(owner, isRoot) {
    const d = el("details", isRoot ? "bl-project" : "bl-mother");
    d.dataset.owner = owner.id;
    d.open = expanded.has(owner.id);
    const summary = el("summary", "", `<span>${esc(owner.name)}</span>`);
    d.append(summary);
    const body = el("div", "bl-children");
    for (const child of owner.children.sort(sortNames)) body.append(accordion(child, false));
    if (owner.units.length) body.append(el("div", "bl-kind", isRoot ? "Tareas del proyecto" : "Tareas Diarias · hasta 4 h"));
    for (const u of owner.units) {
      const row = el("div", "bl-task", `<span>${esc(u.title)}</span>`);
      if (u.when) row.append(el("span", "bl-when", u.when));
      else {
        const go = el("button", "bl-go", "Hoy →");
        go.type = "button";
        go.setAttribute("aria-label", (u.state === "proposed" ? "Comprometer para hoy: " : "Hacer hoy: ") + u.title);
        go.title = u.state === "proposed" ? "Comprometer y hacer hoy" : "Hacer hoy";
        go.onclick = () => doToday(u.id, go);
        row.draggable = true; row.dataset.drag = "u:" + u.id;
        row.append(go);
      }
      body.append(row);
    }
    if (opts) {
      const add = el("button", "lnk bl-note", isRoot ? "+ Anotar tarea" : "+ Anotar Tarea Diaria");
      add.onclick = () => {
        const sel = $("#bl-branch");
        sel.closest("details").open = true;
        sel.value = owner.target;
        projectPicker(sel);
        sel.dispatchEvent(new Event("change"));
        $("#bl-title").focus();
      };
      body.append(add);
    }
    if (st.real) {
      const tree = el("button", "lnk bl-tree", "Ver en el árbol");
      tree.onclick = () => openInTree(owner.id, isRoot ? owner.id : relOf(owner.target)?.mother || owner.id);
      body.append(tree);
    }
    d.append(body);
    return d;
  }
  const list = el("div", "bl-accordion");
  for (const root of roots.sort(sortNames)) list.append(accordion(root, true));
  if (!roots.length) list.append(el("p", "bl-empty", "Crea tu primer proyecto en Mis proyectos."));
  box.append(list);
}

async function routine(key, done, text, exact, at) {
  let res;
  try { res = await api("routine", { key, done, text: text || null, exact: !!exact, at: at || null }); } catch (e) { return toast("No se pudo: " + e.message); }

  if (done) {
    S.st = res.state;
    S.fresh = { done: res.reward.task_id, cell: true, routine: key };
    render();
    reward(res.reward);
  } else {
    S.st = res;
    S.fresh = { routine: key };
    toast("Añadida a Hoy toca");
    render();
  }
}

/* Drag from the backlog onto Hoy (the left column). */
(function dnd() {
  const zone = document.querySelector("#view-hoy .col-main");
  if (!zone) return;
  document.addEventListener("dragstart", (e) => {
    const n = e.target.closest && e.target.closest("[data-drag]");
    if (!n) return;
    e.dataTransfer.setData("text/x-barrerapp", n.dataset.drag);
    e.dataTransfer.effectAllowed = "copy";
    n.classList.add("dragging");
    document.body.classList.add("drag-on");
  });
  document.addEventListener("dragend", () => {
    document.body.classList.remove("drag-on");
    zone.classList.remove("drop-on");
    document.querySelectorAll(".dragging").forEach((n) => n.classList.remove("dragging"));
  });
  zone.addEventListener("dragover", (e) => {
    if (![...e.dataTransfer.types].includes("text/x-barrerapp")) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "copy";
    zone.classList.add("drop-on");
  });
  zone.addEventListener("dragleave", (e) => { if (!zone.contains(e.relatedTarget)) zone.classList.remove("drop-on"); });
  zone.addEventListener("drop", (e) => {
    const v = e.dataTransfer.getData("text/x-barrerapp");
    if (!v) return;
    e.preventDefault();
    zone.classList.remove("drop-on");
    document.body.classList.remove("drag-on");
    const [k, id] = v.split(":");
    if (k === "u") doToday(+id);
    if (k === "r") routine(id, false);
  });
})();

function unitRows(p, inToday, max) {
  const open = p.units.filter((u) => u.state === "committed" || u.state === "in_progress");
  return open.slice(0, max).map((u) => `<div class="unit"><div><div class="ut">${esc(u.title)}</div><div class="us">${ST_LABEL[u.state]}</div></div>
    ${inToday.has(u.id) ? '<span class="in-today">✓ En hoy</span>' : `<button class="key sm go" data-today="${u.id}">Hacer hoy</button>`}</div>`).join("")
    + (open.length > max ? `<div class="small mute" style="padding-top:8px">y ${open.length - max} más</div>` : "");
}

function renderDrawer() {
  const d = $("#drawer"), p = S.st.projects.find((x) => x.id === S.drawer);
  if (!p) return closeDrawer();
  const inToday = new Set(S.st.today.map((t) => t.work_unit_id).filter(Boolean));
  const res = p.units.filter((u) => u.state === "done" || u.state === "verified");
  d.hidden = false;
  d.innerHTML = `<div class="dr-head">${embEl(p.institution, 44)}<div style="min-width:0"><div class="lbl">${esc(p.institution_name || "Sin institución confirmada")}</div><h2 class="${p.name.length > 48 ? "long" : ""}">${esc(p.name)}</h2></div>
      <button class="key sm ghost x" id="dr-x">Cerrar <kbd>Esc</kbd></button></div>
    <div class="f-units">${segs(p.scope, p.resolved, -1)}<span class="lbl">${p.resolved}/${p.scope} unidades resueltas</span></div>
    <div><div class="lbl">Abiertas</div>${unitRows(p, inToday, 50) || '<div class="small mute" style="padding:10px 0">No hay unidades abiertas.</div>'}</div>
    <form class="newunit" id="nu"><input class="field" id="nu-t" placeholder="Nueva unidad de trabajo…"><button class="key sm" type="submit">Crear y hacer hoy</button></form>
    ${res.length ? `<details><summary class="lbl" style="cursor:pointer">Resueltas · ${res.length}</summary>${res.map((u) => `<div class="unit res"><div class="ut">${esc(u.title)}</div><span class="us">${ST_LABEL[u.state]}</span></div>`).join("")}</details>` : ""}
    <div class="diag">Diagnóstico: ${p.last_activity ? "última actividad capturada el " + new Date(p.last_activity * 1000).toLocaleDateString("es") : "todavía no hay actividad capturada para este proyecto"}. «Resuelta» la marcas tú; «verificada» requiere evidencia adicional.</div>`;
  $("#dr-x").onclick = closeDrawer;
  d.querySelectorAll("[data-today]").forEach((b) => b.onclick = () => doToday(+b.dataset.today, b));
  $("#nu").onsubmit = async (e) => {
    e.preventDefault();
    const t = $("#nu-t").value.trim();
    if (!t) return;
    S.st = await api("new_unit", { project_id: p.id, title: t, today: true });
    toast("Unidad creada y añadida a Hoy toca");
    render();
  };
}
function openDrawer(pid) { S.drawer = pid; renderDrawer(); }
function closeDrawer() { S.drawer = null; $("#drawer").hidden = true; }

function renderPV() {
  const st = S.st, inToday = new Set(st.today.map((t) => t.work_unit_id).filter(Boolean));
  $("#hoy-mini").innerHTML = `<span class="lbl">Hoy toca</span><span class="v">${String(st.stats.done).padStart(2, "0")}/${String(st.stats.done + st.stats.pending).padStart(2, "0")}</span>
    <span class="small">${st.today[0] ? "Ahora: " + esc(st.today[0].title.slice(0, 48)) + (st.today[0].title.length > 48 ? "…" : "") : "Nada en curso"}</span><span class="lbl">Volver ↵</span>`;
  const grid = $("#pv-grid");
  grid.innerHTML = "";
  for (const p of st.projects) {
    const c = el("article", "plate pcard", `<div class="pc-h">${embEl(p.institution, 36)}<div style="min-width:0"><div class="lbl">${esc(p.institution_name || "Sin institución")}</div><h3>${esc(p.name)}</h3></div></div>
      <div class="f-units" style="margin:0">${segs(p.scope, p.resolved, -1)}<span class="lbl">${p.resolved}/${p.scope}</span></div>
      <div>${unitRows(p, inToday, 4) || '<div class="small mute">Sin unidades abiertas.</div>'}</div>`);
    const more = el("button", "key sm ghost", "Abrir proyecto");
    more.onclick = () => openDrawer(p.id);
    c.append(more);
    c.querySelectorAll("[data-today]").forEach((b) => b.onclick = () => doToday(+b.dataset.today, b));
    grid.append(c);
  }
  $("#pv-others").innerHTML = st.others.length ? `<span class="lbl">En espera / pausa:</span>${st.others.map((o) => `<span class="chip">${esc(o.name)}</span>`).join("")}` : "";
}

const VIEWS = ["hoy", "manana", "proyectos", "trabajo", "mis"];
// A native window can stay loaded while the widget completes a task.
async function refreshWidgetChanges() {
  const previous = S.st;
  if (!previous || document.hidden) return;
  try {
    const next = await api("state");
    if (S.st !== previous) return;
    const ids = list => list.map(t => t.id).join(",");
    if (ids(previous.today) === ids(next.today) && ids(previous.done) === ids(next.done)) return;
    S.st = next;
    render();
    if (["mis", "trabajo"].includes(S.mode) && typeof showApp === "function") showApp(S.mode);
  } catch (error) { /* The next activation reads the current state again. */ }
}
window.addEventListener("focus", refreshWidgetChanges);
document.addEventListener("visibilitychange", refreshWidgetChanges);
window.openFromWidget = async (target) => {
  if (target && target.review) {
    await setMode("hoy");
    if (!$("#review-reminder").hidden && !$("#plan-review").open) openReview();
  } else if (target && target.project) {
    const link = S.st?.rel?.[target.project];
    if (link) openInTree(link.cid, link.mother);
    else setMode("mis");
  } else {
    setMode("hoy");
  }
};
function setMode(m) {
  if (["trabajo", "mis"].includes(m) && S.st && !S.st.real) { toast("Trabajo y Mis proyectos usan tus datos reales (esta es la copia de prueba)"); return; }
  S.mode = m;
  document.querySelectorAll(".mode[data-mode]").forEach((b) => b.classList.toggle("on", b.dataset.mode === m));
  for (const v of VIEWS) $("#view-" + v).hidden = m !== v;
  if (m === "proyectos") renderPV();
  if (["trabajo", "mis"].includes(m) && typeof showApp === "function") showApp(m);
  if ((m === "hoy" || m === "manana") && S.st) return api("state").then((st) => { S.st = st; render(); });
}

/* ---------- actions ---------- */
let toastT;
function toast(msg, undoId) {
  const t = $("#toast");
  t.innerHTML = esc(msg) + (undoId ? ' <button id="t-undo">Deshacer</button>' : "");
  t.classList.add("on");
  if (undoId) $("#t-undo").onclick = async () => { S.st = await api("undo_complete", { task_id: undoId }); t.classList.remove("on"); render(); };
  clearTimeout(toastT);
  toastT = setTimeout(() => t.classList.remove("on"), 4200);
}

async function doToday(wid, btn) {
  if (btn) btn.classList.add("pressed");
  const proposal = S.st.backlog?.some(u => u.id === wid && u.state === "proposed");
  try { S.st = await api("do_today", { work_unit_id: wid, commit_proposal: !!proposal }); }
  catch (e) { if (btn) btn.classList.remove("pressed"); return toast(e.message); }
  const t = S.st.today.find((x) => x.work_unit_id === wid);
  toast("Añadida a Hoy toca" + (S.st.today[0] && S.st.today[0].work_unit_id === wid ? " · ahora en foco" : ""));
  if (S.mode === "proyectos" && !S.drawer) { render(); return; }
  render();
  if (t) S.fresh.added = t.id;
}

async function later_(tid) {
  const rest = restTasks().map((t) => t.id);
  if (!rest.length) return;
  S.st = await api("focus", { task_id: rest[0] });
  render();
}
async function focus_(tid) { S.st = await api("focus", { task_id: tid }); render(); window.scrollTo({ top: 0, behavior: S.rm ? "auto" : "smooth" }); }
async function remove(tid) { S.st = await api("remove", { task_id: tid }); toast("Quitada de Hoy toca"); render(); }

let busy = false;
async function complete(tid, node, btn) {
  if (busy) return;
  busy = true;
  if (btn) btn.classList.add("pressed");
  if (node.classList.contains("row")) { node.classList.add("ticked"); node.querySelector(".tick").innerHTML = CK; }
  else { node.classList.add("done-anim"); const c = node.querySelector(".check"); if (c) c.innerHTML = CK; }
  let res;
  try { res = await api("complete", { task_id: tid }); } catch (e) { busy = false; toast("No se pudo completar: " + e.message); return render(); }
  await wait(node.classList.contains("row") ? 520 : 260);
  if (!node.classList.contains("row")) { node.classList.add("leaving"); await wait(380); }
  S.st = res.state;
  S.fresh = { done: tid, cell: true, project: res.reward.project_id };
  render();
  busy = false;
  reward(res.reward);
}

/* ---------- rewards: micro · media · cinematic ---------- */
function reward(r) {
  if (r.current_project && r.level === "micro") return toast(`¡Estás al día con ${r.current_project}!`, r.task_id);
  if (r.level === "micro") return toast(`Hecho · ${r.title.length > 50 ? r.title.slice(0, 49) + "…" : r.title}`, r.task_id);
  if (r.level === "media") return showMedia(r);
  return showCine(r);
}

let mediaT;
function showMedia(r) {
  const m = $("#media"), p = S.st.projects.find((x) => x.id === r.project_id) || {};
  const inToday = r.next_unit && S.st.today.some((t) => t.work_unit_id === r.next_unit.id);
  m.hidden = false;
  m.classList.remove("out");
  m.innerHTML = `<div class="m-head">${embEl(p.institution, 26)}<span class="lbl">Unidad resuelta</span><span class="lbl" style="margin-left:auto">${hhmm(r.at)}</span></div>
    <div class="m-title">${esc(r.title)}</div>
    <div class="m-proj">${r.current_project ? `¡Estás al día con ${esc(r.current_project)}!` : esc(r.project_name || "")}</div>
    <div class="m-meter">${segs(r.scope, r.resolved, -1, r.resolved - 1)}<span class="m-read">${r.resolved_before}→${r.resolved}<span class="lbl"> / ${r.scope}</span></span></div>
    ${r.next_unit && !inToday ? `<div class="m-next"><span class="lbl">Siguiente en este proyecto</span><div class="nt">${esc(r.next_unit.title)}</div>
      <div class="m-acts"><button class="key sm go" id="m-do">Hacer hoy</button><button class="key sm ghost" id="m-close">Seguir con Hoy toca</button></div></div>`
      : `<div class="m-next"><div class="m-acts"><button class="key sm ghost" id="m-close">Seguir</button></div></div>`}`;
  const close = () => { m.classList.add("out"); setTimeout(() => { m.hidden = true; }, S.rm ? 0 : 250); };
  $("#m-close").onclick = close;
  if ($("#m-do")) $("#m-do").onclick = async () => { close(); await doToday(r.next_unit.id); };
  clearTimeout(mediaT);
  m.onmouseenter = () => clearTimeout(mediaT);
  m.onmouseleave = () => { mediaT = setTimeout(close, 3500); };
  mediaT = setTimeout(close, 7000);
}

function showCine(r) {
  const c = $("#cine"), head = "TAREA MADRE COMPLETADA";
  const count = r.child_count;
  const now = new Date();
  c.hidden = false;
  c.innerHTML = `<div class="scan"></div><div class="c-inner">
    <div class="c-meta"><span>Toca · registro</span><span>${now.toLocaleDateString("es", { weekday: "short", day: "numeric", month: "short" })} · ${now.toLocaleTimeString("es", { hour: "2-digit", minute: "2-digit" })}</span></div>
    <div class="c-head" aria-label="${esc(head)}">${(() => { let i = 0; return head.split(" ").map((w) => `<span class="w">${[...w].map((ch) => `<span style="animation-delay:${(i++ * 0.035).toFixed(3)}s">${esc(ch)}</span>`).join("")}</span>`).join(" "); })()}</div>
    <h2 class="mother-name">${esc(r.mother_name)}</h2>
    <div class="mother-count"><div><div class="lbl">${r.child_kind === "daily" ? "Tareas Diarias resueltas" : "Subtareas resueltas"}</div><div class="v">${count}</div></div></div>
    ${r.current_project ? `<p>¡Estás al día con ${esc(r.current_project)}!</p>` : r.project_name ? `<p>${esc(r.project_name)}</p>` : ""}
    <div class="c-acts"><button class="key go" id="c-go">Continuar</button></div>
  </div><div class="c-hint">Esc · continuar</div>`;
  $("#c-go").onclick = () => { c.hidden = true; c.innerHTML = ""; };
  setTimeout(() => $("#c-go") && $("#c-go").focus(), S.rm ? 0 : 900);
}

/* ---------- wiring ---------- */
function addOpts(open) {
  $("#add-opts").hidden = !open;
  $("#add-more").setAttribute("aria-expanded", String(open));
  $("#add").classList.toggle("open", open);
}
$("#add-more").onclick = () => { const open = $("#add-opts").hidden; addOpts(open); if (open) $("#add-project-picker").focus(); };
$("#add-project").onchange = () => { if ($("#add-project").value) $("#add-label").value = ""; addSummary(); };
$("#add-label").onchange = () => { if ($("#add-label").value) { $("#add-project").value = ""; projectPicker($("#add-project")); } addSummary(); };
$("#add").addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  e.stopPropagation();
  if (!$("#add-opts").hidden) { addOpts(false); return $("#add-title").focus(); }
  $("#add-title").value = ""; $("#add-title").blur();
});
$("#add").onsubmit = async (e) => {
  e.preventDefault();
  const t = $("#add-title").value.trim();
  if (!t) return $("#add-title").focus();
  try {
    S.st = await api("add", { title: t, ...projectTarget($("#add-project").value), label: $("#add-label").value || null });
  } catch (err) { return toast("No se pudo añadir: " + err.message); }
  $("#add-title").value = "";
  $("#add-project").value = ""; $("#add-label").value = "";
  addOpts(false);

  toast("Añadida a Hoy toca");
  render();
  $("#add-title").focus();
};
document.querySelectorAll(".mode[data-mode]").forEach((b) => b.onclick = () => setMode(b.dataset.mode));
$("#hoy-mini").onclick = () => setMode("hoy");
$("#scenario").onchange = async (e) => {
  S.st = await api("reset", { scenario: e.target.value });
   closeDrawer();
  toast("Escenario: " + S.st.scenarios[S.st.scenario] + " (copia aislada)");
  render();
};
/* «Movimiento: normal / reducido» was removed (owner, 2026-11-30): the app always animates. S.rm stays false. */
document.addEventListener("keydown", (e) => {
  if (document.querySelector("dialog[open]")) return;
  if (!$("#cine").hidden) { if (e.key === "Escape" || e.key === "Enter") { e.preventDefault(); ($("#c-go") || {}).click?.(); } return; }
  if (e.key === "Escape") { if (S.drawer) return closeDrawer(); if (!$("#media").hidden) return ($("#m-close") || {}).click?.(); }
  if ((e.ctrlKey || e.metaKey) && e.key === "Enter" && S.mode === "hoy" && S.st.today[0]) { e.preventDefault(); const f = $(".focus .lane.a"); return complete(S.st.today[0].id, f, f.querySelector(".key.go")); }
  if (e.target.matches("input, select, textarea, .project-trigger")) return;
  const k = e.key.toLowerCase();
  if (k === "h") setMode("hoy");
  if (k === "p" && !S.st.real) setMode("proyectos");
  if (k === "t" && S.st.real && !SIMPLE) setMode("trabajo");
  if (k === "m" && S.st.real) setMode("mis");
  if (e.key.toLowerCase() === "n") { e.preventDefault(); setMode("hoy"); $("#add-title").focus(); }
  if (["1", "2", "3"].includes(e.key) && !S.st.today.length && S.mode === "hoy") {
    const b = document.querySelector(`[data-prop="${e.key}"]`); if (b) b.click();
  }
});

(async () => {
  S.st = await api("state");
  $("#scenario").innerHTML = Object.entries(S.st.scenarios).map(([k, v]) => `<option value="${k}">${v}</option>`).join("");
  $("#scenario").value = S.st.scenario;
  if (S.st.real) { $("#scenario").hidden = true; $("#scenario-lbl").hidden = true; }
  else { $("#ver").textContent = "V2 · copia de prueba"; document.querySelectorAll('[data-mode="trabajo"],[data-mode="mis"]').forEach((b) => b.hidden = true); }
  if (SIMPLE) {                       // no version tag, no Trabajo (the owner's workplaces), no institutions
    $("#ver").hidden = true;
    document.querySelectorAll('[data-mode="trabajo"]').forEach((b) => b.hidden = true);
    $("#add-label").value = "";        // stays empty and hidden (hoy.css: html[data-simple] #add-label)
    $("#backlog").setAttribute("aria-label", "Pendientes");
  }
  render();
  document.addEventListener("visibilitychange", () => { if (!document.hidden) renderPlan(); });
  Clock.start();
  if (typeof appBoot === "function") appBoot(S.st.real);
})();

/* Light / dark: click (or Enter on) the Barrerapp logo. The server serves the page already themed (no flash) and keeps
   the choice in the local cache; nothing in the data store changes. */
(function themeSwitch() {
  const b = document.getElementById("brand");
  if (!b) return;
  const label = () => {
    const dark = document.documentElement.dataset.theme === "dark";
    b.title = dark ? "Cambiar a la versión clara" : "Cambiar a la versión oscura";
    b.setAttribute("aria-label", "Toca · " + b.title);
    if (tb) { tb.textContent = dark ? "☀ Claro" : "☾ Oscuro"; tb.title = b.title; tb.setAttribute("aria-pressed", String(dark)); }
  };
  // a copy for someone else: the switch is a visible button too (the logo click is not discoverable)
  const tb = SIMPLE ? document.getElementById("theme-btn") : null;
  const flip = () => {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    for (const img of document.querySelectorAll("img[data-badge-file]")) {
      img.src = "/hoy-assets/insignias/" + img.dataset.badgeFile + "." + (next === "dark" ? "oscuro" : "claro") + ".png";
    }
    label();
    fetch("/api/ui/theme", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ theme: next }) }).catch(() => {});
  };
  b.addEventListener("click", flip);
  if (tb) { tb.hidden = false; document.getElementById("bar-tools").hidden = false; tb.addEventListener("click", flip); }
  b.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); flip(); } });
  label();
})();

document.getElementById("done-tab").addEventListener("click", () => { S.ledgerOpen = !S.ledgerOpen; renderLedger(); });

/* Borderless window inside the desktop app (owner's request 2026-11-24): looks like a widget, not a browser.
   The empty part of the top bar moves the window (pywebview drag layer); keys on the right go to the reduced widget,
   minimize, maximize (also double-click on the bar) and close to the tray; the corner grip resizes. Browser: nothing. */
window.addEventListener("pywebviewready", () => {
  const api = window.pywebview && window.pywebview.api;
  if (api && api.show_compact) {
    // macOS supplies the other window controls in its native title bar.
    const ctl = document.getElementById("winctl");
    ctl.classList.add("compact-only");
    ctl.querySelector('[data-win="compact"]').onclick = () => api.show_compact();
    ctl.hidden = false;
    return;
  }
  if (!api || !api.v2_window) return;
  document.body.classList.add("shell");
  const ctl = document.getElementById("winctl");
  ctl.hidden = false;
  const max = ctl.querySelector('[data-win="maximize"]');
  const act = async (a, w, h) => {
    const r = await api.v2_window(a, w || null, h || null);
    if (r && typeof r === "object") { document.body.classList.toggle("maxed", !!r.maximized); max.title = r.maximized ? "Restaurar" : "Maximizar"; }
  };
  ctl.querySelectorAll("[data-win]").forEach((b) => (b.onclick = () => act(b.dataset.win)));
  document.querySelector(".bar-drag").addEventListener("dblclick", () => act("maximize"));
  const grip = document.getElementById("v2-grip");
  grip.hidden = false;
  let start = null, pending = null, raf = 0;
  grip.addEventListener("pointerdown", (e) => {
    if (document.body.classList.contains("maxed")) return;
    start = { x: e.screenX, y: e.screenY, w: window.innerWidth, h: window.innerHeight };
    grip.setPointerCapture(e.pointerId);
  });
  grip.addEventListener("pointermove", (e) => {
    if (!start) return;
    pending = [Math.round(start.w + e.screenX - start.x), Math.round(start.h + e.screenY - start.y)];
    if (!raf) raf = requestAnimationFrame(() => { raf = 0; if (pending) api.v2_window("resize", pending[0], pending[1]); });
  });
  const end = () => { start = null; pending = null; };
  grip.addEventListener("pointerup", end);
  grip.addEventListener("pointercancel", end);
});

/* La edición familiar consulta el canal estable al abrir, a petición y cada seis horas. */
(function updates() {
  const btn = document.getElementById("upd-btn");
  const shellApi = () => window.pywebview?.api?.update_check ? window.pywebview.api : null;
  let info;
  let pending;
  function check() {
    const api = shellApi();
    if (!api) return Promise.resolve();
    if (pending) return pending;
    pending = api.update_check().then(result => {
      info = result;
      btn.hidden = !info?.enabled;
      if (!btn.hidden) {
        document.getElementById("bar-tools").hidden = false;
        btn.textContent = info.available ? `Actualizar a ${info.latest}` : "Buscar actualización";
        btn.title = info.available ? `Tienes Toca ${info.current}` : "Consultar la última versión en GitHub";
      }
    }).catch(() => { if (info) info = { ...info, available: false, error: true }; })
      .finally(() => { pending = null; });
    return pending;
  }
  btn.onclick = async () => {
    if (!info?.available) {
      btn.disabled = true;
      try { await check(); } finally { btn.disabled = false; }
      if (!info?.available) {
        toast(info?.error ? "No se pudo consultar GitHub. Vuelve a intentarlo." : `Toca ${info?.current} está al día.`);
        return;
      }
    }
    closeIconPicker();
    const mac = info.installer === "mac";
    const pop = el("div", "icon-pick upd-pick plate");
    pop.setAttribute("role", "dialog");
    pop.setAttribute("aria-label", "Actualizar Toca");
    const mb = info && info.size ? ` (${(info.size / 1e6).toFixed(0)} MB)` : "";
    pop.innerHTML = `<div class="lbl">Versión ${esc(info.latest)} · tienes la ${esc(info.current)}</div>
      ${info.notes ? `<div class="upd-notes">${esc(info.notes)}</div>` : ""}
      <p class="tp-hint">${mac ? `Se abrirá la descarga para tu Mac${mb}. Cierra Toca, abre el ZIP y reemplaza Toca.app en Aplicaciones. Luego vuelve a abrirla.` : `Toca descargará la actualización${mb} y se volverá a abrir.`} Tus proyectos y tareas se conservan.</p>
      <div class="tp-row"><button type="button" class="key sm go" id="upd-go">${mac ? "Descargar para Mac" : "Actualizar ahora"}</button><button type="button" class="key sm ghost" id="upd-x">Más tarde</button></div>`;
    placePop(pop, btn, 340);
    pop.onkeydown = (e) => { if (e.key === "Escape") { e.stopPropagation(); closeIconPicker(btn); } };
    pop.querySelector("#upd-x").onclick = () => closeIconPicker(btn);
    const go = pop.querySelector("#upd-go");
    go.focus();
    go.onclick = async () => {
      go.disabled = true; go.textContent = "Descargando…";
      let r;
      try { r = await shellApi().update_apply(); } catch (e) { r = { ok: false, error: String(e) }; }
      if (r?.ok && r.download_opened) {
        closeIconPicker(btn);
        toast("Abre el ZIP y reemplaza Toca en Aplicaciones.");
        return;
      }
      if (r && r.ok) { toast(`Versión ${r.version} lista. Toca se está reiniciando…`); return; }
      go.disabled = false; go.textContent = "Reintentar";
      toast("No se pudo actualizar: " + ((r && r.error) || "error desconocido"));
    };
  };
  window.addEventListener("pywebviewready", check);
  if (shellApi()) check();
  setInterval(check, 6 * 3600 * 1000);
})();
