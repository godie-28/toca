"use strict";
/* Depurador temporal — one protagonist candidate, its real evidence, one-key decisions, visible session progress. */
const $ = (s, r = document) => r.querySelector(s);
const el = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; };
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const DAY = 86400;
const fmt = (ts) => ts ? new Date(ts * 1000).toLocaleDateString("es", { day: "numeric", month: "short", year: "numeric" }) : null;
const ST_ES = { active: "activo", waiting: "en espera", someday: "algún día", paused: "pausado", closed: "cerrado" };
// institution name → emblem key («Mi Empresa» → «mi-empresa»), the same slug the server uses
const INST_KEY = new Proxy({}, { get: (_, name) => typeof name === "string"
  ? name.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") : undefined });

const KEYS = [
  { a: "activate", k: "A", t: "Activar", cls: "go" },
  { a: "waiting", k: "E", t: "En espera" },
  { a: "someday", k: "S", t: "Algún día" },
  { a: "paused", k: "P", t: "Pausado" },
  { a: "closed", k: "C", t: "Cerrado" },
  { a: "discard", k: "D", t: "Descartar", cls: "warn" },
  { a: "not_project", k: "N", t: "No es proyecto", cls: "warn" },
];
const STATES = [
  ["pending", "Pendientes"], ["postponed", "Pospuestos"], ["session", "Decididos en esta sesión"],
  ["v1", "Decididos antes (V1)"], ["all", "Todos"],
];
const GROUPS = [
  ["all", "Todos los grupos"], ["professional", "Profesionales"], ["creative", "Creativos / personales"],
  ["institution", "Mencionan una institución"], ["recent", "Recientes (30 días)"], ["forgotten", "Posiblemente olvidados"],
  ["duplicates", "Posibles duplicados"], ["claude", "Propuestos por Claude"], ["unclassified", "Sin clasificar"],
];
const S = { data: null, state: "pending", group: "all", role: "all", q: "", cur: null, stampKey: null, busy: false };

async function api(path, body) {
  const r = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || r.status);
  return j;
}

/* ---------- state of a candidate ---------- */
const decision = (g) => S.data.decisions[g.key];
function status(g) {
  const d = decision(g);
  if (d) return d.action;
  if (g.v1) return "v1:" + g.v1;
  return "pending";
}
const isPending = (g) => { const s = status(g); return s === "pending" || s === "postpone"; };
function inState(g, st) {
  const s = status(g), d = decision(g);
  if (st === "pending") return s === "pending" || s === "postpone";
  if (st === "postponed") return s === "postpone";
  if (st === "session") return d && d.session === S.data.summary.session && d.action !== "postpone";
  if (st === "v1") return s.startsWith("v1:");
  return true;
}
function matchesQ(g) {
  if (!S.q) return true;
  const q = S.q.toLowerCase();
  return g.name.toLowerCase().includes(q) || (g.original && g.original.name.toLowerCase().includes(q))
    || g.conversations.some((c) => c.title.toLowerCase().includes(q));
}
const inRole = (g, r) => r === "all" || g.role === r;
const inGroup = (g, k) => k === "all" || g.categories.includes(k);
function list() {
  const out = S.data.groups.filter((g) => inState(g, S.state) && inRole(g, S.role) && inGroup(g, S.group) && matchesQ(g));
  return out.sort((a, b) => (status(a) === "postpone") - (status(b) === "postpone"));
}

/* ---------- rendering ---------- */
function render() {
  renderGauge(); renderFilters(); renderQueue(); renderCard();
}

function filterLabel() {
  const st = STATES.find((x) => x[0] === S.state)[1];
  const parts = [st];
  if (S.role !== "all") parts.push(S.data.roles[S.role]);
  if (S.group !== "all") parts.push(GROUPS.find((x) => x[0] === S.group)[1]);
  if (S.q) parts.push(`«${S.q}»`);
  return parts.join(" › ");
}

function renderGauge() {
  const sum = S.data.summary, groups = S.data.groups;
  const pad = (n) => String(n).padStart(2, "0");
  $("#c-total").textContent = pad(sum.total);
  $("#c-pending").textContent = pad(sum.pending);
  $("#c-pending-sub").textContent = sum.postponed ? `${sum.postponed} pospuesto${sum.postponed === 1 ? "" : "s"}` : "sin decidir";
  $("#c-session").textContent = pad(sum.reviewed);
  $("#c-v2").textContent = pad(sum.decided_total);
  $("#c-v1").textContent = pad(sum.v1_decided);
  const cells = $("#g-cells");
  cells.innerHTML = "";
  for (const g of groups) {
    const s = status(g), i = el("i", s.startsWith("v1:") ? "k-v1" : "k-" + s);
    i.title = g.name;
    if (g.key === S.cur) i.classList.add("cur");
    if (g.key === S.stampKey) i.classList.add("pop");
    i.onclick = () => go(g.key);
    cells.append(i);
  }
  if (S.stampKey) setTimeout(() => { S.stampKey = null; cells.querySelectorAll(".pop").forEach((x) => x.classList.remove("pop")); }, 260);
}

function renderFilters() {
  const nav = $("#filters");
  nav.innerHTML = "";
  nav.append(el("p", "small mute f-help", "Cada cifra = candidatos que verías al elegir esa opción, combinada con las demás elecciones."));
  nav.append(el("div", "lbl f-sec", "1 · Estado"));
  for (const [k, t] of STATES) {
    const n = S.data.groups.filter((g) => inState(g, k) && inRole(g, S.role) && inGroup(g, S.group) && matchesQ(g)).length;
    const b = el("button", "flt" + (S.state === k ? " on" : ""), `<span>${t}</span><span class="num">${n}</span>`);
    b.onclick = () => { S.state = k; S.cur = null; render(); };
    nav.append(b);
  }
  nav.append(el("div", "lbl f-sec", "2 · Tipo"));
  for (const k of ["all", ...Object.keys(S.data.roles)]) {
    const n = S.data.groups.filter((g) => inState(g, S.state) && inRole(g, k) && inGroup(g, S.group) && matchesQ(g)).length;
    const b = el("button", "flt" + (S.role === k ? " on" : ""), `<span>${k === "all" ? "Todos los tipos" : S.data.roles[k]}</span><span class="num">${n}</span>`);
    b.onclick = () => { S.role = k; S.cur = null; render(); };
    nav.append(b);
  }
  nav.append(el("div", "lbl f-sec", "3 · Grupo"));
  for (const [k, t] of GROUPS) {
    const n = S.data.groups.filter((g) => inState(g, S.state) && inRole(g, S.role) && inGroup(g, k) && matchesQ(g)).length;
    const b = el("button", "flt" + (S.group === k ? " on" : ""), `<span>${t}</span><span class="num">${n}</span>`);
    b.onclick = () => { S.group = k; S.cur = null; render(); };
    nav.append(b);
  }
  const at = S.data.snapshot_at;
  $("#snap").innerHTML = `Copia de solo lectura de tus datos reales${at ? ` del ${new Date(at * 1000).toLocaleString("es")}` : ""}.<br>${S.data.raw.total} señales de candidato → ${S.data.groups.length} candidatos tras agrupar.`;
}

function renderQueue() {
  const items = list();
  const ol = $("#queue");
  ol.innerHTML = "";
  $("#q-title").textContent = "En este filtro";
  $("#q-count").textContent = `${items.length} de ${S.data.summary.total}`;
  $("#q-filter").textContent = filterLabel();
  if (!items.some((g) => g.key === S.cur)) S.cur = items[0] ? items[0].key : null;
  for (const g of items) {
    const s = status(g);
    const li = el("li", (g.key === S.cur ? "cur " : "") + (isPending(g) ? "" : "decided"));
    const st = s.startsWith("v1:") ? "v1" : "k-" + s;
    const rec = g.note && isPending(g) ? `<span class="rec v-${g.note.verdict}" title="Recomendación: ${esc(recText(g.note))}">${REC_SHORT[g.note.verdict]}</span>` : "";
    li.innerHTML = `<span class="st ${st}"></span><span class="nm">${esc(g.name)}</span>${rec || `<span class="meta">${g.conversations.length || "—"}</span>`}`;
    li.title = g.name;
    li.onclick = () => go(g.key);
    ol.append(li);
  }
  const cur = ol.querySelector(".cur");
  if (cur) cur.scrollIntoView({ block: "nearest" });
}

const REC_SHORT = { activate: "Activar", waiting: "Espera", someday: "Algún día", paused: "Pausa", closed: "Cerrar",
  discard: "Descartar", not_project: "No es", merge: "Fusionar" };
function recText(n) {
  if (!n) return "";
  return n.verdict === "merge" ? `Fusionar con «${n.target_name || n.target}»` : S.data.actions[n.verdict];
}

const KEEP = { activate: "activo", waiting: "en espera", paused: "pausado", someday: "algún día", closed: "cerrado" };
function targets() {
  const out = S.data.existing.filter((p) => p.status !== "closed")
    .map((p) => ({ v: "project:" + p.id, t: `${p.name} · proyecto existente, ${ST_ES[p.status] || p.status}` }));
  for (const g of S.data.groups) {
    if (g.role === "container") continue;
    const d = decision(g);
    if (d && KEEP[d.action]) out.push({ v: "item:" + g.key, t: `${g.name} · ${KEEP[d.action]}` });
    else if (!d && !g.v1 && g.categories.includes("claude")) out.push({ v: "item:" + g.key, t: `${g.name} · pendiente` });
  }
  return out;
}
function distributionHtml(g) {
  if (!g.distribution) return "";
  const opts = targets(), name = (k) => (S.data.groups.find((x) => x.key === k) || {}).name || k;
  const done = g.distribution.filter((c) => c.assigned).length;
  const withP = g.distribution.filter((c) => c.assigned && c.assigned.target).length;
  return `<section class="dist"><div class="dist-h"><span class="lbl">Reparto de sus conversaciones</span>
    <span class="lbl">${withP} con proyecto · ${done - withP} sin proyecto · ${g.distribution.length - done} sin revisar</span></div>
    <p class="small mute">A qué proyecto pertenece cada conversación. Se guarda en tu diario y puedes cambiarlo cuando quieras. «Sugerido por Claude» indica que lo repartí yo a tu pedido.</p>
    ${g.distribution.map((c) => {
      const cur = c.assigned ? (c.assigned.target || "") : "__none";
      const other = c.also_in.filter((k) => k !== g.key).map(name);
      return `<div class="dist-row"><div class="dt"><div class="tt">${esc(c.title)}</div>
        <div class="small mute">${fmt(c.last) || ""}${other.length ? " · aparece en: " + esc(other.join(", ")) : ""}${c.assigned && c.assigned.origin === "claude" ? " · sugerido por Claude" : ""}</div></div>
        <select class="sel dist-sel" data-conv="${esc(c.id)}">
          ${cur === "__none" ? '<option value="__none" selected>— sin revisar —</option>' : ""}
          <option value="" ${cur === "" ? "selected" : ""}>Sin proyecto (no pertenece a ninguno)</option>
          ${opts.map((o) => `<option value="${esc(o.v)}" ${o.v === cur ? "selected" : ""}>${esc(o.t)}</option>`).join("")}
          ${cur && cur !== "__none" && !opts.some((o) => o.v === cur) ? `<option value="${esc(cur)}" selected>${esc(name(cur.replace(/^item:/, "")))} (ya no está en espera, pausa o algún día)</option>` : ""}
        </select></div>`;
    }).join("")}</section>`;
}

function emblemFor(name, ink) {
  const key = INST_KEY[name] || (S.data && (S.data.institutions.find((i) => i.name === name) || {}).key);
  return key && typeof Emblems !== "undefined" ? Emblems.markup(key, 18, { ink: ink || "#0B0D0C", acc: "#FF5A1F" }) : "";
}

function timeline(g, now) {
  const days = g.days;
  if (!days.length) return `<div class="tl well"><div class="tl-head"><span class="lbl">Actividad</span><span class="lbl">sin días registrados</span></div><svg viewBox="0 0 600 46" preserveAspectRatio="none"><rect x="0" y="20" width="600" height="6" fill="#1F2622"/></svg></div>`;
  const t = (d) => Date.parse(d + "T12:00:00") / 1000;
  const first = Math.min(t(days[0]), now - 120 * DAY), span = Math.max(now - first, DAY);
  const x = (ts) => ((ts - first) / span) * 596 + 2;
  const lastDay = days[days.length - 1];
  let ticks = "";
  for (const d of days) ticks += `<rect x="${x(t(d)).toFixed(1)}" y="8" width="2.2" height="30" fill="${d === lastDay ? "#FF7A3D" : "#6BFFA8"}" opacity="${d === lastDay ? 1 : .85}"/>`;
  const w120 = x(now - 120 * DAY);
  return `<div class="tl well">
    <div class="tl-head"><span class="lbl">Actividad · ${days.length} día${days.length === 1 ? "" : "s"}</span><span class="lbl">ventana depuración 120 días ▸</span></div>
    <svg viewBox="0 0 600 46" preserveAspectRatio="none" role="img" aria-label="Días con actividad">
      <rect x="${w120.toFixed(1)}" y="2" width="${(600 - w120).toFixed(1)}" height="42" fill="#13201A"/>
      <line x1="0" y1="23" x2="600" y2="23" stroke="#25302A" stroke-width="1"/>
      ${ticks}
      <rect x="597" y="2" width="2" height="42" fill="#E9EFEA"/>
    </svg>
    <div class="axis"><span>${fmt(first)}</span><span>hoy · ${fmt(now)}</span></div></div>`;
}

function renderCard() {
  const stage = $("#stage");
  stage.innerHTML = "";
  const g = S.data.groups.find((x) => x.key === S.cur);
  if (!g) {
    const pend = S.data.summary.pending;
    stage.append(el("div", "plate empty", `<div class="lbl">${S.state === "pending" ? "Cola vacía" : "Nada aquí"}</div>
      <h2>${pend === 0 ? "No quedan candidatos pendientes" : "Ningún candidato coincide con el filtro"}</h2>
      <p class="mute">${pend === 0 ? "Revisa el resultado de la sesión." : "Cambia de grupo o de búsqueda."}</p>
      ${pend === 0 ? '<p><button class="key go" onclick="openResult()">Ver resultado</button></p>' : ""}`));
    return;
  }
  const items = list(), idx = items.findIndex((x) => x.key === g.key);
  const s = status(g), d = decision(g), now = S.data.now;
  const card = el("article", "plate card");
  const idle = g.idle_days;
  const lastTxt = g.last ? fmt(g.last) : "Desconocida";
  const confN = { alta: 3, media: 2, baja: 1 }[g.confidence];
  const srcs = g.sources.length ? g.sources.join(" · ") : "Desconocido";
  // a literal mention in titles is not an institution assignment (only the owner declares it): no emblem here
  const inst = (g.institutions || []).map((n) => `<span class="chip" title="El nombre aparece en los títulos; no es una asignación">menciona ${esc(n)}</span>`).join("");
  const cats = g.categories.filter((c) => !["unclassified"].includes(c)).map((c) => ({ professional: "Profesional", creative: "Creativo / personal", recent: "Reciente", forgotten: "Posiblemente olvidado", duplicates: "Posible duplicado", claude: "Nuevo · propuesto por Claude", institution: "" }[c])).filter(Boolean);

  const decl = g.institution_declared;
  const declChip = decl ? (decl === "unconfirmed" ? '<span class="chip">Institución sin confirmar</span>'
    : `<span class="chip k">${emblemFor((S.data.institutions.find((x) => x.key === decl) || {}).name, "#FAFBF8")}${esc((S.data.institutions.find((x) => x.key === decl) || {}).name || decl)} · declarada por ti</span>`) : "";
  let html = `
    <div class="pos"><span class="lbl">Posición <b class="num">${idx + 1}</b> de <b class="num">${items.length}</b> en este filtro</span><span class="lbl mute">${esc(filterLabel())}</span></div>
    <div class="c-top">
      <span class="chip role r-${g.role}">${esc(g.role_label)}</span>
      ${declChip}
      ${cats.map((c) => `<span class="chip">${c}</span>`).join("")}
      ${inst}
      <span class="ref">${esc(g.members.map((m) => m.kind_label).filter((v, i, a) => a.indexOf(v) === i).join(" + "))}</span>
    </div>
    <h1 class="c-name">${esc(g.name)}</h1>
    ${g.edited.includes("name") ? `<div class="small mute orig">Nombre corregido por ti · original: «${esc(g.original.name)}»</div>` : ""}
    <p class="role-note small">${esc(g.role_note)}${g.parent ? ` <button class="lnk" data-go="${esc(g.parent.key)}">Ver la carpeta</button>` : ""}</p>
    ${g.note ? `<section class="note">
      <div class="lbl">De qué trata · resumen redactado por Claude con tu evidencia</div>
      <p class="n-sum">${esc(g.note.summary)}</p>
      <div class="n-rec"><div><span class="lbl">Recomendación · confianza ${esc(g.note.confidence)}</span>
        <div class="n-what">${esc(recText(g.note))}${g.note.rename && g.note.rename !== g.name ? ` · renombrar a «${esc(g.note.rename)}»` : ""}${g.note.institution ? ` · institución ${esc((S.data.institutions.find((i) => i.key === g.note.institution) || {}).name || g.note.institution)}` : ""}</div>
        <div class="small mute">${esc(g.note.reason)}</div></div>
        <button class="key sm ${g.note.verdict === "activate" ? "go" : g.note.verdict === "not_project" || g.note.verdict === "discard" ? "warn" : ""}" id="apply-rec">Aplicar <kbd>Y</kbd></button></div>
    </section>` : ""}
    <div class="c-kind">
      ${g.kind_label === g.role_label ? "" : `<span class="lbl">Lectura de la evidencia:</span>`}<span class="chip ${g.kind === "project" ? "g" : g.kind === "no_project" || g.kind === "mixed" ? "o" : ""}" ${g.kind_label === g.role_label ? "hidden" : ""}>${esc(g.kind_label)}</span>
      <span class="conf"><span class="meter g">${[1, 2, 3].map((i) => `<i class="${i <= confN ? "on" : ""}"></i>`).join("")}</span>
        <span class="lbl">Confianza ${g.confidence}</span></span>
      ${g.unknown.length ? `<span class="small mute">Falta evidencia de: ${g.unknown.join(", ")}</span>` : ""}
    </div>`;
  for (const ex of g.existing) {
    html += `<div class="match"><span class="dot o"></span><div class="m-txt"><b>Coincide con un proyecto existente: «${esc(ex.name)}»</b>
      <div class="small">${esc(ex.why)} · estado actual: ${esc(ST_ES[ex.status] || ex.status)}</div></div>
      <button class="key sm hot" data-merge="project:${ex.id}">Fusionar con ${esc(ex.name.length > 22 ? ex.name.slice(0, 21) + "…" : ex.name)}</button></div>`;
  }
  if (s.startsWith("v1:")) {
    const m = g.members.find((x) => x.v1);
    html += `<div class="v1note small">En Barrerapp V1 lo marcaste como <b>${esc(S.data.actions[g.v1] || g.v1)}</b>${m && m.v1_at ? " el " + fmt(m.v1_at) : ""}. Puedes reclasificarlo aquí.</div>`;
  }
  html += `
    <div class="readouts">
      <div class="ro"><div class="lbl">Última actividad</div><div class="v ${g.last ? "" : "unk"}">${lastTxt}</div><div class="s">${idle != null ? (idle <= 0 ? "hoy" : `hace ${idle} día${idle === 1 ? "" : "s"}`) : "—"}</div></div>
      <div class="ro"><div class="lbl">Conversaciones</div><div class="v ${g.conversations.length ? "" : "unk"}">${g.conversations.length || "0"}</div><div class="s">${g.messages ? g.messages + " mensajes tuyos" : "mensajes: desconocido"}</div></div>
      <div class="ro"><div class="lbl">Días con actividad</div><div class="v ${g.days.length ? "" : "unk"}">${g.days.length}</div><div class="s">${g.first ? "desde " + fmt(g.first) : "—"}</div></div>
      <div class="ro"><div class="lbl">Origen</div><div class="s" style="margin-top:8px;color:var(--ink)">${esc(srcs)}</div></div>
    </div>
    ${timeline(g, now)}
    <div class="cols">
      <div>
        <h3 class="lbl">Por qué parece un proyecto</h3>
        <ul class="reasons">${g.reasons.map((r) => `<li>${esc(r)}</li>`).join("") || '<li class="miss">Sin razones registradas</li>'}
          ${g.unknown.map((u) => `<li class="miss">Sin ${esc(u)} en la evidencia</li>`).join("")}</ul>
      </div>
      <div>
        <h3 class="lbl">Resumen</h3>
        <p class="summary">${esc(g.summary)}</p>
        <h3 class="lbl" style="margin-top:14px">Objetivo probable</h3>
        ${g.objective ? `<blockquote class="quote">«${esc(g.objective.text)}»<cite>${g.objective.by_owner ? "Corregido por ti en el depurador" : "Frase tuya · " + esc(g.objective.conversation || "conversación")}</cite></blockquote>`
          : '<p class="unk" style="margin:6px 0 0">Desconocido — ninguna conversación lo declara.</p>'}
      </div>
    </div>`;
  if (g.members.length > 1) {
    html += `<div class="members"><div class="mem" style="background:var(--paper)"><span class="lbl">Agrupado automáticamente · ${g.members.length} señales</span><span></span></div>
      ${g.members.map((m) => `<div class="mem"><span>${esc(m.name)} <span class="small mute">· ${esc(m.kind_label)}${m.why ? " · " + esc(m.why) : ""}</span></span>
        ${m.key !== g.key ? `<button class="key sm ghost" data-split="${esc(m.key)}">Separar</button>` : '<span class="lbl">principal</span>'}</div>`).join("")}</div>`;
  }
  if (g.related.length) {
    html += `<div class="rel"><div class="lbl">Relacionado (no agrupado)</div>${g.related.map((r) => `<div class="rel-row"><span class="dot"></span><button data-go="${esc(r.key)}">${esc(r.name)}</button><span class="small mute">${esc(r.why)}</span></div>`).join("")}</div>`;
  }
  html += distributionHtml(g);
  const ph = g.phrases || {};
  const quotes = [...(ph.progress || []).slice(0, 2).map((p) => ["Avance", p]), ...(ph.decisions || []).slice(0, 2).map((p) => ["Decisión", p])];
  if (g.conversations.length || quotes.length) {
    html += `<details class="ev"><summary><span class="lbl">Evidencia · ${g.conversations.length} conversaciones${quotes.length ? " · " + quotes.length + " frases" : ""}</span></summary>
      ${quotes.map(([k, p]) => `<blockquote class="quote">«${esc(p.text)}»<cite>${k} · ${esc(p.conversation)}</cite></blockquote>`).join("")}
      <div class="convs">${g.conversations.slice(0, 40).map((c) => `<div class="conv"><span class="t" title="${esc(c.title)}">${esc(c.title)}</span>
        <span class="m">${fmt(c.last) || "—"}</span><span class="m">${c.days.length} día${c.days.length === 1 ? "" : "s"}</span><span class="m">${esc(c.sources.join(", "))}</span></div>`).join("")}
        ${g.conversations.length > 40 ? `<div class="small mute" style="padding:8px 0">y ${g.conversations.length - 40} más</div>` : ""}</div></details>`;
  }
  card.innerHTML = html;
  if (d && d.action !== "postpone" || s.startsWith("v1:") || (d && d.action === "postpone")) {
    const a = d ? d.action : g.v1;
    let label = S.data.actions[a] || a;
    if (d && d.action === "merge") {
      const t = d.target || "";
      const name = t.startsWith("project:") ? (S.data.existing.find((p) => "project:" + p.id === t) || {}).name
        : (S.data.groups.find((x) => "item:" + x.key === t) || {}).name;
      label = "Fusionado" + (name ? " → " + name : "");
    }
    const st = el("div", "stamp k-" + a + (S.stampKey === g.key ? " fresh" : ""), esc(label) + (d ? "" : " · V1"));
    card.append(st);
  }
  stage.append(card);
  stage.append(consoleFor(g, idx, items.length));
  card.querySelectorAll("[data-merge]").forEach((b) => b.onclick = () => decide("merge", b.dataset.merge));
  const ap = card.querySelector("#apply-rec"); if (ap) ap.onclick = applyRec;
  card.querySelectorAll(".dist-sel").forEach((sel) => sel.onchange = async () => {
    if (sel.value === "__none") return;
    try { S.data = await api("/api/dep/assign", { assign: { [sel.dataset.conv]: sel.value || null } }); }
    catch (e) { return toast("No se pudo guardar: " + e.message); }
    toast("Reparto guardado"); render();
  });
  card.querySelectorAll("[data-split]").forEach((b) => b.onclick = () => split(g.key, b.dataset.split));
  card.querySelectorAll("[data-go]").forEach((b) => b.onclick = () => go(b.dataset.go, true));
}

function consoleFor(g, idx, n) {
  const c = el("div", "plate console");
  const d = decision(g);
  const row = el("div", "cons-row");
  for (const k of KEYS) {
    const b = el("button", "key " + (k.cls || ""), `${k.t} <kbd>${k.k}</kbd>`);
    if (d && d.action === k.a) b.classList.add("pressed");
    b.onclick = () => decide(k.a);
    row.append(b);
  }
  const row2 = el("div", "cons-row");
  const mg = el("button", "key", `Fusionar… <kbd>F</kbd>`); mg.onclick = openMerge;
  const pp = el("button", "key ghost", `Posponer <kbd>X</kbd>`); pp.onclick = () => decide("postpone");
  const ed = el("button", "key ghost", `Corregir <kbd>R</kbd>`); ed.onclick = openEdit;
  row2.append(ed, mg, pp);
  if (d) { const u = el("button", "key ghost sm", "Deshacer esta decisión"); u.onclick = () => undo(g.key); row2.append(u); }
  row2.append(el("span", "sp"));
  const nav = el("div", "nav");
  const prev = el("button", "key sm ghost", "← Anterior"); prev.disabled = idx <= 0; prev.onclick = () => step(-1);
  const next = el("button", "key sm ghost", "Siguiente →"); next.disabled = idx >= n - 1; next.onclick = () => step(1);
  nav.append(prev, el("span", "lbl", `${idx + 1}/${n}`), next);
  nav.querySelector(".lbl").style.alignSelf = "center";
  row2.append(nav);
  c.append(row, row2);
  return c;
}

/* ---------- actions ---------- */
function go(key, switchToAll) {
  if (switchToAll && !list().some((g) => g.key === key)) { S.state = "all"; S.group = "all"; S.q = ""; $("#q").value = ""; }
  S.cur = key; render();
}
function step(dir) {
  const items = list(), i = items.findIndex((g) => g.key === S.cur);
  const n = items[i + dir];
  if (n) { S.cur = n.key; render(); }
}

let toastTimer;
function toast(msg, undoKey) {
  const t = $("#toast");
  t.innerHTML = esc(msg) + (undoKey ? ' <button id="t-undo">Deshacer</button>' : "");
  t.classList.add("on");
  if (undoKey) $("#t-undo").onclick = () => undo(undoKey);
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("on"), 3200);
}

async function decide(action, target) {
  const g = S.data.groups.find((x) => x.key === S.cur);
  if (!g || S.busy) return;
  if (action === "merge" && !target) return openMerge();
  S.busy = true;
  const before = list(), i = before.findIndex((x) => x.key === g.key);
  try {
    S.data = await api("/api/dep/decide", { key: g.key, action, target });
  } catch (e) { toast("No se pudo guardar: " + e.message); S.busy = false; return; }
  S.stampKey = g.key;
  render();
  const label = action === "merge" ? "Fusionado" : S.data.actions[action];
  toast(`${g.name.length > 40 ? g.name.slice(0, 39) + "…" : g.name} → ${label}`, g.key);
  setTimeout(() => {
    S.busy = false;
    const after = list();
    const nextKey = (before.slice(i + 1).find((x) => after.some((a) => a.key === x.key && a.key !== g.key))
      || after.find((a) => a.key !== g.key) || {}).key;
    if (S.state === "pending" && S.data.summary.pending === 0) { S.cur = null; render(); openResult(); return; }
    if (nextKey) { const card = $(".card"); if (card) card.classList.add("leaving"); setTimeout(() => { S.cur = nextKey; render(); }, document.body.classList.contains("rm") ? 0 : 200); }
  }, 520);
}

async function undo(key) {
  try { S.data = await api("/api/dep/undo", key ? { key } : {}); } catch (e) { return toast(e.message); }
  const back = key || S.data.undone;
  if (back) { if (!list().some((g) => g.key === back)) { S.state = "all"; S.group = "all"; } S.cur = back; }
  toast(back ? "Decisión deshecha" : "No hay decisiones que deshacer");
  render();
}

async function split(groupKey, member) {
  S.data = await api("/api/dep/split", { key: groupKey, member });
  toast("Separado: ahora es un candidato propio");
  render();
}

function openMerge() {
  const g = S.data.groups.find((x) => x.key === S.cur);
  if (!g) return;
  $("#merge-title").textContent = `Fusionar «${g.name}» con…`;
  const box = $("#merge-list");
  box.innerHTML = "";
  const sug = new Set(g.existing.map((e) => e.id));
  const add = (target, name, sub, isSug, emb) => {
    const b = el("button", isSug ? "sug" : "", `<span>${emb || ""}</span><span>${esc(name)}<br><span class="small mute">${esc(sub)}</span></span>${isSug ? '<span class="chip o">sugerido</span>' : ""}`);
    b.type = "button";
    b.onclick = () => { $("#merge").close(); decide("merge", target); };
    box.append(b);
  };
  const ex = [...S.data.existing].sort((a, b) => sug.has(b.id) - sug.has(a.id));
  box.append(el("div", "lbl", "Proyectos existentes"));
  for (const p of ex) add("project:" + p.id, p.name, (sug.has(p.id) ? g.existing.find((e) => e.id === p.id).why + " · " : "") + (ST_ES[p.status] || p.status), sug.has(p.id), emblemFor(p.institution));
  box.append(el("div", "lbl f-sec", "Otros candidatos"));
  for (const o of S.data.groups.filter((x) => x.key !== g.key && isPending(x))) add("item:" + o.key, o.name, `${o.conversations.length} conversaciones`, false);
  $("#merge").showModal();
}

async function applyRec() {
  const g = S.data.groups.find((x) => x.key === S.cur);
  if (!g || !g.note || S.busy) return;
  const n = g.note, body = { key: g.key };
  if (n.rename && n.rename !== g.name) body.name = n.rename;
  if (n.institution && n.institution !== g.institution_declared) body.institution = n.institution;
  if (Object.keys(body).length > 1) {
    try { S.data = await api("/api/dep/edit", body); } catch (e) { return toast("No se pudo guardar: " + e.message); }
  }
  return decide(n.verdict, n.target);
}

function openEdit() {
  const g = S.data.groups.find((x) => x.key === S.cur);
  if (!g) return;
  $("#e-name").value = g.name;
  $("#e-name-orig").textContent = `Original: «${g.original.name}»`;
  $("#e-obj").value = g.objective ? g.objective.text : "";
  $("#e-obj-orig").textContent = g.original.objective ? `Original: «${g.original.objective.text.slice(0, 140)}${g.original.objective.text.length > 140 ? "…" : ""}»` : "Original: desconocido";
  const sel = $("#e-inst");
  sel.innerHTML = `<option value="">No declarada (como en la evidencia)</option><option value="unconfirmed">Sin confirmar</option>`
    + S.data.institutions.map((i) => `<option value="${esc(i.key)}">${esc(i.name)}</option>`).join("");
  sel.value = g.institution_declared || "";
  $("#edit").dataset.key = g.key;
  $("#edit").showModal();
  $("#e-name").focus();
}
async function saveEdit(e) {
  e.preventDefault();
  const key = $("#edit").dataset.key, g = S.data.groups.find((x) => x.key === key);
  const body = { key };
  const name = $("#e-name").value.trim(), obj = $("#e-obj").value.trim(), inst = $("#e-inst").value;
  if (!name) { $("#e-name").focus(); return; }
  if (name !== g.name) body.name = name === g.original.name ? "" : name;
  const curObj = g.objective ? g.objective.text : "";
  if (obj !== curObj) body.objective = (g.original.objective && obj === g.original.objective.text) ? "" : obj;
  if (inst !== (g.institution_declared || "")) body.institution = inst;
  if (Object.keys(body).length > 1) {
    try { S.data = await api("/api/dep/edit", body); } catch (err) { return toast("No se pudo guardar: " + err.message); }
    toast("Corrección guardada en el diario del depurador");
  }
  $("#edit").close();
  S.cur = key;
  render();
}
function restoreField(field) {
  const g = S.data.groups.find((x) => x.key === $("#edit").dataset.key);
  if (field === "name") $("#e-name").value = g.original.name;
  if (field === "objective") $("#e-obj").value = g.original.objective ? g.original.objective.text : "";
}

function openResult() {
  const sum = S.data.summary, by = sum.by_action || {};
  const cells = [
    ["Revisados", sum.reviewed, ""], ["Activados", by.activate || 0, "g"], ["Fusionados", by.merge || 0, ""],
    ["Algún día", by.someday || 0, ""], ["Descartados", (by.discard || 0) + (by.not_project || 0), "o"], ["Pendientes", sum.pending, ""],
  ];
  $("#res-grid").innerHTML = cells.map(([t, v, c]) => `<div class="${c}"><div class="lbl">${t}</div><div class="v">${String(v).padStart(2, "0")}</div></div>`).join("");
  $("#res-note").innerHTML = `Además: en espera ${by.waiting || 0} · pausados ${by.paused || 0} · cerrados ${by.closed || 0} · no es proyecto ${by.not_project || 0} · pospuestos ${by.postpone || 0}.<br>
    Nada se activó en Barrerapp V1: las decisiones están en el diario del depurador y se pueden deshacer o exportar.`;
  $("#result").showModal();
}
window.openResult = openResult;

/* ---------- keyboard ---------- */
document.addEventListener("keydown", (e) => {
  if (document.querySelector("dialog[open]")) return;
  if (e.target.matches("input, textarea")) { if (e.key === "Escape") e.target.blur(); return; }
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  const k = e.key.toUpperCase();
  const hit = KEYS.find((x) => x.k === k);
  if (hit) { e.preventDefault(); return decide(hit.a); }
  if (k === "F") { e.preventDefault(); return openMerge(); }
  if (k === "X") return decide("postpone");
  if (k === "R") { e.preventDefault(); return openEdit(); }
  if (k === "Y") { e.preventDefault(); return applyRec(); }
  if (k === "Z") return undo();
  if (e.key === "ArrowRight" || k === "J") return step(1);
  if (e.key === "ArrowLeft" || k === "K") return step(-1);
  if (e.key === "/") { e.preventDefault(); $("#q").focus(); }
});

$("#edit-form").addEventListener("submit", saveEdit);
$("#e-name-r").onclick = () => restoreField("name");
$("#e-obj-r").onclick = () => restoreField("objective");
$("#q").addEventListener("input", (e) => { S.q = e.target.value.trim(); S.cur = null; render(); });
$("#undo").onclick = () => undo();
$("#finish").onclick = openResult;
$("#close-result").onclick = () => $("#result").close();
$("#new-session").onclick = async () => { S.data = await api("/api/dep/session", {}); $("#result").close(); toast("Sesión nueva: el contador vuelve a cero, las decisiones se conservan"); render(); };
$("#resnap").onclick = async () => { S.data = await api("/api/dep/snapshot", {}); toast("Copia actualizada desde tus datos reales"); render(); };

(async () => {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) document.body.classList.add("rm");
  S.data = await api("/api/dep/state");
  render();
})();
