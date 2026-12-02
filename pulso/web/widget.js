"use strict";
/* Compact widget: complete today’s tasks here; open the full view for details. */
const $ = (s) => document.querySelector(s);
const shell = () => (window.pywebview && window.pywebview.api) || null;
const WIDTH = { compact: 360, normal: 440 };   // window width per density (12 px transparent margin each side)

async function get(path) {
  const r = await fetch(path);
  if (!r.ok) throw new Error(r.statusText);
  return r.json();
}
async function setPrefs(changes) {
  const r = await fetch("/api/ui", { method: "POST", headers: { "X-Pulso": "1", "Content-Type": "application/json" },
                                    body: JSON.stringify(changes) });
  if (!r.ok) throw new Error(r.statusText);
  return r.json();
}
function el(tag, attrs = {}, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null && v !== false) e.setAttribute(k, v);
  }
  for (const c of children) if (c !== null && c !== undefined) e.append(c);
  return e;
}

function expand(target) {
  const s = shell();
  if (s) return s.expand(target === undefined ? null : target);
  location.href = "/";   // plain browser (development): the full view
}

const MAX_TASKS = 8;
let prefs = { view: "projects", density: "compact", wake: true, motion: "system" };
let last = null;
let showAllTasks = false;
let loading = 0;
const completing = new Set();

async function completeTask(task, button, event) {
  if (event.detail > 1 || completing.has(task.id)) return;
  completing.add(task.id);
  button.setAttribute("aria-disabled", "true");
  const feedback = $("#taskFeedback");
  try {
    const response = await fetch(`/api/tasks/${task.id}/complete`, {
      method: "POST", headers: { "X-Pulso": "1" }
    });
    if (!response.ok) throw new Error(String(response.status));
    ++loading;
    last[1] = { ...last[1], pending: last[1].pending.filter(t => t.id !== task.id) };
    render(...last);
    feedback.textContent = "Hecha · " + task.title;
    if (document.activeElement === document.body && prefs.view === "tasks") {
      ($("#taskList button") || $("#viewBtn")).focus({ preventScroll: true });
    }
  } catch (error) {
    feedback.textContent = "No se pudo confirmar la tarea. Vuelve a intentarlo.";
  } finally {
    completing.delete(task.id);
    button.removeAttribute("aria-disabled");
    await load();
  }
}
const rmq = matchMedia("(prefers-reduced-motion: reduce)");
const applyMotion = () => document.documentElement.classList.toggle("rm", prefs.motion === "reduced" || rmq.matches);
rmq.addEventListener("change", applyMotion);

function clock() {
  const d = new Date();
  $("#clock").textContent = d.toLocaleDateString("es", { weekday: "short", day: "numeric", month: "short" }).replace(/\./g, "").toUpperCase();
}

function render(day, tasks) {
  $("#reviewDay").hidden = !tasks.review_due;
  const inTasks = prefs.view === "tasks";
  const w = $("#widget");
  w.classList.toggle("view-tasks", inTasks);
  w.classList.toggle("normal", prefs.density === "normal");
  for (const s of $("#viewBtn").children) s.classList.toggle("on", s.dataset.v === prefs.view);
  $("#viewBtn").setAttribute("aria-label", inTasks ? "Vista tareas activa · cambiar a Vista proyectos" : "Vista proyectos activa · cambiar a Vista tareas");
  $("#densityBtn").setAttribute("aria-pressed", String(prefs.density === "normal"));
  $("#densityBtn").title = prefs.density === "normal" ? "Densidad normal (con descripciones) · pasar a compacto" : "Densidad compacta · pasar a normal";

  const ul = $("#projects"); ul.textContent = "";
  $("#projMod").hidden = inTasks;
  const px = prefs.density === "normal" ? 32 : 24;
  for (const p of inTasks ? [] : day.pulse) {
    const b = p.progress;
    const inst = institutionLabel(p);
    const info = pulseInfo(p);
    const sub = p.subtitle && prefs.density === "normal" ? el("span", { class: "sub" }, p.subtitle.text) : null;
    ul.append(el("li", { class: `row s-${p.status}${p.stale ? " stale" : ""}`, tabindex: "0", role: "button",
        title: `${p.name} · ${inst}. Pulso: ${info.label}. Progreso: ${b.label}`, "data-id": p.project_id,
        onclick: () => expand({ project: p.project_id }),
        onkeydown: (e) => { if (e.key === "Enter") expand({ project: p.project_id }); } },
      Emblems.of(p, px, inst),
      el("span", { class: "names" }, el("span", { class: "inst" }, inst), el("span", { class: "name" }, p.name), sub),
      pulseReading(p),
      progressBar(b)));
  }
  FX.restamp(ul);
  $("#projCount").textContent = String(day.pulse.length).padStart(2, "0");
  $("#empty").hidden = day.pulse.length > 0;

  // Pending tasks and suggestions have different actions.
  const n = tasks.pending.length;
  $("#taskBox").hidden = !inTasks;
  $("#taskCount").textContent = String(n).padStart(2, "0");
  const tl = $("#taskList");
  const focused = document.activeElement?.dataset.taskId;
  const scroll = tl.scrollTop;
  tl.textContent = "";
  if (n <= MAX_TASKS) showAllTasks = false;
  if (inTasks) {
    const byId = Object.fromEntries(day.pulse.map((p) => [p.project_id, p]));
    for (const t of (showAllTasks ? tasks.pending : tasks.pending.slice(0, MAX_TASKS))) {
      const proj = t.project_id && byId[t.project_id];
      const button = el("button", { type: "button", class: "wtask" + (t.project_name ? " linked" : ""),
          "data-task-id": t.id, "aria-label": "Completar " + t.title,
          "aria-disabled": completing.has(t.id) ? "true" : null,
          onclick: (e) => completeTask(t, e.currentTarget, e) },
        el("span", { class: "tick", "aria-hidden": "true" }),
        el("span", { class: "ttext" }, t.title, t.project_name
          ? el("span", { class: "tproj" }, proj ? Emblems.of(proj, 12) : null, t.project_name) : null));
      tl.append(el("li", {}, button));
    }
    if (!n) tl.append(el("li", { class: "quiet wtask-empty" }, "Sin tareas pendientes"));
    // «Sugerido para hoy» (read-only here: choosing happens in the expanded view)
    for (const sg of (tasks.suggestions || []).slice(0, n ? 1 : 3)) {
      tl.append(el("li", { class: "wtask wsuggest", role: "button", tabindex: "0", title: "Sugerido para hoy · " + sg.why,
          onclick: () => expand("tasks"), onkeydown: (e) => { if (e.key === "Enter") expand("tasks"); } },
        el("span", { class: "tick sugg" }, "+"),
        el("span", { class: "ttext" }, sg.title, el("span", { class: "tproj" }, "Sugerido · " + sg.project))));
    }
  }
  $("#taskMore").hidden = !inTasks || n <= MAX_TASKS;
  $("#taskMore").textContent = showAllTasks ? "Ver menos" : `Ver ${n - MAX_TASKS} más`;
  $("#taskMore").setAttribute("aria-expanded", String(showAllTasks));
  tl.scrollTop = scroll;
  if (focused) tl.querySelector(`[data-task-id="${focused}"]`)?.focus({ preventScroll: true });

  // Other activities only when there is something meaningful (same rule as the full view).
  const other = day.other.filter((o) => o.kind !== "unlabeled" || day.other.length > 1);
  const ol = $("#otherLine");
  ol.hidden = other.length === 0 || inTasks;
  ol.textContent = other.length ? "Otras actividades · " + other.slice(0, 3).map((o) => o.title).join(" · ") : "";

  $("#tasksLine").hidden = inTasks;
  $("#tasksLine").textContent = n === 0 ? "Sin tareas pendientes" : n === 1 ? "1 tarea pendiente" : `${n} tareas pendientes`;

  const asOf = $("#asOf");
  if (asOf) {
    const stale = day.pulse.find(p => p.stale);
    asOf.hidden = !stale;
    asOf.textContent = stale ? `Pulso con datos de ChatGPT hasta ${stale.as_of}: no es «hoy»` : "";
  }
  $(".mod-foot").hidden = [...$(".mod-foot").children].every((c) => c.hidden);
  requestAnimationFrame(() => { snapBars(ul); fit(); });
}

function fit() {
  const s = shell();
  if (!s) return;
  const widget = $("#widget");
  // screen.availHeight is independent of the widget's current, content-sized viewport.
  widget.style.setProperty("--widget-height-limit", Math.min(760, (screen.availHeight || 768) - 8) + "px");
  const h = Math.ceil(widget.getBoundingClientRect().height);
  s.fit(h, WIDTH[prefs.density] || WIDTH.compact);
}

async function load(opened = false) {
  const request = ++loading;
  try {
    const [day, tasks, ui] = await Promise.all([get("/api/day"), get("/api/tasks"), get("/api/ui")]);
    if (request !== loading) return;
    prefs = ui;
    applyMotion();
    last = [day, tasks];
    render(day, tasks);
    if (opened) maybeWake();
  } catch (e) { /* backend restarting: keep the last view, retry on the next tick */ }
}

/* System wake: the first time the widget is actually on screen each day (start or shown from the tray), only if
   enabled in Ajustes. Never on the periodic refresh, never while hidden; remembered in ui.json (wake_day), so
   hiding and showing again the same day does not replay it. The expanded view does the same when it opens first. */
async function maybeWake() {
  const today = last && last[0].today;
  if (!prefs.wake || !shell() || !today || prefs.wake_day === today) return;
  try { const st = await shell().state(); if (!st.visible || st.mode !== "compact") return; } catch (e) { return; }
  try { await setPrefs({ wake_day: today }); prefs.wake_day = today; } catch (e) { return; }
  FX.wake();
}

/* Light / dark: the same choice as Barrerapp V2 (click on its logo); the shell knows it. Checked whenever the
   widget is shown and on each refresh, so switching in V2 and going compact shows the widget in that theme. */
async function syncTheme() {
  const s = shell();
  if (!s || !s.theme) return;
  try {
    const t = await s.theme();
    if (t === "light" || t === "dark") document.documentElement.dataset.theme = t;
  } catch (e) { /* keep the current one */ }
}

async function syncShell() {
  const s = shell();
  if (!s) return;
  syncTheme();
  $("#pinBtn").hidden = false; $("#hideBtn").hidden = false;
  const st = await s.state();
  $("#pinBtn").setAttribute("aria-pressed", String(!!st.on_top));
}

async function switchView(next = prefs.view === "tasks" ? "projects" : "tasks") {
  if (next === prefs.view) return;
  try { prefs = await setPrefs({ view: next }); } catch (e) { return; }
  if (!last) return;
  const w = $("#widget");
  w.classList.add("recal");
  render(...last);
  setTimeout(() => w.classList.remove("recal"), 450);
}

/* Development triggers for the cinematic layer (simulation: nothing is recorded). */
function devEvent(kind) {
  if (!last || FX.isBusy()) return;
  const p = last[0].pulse[0];
  if (!p) return;
  const row = document.querySelector(`#projects .row[data-id="${p.project_id}"]`);
  const reached = p.progress && p.progress.inputs ? p.progress.inputs.milestones_reached : 0;
  const open = p.progress && p.progress.inputs ? p.progress.inputs.milestones_open : 0;
  const gtReached = ((p.ground_truth && p.ground_truth.sections) || []).find((s) => s.kind === "milestone_reached");
  const cur = ((p.ground_truth && p.ground_truth.sections) || []).find((s) => s.kind === "milestone_current");
  if (kind === "seal") FX.seal({ row, emblem: p.institution && p.institution.key, badge: p.badge, name: p.name, n: reached + 1, total: reached + open, ephemeral: true,
                                 title: cur && cur.items[0] && cur.items[0].text });
  if (kind === "phase") FX.phase({ n: reached, labels: gtReached ? gtReached.items.map((i) => i.text) : [], title: cur && cur.items[0] ? cur.items[0].text : "" });
  if (kind === "wake") FX.wake();
}

$("#viewBtn").onclick = (event) => switchView(event.target.closest("[data-v]")?.dataset.v);
$("#taskMore").onclick = () => {
  showAllTasks = !showAllTasks;
  render(...last);
  if (showAllTasks) $("#taskList").querySelectorAll("button")[MAX_TASKS]?.focus();
};
$("#densityBtn").onclick = async () => {
  try { prefs = await setPrefs({ density: prefs.density === "normal" ? "compact" : "normal" }); } catch (e) { return; }
  if (last) render(...last);
};
$("#expandBtn").onclick = () => expand();
$("#reviewDay").onclick = () => expand({ review: true });
$("#otherLine").onclick = () => expand();
$("#tasksLine").onclick = () => switchView("tasks");
$("#hideBtn").onclick = () => shell() && shell().hide();
$("#pinBtn").onclick = async () => {
  const st = await shell().toggle_on_top();
  $("#pinBtn").setAttribute("aria-pressed", String(!!st.on_top));
};
document.addEventListener("keydown", (e) => {
  if (e.ctrlKey && e.key === ".") { e.preventDefault(); switchView(); }
  if (e.ctrlKey && e.altKey && e.shiftKey && e.key.toLowerCase() === "d") { e.preventDefault(); expand("demo"); return; }   // animation lab
  if (e.ctrlKey && e.altKey && !e.shiftKey) {
    const k = e.key.toLowerCase();
    if (k === "h") devEvent("seal"); else if (k === "f") devEvent("phase"); else if (k === "w") devEvent("wake");
  }
});
window.shellRefresh = () => { load(true); syncShell(); };   // the shell calls it when the widget is shown
window.addEventListener("pywebviewready", () => { syncShell(); fit(); });
clock();
load(true);
setInterval(() => { clock(); load(); syncTheme(); }, 60000);
