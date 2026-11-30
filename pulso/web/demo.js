"use strict";
/* MODO DEMO · Laboratorio de animación (expanded view only).

   A fictitious desk to try every animation without touching real information: six projects «DEMO — Animación
   01…06», a demo task list and the «Laboratorio de animación» module with one trigger per animation.
   Everything lives in this page's memory: app.js routes /api/day, /api/projects and /api/tasks* here while the
   mode is on, and refuses every other write. Nothing reaches the backend (no ground truth, progress, history,
   analysis or real projects), nothing is stored, and leaving the mode (or closing the window) makes it all
   disappear. The triggers drive the same code paths as real use, so what you see is what real use shows.
   Entry: Ajustes → «Laboratorio de animación» or Ctrl + Alt + Shift + D (from the widget too). */
const Demo = (() => {
  const SPEC = [
    { n: "01", what: "Microinteracciones de tarea: completar, agregar, mover, editar, vincular, borrar", emblem: "ico:pen-tool", status: "GREEN", fraction: 0.34 },
    { n: "02", what: "Recompensa media: tarea importante o vinculada a un proyecto", emblem: "ico:rocket", status: "YELLOW", fraction: 0.5 },
    { n: "03", what: "Última tarea del día: Día despejado", emblem: "ico:sun", status: "GREEN", fraction: 0.62 },
    { n: "04", what: "Sello de hito", emblem: "ico:sprout", status: "GREEN", fraction: 0.78 },
    { n: "05", what: "Fin de fase: sello + apertura de fase", emblem: "ico:flag", status: "ORANGE", fraction: 0.92 },
    { n: "06", what: "Detección de proyecto nuevo", emblem: "none", status: "NONE", fraction: null },
  ];
  const PID = (i) => -101 - i;                     // negative ids: can never match a real project
  let tid = 900000;

  const today = () => { const d = new Date(); return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0"); };
  function project(s, i) {
    const known = s.fraction !== null;
    return {
      demo: true, project_id: PID(i), name: `DEMO — Animación ${s.n}`, project_status: "active", status: s.status, stale: false,
      evidence: [], reason: "Datos ficticios del modo demo.", subtitle: { text: s.what, certainty: "confirmed" },
      institution: { key: s.emblem, name: null, label: "Demo · datos ficticios", confirmed: false, source: null },
      progress: known
        ? { state: "known", reading: "measured", confidence: "estimated", label: "Estimado", fraction: s.fraction, percent: null, explain: [],
            inputs: { milestones_reached: 3, milestones_open: 2, progress_events: 0, scope_increases: 0, scope_reductions: 0 } }
        : { state: "unknown", reading: "no_evidence", confidence: "unknown", label: "Sin evidencia", fraction: null, percent: null, explain: [],
            inputs: { milestones_reached: 0, milestones_open: 0, progress_events: 0, scope_increases: 0, scope_reductions: 0 } },
      ground_truth: null, context: { milestones_reached: [] }, today_events: [], history: [],
    };
  }
  const task = (title, extra = {}) => ({ id: ++tid, title, project_id: null, important: 0, status: "pending",
                                         position: tid, created_at: Date.now() / 1000, closed_at: null, ...extra });
  function freshTasks() {
    return { pending: [
      task("DEMO 01 · Complétame: confirmación rápida"),
      task("DEMO 01 · Otra tarea normal (prueba varias seguidas)"),
      task("DEMO 01 · Bórrame con ✕: purga"),
      task("DEMO 01 · Edítame (✎) o vincúlame a un proyecto"),
      task("DEMO 02 · Tarea importante: recompensa media", { important: 1 }),
      task("DEMO 02 · Tarea vinculada: aparece el emblema del proyecto", { project_id: PID(1) }),
      task("DEMO 03 · Cuando no quede ninguna pendiente: Día despejado"),
    ], history: [] };
  }

  /* ---------- in-memory API (same shapes as the backend) ---------- */
  function payload() {
    const D = state.demo, names = Object.fromEntries(D.projects.map((p) => [p.project_id, p.name]));
    const deco = (t) => ({ ...t, project_name: names[t.project_id] || null });
    return { pending: D.tasks.pending.map(deco), history: [...D.tasks.history].sort((a, b) => b.closed_at - a.closed_at).map(deco) };
  }
  function tasks(method, id, action, body) {
    const T = state.demo.tasks, find = () => T.pending.find((t) => t.id === id) || T.history.find((t) => t.id === id);
    if (method === "GET") return payload();
    if (method === "POST" && !id && !action) T.pending.push(task(String(body.title || "").trim().slice(0, 300) || "Tarea demo",
                                                               { project_id: body.project_id || null, important: body.important ? 1 : 0 }));
    else if (method === "PUT" && id) {
      const t = find(); if (!t) throw new Error("no encontrada");
      if (body.title) t.title = String(body.title).trim().slice(0, 300);
      if ("project_id" in body) t.project_id = body.project_id || null;
      if ("important" in body) t.important = body.important ? 1 : 0;
    } else if (method === "POST" && id && (action === "complete" || action === "delete")) {
      const i = T.pending.findIndex((t) => t.id === id); if (i < 0) throw new Error("no encontrada");
      const [t] = T.pending.splice(i, 1);
      T.history.push({ ...t, status: action === "complete" ? "done" : "deleted", closed_at: Date.now() / 1000 });
    } else if (method === "POST" && id && action === "restore") {
      const i = T.history.findIndex((t) => t.id === id); if (i < 0) throw new Error("no encontrada");
      const [t] = T.history.splice(i, 1);
      T.pending.push({ ...t, status: "pending", closed_at: null });
    } else if (method === "POST" && action === "reorder") {
      const order = (body.ids || []).map(Number);
      T.pending.sort((a, b) => order.indexOf(a.id) - order.indexOf(b.id));
    } else throw new Error("acción no disponible en demo");
    return payload();
  }
  function route(path, opts = {}) {
    const method = opts.method || "GET", body = opts.json || {};
    if (path.startsWith("/api/day")) {
      return { day: today(), today: today(), pulse: state.demo.projects, others: [], candidates: [], rejected: [], other: [],
               episodes: [], chatgpt_until: null, freshness: { state: "fresh", label: "datos ficticios" }, has_chatgpt: true, has_demo: false };
    }
    if (path === "/api/projects") return state.demo.projects.map((p) => ({ id: p.project_id, name: p.name, status: "active" }));
    if (path === "/api/ui" || path === "/api/status" || ((path === "/api/claude_capture" || path === "/api/web_capture" || path === "/api/health") && method === "GET")) return undefined;   // preferences and status only: real, no data
    if (path.startsWith("/api/candidates")) return { capture: [], depuracion: { available: false, scanned: false } };   // never the real ZIP analysis
    if (path === "/api/tasks/reorder") return tasks(method, null, "reorder", body);
    const m = path.match(/^\/api\/tasks(?:\/(\d+))?(?:\/(\w+))?$/);
    if (m) return tasks(method, m[1] ? Number(m[1]) : null, m[2], body);
    alert("Modo demo: esta acción no existe en el laboratorio (no se guarda nada).");
    throw new Error("demo");
  }

  /* ---------- enter / exit ---------- */
  function resetRewards() { Reward.recent = []; Reward.lastL2 = 0; Reward.lastRun = 0; }
  async function enter() {
    if (state.demo) return;
    state.demo = { projects: SPEC.map(project), tasks: freshTasks() };
    state.candidates = null;
    resetRewards();
    document.body.classList.add("demo-on");
    document.documentElement.classList.remove("rm-test");
    applyMotion();                                   // the lab plays every event in full (its toggle previews reduced motion)
    $("#demoChip").hidden = false; $("#labMod").hidden = false;
    renderLab();
    closePanel();
    await refreshAll();
  }
  async function exit() {
    if (!state.demo) return;
    state.demo = null; state.candidates = null;
    resetRewards();
    document.body.classList.remove("demo-on");
    document.documentElement.classList.remove("rm-test");
    $("#demoChip").hidden = true; $("#labMod").hidden = true;
    closePanel();
    applyMotion();
    await refreshAll();
  }

  /* ---------- triggers: they press the same buttons real use presses ---------- */
  const li = (id) => document.querySelector(`#tasks .task[data-id="${id}"]`);
  async function ensure(pred, make) {
    let t = state.demo.tasks.pending.find(pred);
    if (!t) { t = make(); state.demo.tasks.pending.unshift(t); }
    await loadTasks();
    const node = li(t.id);
    node.scrollIntoView({ block: "nearest" });
    return { t, node };
  }
  const normal = () => ensure((t) => !t.important && !t.project_id, () => task("DEMO 01 · Tarea normal nueva"));
  const press = (node, sel) => node.querySelector(sel).click();
  const rowOf = (i) => document.querySelector(`#projects .project[data-id="${PID(i)}"]`);
  const T = {
    async complete() { press((await normal()).node, ".check"); },
    async important() { Reward.lastL2 = 0; press((await ensure((t) => t.important && !t.project_id, () => task("DEMO 02 · Tarea importante", { important: 1 }))).node, ".check"); },
    async linked() { Reward.lastL2 = 0; press((await ensure((t) => t.project_id, () => task("DEMO 02 · Tarea vinculada", { project_id: PID(1) }))).node, ".check"); },
    async last() {
      state.demo.tasks.pending = [task("DEMO 03 · Última tarea del día")];
      await loadTasks();
      await sleep(350);
      press(li(state.demo.tasks.pending[0].id), ".check");
    },
    async add() { $("#taskTitle").value = "DEMO · Tarea agregada " + new Date().toLocaleTimeString("es"); $("#taskForm").requestSubmit(); },
    async remove() { press((await normal()).node, ".del"); },
    async move() {
      if (state.demo.tasks.pending.length < 2) state.demo.tasks.pending.push(task("DEMO 01 · Tarea para mover"));
      await loadTasks();
      press(li(state.demo.tasks.pending[0].id), 'button[aria-label="Bajar"]');
    },
    async edit(link) {
      const { t, node } = await normal();
      startEdit(node, t);
      await sleep(700);
      const input = node.querySelector("input.edit");
      if (link) node.querySelector(".edit-proj").value = String(PID(1));
      else input.value = t.title.replace(/ \(editada\)$/, "") + " (editada)";
      node.querySelector(".edit-row .btn.primary").click();
    },
    async seal() {
      await FX.seal({ row: rowOf(3), emblem: SPEC[3].emblem, name: "DEMO — Animación 04", n: 4, total: 6, ephemeral: true });
    },
    async phase() {
      await FX.phase({ n: 4, labels: ["Hito demo 1 (ficticio)", "Hito demo 2 (ficticio)", "Hito demo 3 (ficticio)", "Hito demo 4 (ficticio)"],
                       title: "Fase demo 05 · datos ficticios" });
    },
    async phaseEnd() {
      await FX.seal({ row: rowOf(4), emblem: SPEC[4].emblem, name: "DEMO — Animación 05", n: 5, total: 5, ephemeral: true });
      await sleep(250);
      await T.phase();
    },
    async detect() { await FX.detect({ signals: 4, conversations: 4 }); openPanel({ type: "demo-candidate" }); },
    async wake() { await FX.wake(); },
  };
  const run = (fn) => async () => { if (FX.isBusy()) return; closePanel(); await fn(); };

  function renderLab() {
    const box = $("#labBody"); box.textContent = "";
    const group = (title, items) => box.append(el("div", { class: "lab-group" }, el("div", { class: "lab-title" }, title),
      el("div", { class: "lab-buttons" }, ...items.map(([label, fn]) => btn(label, run(fn), "btn lab-btn")))));
    group("Nivel 1 · micro", [["Completar tarea", T.complete], ["Agregar", T.add], ["Mover", T.move], ["Editar", () => T.edit(false)],
                               ["Vincular", () => T.edit(true)], ["Borrar", T.remove]]);
    group("Nivel 2 · recompensa diaria", [["Tarea importante", T.important], ["Tarea vinculada", T.linked], ["Última tarea del día", T.last]]);
    group("Nivel 3 · cinematográfico", [["Sello de hito", T.seal], ["Apertura de fase", T.phase], ["Fin de fase (sello + fase)", T.phaseEnd],
                                         ["Detección de proyecto", T.detect], ["System wake", T.wake]]);
    const rm = el("button", { class: "btn lab-btn", "aria-pressed": "false" }, "Movimiento reducido: no");
    rm.onclick = () => {
      const on = !document.documentElement.classList.contains("rm-test");
      document.documentElement.classList.toggle("rm-test", on);
      applyMotion();
      rm.textContent = "Movimiento reducido: " + (on ? "sí" : "no"); rm.setAttribute("aria-pressed", String(on));
    };
    box.append(el("div", { class: "lab-group" }, el("div", { class: "lab-title" }, "Herramientas"),
      el("div", { class: "lab-buttons" }, rm,
        btn("Restablecer tareas demo", async () => { state.demo.tasks = freshTasks(); resetRewards(); await loadTasks(); }, "btn lab-btn"),
        btn("Salir del modo demo", exit, "btn danger lab-btn"))));
  }

  /* ---------- panels ---------- */
  const HOW = {
    "01": ["Completa una tarea «DEMO 01» (cuadrado a la izquierda): confirmación de 0,5 s.", "Escribe una tarea y pulsa Añadir: registro.",
           "Usa ↑ ↓ o arrastra: recalibración. ✎: desbloquear → modificar → confirmar. Elige un proyecto al editar: conexión. ✕: purga."],
    "02": ["Completa «DEMO 02 · Tarea importante» (◆ naranja) o «DEMO 02 · Tarea vinculada»: confirmación + recompensa media con el emblema."],
    "03": ["Completa todas las tareas pendientes, o pulsa «Última tarea del día» en el laboratorio: Día despejado."],
    "04": ["Pulsa «Registrar hito»: sello de hito sobre esta fila."],
    "05": ["Pulsa «Cerrar la fase»: sello y, a continuación, la apertura de fase."],
    "06": ["Pulsa «Señal nueva»: detección y, al final, la propuesta (nunca se activa sola)."],
  };
  function detail(p) {
    const n = p.name.slice(-2);
    const action = { "01": ["Completar una tarea normal", T.complete], "02": ["Completar una tarea importante", T.important],
                     "03": ["Completar la última tarea del día", T.last], "04": ["Registrar hito", T.seal],
                     "05": ["Cerrar la fase", T.phaseEnd], "06": ["Señal nueva", T.detect] }[n];
    return el("div", { class: "detail" },
      el("h3", {}, Emblems.element(p.institution.key, 48), p.name),
      el("div", { class: "demo-stripe" }, "Demo · datos ficticios · nada se guarda"),
      el("p", { class: "subtitle" }, p.subtitle.text),
      el("h4", {}, "Cómo probarlo"),
      el("ul", { class: "plainlist small" }, ...(HOW[n] || []).map((x) => el("li", {}, "› " + x))),
      el("div", { class: "fix actions-row" }, btn(action[0], run(action[1]), "btn primary")));
  }
  function candidate() {
    const done = () => { closePanel(); };
    return el("div", { class: "candidate-demo" },
      el("h3", {}, "Posible proyecto nuevo"),
      el("div", { class: "demo-stripe" }, "Demo · propuesta ficticia · nada se guarda"),
      el("div", { class: "candidate" },
        el("div", {}, el("strong", {}, "DEMO — Proyecto detectado"), " ", el("span", { class: "quiet small" }, "Parece activo")),
        el("div", { class: "small quiet" }, "4 conversaciones ficticias · tema recurrente"),
        el("div", { class: "fix" }, btn("Confirmar", done, "btn primary"), btn("No es proyecto", done), btn("Más tarde", done))),
      el("p", { class: "small quiet" }, "En uso real, la detección termina aquí: el sistema propone y tú decides."));
  }

  /* Development/acceptance hook (shell action «lab»): enter demo mode and run one trigger by name. */
  async function trigger(name) {
    if (!state.demo) { await enter(); await sleep(400); }
    if (name === "exit") return exit();
    const fn = { ...T, edit: () => T.edit(false), link: () => T.edit(true) }[name];
    if (fn) await run(fn)();
  }

  return { enter, exit, route, detail, candidate, trigger, isOn: () => !!state.demo };
})();
