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
let prefs = { view: "tasks", density: "compact", wake: true, motion: "system" };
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
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "No se pudo confirmar la tarea.");
    ++loading;
    last = { ...last, pending: last.pending.filter(t => t.id !== task.id) };
    render(last);
    const r = result.reward || {};
    feedback.classList.toggle("celebration", r.reason === "mother_task");
    feedback.textContent = (r.reason === "mother_task" ? "¡Tarea madre completada! " + r.mother_name : "Hecha · " + task.title)
      + (r.current_project ? " · ¡Estás al día con " + r.current_project + "!" : "");
    if (document.activeElement === document.body) {
      ($("#taskList button") || $("#viewBtn")).focus({ preventScroll: true });
    }
  } catch (error) {
    feedback.classList.remove("celebration");
    feedback.textContent = error.message || "No se pudo confirmar la tarea.";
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

function render(tasks) {
  const grouped = prefs.view === "projects";
  const widget = $("#widget");
  widget.classList.toggle("view-tasks", !grouped);
  widget.classList.toggle("normal", prefs.density === "normal");
  for (const tab of $("#viewBtn").children) tab.classList.toggle("on", tab.dataset.v === prefs.view);
  $("#viewBtn").setAttribute("aria-label", grouped ? "Tareas de hoy por proyecto · cambiar a lista" : "Tareas de hoy · agrupar por proyecto");
  $("#densityBtn").setAttribute("aria-pressed", String(prefs.density === "normal"));
  $("#reviewDay").hidden = !tasks.review_due;
  $(".mod-foot").hidden = !tasks.review_due;
  const daily = tasks.pending.filter(t => t.daily), other = tasks.pending.filter(t => !t.daily);
  const ordered = [...daily, ...other];
  $("#taskCount").textContent = String(daily.length).padStart(2, "0");
  const list = $("#taskList"), focused = document.activeElement?.dataset.taskId, scroll = list.scrollTop;
  list.replaceChildren();
  if (ordered.length <= MAX_TASKS) showAllTasks = false;
  const visible = showAllTasks ? ordered : ordered.slice(0, MAX_TASKS);
  const sections = new Map();
  for (const t of visible) {
    const key = grouped ? (t.root_id ?? "loose") : (t.daily ? "daily" : "other");
    if (!sections.has(key)) sections.set(key, []);
    sections.get(key).push(t);
  }
  for (const [key, rows] of sections) {
    const label = grouped ? rows[0].root_name || "Otras tareas de hoy" : key === "other" ? "Otras tareas de hoy" : "";
    if (label) list.append(el("li", { class: "wt-group" }, label));
    for (const t of rows) {
      const context = [grouped ? null : t.root_name, t.parent_name, t.at ? t.at + (t.until ? "–" + t.until : "") : null].filter(Boolean).join(" › ");
      const button = el("button", { type: "button", class: "wtask" + (t.daily ? " linked" : ""),
        "data-task-id": t.id, "aria-label": "Completar " + t.title, title: context || t.title,
        "aria-disabled": completing.has(t.id) ? "true" : null, onclick: e => completeTask(t, e.currentTarget, e) },
        el("span", { class: "tick", "aria-hidden": "true" }), el("span", { class: "ttext" }, t.title,
          context ? el("span", { class: "tproj" }, context) : null));
      list.append(el("li", {}, button));
    }
  }
  if (!ordered.length) list.append(el("li", { class: "quiet wtask-empty" }, "Sin tareas pendientes para hoy"));
  $("#taskMore").hidden = ordered.length <= MAX_TASKS;
  $("#taskMore").textContent = showAllTasks ? "Ver menos" : `Ver ${ordered.length - MAX_TASKS} más`;
  $("#taskMore").setAttribute("aria-expanded", String(showAllTasks));
  list.scrollTop = scroll;
  if (focused) list.querySelector(`[data-task-id="${focused}"]`)?.focus({preventScroll:true});
  requestAnimationFrame(fit);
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
    const [tasks, ui] = await Promise.all([get("/api/widget_tasks"), get("/api/ui")]);
    if (request !== loading) return;
    prefs = ui;
    applyMotion();
    last = tasks;
    render(tasks);
    if (opened) maybeWake();
  } catch (e) { /* backend restarting: keep the last view, retry on the next tick */ }
}

/* System wake: the first time the widget is actually on screen each day (start or shown from the tray), only if
   enabled in Ajustes. Never on the periodic refresh, never while hidden; remembered in ui.json (wake_day), so
   hiding and showing again the same day does not replay it. The expanded view does the same when it opens first. */
async function maybeWake() {
  const today = last?.today;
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
  render(last);
  setTimeout(() => w.classList.remove("recal"), 450);
}

/* Development triggers for the cinematic layer (simulation: nothing is recorded). */
async function devEvent(kind) {
  if (FX.isBusy()) return;
  const day = await get("/api/day").catch(() => null);
  const p = day?.pulse[0];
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
  render(last);
  if (showAllTasks) $("#taskList").querySelectorAll("button")[MAX_TASKS]?.focus();
};
$("#densityBtn").onclick = async () => {
  try { prefs = await setPrefs({ density: prefs.density === "normal" ? "compact" : "normal" }); } catch (e) { return; }
  if (last) render(last);
};
$("#expandBtn").onclick = () => expand();
$("#reviewDay").onclick = () => expand({ review: true });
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
