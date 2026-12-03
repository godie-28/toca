"use strict";
/* Barrerapp V2 · Mis proyectos: six mother projects (gallery) → a spatial, navigable tree per mother.
   Uses app.js (A, act, call) and hoy.js ($, esc, S, toast, embEl). Nothing here changes data except the owner's own
   explicit actions (Hacer hoy, Quitar de Hoy, Comprometer, Hecha, Reabrir, Nueva unidad), through /api/app/*.
   Mothers, branches and units come from the control model: mother = role «madre», branch = an entity whose «padre»
   is the mother (or a branch), units = the branch's work units. Merged entities are not drawn (shown as «Integra»). */
const T = { root: null, sel: null, exp: {}, cam: null, pos: {}, anim: 0, drag: null, pointers: new Map(), units: true };
const SPARE = ["#FF5A1F", "#7C5CFF", "#C89B2C", "#E0457B", "#0FA3A3", "#2F6BFF"];
const ROLE = { derivado: "Proyecto", "línea": "Línea", obra: "Obra", fase: "Fase", madre: "Proyecto madre" };
const STATE_CLS = { "en desarrollo": "s-dev", "incubación": "s-inc", "en espera": "s-wait", "pausado": "s-pause", "reserva": "s-res",
  "cerrado": "s-off", "descartado": "s-off", "por revisar": "s-wait" };
const UNIT_CLS = { proposed: "u-prop", committed: "u-com", in_progress: "u-run", done: "u-done", verified: "u-done" };
const LIVE = ["en desarrollo", "incubación", "en espera", "pausado", "reserva"];
const DIM = { mother: { w: 280, py: 22, lh: 26, font: "700 22px 'Space Grotesk'", max: 3 },
  branch: { w: 250, py: 14, lh: 19, font: "700 15.5px 'Space Grotesk'", max: 3, padR: 58 },
  unit: { w: 270, py: 10, lh: 16, font: "500 12.5px 'Space Grotesk'", max: 3 },
  add: { w: 170, py: 11, lh: 18, font: "600 13px 'Space Grotesk'", max: 1 } };
/* Plain words for a copy shared with someone else (SIMPLE, defined in hoy.js): project → parts → tasks. */
const SIMPLE_UNIT = { proposed: "idea", committed: "pendiente", in_progress: "en curso", done: "hecha", verified: "hecha" };
const unitWord = (u) => (SIMPLE ? SIMPLE_UNIT[u.state] || u.label : u.label);
const ROLE_OPTS = [["derivado", "Proyecto"], ["línea", "Línea"], ["obra", "Obra"], ["fase", "Fase"]];
const COLX = 86, ROWGAP = 12;
const SVGNS = "http://www.w3.org/2000/svg";

const lsGet = (k, d) => { try { const v = localStorage.getItem("barrerapp.tree." + k); return v ? JSON.parse(v) : d; } catch { return d; } };
const lsSet = (k, v) => { try { localStorage.setItem("barrerapp.tree." + k, JSON.stringify(v)); } catch { /* private window */ } };
T.exp = lsGet("exp", {});
const ents = () => Object.fromEntries((A.st.projects || []).map((p) => [p.id, p]));
// a project's own colour (the owner's, from pulso/perfil_dueno.py via the app state) or one from the spare palette
const accent = (id, i = 0) => ((A.st && A.st.accents) || {})[id] || SPARE[i % SPARE.length];
const live = (p) => p && !p.merge_into && LIVE.includes(p.state);
function kidsOf(p, E) { return (p.children || []).map((k) => E[k]).filter((c) => c && live(c)); }
function allUnits(p, E, out = []) { (p.units || []).forEach((u) => out.push(u)); kidsOf(p, E).forEach((c) => allUnits(c, E, out)); return out; }

/* ================================================================= entry */
function renderMis() {
  const v = $("#view-mis");
  v.className = "gx";
  const bar = document.querySelector(".bar");
  if (bar) document.documentElement.style.setProperty("--bar-h", bar.offsetHeight + "px");
  if (!A.st || !A.st.mothers) { v.innerHTML = '<div class="gx-empty">Cargando…</div>'; return; }
  const E = ents();
  if (T.root && !E[T.root]) T.root = null;
  if (T.root) return renderTree(v, E);
  cancelAnimationFrame(T.anim);
  cancelAnimationFrame(camAnim);
  renderGallery(v, E);
}

/* ================================================================= gallery */
function glyph(m, E, i) {
  const kids = kidsOf(m, E), n = Math.max(kids.length, 1), acc = accent(m.id, i);
  const cx = 90, cy = 90, R = 62, rot = (i * 37) % 360;
  const phases = kids.length && kids.every((k) => k.role === "fase");
  let h = `<svg class="gx-glyph" viewBox="0 0 180 180" aria-hidden="true">
    <circle cx="${cx}" cy="${cy}" r="${R}" class="orbit"/><circle cx="${cx}" cy="${cy}" r="${R - 22}" class="orbit faint"/>`;
  const pts = kids.map((k, j) => {
    const a = ((rot + (360 / n) * j) - 90) * Math.PI / 180;
    return [cx + R * Math.cos(a), cy + R * Math.sin(a), k];
  });
  if (phases) h += `<path d="M ${pts.map(([x, y]) => `${x.toFixed(1)} ${y.toFixed(1)}`).join(" L ")}" class="seq" style="stroke:${acc}"/>`;
  else pts.forEach(([x, y]) => { h += `<line x1="${cx}" y1="${cy}" x2="${x.toFixed(1)}" y2="${y.toFixed(1)}" class="spoke" style="stroke:${acc}"/>`; });
  pts.forEach(([x, y, k]) => {
    const u = allUnits(k, E).length, r = 4.5 + Math.min(7, Math.sqrt(u) * 2.2);
    h += `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${r.toFixed(1)}" class="dot ${STATE_CLS[k.state] || ""}"/>`;
  });
  h += `<circle cx="${cx}" cy="${cy}" r="9" style="fill:${acc}"/><circle cx="${cx}" cy="${cy}" r="15" class="halo" style="stroke:${acc}"/></svg>`;
  return h;
}
function renderGallery(v, E) {
  const mothers = A.st.mothers.map((id) => E[id]).filter(Boolean);
  const cards = mothers.map((m, i) => {
    const kids = kidsOf(m, E), units = allUnits(m, E);
    const today = units.filter((u) => u.today).length;
    const open = m.task_progress.pending;
    return `<button class="gx-card" data-root="${esc(m.id)}" style="--acc:${accent(m.id, i)}" aria-label="Abrir ${esc(m.name)}">
      <span class="gx-no">${String(i + 1).padStart(2, "0")}</span>
      <span class="gx-emb">${embEl(m.institution_key, 34)}</span>
      ${glyph(m, E, i)}
      <span class="gx-title">${esc(m.name)}</span>
      <span class="gx-meta">${open ? `<span>${open} tarea${open === 1 ? "" : "s"} pendiente${open === 1 ? "" : "s"}</span>` : `<span class="gx-dev">${m.has_task_history ? "¡Estás al día!" : "Añade tu primera tarea"}</span>`}${kids.length ? `<span>${kids.length} tarea${kids.length === 1 ? "" : "s"} madre</span>` : ""}${today ? `<span class="gx-today">${today} en Hoy toca</span>` : ""}</span>
    </button>`;
  }).join("");
  const tools = (A.st.projects || []).filter((p) => p.scope === "herramientas" && !p.parent && live(p));
  const n = mothers.length;
  const intro = SIMPLE && !n ? `<div class="gx-intro plate"><h2>Aún no tienes proyectos</h2>
      <p>Un proyecto reúne varias tareas con un mismo fin: «Arreglar la casa», «Estudiar inglés», «Viaje a la playa».</p>
      <ol><li>Escribe el nombre en «Nuevo proyecto» y pulsa Crear.</li><li>Ábrelo y añádele sus tareas.</li><li>Cada día, pasa a «Hoy toca» las que vas a hacer.</li></ol></div>` : "";
  const add = SIMPLE ? `<form class="gx-card gx-new" id="gx-new" autocomplete="off" aria-label="Nuevo proyecto">
      <div class="gx-new-h"><span class="gx-plus" aria-hidden="true">+</span><label class="gx-title" for="gx-new-name">Nuevo proyecto</label></div>
      <div class="gx-new-row"><input class="field" id="gx-new-name" maxlength="80" placeholder="Ej.: Arreglar la casa" required>
      <button class="key go sm" type="submit">Crear</button></div></form>` : "";
  v.innerHTML = `<div class="gx-head"><h1>Mis proyectos</h1><span class="lbl">${SIMPLE ? `${n} proyecto${n === 1 ? "" : "s"}` : `${n} proyectos madre`}</span></div>
    ${intro}<div class="gx-grid${SIMPLE && n < 3 ? " few" : ""}">${cards}${add}</div>
    ${tools.length ? `<div class="gx-foot">${tools.map((t) => `<button class="gx-tool" data-root="${esc(t.id)}">Herramientas personales · ${esc(t.name)}</button>`).join("")}</div>` : ""}`;
  v.querySelectorAll("[data-root]").forEach((b) => b.onclick = () => openTree(b.dataset.root, b));
  const f = $("#gx-new");
  if (f) f.onsubmit = async (e) => {
    e.preventDefault();
    const inp = $("#gx-new-name"), name = inp.value.trim();
    if (!name) return inp.focus();
    try {
      A.st = await call("/api/app/add_project", { name });
    } catch (err) { toast(err.message); return inp.focus(); }
    const made = A.st.projects.find((x) => x.name === name && !x.parent);
    toast(`Proyecto «${name}» creado. Añádele sus tareas.`);
    if (made) openTree(made.id);
    else renderMis();
  };
}
function openTree(id, from) {
  const go = () => { T.root = id; T.sel = null; T.cam = null; T.pos = {}; renderMis(); };
  if (from && document.startViewTransition && !S.rm) {
    from.style.viewTransitionName = "gx-open";
    document.startViewTransition(go);
  } else go();
}
function openInTree(cid, mother) {          // from Hoy: straight to a branch inside its mother's tree
  T.root = mother; T.sel = cid === mother ? null : cid; T.cam = null; T.pos = {};
  if (cid !== mother) { T.exp[cid] = true; lsSet("exp", T.exp); }
  setMode("mis");
}
function closeTree() {
  const go = () => { T.root = null; T.sel = null; renderMis(); };
  if (document.startViewTransition && !S.rm) document.startViewTransition(go); else go();
}

/* ================================================================= tree model + layout */
let mctx;
function wrap(text, d) {
  mctx = mctx || document.createElement("canvas").getContext("2d");
  mctx.font = d.font;
  const maxW = d.w - (d.padR || 36), words = String(text).split(/\s+/), lines = [];
  let cur = "";
  for (const w of words) {
    const t = cur ? cur + " " + w : w;
    if (mctx.measureText(t).width <= maxW || !cur) cur = t; else { lines.push(cur); cur = w; }
  }
  if (cur) lines.push(cur);
  if (lines.length > d.max) {
    const keep = lines.slice(0, d.max);
    let last = keep[d.max - 1];
    while (last.length > 1 && mctx.measureText(last + "…").width > maxW) last = last.slice(0, -1);
    keep[d.max - 1] = last.replace(/\s+$/, "") + "…";
    return { lines: keep, cut: true };
  }
  return { lines, cut: false };
}
const resolvedUnit = u => u.state === "done" || u.state === "verified";
const finishedGroup = p => p.task_progress.done > 0 && !p.task_progress.pending;
function buildTree(E) {
  const root = E[T.root];
  const mk = (kind, ref, depth, parent) => {
    const d = DIM[kind], label = kind === "unit" ? ref.title : ref.name, w = wrap(label, d);
    const meta = kind === "mother" ? 0 : 18;
    return { id: kind === "unit" ? "wu:" + ref.id : ref.id, kind, ref, depth, parent, children: [], lines: w.lines, cut: w.cut,
      w: d.w, h: d.py * 2 + w.lines.length * d.lh + meta };
  };
  const grow = (n) => {
    kidsOf(n.ref, E).filter(k => !finishedGroup(k)).forEach((k) => { const c = mk("branch", k, n.depth + 1, n); n.children.push(c); grow(c); });
    const pending = (n.ref.units || []).filter(u => !resolvedUnit(u));
    n.unitCount = pending.length;
    const open = T.exp[n.id] ?? (n.kind === "mother");     // a root's own units (Barrerapp) show; a branch's on demand
    if (n.unitCount && open) pending.forEach((u) => n.children.push(mk("unit", u, n.depth + 1, n)));
    // the (+): always on the mother; on a branch while it (or its «+») is selected
    if (n.kind === "mother" || T.sel === n.id || T.sel === "add:" + n.id) {
      n.children.push({ id: "add:" + n.id, kind: "add", ref: n.ref, depth: n.depth + 1, parent: n, children: [], lines: ["Nueva tarea madre"], w: DIM.add.w, h: 40 });
    }
  };
  const r = mk("mother", root, 0, null);
  grow(r);
  return r;
}
function layout(root) {
  const colW = {};
  const walk = (n) => { colW[n.depth] = Math.max(colW[n.depth] || 0, n.w); n.children.forEach(walk); };
  walk(root);
  const colX = [0];
  for (let d = 1; colW[d] !== undefined; d++) colX[d] = colX[d - 1] + colW[d - 1] + COLX;
  const nodes = [];
  const shift = (n, dy) => { n.y += dy; n.children.forEach((c) => shift(c, dy)); };
  const place = (n, top) => {
    n.x = colX[n.depth];
    nodes.push(n);
    if (!n.children.length) { n.y = top; return top + n.h + ROWGAP; }
    let t = top;
    n.children.forEach((c) => { t = place(c, t); });
    const first = n.children[0], last = n.children[n.children.length - 1];
    const mid = (first.y + first.h / 2 + last.y + last.h / 2) / 2;
    n.y = mid - n.h / 2;
    if (n.y < top) { const dy = top - n.y; shift(n, dy); t += dy; }
    return Math.max(t, n.y + n.h + ROWGAP + (n.depth === 0 ? 0 : 8));
  };
  place(root, 0);
  return nodes;
}

/* ================================================================= tree render */
function renderTree(v, E) {
  const root = E[T.root];
  const mi = A.st.mothers.indexOf(root.id);
  const acc = accent(root.id, mi < 0 ? 5 : mi);
  if (!v.querySelector(".tv")) {
    v.innerHTML = `<section class="tv" style="--acc:${acc}">
      <div class="tv-bar">
        <button class="key sm" id="tv-back" title="Volver a la galería (Esc)">← Proyectos</button>
        <nav class="tv-projects" id="tv-projects" aria-label="Cambiar de proyecto"></nav>
        <div class="tv-tools">
          <span class="tv-legend" aria-hidden="true"${SIMPLE ? " hidden" : ""}><i class="s-dev"></i>en desarrollo<i class="s-inc"></i>incubación<i class="s-wait"></i>en espera<i class="s-pause"></i>pausado<i class="s-res"></i>reserva</span>
          <button class="key sm ghost" id="tv-edit" type="button">Editar proyecto</button>
          <button class="key sm ghost" id="tv-units" aria-pressed="false" title="Mostrar u ocultar las tareas pendientes">${W("Unidades", "Tareas")}</button>
          <button class="key sm ghost" id="tv-out" title="Alejar (−)">−</button><span class="tv-zoom mono" id="tv-zoom">100%</span>
          <button class="key sm ghost" id="tv-in" title="Acercar (+)">+</button>
          <button class="key sm ghost" id="tv-fit" title="Encuadrar todo (0)">Encuadrar</button>
          <button class="tv-history" id="tv-history" type="button" aria-haspopup="dialog" title="Ver historial de tareas" aria-label="Ver historial de tareas">Historial</button>
        </div>
      </div>
      <div class="tv-stage" id="tv-stage" tabindex="0">
        <svg class="tv-svg" id="tv-svg"><g id="tv-vp"><g id="tv-edges"></g><g id="tv-nodes"></g></g></svg>
        <div class="tv-mini" id="tv-mini" title="Mapa: haz clic para ir"><svg id="tv-mini-svg"></svg></div>
        <aside class="tv-panel" id="tv-panel" hidden aria-live="polite"></aside>
      </div>
    </section>`;
    $("#tv-projects").onclick = (e) => {
      const button = e.target.closest("[data-project]");
      if (button && (button.dataset.project !== T.root || T.sel)) openTree(button.dataset.project);
    };
    $("#tv-projects").addEventListener("wheel", e => {
      const nav = e.currentTarget;
      if (e.ctrlKey || e.shiftKey || e.deltaX || nav.scrollWidth <= nav.clientWidth) return;
      const before = nav.scrollLeft;
      const step = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? nav.clientWidth : 1;
      nav.scrollLeft += e.deltaY * step;
      if (nav.scrollLeft !== before) e.preventDefault();
    }, { passive: false });
    $("#tv-edit").onclick = () => { select(T.root); $("#pn-ren")?.focus(); };
    $("#tv-history").onclick = openTaskHistory;
    $("#tv-back").onclick = closeTree;
    $("#tv-fit").onclick = () => fit(true);
    $("#tv-in").onclick = () => zoomBy(1.25);
    $("#tv-out").onclick = () => zoomBy(0.8);
    $("#tv-units").onclick = toggleAllUnits;
    $("#tv-panel").addEventListener("click", e => {
      const b = e.target.closest("[data-parent]");
      if (b) select(b.dataset.parent);
    });
    wireStage();
  }
  $("#tv-edit").hidden = mi < 0 && !(SIMPLE && root.project_id);
  $(".tv").style.setProperty("--acc", acc);
  T.tree = buildTree(E);
  T.nodes = layout(T.tree);
  T.byId = Object.fromEntries(T.nodes.map((n) => [n.id, n]));
  if (!T.byId[T.sel]) T.sel = null;
  const branches = T.nodes.filter((n) => n.kind === "branch");
  const allOpen = branches.length && branches.every((n) => T.exp[n.id]);
  $("#tv-units").setAttribute("aria-pressed", String(!!allOpen));
  $("#tv-units").textContent = allOpen ? W("Ocultar unidades", "Ocultar tareas") : W("Mostrar unidades", "Mostrar tareas");
  $("#tv-stage").setAttribute("aria-label", `Árbol de ${root.name}. Flechas para moverte, Intro para seleccionar.`);
  renderProjectBar(E);
  renderPanel();
  draw();
  if (!T.cam) fit(false);
  else applyCam();
}
function draw() {
  const target = {};
  T.nodes.forEach((n) => { target[n.id] = { x: n.x, y: n.y }; });
  const from = {};
  T.nodes.forEach((n) => {
    from[n.id] = T.pos[n.id] || (n.parent && T.pos[n.parent.id] ? { x: T.pos[n.parent.id].x + 40, y: T.pos[n.parent.id].y } : target[n.id]);
  });
  const nodesG = $("#tv-nodes");
  T.focus = focusSets();
  nodesG.innerHTML = T.nodes.map(nodeSVG).join("");
  nodesG.querySelectorAll("[data-n]").forEach((g) => {
    g.addEventListener("click", (e) => { if (T.drag && T.drag.moved) return; e.stopPropagation(); onNodeClick(g.dataset.n, e); });
  });
  cancelAnimationFrame(T.anim);
  const t0 = performance.now(), dur = S.rm ? 0 : 340;
  const step = (now) => {
    const k = dur ? Math.min(1, (now - t0) / dur) : 1, e = 1 - Math.pow(1 - k, 3);
    T.nodes.forEach((n) => {
      const a = from[n.id], b = target[n.id];
      n.cx = a.x + (b.x - a.x) * e; n.cy = a.y + (b.y - a.y) * e;
      const g = nodesG.querySelector(`[data-n="${CSS.escape(n.id)}"]`);
      if (g) { g.setAttribute("transform", `translate(${n.cx.toFixed(1)} ${n.cy.toFixed(1)})`); g.style.opacity = T.pos[n.id] ? 1 : e; }
    });
    drawEdges();
    if (k < 1) T.anim = requestAnimationFrame(step);
    else { T.pos = target; drawMini(); }
  };
  T.anim = requestAnimationFrame(step);
}
function focusSets() {
  const anc = new Set(), desc = new Set(), sel = T.byId[T.sel];
  for (let c = sel; c; c = c.parent) anc.add(c.id);
  const down = (n) => n.children.forEach((c) => { desc.add(c.id); down(c); });
  if (sel) down(sel);
  return { anc, desc, rootSel: !sel || sel === T.tree };
}
function drawEdges() {
  const sel = T.byId[T.sel], onPath = new Set();
  for (let c = sel; c; c = c.parent) onPath.add(c.id);
  let h = "";
  T.nodes.forEach((n) => {
    if (!n.parent) return;
    const p = n.parent, x1 = p.cx + p.w, y1 = p.cy + p.h / 2, x2 = n.cx, y2 = n.cy + n.h / 2, mx = (x1 + x2) / 2;
    const hot = onPath.has(n.id) || (sel && n.parent.id === sel.id);
    h += `<path class="edge ${n.kind === "unit" || n.kind === "add" ? "u" : ""} ${hot ? "hot" : ""}" d="M${x1.toFixed(1)} ${y1.toFixed(1)} C${mx.toFixed(1)} ${y1.toFixed(1)} ${mx.toFixed(1)} ${y2.toFixed(1)} ${x2.toFixed(1)} ${y2.toFixed(1)}"/>`;
  });
  // phases: the sequence concepto → marketing → implementación, drawn between consecutive «fase» siblings
  T.nodes.forEach((n) => {
    const fases = n.children.filter((c) => c.kind === "branch" && c.ref.role === "fase");
    for (let i = 1; i < fases.length; i++) {
      const a = fases[i - 1], b = fases[i], x = a.cx + 22;
      h += `<path class="seq-edge" d="M${x} ${(a.cy + a.h).toFixed(1)} L${x} ${(b.cy - 2).toFixed(1)}" marker-end="url(#tv-arrow)"/>`;
    }
  });
  $("#tv-edges").innerHTML = `<defs><marker id="tv-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0 L8 4 L0 8 z" class="seq-head"/></marker></defs>` + h;
}
function nodeSVG(n) {
  const d = DIM[n.kind], sel = n.id === T.sel, F = T.focus, path = F.anc.has(n.id);
  const cls = `node ${n.kind} ${sel ? "sel" : ""} ${path && !sel ? "path" : ""} ${!F.rootSel && !path && !F.desc.has(n.id) ? "dim" : ""}`;
  const title = n.kind === "unit" ? n.ref.title : n.ref.name;
  let body = "", y0 = d.py + d.lh * 0.78;
  const text = n.lines.map((l, i) => `<tspan x="18" y="${(y0 + i * d.lh).toFixed(1)}">${esc(l)}</tspan>`).join("");
  if (n.kind === "mother") {
    body = `<rect class="box" width="${n.w}" height="${n.h}" rx="6"/><rect class="acc" x="0" y="0" width="6" height="${n.h}" rx="3"/>
      <text class="t">${text}</text>`;
  } else if (n.kind === "branch") {
    const r = n.ref, units = r.units || [], today = units.filter((u) => u.today).length;
    const metaY = n.h - d.py + 2;
    const tog = n.unitCount ? `<g class="tog" data-tog="${esc(n.id)}" transform="translate(${n.w - 30} ${n.h / 2 - 11})"><rect width="22" height="22" rx="11"/><text x="11" y="15.5">${T.exp[n.id] ? "−" : n.unitCount}</text></g>` : "";
    body = `<rect class="box" width="${n.w}" height="${n.h}" rx="5"/><rect class="sbar ${STATE_CLS[r.state] || ""}" x="0" y="0" width="5" height="${n.h}" rx="2"/>
      <text class="t">${text}</text>
      <text class="m" x="18" y="${metaY}"><tspan class="role">${esc("TAREA MADRE")}</tspan>${SIMPLE && (!r.state || r.state === "en desarrollo") ? "" : `<tspan dx="8" class="st">${esc(r.state)}</tspan>`}${today ? `<tspan dx="8" class="today">● ${today} HOY</tspan>` : ""}</text>${tog}`;
  } else if (n.kind === "add") {
    body = `<rect class="box" width="${n.w}" height="${n.h}" rx="20"/><circle class="plus" cx="20" cy="20" r="11"/>
      <path class="plus-x" d="M20 14 V26 M14 20 H26"/><text class="t" x="40" y="24.5">${"Nueva tarea madre"}</text>`;
  } else {
    const u = n.ref, metaY = n.h - d.py + 2;
    body = `<rect class="box ${UNIT_CLS[u.state] || ""}" width="${n.w}" height="${n.h}" rx="4"/>
      <circle class="ust ${UNIT_CLS[u.state] || ""}" cx="9" cy="${(d.py + d.lh * 0.45).toFixed(1)}" r="3.6"/>
      <text class="t">${text}</text><text class="m" x="18" y="${metaY}"><tspan class="st">${n.parent.kind === "branch" ? "DIARIA · " : ""}${esc(unitWord(u).toLowerCase())}</tspan>${u.today ? '<tspan dx="8" class="today">● EN HOY</tspan>' : ""}</text>`;
  }
  const label = n.kind === "add" ? `${"Añadir una tarea madre a"} ${n.ref.name}` : title;
  return `<g class="${cls}" data-n="${esc(n.id)}" tabindex="-1" role="${n.kind === "add" ? "button" : "treeitem"}" aria-label="${esc(label)}"><title>${esc(label)}</title>${body}</g>`;
}
function onNodeClick(id, e) {
  const n = T.byId[id];
  if (!n) return;
  if (e.target.closest && e.target.closest("[data-tog]")) { toggle(id); return; }
  if (n.kind === "add") { T.sel = id; renderMis(); reveal(id); setTimeout(() => { const i = $("#pn-name"); if (i) i.focus(); }, 50); return; }
  if (n.kind === "branch" && T.sel === id && n.unitCount) { toggle(id); return; }
  select(id, n.kind === "branch" && n.unitCount && T.exp[id] === undefined);
}
function select(id, expand) {
  T.sel = id;
  if (expand) { T.exp[id] = true; lsSet("exp", T.exp); }
  renderMis();
  const n = T.byId[id];
  if (n && n.children.length && n.kind !== "mother") frame(id); else reveal(id);
}
function clearSelection() {
  if (T.sel) { T.sel = null; renderMis(); }
  $("#tv-stage").focus({ preventScroll: true });
}
function toggle(id) { T.exp[id] = !T.exp[id]; lsSet("exp", T.exp); renderMis(); frame(id); }
function toggleAllUnits() {
  const branches = T.nodes.filter((n) => n.kind === "branch" && n.unitCount);
  const open = !branches.every((n) => T.exp[n.id]);
  branches.forEach((n) => { T.exp[n.id] = open; });
  lsSet("exp", T.exp);
  renderMis();
  const root = T.root;
  setTimeout(() => { if (T.root === root && S.mode === "mis") fit(true); }, S.rm ? 0 : 360);
}
function renderProjectBar(E) {
  const nav = $("#tv-projects");
  const ids = A.st.mothers.includes(T.root) ? A.st.mothers : [...A.st.mothers, T.root];
  const markup = ids.filter(id => E[id]).map(id => {
    const name = esc(E[id].name);
    return `<button type="button" data-project="${esc(id)}" title="${name}" style="--project-accent:${accent(id, Math.max(0, A.st.mothers.indexOf(id)))}">${name}</button>`;
  }).join("");
  // Keep the actual buttons when navigating so keyboard focus and horizontal scroll survive.
  const changed = nav.projectMarkup !== markup;
  if (changed) { nav.innerHTML = markup; nav.projectMarkup = markup; }
  if (!changed && nav.dataset.current === T.root) return;
  nav.dataset.current = T.root;
  for (const b of nav.children) {
    if (b.dataset.project === T.root) {
      b.setAttribute("aria-current", "page");
      const rect = b.getBoundingClientRect(), viewport = nav.getBoundingClientRect();
      if (rect.left < viewport.left) nav.scrollLeft += rect.left - viewport.left;
      else if (rect.right > viewport.right) nav.scrollLeft += rect.right - viewport.right;
    } else b.removeAttribute("aria-current");
  }
}

/* ================================================================= camera */
function stageRect() { return $("#tv-stage").getBoundingClientRect(); }
function bbox() {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  T.nodes.forEach((n) => { x0 = Math.min(x0, n.x); y0 = Math.min(y0, n.y); x1 = Math.max(x1, n.x + n.w); y1 = Math.max(y1, n.y + n.h); });
  return { x0, y0, x1, y1 };
}
function panelW() { const p = $("#tv-panel"); return p && !p.hidden && innerWidth > 760 ? p.offsetWidth + 24 : 0; }
function fit(animate) {
  const r = stageRect(), b = bbox(), pad = 56, W = r.width - panelW(), H = r.height;
  const k = Math.max(0.3, Math.min(1.1, (W - pad * 2) / (b.x1 - b.x0), (H - pad * 2) / (b.y1 - b.y0)));
  moveCam({ k, x: (W - (b.x1 - b.x0) * k) / 2 - b.x0 * k, y: (H - (b.y1 - b.y0) * k) / 2 - b.y0 * k }, animate);
}
function zoomBy(f, cx, cy) {
  const r = stageRect(), c = T.cam;
  cx = cx ?? (r.width - panelW()) / 2; cy = cy ?? r.height / 2;
  const k = Math.max(0.25, Math.min(2.6, c.k * f)), wx = (cx - c.x) / c.k, wy = (cy - c.y) / c.k;
  moveCam({ k, x: cx - wx * k, y: cy - wy * k }, false);
}
function reveal(id) {
  const n = T.byId[id];
  if (!n || !T.cam) return;
  const r = stageRect(), c = T.cam, W = r.width - panelW(), m = 40;
  const sx = n.x * c.k + c.x, sy = n.y * c.k + c.y, sw = n.w * c.k, sh = n.h * c.k;
  let dx = 0, dy = 0;
  if (sx < m) dx = m - sx; else if (sx + sw > W - m) dx = W - m - sx - sw;
  if (sy < m) dy = m - sy; else if (sy + sh > r.height - m) dy = r.height - m - sy - sh;
  if (dx || dy) moveCam({ k: c.k, x: c.x + dx, y: c.y + dy }, true);
}
function frame(id) {                    // the node and its children, centred in the free area (left of the panel)
  const n = T.byId[id];
  if (!n || !T.cam) return;
  const set = [n, ...n.children], r = stageRect(), W = r.width - panelW(), H = r.height, pad = 44;
  const x0 = Math.min(...set.map((m) => m.x)), y0 = Math.min(...set.map((m) => m.y));
  const x1 = Math.max(...set.map((m) => m.x + m.w)), y1 = Math.max(...set.map((m) => m.y + m.h));
  const k = Math.max(0.42, Math.min(T.cam.k, 1.1, (W - pad * 2) / (x1 - x0), (H - pad * 2) / (y1 - y0)));
  moveCam({ k, x: W / 2 - ((x0 + x1) / 2) * k, y: H / 2 - ((y0 + y1) / 2) * k }, true);
}
let camAnim = 0;
function moveCam(to, animate) {
  cancelAnimationFrame(camAnim);
  const from = T.cam || to;
  if (!animate || S.rm || !T.cam) { T.cam = to; applyCam(); return; }
  const t0 = performance.now();
  const step = (now) => {
    const k = Math.min(1, (now - t0) / 320), e = 1 - Math.pow(1 - k, 3);
    T.cam = { k: from.k + (to.k - from.k) * e, x: from.x + (to.x - from.x) * e, y: from.y + (to.y - from.y) * e };
    applyCam();
    if (k < 1) camAnim = requestAnimationFrame(step);
  };
  camAnim = requestAnimationFrame(step);
}
function applyCam() {
  const c = T.cam;
  $("#tv-vp").setAttribute("transform", `translate(${c.x.toFixed(1)} ${c.y.toFixed(1)}) scale(${c.k.toFixed(4)})`);
  $("#tv-zoom").textContent = Math.round(c.k * 100) + "%";
  drawMini();
}
function drawMini() {
  const svg = $("#tv-mini-svg");
  if (!svg || !T.nodes || !T.cam) return;
  const b = bbox(), r = stageRect(), c = T.cam, MW = 180, MH = 116, pad = 8;
  const s = Math.min((MW - pad * 2) / (b.x1 - b.x0), (MH - pad * 2) / (b.y1 - b.y0));
  const ox = pad - b.x0 * s + ((MW - pad * 2) - (b.x1 - b.x0) * s) / 2, oy = pad - b.y0 * s + ((MH - pad * 2) - (b.y1 - b.y0) * s) / 2;
  T.mini = { s, ox, oy };
  const vx = (-c.x / c.k) * s + ox, vy = (-c.y / c.k) * s + oy, vw = (r.width / c.k) * s, vh = (r.height / c.k) * s;
  svg.setAttribute("viewBox", `0 0 ${MW} ${MH}`);
  svg.innerHTML = T.nodes.map((n) => `<rect class="mn ${n.kind} ${n.id === T.sel ? "sel" : ""}" x="${(n.x * s + ox).toFixed(1)}" y="${(n.y * s + oy).toFixed(1)}" width="${Math.max(2, n.w * s).toFixed(1)}" height="${Math.max(1.5, n.h * s).toFixed(1)}"/>`).join("")
    + `<rect class="mv" x="${vx.toFixed(1)}" y="${vy.toFixed(1)}" width="${vw.toFixed(1)}" height="${vh.toFixed(1)}"/>`;
}
function wireStage() {
  const st = $("#tv-stage");
  st.addEventListener("wheel", (e) => {
    e.preventDefault();
    const r = stageRect();
    if (e.ctrlKey || Math.abs(e.deltaY) >= Math.abs(e.deltaX)) zoomBy(Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0016)), e.clientX - r.left, e.clientY - r.top);
    else moveCam({ ...T.cam, x: T.cam.x - e.deltaX }, false);
  }, { passive: false });
  st.addEventListener("pointerdown", (e) => {
    if (e.target.closest(".tv-panel, .tv-mini")) return;
    T.pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (T.pointers.size === 1) T.drag = { x: e.clientX, y: e.clientY, cam: { ...T.cam }, moved: false };
    if (T.pointers.size === 2) { const [a, b] = [...T.pointers.values()]; T.pinch = { d: Math.hypot(a.x - b.x, a.y - b.y), k: T.cam.k }; }
  });
  st.addEventListener("pointermove", (e) => {
    if (!T.pointers.has(e.pointerId)) return;
    T.pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (T.pinch && T.pointers.size === 2) {
      const [a, b] = [...T.pointers.values()], r = stageRect();
      const f = Math.hypot(a.x - b.x, a.y - b.y) / T.pinch.d;
      zoomBy((T.pinch.k * f) / T.cam.k, (a.x + b.x) / 2 - r.left, (a.y + b.y) / 2 - r.top);
      return;
    }
    const d = T.drag;
    if (!d) return;
    const dx = e.clientX - d.x, dy = e.clientY - d.y;
    if (!d.moved && Math.hypot(dx, dy) > 4) { d.moved = true; st.setPointerCapture(e.pointerId); st.classList.add("grab"); }
    if (d.moved) moveCam({ k: T.cam.k, x: d.cam.x + dx, y: d.cam.y + dy }, false);
  });
  const end = (e) => {
    T.pointers.delete(e.pointerId);
    if (T.pointers.size < 2) T.pinch = null;
    if (!T.pointers.size) {
      st.classList.remove("grab");
      const d = T.drag;
      setTimeout(() => { T.drag = null; }, 0);
      if (d && !d.moved && e.type === "pointerup" && !e.target.closest("[data-n], .tv-panel, .tv-mini")) clearSelection();
    }
  };
  st.addEventListener("pointerup", end);
  st.addEventListener("pointercancel", end);
  $("#tv-mini").addEventListener("click", (e) => {
    if (!T.mini) return;
    const r = e.currentTarget.getBoundingClientRect(), MW = 180;
    const mx = (e.clientX - r.left) * (MW / r.width), my = (e.clientY - r.top) * (MW / r.width);
    const wx = (mx - T.mini.ox) / T.mini.s, wy = (my - T.mini.oy) / T.mini.s, sr = stageRect();
    moveCam({ k: T.cam.k, x: (sr.width - panelW()) / 2 - wx * T.cam.k, y: sr.height / 2 - wy * T.cam.k }, true);
  });
  addEventListener("resize", () => { if (T.root && S.mode === "mis") { applyCam(); } });
}
document.addEventListener("keydown", (e) => {
  if (S.mode !== "mis" || !T.root || !$("#cine").hidden) return;
  if (document.querySelector("dialog[open]")) return;
  if (e.target.matches("input, select, textarea")) { if (e.key === "Escape") e.target.blur(); return; }
  if (e.key !== "Escape" && e.target.closest("button, [role=button], .tv-panel")) return;
  const n = T.byId[T.sel] || T.tree;
  const sib = (d) => { if (!n || !n.parent) return; const s = n.parent.children, i = s.indexOf(n); const t = s[i + d]; if (t) select(t.id); };
  const keys = {
    Escape: () => { if (T.sel) clearSelection(); else closeTree(); },
    ArrowRight: () => { if (!n) return; if (n.kind === "branch" && n.unitCount && !T.exp[n.id]) { toggle(n.id); } const c = n.children[0]; if (c) select(c.id); },
    ArrowLeft: () => { if (n && n.parent) select(n.parent.id); },
    ArrowDown: () => sib(1), ArrowUp: () => sib(-1),
    Enter: () => { if (!T.sel) select(T.tree.id); else if (n.kind === "branch" && n.unitCount) toggle(n.id); },
    "+": () => zoomBy(1.25), "=": () => zoomBy(1.25), "-": () => zoomBy(0.8), "0": () => fit(true),
  };
  if (keys[e.key] && !(e.ctrlKey || e.metaKey)) { e.preventDefault(); e.stopImmediatePropagation(); keys[e.key](); }
}, true);

/* ================================================================= contextual panel */
function unitActions(u) {
  const open = u.state === "committed" || u.state === "in_progress";
  if (open) return u.today
    ? `<div class="pn-today">● En Hoy toca</div><div class="pn-acts"><button class="key sm ghost" data-a="remove_today" data-w="${u.id}">Quitar de Hoy toca</button><button class="key sm ghost" data-a="complete_unit" data-w="${u.id}">Hecha</button></div>`
    : `<button class="key go pn-big" data-a="do_today" data-w="${u.id}">HACER HOY</button><div class="pn-acts"><button class="key sm ghost" data-a="complete_unit" data-w="${u.id}">Hecha</button></div>`;
  if (u.state === "proposed") return `<button class="key go pn-big" data-a="commit_today" data-w="${u.id}">HACER HOY</button>
    <div class="pn-note">Es una propuesta: al pulsar, la comprometes y va a Hoy toca.</div><div class="pn-acts"><button class="key sm ghost" data-a="commit_unit" data-w="${u.id}">Solo comprometer</button></div>`;
  if (u.state === "done") return `<div class="pn-acts"><button class="key sm ghost" data-a="reopen_unit" data-w="${u.id}">Reabrir</button></div>`;
  return "";
}
function unitLine(u) {
  return `<button class="pn-u ${UNIT_CLS[u.state] || ""}" data-goto="wu:${u.id}"><i></i><span>${esc(u.title)}</span>${u.today ? '<b>HOY</b>' : ""}</button>`;
}
function renameInPanel(n) {
  const r = n.ref, h = $("#pn-name-h");
  h.innerHTML = `<form id="pn-ren-f" class="pn-ren" autocomplete="off"><input class="field" id="pn-ren-in" maxlength="80" value="${esc(r.name)}" aria-label="Nuevo nombre">
    <button class="key sm go" type="submit">Guardar</button><button class="key sm ghost" type="button" id="pn-ren-x">Cancelar</button></form>`;
  const inp = $("#pn-ren-in");
  inp.focus(); inp.select();
  $("#pn-ren-x").onclick = () => renderPanel();
  inp.onkeydown = (e) => { if (e.key === "Escape") { e.stopPropagation(); renderPanel(); } };
  $("#pn-ren-f").onsubmit = async (e) => {
    e.preventDefault();
    const name = inp.value.trim();
    if (!name) return inp.focus();
    if (name === r.name) return renderPanel();
    try { A.st = await call("/api/app/rename_project", A.st.mothers.includes(r.id) ? { mother_id: r.id, name } : { project_id: r.project_id, name }); }
    catch (err) { toast(err.message); return inp.focus(); }
    toast("Nombre cambiado");
    renderMis();
  };
}
function convertInPanel(n) {
  const area = $("#pn-own"), E = ents();
  const targets = A.st.mothers.map(id => E[id]).filter(p => p && p.id !== n.id && !p.merge_into &&
    !["cerrado", "descartado"].includes(p.state) && (!p.v1 || ["active", "waiting", "someday", "paused"].includes(p.v1.status)));
  area.innerHTML = targets.length ? `<form class="pn-move" id="pn-move">
    <label for="pn-target">Proyecto de destino</label>
    <select class="sel" id="pn-target" required><option value="">Elige un proyecto…</option>${targets.map(p => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("")}</select>
    <p class="pn-note">Sus tareas e historial se moverán con ella.</p>
    <div class="pn-acts"><button class="key sm go" type="submit" disabled>Convertir</button><button class="key sm ghost" type="button" id="pn-move-x">Cancelar</button></div></form>`
    : `<p class="pn-note">Crea otro proyecto para poder elegirlo como destino.</p><button class="key sm ghost" id="pn-move-x">Volver</button>`;
  $("#pn-move-x").onclick = () => { renderPanel(); $("#pn-convert")?.focus(); };
  const form = $("#pn-move");
  if (!form) { $("#pn-move-x").focus(); return; }
  const target = $("#pn-target"), submit = form.querySelector('[type="submit"]');
  target.focus();
  target.onchange = () => { submit.disabled = !target.value; };
  form.onsubmit = async e => {
    e.preventDefault();
    const dest = target.value;
    if (!dest || submit.disabled) return;
    submit.disabled = true;
    try { A.st = await call("/api/app/convert_project", { id: n.id, parent_id: dest }); }
    catch (err) { toast(err.message); submit.disabled = false; return; }
    T.root = dest; T.sel = n.id; T.cam = null; T.pos = {}; T.exp[n.id] = true;
    renderMis();
    if (T.sel) reveal(T.sel);
    toast(`Tarea madre de ${E[dest].name}`);
  };
}
function deleteInPanel(n) {
  const r = n.ref, mother = n.kind === "mother";
  const what = mother ? "el proyecto" : "la tarea madre";
  const p = $("#tv-panel");
  const box = document.createElement("div");
  box.className = "pn-confirm";
  box.setAttribute("role", "alertdialog");
  box.innerHTML = `<p>¿Eliminar ${what} «${esc(r.name)}»${(r.units || []).length ? ` y sus ${(r.units || []).length} tareas` : ""}? Dejará de verse en Mis proyectos y en Hoy toca.</p>
    <div class="pn-acts"><button class="key sm warn" id="pn-del-ok">Sí, eliminar</button><button class="key sm ghost" id="pn-del-x">Cancelar</button></div>`;
  p.querySelector(".pn-own").replaceWith(box);
  $("#pn-del-x").focus();
  $("#pn-del-x").onclick = () => renderPanel();
  $("#pn-del-ok").onclick = async () => {
    try { A.st = await call("/api/app/delete_project", { project_id: r.project_id }); }
    catch (err) { return toast(err.message); }
    toast(`${mother ? "Proyecto" : "Tarea madre"} «${r.name}» eliminado`);
    if (mother) { T.root = null; T.sel = null; } else T.sel = null;
    renderMis();
  };
}
function openTaskHistory() {
  const dialog = el("dialog", "task-history plate");
  dialog.setAttribute("aria-labelledby", "task-history-title");
  const rootId = T.root;
  function paint() {
    const E = ents(), root = E[rootId];
    if (!root) { dialog.close(); return; }
    const rows = [], seen = new Set();
    function visit(p) {
      if (seen.has(p.id)) return;
      seen.add(p.id);
      for (const u of p.units || []) if (resolvedUnit(u)) rows.push({title: u.title, at: u.done_at, owner: p.name, wid: u.id});
      for (const t of p.done_tasks || []) rows.push({title: t.title, at: t.closed_at, owner: p.name});
      for (const id of p.children || []) {
        const child = E[id];
        if (child && !child.merge_into && child.state !== "descartado") visit(child);
      }
    }
    visit(root);
    rows.sort((a,b) => (b.at || 0) - (a.at || 0));
    dialog.innerHTML = `<header><div><span class="lbl">${esc(root.name)}</span><h2 id="task-history-title">Historial de tareas</h2></div>
      <button class="key sm ghost" autofocus type="button">Cerrar</button></header><div class="th-list"></div>`;
    dialog.querySelector("header button").onclick = () => dialog.close();
    const list = dialog.querySelector(".th-list");
    if (!rows.length) list.append(el("p", "mute", "Aún no has completado tareas en este proyecto."));
    for (const r of rows) {
      const date = r.at ? new Date(r.at * 1000).toLocaleDateString("es", { day:"numeric", month:"short", year:"numeric" }) : "";
      const item = el("div", "th-row", `<div><strong>${esc(r.title)}</strong><small>${esc(r.owner)}${date ? " · " + esc(date) : ""}</small></div>`);
      if (r.wid) {
        const reopen = el("button", "lnk", "Reabrir");
        reopen.onclick = async () => {
          reopen.disabled = true;
          try { A.st = await call("/api/app/reopen_unit", {work_unit_id: r.wid}); }
          catch (err) { reopen.disabled = false; return toast(err.message); }
          rerender(); paint(); dialog.querySelector("header button").focus();
        };
        item.append(reopen);
      }
      list.append(item);
    }
  }
  document.body.append(dialog);
  paint(); dialog.showModal();
  dialog.addEventListener("close", () => { dialog.remove(); $("#tv-history")?.focus(); }, {once:true});
}
function renderPanel() {
  const p = $("#tv-panel"), n = T.byId[T.sel];
  if (!n) {
    p.hidden = true;
    p.replaceChildren();
    return;
  }
  p.hidden = false;
  const E = ents();
  let h = `<button class="pn-x" id="pn-x" aria-label="Cerrar panel">×</button>`;
  if (n.parent) {
    const ancestors = [];
    for (let a = n.parent; a; a = a.parent) ancestors.unshift(a);
    h += `<nav class="pn-path" aria-label="Ubicación">${ancestors.map(a =>
      `<button class="lnk" type="button" data-parent="${esc(a.id)}">${esc(a.ref.name)}</button>`
    ).join('<span aria-hidden="true"> / </span>')}</nav>`;
  }
  if (n.kind === "add") {
    const par = n.parent.ref;
    h += SIMPLE ? `<div class="lbl">Nueva tarea madre</div><h2>En ${esc(par.name)}</h2>
      <form class="pn-branch" id="pn-branch" autocomplete="off">
        <label class="lbl" for="pn-name">Nombre de la tarea madre</label><input class="field" id="pn-name" maxlength="80" placeholder="Ej.: Cocina" required>
        <input type="hidden" id="pn-role" value="derivado"><input type="hidden" id="pn-state" value="en desarrollo">
        <button class="key go pn-big" type="submit">CREAR TAREA MADRE</button>
        <div class="pn-note">Agrupa Tareas Diarias de hasta 4 horas.</div>
      </form>` : `<div class="lbl">Nueva tarea madre</div><h2>En ${esc(par.name)}</h2>
      <form class="pn-branch" id="pn-branch" autocomplete="off">
        <label class="lbl" for="pn-name">Nombre</label><input class="field" id="pn-name" placeholder="Ej.: Identidad corporativa" required>
        <label class="lbl" for="pn-role">Tipo</label><select class="sel" id="pn-role">${ROLE_OPTS.map(([v, l]) => `<option value="${v}">${l}</option>`).join("")}</select>
        <label class="lbl" for="pn-state">Estado</label><select class="sel" id="pn-state">${LIVE.map((s) => `<option ${s === "incubación" ? "selected" : ""}>${s}</option>`).join("")}</select>
        <button class="key go pn-big" type="submit">CREAR TAREA MADRE</button>
        <div class="pn-note">Agrupa Tareas Diarias de hasta 4 horas.</div>
      </form>`;
    p.innerHTML = h;
    $("#pn-x").onclick = clearSelection;
    $("#pn-branch").onsubmit = async (e) => {
      e.preventDefault();
      const name = $("#pn-name").value.trim();
      if (!name) return $("#pn-name").focus();
      try {
        A.st = await call("/api/app/add_branch", { parent_id: n.parent.id, name, role: $("#pn-role").value, state: $("#pn-state").value });
      } catch (err) { return toast("No se pudo: " + err.message); }
      const made = A.st.projects.find((x) => x.name === name && x.parent === n.parent.id);
      toast(`${"Tarea madre"} «${name}» creada`);
      T.sel = made ? made.id : n.parent.id;
      renderMis();
      frame(T.sel);
    };
    return;
  }
  if (n.kind === "unit") {
    const u = n.ref, owner = n.parent.ref;
    h += `<div class="lbl">${n.parent.kind === "branch" ? "Tarea Diaria · hasta 4 h" : "Tarea del proyecto"} · ${esc(unitWord(u))}</div><h2>${esc(u.title)}</h2>
      <div class="pn-rel">En <button class="lnk" data-goto="${esc(owner.id)}">${esc(owner.name)}</button></div>${unitActions(u)}
      ${SIMPLE ? `<div class="pn-acts pn-own"><button class="key sm ghost warn" data-a="discard_unit" data-w="${u.id}">Eliminar tarea</button></div>` : ""}`;
  } else {
    const r = n.ref, units = r.units || [], mom = T.tree.ref;
    const open = units.filter((u) => u.state === "committed" || u.state === "in_progress"), props = units.filter((u) => u.state === "proposed");
    const merged = (r.merged_here || []).map((k) => E[k]).filter(Boolean);
    h += SIMPLE ? `<div class="lbl">${n.kind === "mother" ? "Proyecto" : "Tarea madre"}</div><h2 id="pn-name-h">${esc(r.name)}</h2>
      ${r.state && r.state !== "en desarrollo" && n.kind !== "mother" ? `<div class="pn-nat">Estado: ${esc(r.state)}</div>` : ""}`
      : `<div class="lbl">${n.kind === "mother" ? "Proyecto" : "Tarea madre"}${r.state ? " · " + esc(r.state) : ""}</div><h2 id="pn-name-h">${esc(r.name)}</h2>
      <div class="pn-inst">${embEl(r.institution_key, 22)}<span>${esc(r.emblem ? "Emblema elegido" : r.institution_key ? r.institution || "" : "Sin insignia")}</span></div>`;
    const isProject = A.st.mothers.includes(r.id);
    const isBranch = n.kind === "branch";
    const canRename = isProject || (SIMPLE && r.project_id);
    if (canRename || isBranch) {
      h += `<div class="pn-acts pn-own" id="pn-own">
        ${canRename ? '<button class="key sm ghost" id="pn-ren">Cambiar nombre</button>' : ""}
        ${isBranch ? '<button class="key sm ghost" id="pn-promote" type="button">Convertir en proyecto</button>' : ""}
        ${isProject ? '<button class="key sm ghost" id="pn-convert">Convertir en tarea madre</button>' : ""}
        ${SIMPLE && r.project_id ? `<button class="key sm ghost warn" id="pn-del">${n.kind === "mother" ? "Eliminar proyecto" : "Eliminar tarea madre"}</button>` : ""}</div>`;
    }
    if (r.project_id) h += `<div class="pn-emb"><button type="button" class="key sm ghost" id="pn-emb">${embEl(r.institution_key, 18)}<span>${r.emblem ? "Cambiar emblema" : "Elegir emblema"}</span></button></div>`;
    h += `
      ${!r.task_progress.pending ? `<p class="pn-note">${n.kind === "mother" ? (r.has_task_history ? `¡Estás al día con ${esc(r.name)}!` : "Añade tu primera tarea para empezar.") : (r.task_progress.done ? "¡Tarea madre completada!" : "Añade tu primera Tarea Diaria.")}</p>` : ""}
      ${n.kind !== "mother" ? `<div class="pn-rel">Dentro de <button class="lnk" data-goto="${esc(n.parent.id)}">${esc(n.parent.ref.name)}</button>${n.parent.id !== mom.id ? ` · ${esc(mom.name)}` : ""}</div>` : ""}
      ${r.purpose ? `<p class="pn-p">${esc(r.purpose)}</p>` : ""}
      ${r.nature ? `<div class="pn-nat">${esc(r.nature)}</div>` : ""}
      ${merged.length ? `<div class="pn-nat">Integra: ${merged.map((m) => esc(m.name)).join(", ")}</div>` : ""}
      ${(r.related_names || []).length ? `<div class="pn-nat">Relacionado: ${r.related_names.map((x) => `<button class="lnk" data-goto="${esc(x.id)}">${esc(x.name)}</button>`).join(", ")}</div>` : ""}
      ${open.length ? `<div class="pn-sec"><div class="lbl">${n.kind === "branch" ? "Tareas Diarias" : "Pendientes"} · ${open.length}</div>${open.map(unitLine).join("")}</div>` : ""}
      ${props.length ? `<div class="pn-sec"><div class="lbl">${W("Propuestas", "Ideas")} · ${props.length}</div>${props.map(unitLine).join("")}</div>` : ""}
      ${r.project_id || n.kind === "mother" ? (SIMPLE
        ? `<form class="pn-add" id="pn-add" autocomplete="off"><input class="field" maxlength="200" placeholder="${n.kind === 'branch' ? 'Tarea Diaria · hasta 4 h' : 'Nueva tarea…'}" aria-label="Nueva tarea para ${esc(r.name)}">
        <input type="hidden" value="committed"><button class="key sm go" type="submit">Añadir</button></form>`
        : `<form class="pn-add" id="pn-add" autocomplete="off"><input class="field" placeholder="${n.kind === 'branch' ? 'Tarea Diaria · hasta 4 h' : 'Nueva tarea…'}" aria-label="Nueva unidad para ${esc(r.name)}">
        <select class="sel" aria-label="Estado"><option value="proposed">propuesta</option><option value="committed">comprometida</option></select><button class="key sm" type="submit">Añadir</button></form>`) : ""}`;
  }
  p.innerHTML = h;
  $("#pn-x").onclick = clearSelection;
  p.querySelectorAll("[data-goto]").forEach((b) => b.onclick = () => {
    const id = b.dataset.goto;
    if (id.startsWith("wu:") && !T.byId[id]) {               // reveal the unit: open its branch first
      const owner = T.nodes.find((x) => x.kind !== "unit" && (x.ref.units || []).some((u) => "wu:" + u.id === id));
      if (owner) { T.exp[owner.id] = true; lsSet("exp", T.exp); }
    }
    if (!id.startsWith("wu:") && !T.byId[id]) return toast(W("Esa entidad pertenece a otro proyecto madre", "Eso pertenece a otro proyecto"));
    T.sel = id; renderMis(); reveal(id);
  });
  p.querySelectorAll("[data-a]").forEach((b) => b.onclick = () => {
    const w = +b.dataset.w, a = b.dataset.a;
    const msgs = SIMPLE ? { do_today: "Pasada a Hoy toca", remove_today: "Quitada de Hoy toca; sigue en su proyecto", commit_unit: "Guardada",
      commit_today: "Pasada a Hoy toca", complete_unit: "Hecha", reopen_unit: "Pendiente otra vez", discard_unit: "Tarea eliminada" } : { do_today: "En Hoy toca · es la misma unidad, no una copia", remove_today: "Quitada de Hoy toca; la unidad sigue en su rama",
      commit_unit: "Comprometida", commit_today: "Comprometida y en Hoy toca", complete_unit: "Hecha", reopen_unit: "Reabierta" };
    if (a === "commit_today") return act("commit_unit", { work_unit_id: w, today: true }, msgs[a]);
    if (a === "discard_unit") {                     // two steps: the first press only asks
      if (!b.dataset.sure) { b.dataset.sure = "1"; b.textContent = "¿Seguro? Pulsa otra vez para eliminar"; return; }
      T.sel = null;
    }
    act(a, { work_unit_id: w }, msgs[a]);
  });
  const f = $("#pn-add");
  if (f) f.onsubmit = (e) => {
    e.preventDefault();
    const t = f.querySelector("input").value.trim();
    if (!t) return f.querySelector("input").focus();
    T.exp[n.id] = true; lsSet("exp", T.exp);
    const st = SIMPLE ? "committed" : f.querySelector("select").value;
    act("add_unit", { ...(n.ref.project_id ? { project_id: n.ref.project_id } : { mother_id: n.ref.id }), title: t, state: st }, W("Unidad añadida", "Tarea añadida"))
      .then(() => { const i = $("#pn-add input"); if (i) i.focus(); });    // keep writing the next one
  };
  const eb = $("#pn-emb");
  if (eb) eb.onclick = () => {
    const r = n.ref;
    const inst = (A.st.institution_emblems || []).map((i) => ({ key: i.key, label: i.name, svg: emb(i.key, 22) }));
    openIconPicker(eb, {
      current: r.emblem ? (r.emblem.startsWith("ico:") ? r.emblem.slice(4) : r.emblem) : null, allowNone: true,
      noneLabel: inst.length ? "Sin emblema elegido (el de su institución, si tiene)" : "Sin emblema", extra: inst,
      onPick: async (k) => {
        const emblem = k == null ? null : inst.some((i) => i.key === k) ? k : "ico:" + k;
        try { A.st = await call("/api/app/set_emblem", { project_id: r.project_id, emblem }); } catch (err) { return toast(err.message); }
        toast(emblem ? "Emblema cambiado" : "Emblema quitado");
        renderMis();
        const b2 = $("#pn-emb"); if (b2) b2.focus();
      },
    });
  };
  const ren = $("#pn-ren"), del = $("#pn-del");
  if (ren) ren.onclick = () => renameInPanel(n);
  const convert = $("#pn-convert");
  if (convert) convert.onclick = () => convertInPanel(n);
  const promote = $("#pn-promote");
  if (promote) promote.onclick = async () => {
    promote.disabled = true;
    try { A.st = await call("/api/app/promote_branch", { id: n.id, parent_id: n.ref.parent }); }
    catch (err) { toast(err.message); promote.disabled = false; return; }
    if (T.sel === n.id && S.mode === "mis") {
      T.root = n.id; T.cam = null; T.pos = {}; T.exp[n.id] = true;
      renderMis();
      $("#pn-ren")?.focus({ preventScroll: true });
    } else rerender();
    toast(`«${n.ref.name}» ya es un proyecto`);
  };
  if (del) del.onclick = () => deleteInPanel(n);
}
