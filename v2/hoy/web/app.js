"use strict";
/* Barrerapp V2 · Trabajo · Mis proyectos (real data). Uses helpers from hoy.js ($, el, esc, S, toast, embEl).
   Portfolio state, unit state, Hoy selection and verified progress stay separate: proposals are never obligations,
   «Comprometer» is the owner's act, «Hacer hoy» only references the unit. */
const A = { st: null };

async function call(url, body) {
  const r = await fetch(url, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || r.status);
  if (j.control_sync) onControlSync(j.control_sync);
  return j;
}

/* ---------- control file sync banner (shown on every screen) ---------- */
function onControlSync(cs) {
  // the control file is applied by Claude (tools/control.py), not from a settings screen: here only a quiet notice
  const b = $("#sync-banner");
  if (!cs || cs.state === "in_sync" || cs.state === "no_file" || cs.state === "written") { b.hidden = true; return; }
  b.hidden = false;
  b.className = "sync-banner" + (cs.state === "invalid" ? " err" : "");
  b.innerHTML = cs.state === "invalid"
    ? "<b>El archivo de control tiene errores.</b> Toca sigue funcionando; no se aplica nada hasta corregirlo."
    : `<b>El archivo de control tiene cambios sin aplicar.</b> ${pendingText(cs.counts)} Toca no sobrescribe tus ediciones.`;
}
function pendingText(c) {
  if (!c) return "";
  const p = [];
  if (c.to_app) p.push(`${c.to_app} por aplicar`);
  if (c.conflicts) p.push(`${c.conflicts} en conflicto`);
  if (c.to_file) p.push(`${c.to_file} de Toca por escribir en el archivo`);
  return p.join(" · ") + ".";
}

async function appBoot(real) {
  if (!real) return;
  try { A.st = await call("/api/app/state"); } catch (e) { return toast("No se pudo leer el estado: " + e.message); }
  const s = A.st.storage || {};
  const chip = $("#store-chip");
  chip.hidden = false;
  chip.className = "chip store " + (s.available ? "g" : "o");
  chip.textContent = s.available ? "Historial · " + (s.mode === "external" ? String(s.data).slice(0, 2) : "local") : "Almacenamiento no disponible";
  chip.title = String(s.data || "");
  const lab = $("#add-label");
  lab.hidden = false;
  lab.innerHTML = `<option value="">Sin institución</option>` + (A.st.labels || []).map((l) => `<option>${esc(l)}</option>`).join("");
  const c = A.st.control || {};
  if (c.exists && (!c.valid || !c.synced)) onControlSync(!c.valid ? { state: "invalid" } : (c.counts && (c.counts.to_app || c.counts.conflicts || c.counts.to_file)) ? { state: "pending", counts: c.counts } : { state: "in_sync" });
}

async function showApp(m) {
  try { A.st = await call("/api/app/state"); } catch (e) { return toast(e.message); }
  if (m === "trabajo") renderTrabajo();
  if (m === "mis") renderMis();
}
function rerender() { if (S.mode === "trabajo") renderTrabajo(); else if (S.mode === "mis") renderMis(); }

async function act(action, body, msg) {
  try { A.st = await call("/api/app/" + action, body); } catch (e) { return toast("No se pudo: " + e.message); }
  const r = A.st.reward;
  rerender();
  if (r && r.reason === "mother_task") return showCine(r);
  if (r && r.current_project) toast(`¡Estás al día con ${r.current_project}!`);
  else if (msg) toast(msg);
}

/* ---------- Trabajo ---------- */
function renderTrabajo() {
  const v = $("#view-trabajo"), st = A.st;
  // past work, for consultation only: nothing here asks for a decision; discarded work is not shown
  const archived = st.projects.filter((p) => p.scope === "trabajo" && !p.parent && !p.merge_into && ["cerrado", "por revisar"].includes(p.state));
  v.innerHTML = `<div class="wk-head"><div><div class="lbl">Trabajo</div><h1>Tareas de trabajo</h1></div>
      <p class="mute">Una tarea de trabajo no necesita proyecto: escríbela, asígnala a ${st.labels.map(esc).join(", ").replace(/, ([^,]*)$/, " o $1")} y va a Hoy toca.</p></div>
    <section class="plate wk-tasks"><div class="ph"><span class="lbl">Tareas sueltas en Hoy toca · ${st.tasks.length}</span></div>
      <form id="wk-add" class="wk-add" autocomplete="off"><input class="field" id="wk-t" placeholder="Llamar, responder, entregar…" aria-label="Nueva tarea de trabajo">
        <select class="sel" id="wk-l"><option value="">Sin institución</option>${st.labels.map((l) => `<option>${esc(l)}</option>`).join("")}</select>
        <button class="key sm go" type="submit">Añadir a Hoy toca</button></form>
      ${st.tasks.map((t) => `<div class="u"><button class="tick" data-done="${t.id}" aria-label="Completar ${esc(t.title)}"></button><div class="ut">${esc(t.title)}</div>${t.label ? `<span class="chip">${esc(t.label)}</span>` : '<span class="us">sin institución</span>'}</div>`).join("") || '<div class="small mute">No hay tareas sueltas pendientes.</div>'}
    </section>
    ${archived.length ? `<details class="wk-group"><summary class="lbl">Archivo · trabajos anteriores · ${archived.length} <span class="mute">(solo consulta)</span></summary><div class="wk-list">${archived.map(archRow).join("")}</div></details>` : ""}`;
  $("#wk-add").onsubmit = (e) => {
    e.preventDefault();
    const t = $("#wk-t").value.trim();
    if (!t) return $("#wk-t").focus();
    act("add_task", { title: t, label: $("#wk-l").value || null }, "Tarea añadida a Hoy toca");
  };
  v.querySelectorAll("[data-done]").forEach((b) => b.onclick = () => act("complete_task", { task_id: +b.dataset.done }, "Hecha"));
}
function archRow(p) {
  return `<div class="mini-row"><span class="nm">${esc(p.name)}</span><span class="small mute">${esc(p.institution || "")}</span><span></span><span class="wcard-id mono">${esc(p.id)}</span></div>`;
}

/* ---------- Mis proyectos: tree.js (six mother projects + spatial tree) ---------- */
