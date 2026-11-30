"use strict";
/* Trajectory review, round 2 (prototype). Two models of the route to the next milestone over the SAME normalized
   history served by /api/trajectory_review. Read-only: switching model or case only changes the drawing.
   No axes, no legend, no long text inside the drawing; the explanation appears on click.
   Never shows a percentage, a numeric distance or a date the source does not have: lengths are relative. */
const NS = "http://www.w3.org/2000/svg";
const $ = (s) => document.querySelector(s);
const MARK = { progress: "p", scope_reduction: "r", scope_increase: "s", scope_change: "u", activity: "act",
  blocker: "blk", unblocked: "unblk" };
const EFFECT_TEXT = { closer: "acorta la distancia al siguiente hito", farther: "alarga el tramo pendiente (más alcance comprometido)",
  none: "no cambia la distancia", unknown: "efecto desconocido (sin clasificar): no cambia el dibujo", reached: "cierra el tramo" };

let DATA = null, byKey = {}, byId = {}, pinned = null;
const cur = { variant: "milestone_route", key: null };

function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) e[k] = v; else e.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat()) if (k != null && k !== false) e.append(k.nodeType ? k : document.createTextNode(k));
  return e;
}
function sv(tag, attrs = {}, text) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null) e.setAttribute(k, v);
  if (text != null) e.textContent = text;
  return e;
}
function svgBox(w, h) {
  const s = sv("svg", { width: w, height: h, viewBox: `0 0 ${w} ${h}` });
  const defs = sv("defs"), pat = sv("pattern", { id: "hatch", width: 6, height: 6, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" });
  pat.append(sv("rect", { width: 6, height: 6, fill: "#f4f2ec" }), sv("line", { x1: 0, y1: 0, x2: 0, y2: 6, stroke: "#dedad0", "stroke-width": 2 }));
  defs.append(pat); s.append(defs);
  return s;
}
const diamond = (x, y, r, cls) => sv("rect", { x: x - r, y: y - r, width: 2 * r, height: 2 * r, transform: `rotate(45 ${x} ${y})`, class: cls });
const provisional = (t) => t && !["confirmed", "synthetic"].includes(t.certainty);
const certText = (c) => ({ confirmed: "confirmado", synthetic: "sintético" })[c] || c;

/* ---------------- inspection (click) ---------------- */
function provenance(e) {
  const p = e.provenance;
  if (p.source === "ground_truth") return `${p.ref} (v${p.version}) · sección «${p.section}» · punto ${p.item} · cierto al ${p.known_on}`;
  if (p.source === "chatgpt") return `ChatGPT · conversación ${p.reference || "?"} · ${p.day}`;
  return `SINTÉTICO · ${p.file} · caso «${p.fixture}»`;
}
function legText(h, e) {
  if (e.phase == null) return "sin situar: la fuente no dice entre qué hitos ocurrió";
  const t = h.phase_targets[e.phase];
  return t ? `tramo hacia «${t.text}»` : "tramo hacia un hito desconocido";
}
function showEvent(e) {
  const h = byKey[cur.key];
  $("#inspector").replaceChildren(
    el("div", { class: "t" }, e.type_label, " ", el("span", { class: "badge" + (e.synthetic ? " syn" : "") }, e.status_label)),
    el("div", {}, e.text),
    el("dl", {},
      el("dt", {}, "Efecto"), el("dd", {}, EFFECT_TEXT[e.effect] + (e.effect_basis ? ` — ${e.effect_basis}` : "")),
      el("dt", {}, "Tramo"), el("dd", {}, legText(h, e)),
      el("dt", {}, "Cronología"), el("dd", {}, e.chronology_label + (e.date ? ` (${e.date})` : "") + (e.t != null ? ` (día ${e.t}, inventado)` : "")),
      el("dt", {}, "Procedencia"), el("dd", {}, provenance(e))));
}
function showExplain() {
  const h = byKey[cur.key], st = h.variants[cur.variant].state;
  $("#inspector").replaceChildren(el("div", { class: "t" }, `${h.name} — ${st.label}`),
    el("ul", {}, ...h.route_explain.map((l) => el("li", {}, l))));
}
function showGroup(ids, title, note) {
  $("#inspector").replaceChildren(el("div", { class: "t" }, title), note ? el("div", { class: "quiet" }, note) : null,
    el("ol", { class: "small" }, ...ids.map((id) => el("li", { onclick: () => pick(byId[id]) }, `${byId[id].type_label}: ${byId[id].text}`))));
}
function showTarget(t, label) {
  $("#inspector").replaceChildren(el("div", { class: "t" }, label),
    el("div", {}, t ? t.text : "Hito desconocido: la fuente no lo dice."),
    t ? el("div", { class: "quiet" }, certText(t.certainty)) : null);
}
function restore() {
  if (!pinned) { $("#inspector").replaceChildren(el("span", { class: "quiet" }, "Haz clic en el dibujo para ver la explicación, o en una marca para ver su evento.")); return; }
  if (pinned.event) showEvent(pinned.event);
  else if (pinned.group) showGroup(...pinned.group);
  else if (pinned.target) showTarget(...pinned.target);
  else showExplain();
}
function pin(p) {
  pinned = p;
  document.querySelectorAll(".sel").forEach((n) => n.classList.remove("sel"));
  if (p && p.event) document.querySelectorAll(`[data-ev="${CSS.escape(p.event.id)}"]`).forEach((n) => n.classList.add("sel"));
  restore();
}
const pick = (e) => pin({ event: e });
function hit(node, title, onpick) {
  node.classList.add("m");
  node.append(sv("title", {}, title));
  node.addEventListener("click", (ev) => { ev.stopPropagation(); onpick(); });
  return node;
}
function bind(node, e) {
  node.setAttribute("data-ev", e.id);
  return hit(node, `${e.type_label}: ${e.text}`, () => pick(e));
}
function bindGroup(node, ids, title, note) { return hit(node, title, () => pin({ group: [ids, title, note] })); }
function bindTarget(node, t, label) { return hit(node, label + (t ? `: ${t.text}` : ""), () => pin({ target: [t, label] })); }

function eventMark(e, x, y, r, live) {
  const shape = e.type === "blocker" || e.type === "unblocked"
    ? sv("rect", { x: x - r, y: y - r * 1.6, width: r * 1.3, height: r * 3.2, class: MARK[e.type] })
    : e.type === "scope_increase" || e.type === "scope_reduction"
      ? sv("rect", { x: x - r, y: y - r, width: 2 * r, height: 2 * r, class: MARK[e.type] })
      : sv("circle", { cx: x, cy: y, r, class: MARK[e.type] });
  return live ? bind(shape, e) : shape;
}

/* ---------------- model A: camino de hitos ---------------- */
function renderRoute(h, v, W, H, compact) {
  const svg = svgBox(W, H);
  const live = !compact;
  const y = compact ? H / 2 : 46;
  const pad = compact ? 4 : 18;
  const legs = v.legs, closed = legs.slice(0, -1), leg = legs[legs.length - 1];
  const shownClosed = compact ? closed.slice(-4) : closed;
  const closedW = compact ? 8 : Math.min(54, (W * 0.38) / Math.max(1, closed.length));
  const bundleW = live && v.unplaced.length && !closed.length ? 34 : 0;
  const nextW = v.next ? (compact ? 10 : 42) : 0;
  const lead = closed.length ? (compact ? 6 : 16) : 0;   // the new leg starts just after the last reached milestone
  const xs = pad + (compact && closed.length > 4 ? 5 : 0) + shownClosed.length * closedW + bundleW + lead;
  const xe = W - pad - nextW - (compact ? 4 : 8);

  // behind: closed legs, each ends at its reached milestone
  if (compact && closed.length > 4) svg.append(sv("line", { x1: pad, x2: pad + 5, y1: y, y2: y, class: "trail closed", "stroke-dasharray": "1 2" }));
  let x = xs - lead - shownClosed.length * closedW - bundleW;
  shownClosed.forEach((l) => {
    svg.append(sv("line", { x1: x, x2: x + closedW, y1: y, y2: y, class: "trail closed" }));
    if (live) l.steps.forEach((s, k) => s.event_ids.forEach((id, j) =>
      svg.append(eventMark(byId[id], x + 6 + ((k + j * 0.3) * (closedW - 14)) / Math.max(1, l.steps.length), y, 2.6, true))));
    const d = diamond(x + closedW, y, compact ? 2.4 : 6, "ms closed");
    svg.append(live && l.milestone_event ? bind(d, byId[l.milestone_event]) : d);
    x += closedW;
  });
  // events whose leg is unknown: a hatched bundle under (or before) the route, never placed on it (expanded only)
  if (live && v.unplaced.length) {
    const r = closed.length
      ? sv("rect", { x: pad - 2, y: y + 12, width: xs - lead - pad + 2, height: 12, rx: 3, class: "bundle" })
      : sv("rect", { x: pad - 2, y: y - 9, width: bundleW - 4, height: 18, rx: 3, class: "bundle" });
    svg.append(bindGroup(r, v.unplaced, `${v.unplaced.length} eventos sin situar`, "La fuente no dice entre qué hitos ocurrieron: no acortan ni alargan ningún tramo."));
    if (!closed.length) svg.append(sv("text", { x: pad + bundleW / 2 - 4, y: y + 5, class: "q", "text-anchor": "middle", "pointer-events": "none" }, "?"));
  }

  // the current leg: traveled (solid) → you → pending (dashed) → next milestone
  const steps = leg.steps;
  const ends = [1, ...steps.map((s) => s.traveled[1] + s.pending[1]), ...steps.map((s) => s.traveled[0] + s.pending[0])];
  const L = Math.max(...ends);
  const X = (u) => xs + ((xe - xs) * u) / L;
  const now = { t: leg.traveled, p: leg.pending };
  const xYou = X(now.t), xFlag = X(now.t + now.p);
  if (now.t > 0) svg.append(sv("line", { x1: xs, x2: xYou, y1: y, y2: y, class: "trail" }));
  const lm = leg.last_move;
  const fresh = lm && v.state.key !== "stalled";   // a stalled leg shows no "last change" trace
  if (fresh && lm.moved === "farther") {
    const xOld = X(lm.traveled[1] + lm.pending[0]);
    svg.append(sv("line", { x1: xYou, x2: xOld, y1: y, y2: y, class: "ahead" }), sv("line", { x1: xOld, x2: xFlag, y1: y, y2: y, class: "grew" }));
    svg.append(diamond(xOld, y, compact ? 2.5 : 5, "ghost"));
  } else {
    svg.append(sv("line", { x1: xYou, x2: xFlag, y1: y, y2: y, class: "ahead" + (leg.measured ? "" : " unk") }));
    if (fresh && lm.types.includes("scope_reduction") && !lm.types.includes("progress")) {
      const xOld = X(lm.traveled[1] + lm.pending[0]);
      svg.append(sv("line", { x1: xFlag, x2: xOld, y1: y, y2: y, class: "shrank" }), diamond(xOld, y, compact ? 2.5 : 5, "ghost"));
    }
  }
  if (!leg.measured) svg.append(sv("text", { x: (xYou + xFlag) / 2, y: y - (compact ? 3 : 8), class: "q", "text-anchor": "middle", "font-size": compact ? 10 : 15 }, "?"));

  if (live) {   // where each step happened on the route (click a mark to see its event)
    const stack = {};   // marks at the same spot (e.g. repeated activity while stalled) line up instead of overlapping
    const next = (k) => (stack[k] = (stack[k] ?? -1) + 1);
    steps.forEach((s) => {
      const xa = X(s.traveled[1]), k = Math.round(xa);
      s.event_ids.forEach((id) => {
        const e = byId[id];
        if (e.type === "progress") svg.append(eventMark(e, X(s.traveled[0]) + (xa - X(s.traveled[0])) * 0.55, y, 4, true));
        else if (["scope_increase", "scope_reduction", "scope_change"].includes(e.type)) svg.append(eventMark(e, xa + next("u" + k) * 9, y - 15, 3.6, true));
        else svg.append(eventMark(e, xa + next("d" + k) * 9, y + 15, 3.4, true));
      });
    });
  }
  const you = sv("circle", { cx: xYou, cy: y, r: compact ? 4.2 : 8, class: "you" });
  svg.append(live ? hit(you, "Tú: posición actual en el tramo", () => pin({ explain: true })) : you);
  if (v.state.key === "stalled") svg.append(sv("text", { x: xYou + (compact ? 9 : 0), y: y + (compact ? 3.5 : -13), class: "glyph", "text-anchor": "middle", "font-size": compact ? 9 : 13 }, "‖"));
  if (v.state.key === "blocked") svg.append(sv("rect", { x: xYou + (compact ? 6 : 13), y: y - (compact ? 5 : 9), width: compact ? 2.5 : 4, height: compact ? 10 : 18, class: "blk" }));
  const flag = diamond(xFlag, y, compact ? 4.4 : 9, "target" + (provisional(leg.target) ? " prov" : ""));
  svg.append(live ? bindTarget(flag, leg.target, "Siguiente hito") : flag);
  if (v.next) {
    const xn = W - pad - (compact ? 3 : 6);
    svg.append(sv("line", { x1: xFlag + (compact ? 5 : 11), x2: xn - (compact ? 3 : 6), y1: y, y2: y, class: "beyond" }));
    const n = diamond(xn, y, compact ? 2.6 : 5, "target prov");
    n.setAttribute("opacity", 0.55);
    svg.append(live ? bindTarget(n, v.next, "Hito posterior") : n);
  }
  return svg;
}

/* ---------------- model B: distancia pendiente ---------------- */
function renderDistance(h, v, W, H, compact) {
  const live = !compact;
  const pad = compact ? 4 : 18;
  const rows = live ? v.rows.slice(1).reverse().slice(0, 8) : [];   // latest change first, under the big gap
  const svg = svgBox(W, compact ? H : 58 + (rows.length ? 12 + rows.length * 12 : 0));
  const y = compact ? H / 2 : 30;
  // behind: one small reached-milestone mark per closed leg (latest 4 in the widget)
  const closed = compact ? v.closed.slice(-4) : v.closed;
  const cw = compact ? 7 : 15;
  closed.forEach((c, i) => {
    const d = diamond(pad + 3 + i * cw, y, compact ? 2.6 : 5, "ms closed");
    svg.append(live && c.milestone_event ? bind(d, byId[c.milestone_event]) : d);
  });
  let x0 = pad + closed.length * cw + (closed.length ? (compact ? 4 : 10) : 0);
  if (live && v.unplaced.length) {   // events whose leg is unknown (expanded only; the widget explains them on click)
    const r = sv("rect", { x: x0, y: y - 9, width: 22, height: 18, rx: 3, class: "bundle" });
    svg.append(bindGroup(r, v.unplaced, `${v.unplaced.length} eventos sin situar`, "La fuente no dice entre qué hitos ocurrieron: no acortan ni alargan la distancia."));
    svg.append(sv("text", { x: x0 + 11, y: y + 5, class: "q", "text-anchor": "middle", "pointer-events": "none" }, "?"));
    x0 += 32;
  }
  const xYou = x0 + (compact ? 4 : 9);
  const xe = W - pad - (compact ? 6 : 12);
  const span = Math.max(1, v.now.pending, v.now.before || 0, ...v.rows.map((r) => r.pending), ...v.rows.map((r) => r.before || 0));
  const X = (u) => xYou + ((xe - xYou) * u) / span;
  const bh = compact ? 9 : 22;

  // the gap now
  const now = v.now;
  if (!v.measured) svg.append(sv("rect", { x: xYou, y: y - bh / 2, width: X(now.pending) - xYou, height: bh, rx: 3, class: "gap unk" }));
  else {
    svg.append(sv("rect", { x: xYou, y: y - bh / 2, width: X(now.pending) - xYou, height: bh, rx: 3, class: "gap" }));
    if (now.moved === "farther" && v.state.key !== "stalled") svg.append(sv("rect", { x: X(now.before), y: y - bh / 2, width: X(now.pending) - X(now.before), height: bh, class: "gap grew" }));
    if (now.moved === "closer" && v.state.key !== "stalled") svg.append(sv("rect", { x: X(now.pending), y: y - bh / 2 + 1, width: X(now.before) - X(now.pending), height: bh - 2, class: "gap shrank" }));
  }
  if (!v.measured) svg.append(sv("text", { x: (xYou + X(now.pending)) / 2, y: y + (compact ? 3.5 : 5), class: "q", "text-anchor": "middle", "font-size": compact ? 10 : 15 }, "?"));
  if (v.state.key === "stalled") svg.append(sv("text", { x: (xYou + X(now.pending)) / 2, y: y + (compact ? 3.5 : 5), class: "glyph", "text-anchor": "middle", "font-size": compact ? 9 : 14 }, "‖"));
  if (v.state.key === "blocked") svg.append(sv("rect", { x: xYou + (compact ? 6 : 13), y: y - bh / 2 - 2, width: compact ? 2.5 : 4, height: bh + 4, class: "blk" }));
  const you = sv("circle", { cx: xYou, cy: y, r: compact ? 4.2 : 8, class: "you" });
  svg.append(live ? hit(you, "Tú: posición actual", () => pin({ explain: true })) : you);
  const flag = diamond(X(now.pending), y, compact ? 4.4 : 9, "target" + (provisional(v.target) ? " prov" : ""));
  svg.append(live ? bindTarget(flag, v.target, "Siguiente hito") : flag);

  // how each step changed the gap (latest first); click a row for its explanation
  rows.forEach((r, i) => {
    const ry = 60 + i * 12;
    const g = sv("g", {});
    g.append(sv("rect", { x: xYou - 4, y: ry - 6, width: xe - xYou + 8, height: 12, class: "row-hit" }));
    const base = r.moved === "farther" ? r.before : r.pending;
    g.append(sv("rect", { x: xYou, y: ry - 2.5, width: X(base) - xYou, height: 5, rx: 2, class: "gap" }));
    if (r.moved === "farther") g.append(sv("rect", { x: X(r.before), y: ry - 2.5, width: X(r.pending) - X(r.before), height: 5, class: "gap grew" }));
    if (r.moved === "none") g.append(sv("circle", { cx: X(r.pending) + 6, cy: ry, r: 2, class: r.blocked ? "blk" : "act" }));
    svg.append(r.event_ids.length === 1 ? bind(g, byId[r.event_ids[0]]) : bindGroup(g, r.event_ids, r.explain));
  });
  if (live && v.rows.length - 1 > rows.length) svg.append(sv("text", { x: xYou, y: 60 + rows.length * 12 + 4, class: "glyph" }, "⋯"));
  return svg;
}

const RENDER = { milestone_route: renderRoute, remaining_distance: renderDistance };

/* ---------------- page ---------------- */
function render() {
  const h = byKey[cur.key];
  if (render.key !== cur.key) pinned = null;
  render.key = cur.key;
  byId = Object.fromEntries(h.events.map((e) => [e.id, e]));
  document.querySelectorAll("#variants button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.v === cur.variant));
  document.querySelectorAll(".cases button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.k === cur.key));
  try { history.replaceState(null, "", `#v=${cur.variant}&c=${encodeURIComponent(cur.key)}`); } catch (e) { /* ignore */ }

  $("#caseHead").replaceChildren(
    el("div", { class: "case-head" }, el("h3", {}, h.name), el("span", { class: "badge" + (h.synthetic ? " syn" : "") }, h.kind_label)),
    el("div", { class: "case-note small quiet" }, h.subtitle ? `${h.subtitle.text} · ` : "", h.description ? `${h.description} · ` : "", h.chronology_note));

  const v = h.variants[cur.variant];
  const chart = $("#chart");
  const W = Math.max(520, Math.min(820, chart.clientWidth - 22));
  chart.classList.toggle("syn", h.synthetic);
  chart.replaceChildren(RENDER[cur.variant](h, v, W, 92, false));
  chart.onclick = () => pin({ explain: true });
  restore();
  if (pinned && pinned.event) document.querySelectorAll(`[data-ev="${CSS.escape(pinned.event.id)}"]`).forEach((n) => n.classList.add("sel"));

  /* every case in both models, at real widget-row size */
  const comp = $("#compact");
  comp.replaceChildren(el("span", { class: "hd" }, "caso"),
    ...DATA.variants.map((m) => el("span", { class: "hd" + (m.key === cur.variant ? " cur" : "") }, m.label)));
  for (const hh of [...DATA.real, ...DATA.synthetic]) {
    comp.append(el("span", { class: "cname" + (hh.key === cur.key ? " cur" : "") }, hh.name));
    for (const m of DATA.variants) {
      const vv = hh.variants[m.key];
      const mini = RENDER[m.key](hh, vv, 112, 24, true);   // compact drawings never look events up
      comp.append(el("div", { class: "wrow" + (hh.key === cur.key && m.key === cur.variant ? " cur" : "") + (hh.synthetic ? " syn" : ""),
        title: "Clic: explicación", onclick: () => { cur.key = hh.key; cur.variant = m.key; render(); pin({ explain: true }); } },
        el("span", { class: "dot", title: "pulso diario: sin evidencia con fecha" }),
        el("span", { class: "names" }, el("span", { class: "name" }, hh.name)),
        mini, el("span", { class: "state", title: vv.state.reason }, vv.state.label)));
    }
  }

  $("#eventList").replaceChildren(...h.events.map((e) => el("li", { onclick: () => pick(e) },
    `${e.type_label}: ${e.text} `, el("span", { class: "quiet" }, `(${e.synthetic ? "sintético · día " + e.t + " inventado" : e.status_label} · ${legText(h, e)})`))));
  if (!h.events.length) $("#eventList").replaceChildren(el("li", { class: "quiet" }, "Ninguno."));
}

function caseButton(h) {
  return el("li", {}, el("button", { "data-k": h.key, onclick: () => { cur.key = h.key; render(); } },
    h.name, el("span", { class: "sub" }, h.synthetic ? h.description : (h.subtitle ? h.subtitle.text : ""))));
}

async function init() {
  const r = await fetch("/api/trajectory_review");
  DATA = await r.json();
  for (const h of [...DATA.real, ...DATA.synthetic]) byKey[h.key] = h;
  $("#variants").replaceChildren(...DATA.variants.map((v) => el("button", { "data-v": v.key, onclick: () => { cur.variant = v.key; render(); } }, v.label)));
  $("#realCases").replaceChildren(...DATA.real.map(caseButton));
  $("#synCases").replaceChildren(...DATA.synthetic.map(caseButton));
  $("#synNote").textContent = DATA.synthetic_note;
  const hp = new URLSearchParams(location.hash.slice(1));
  cur.variant = DATA.variants.some((v) => v.key === hp.get("v")) ? hp.get("v") : cur.variant;
  cur.key = byKey[hp.get("c")] ? hp.get("c") : (DATA.real[0] || DATA.synthetic[0]).key;
  render();
  if (hp.get("x")) pin({ explain: true });                 // optional deep link: open the explanation (#...&x=1)
  const ev = hp.get("e") && byId[hp.get("e")];             // or one event (#...&e=<id>)
  if (ev) pick(ev);
  window.addEventListener("resize", () => render());
  document.addEventListener("keydown", (e) => {            // 1/A → model A, 2/B → model B
    const i = { "1": 0, a: 0, "2": 1, b: 1 }[e.key.toLowerCase()];
    if (i != null && !e.ctrlKey && !e.altKey) { cur.variant = DATA.variants[i].key; render(); }
  });
}
init().catch((e) => { document.body.append(el("p", {}, "No se pudo cargar la revisión: " + e)); });
