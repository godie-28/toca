"use strict";
/* Cinematic system events (Figma «F8 — CINEMATIC SYSTEM EVENTS — FINAL»).

   Technique: Canvas 2D + requestAnimationFrame, no libraries, no WebGL. Simulated 3D = points on spheres,
   rings and planes rotated in Y/X and divided by perspective (s = f / (f + z)); segments behind (z > 0)
   are drawn at ~28 % so the volume reads. Glow = each stroke drawn 3× with globalCompositeOperation
   "lighter" (core 1 px + halo + bloom). One canvas layer is created once and reused: the animation loop
   runs only while an event plays and the canvas is cleared at the end, so nothing runs at rest. (Creating
   a full-window layer per event made the transparent WebView2 window flash the desktop for a frame.)

   Events never write data; they only dramatise something the owner did (or a lab trigger):
     seal()     SELLO DE HITO      ~1.6 s  F1 detección → F2 aislamiento → F3 construcción → F4 verificación → F5 retorno
     phase()    APERTURA DE FASE   ~2.6 s  retracción → espacio técnico → construcción → revelación → retorno
     detect()   DETECCIÓN          ~1.8 s  ruido → scan → triangulación → lock-on → (propuesta: the caller opens it)
     wake()     SYSTEM WAKE        ~1.1 s  señal → calibración → módulos → listo
     dayClear() DÍA DESPEJADO      ~2.3 s  la cola colapsa → instrumento → bloqueo → «DÍA DESPEJADO» (strongest daily reward)
   Reduced motion (html.rm): no camera, no rotation, no sweeps; the same meaning as a fixed card with short fades.

   Reading time (every event and reward that ends on text): once the final composition is complete and its text is
   fully visible, it is held READ_MS_PER_LINE for each rendered line before the exit starts. The build is never
   slowed down; the hold happens at the end, and reduced motion keeps it. Small technical readouts (coordinates,
   counters) do not count as lines to read. */
const FX = (() => {
  const G = "108,240,143", O = "255,139,43", T1 = "235,246,238", CY = "86,217,227", ST = "54,96,74", T3 = "107,139,119";
  let busy = null, layer = null;
  const reduced = () => document.documentElement.classList.contains("rm");
  const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
  const seg = (t, a, b) => clamp((t - a) / (b - a));
  const out3 = (x) => 1 - Math.pow(1 - x, 3);
  const inout = (x) => (x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2);
  const pad2 = (n) => String(n).padStart(2, "0");

  /* ---------- stage & loop ---------- */
  function stage() {                 // the reusable layer, sized to the window when an event starts
    if (!layer || !layer.cv.isConnected) {
      const cv = document.createElement("canvas");
      cv.className = "fx-canvas";
      cv.setAttribute("aria-hidden", "true");
      document.body.append(cv);
      layer = { cv, ctx: cv.getContext("2d"), w: 0, h: 0, dpr: 0 };
    }
    const dpr = Math.min(2, window.devicePixelRatio || 1), w = innerWidth, h = innerHeight;
    if (layer.w !== w || layer.h !== h || layer.dpr !== dpr) {
      layer.cv.width = Math.round(w * dpr); layer.cv.height = Math.round(h * dpr);
      Object.assign(layer, { w, h, dpr });
    }
    layer.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return layer;
  }
  const READ_MS_PER_LINE = 1000;
  const readMs = (lines) => Math.max(0, Math.round(lines)) * READ_MS_PER_LINE;
  /* Choreography time t (0→1) for elapsed ms: it runs normally, stops at hold.at for hold.ms (the reading pause)
     and then finishes the exit. total = duration + hold.ms. */
  function timeline(duration, hold) {
    const at = hold ? hold.at * duration : Infinity, ms = hold ? hold.ms : 0;
    return {
      total: duration + ms,
      t: (el) => Math.min(1, (el <= at ? el : el <= at + ms ? at : el - ms) / duration),
    };
  }
  /* draw(ctx, t, s): t is the choreography time; s.live keeps running through the hold (rotation, drift), so a
     held composition stays alive instead of freezing. */
  function run(duration, draw, hold) {
    return new Promise((resolve) => {
      const s = stage(), tl = timeline(duration, hold);
      const t0 = performance.now();
      const frame = (now) => {
        const el = now - t0, t = tl.t(el);
        s.ctx.clearRect(0, 0, s.w, s.h);
        if (el >= tl.total) { resolve(); return; }   // the last frame leaves the layer empty; the loop ends here
        s.live = el / duration;
        s.ctx.save();
        try { draw(s.ctx, t, s); } catch (e) { console.error(e); }
        s.ctx.restore();                       // clips and state never leak into the next frame
        requestAnimationFrame(frame);
      };
      requestAnimationFrame(frame);
    });
  }
  /* One event at a time. A second trigger is dropped, except the rewards the owner must never miss
     (queue: true), which wait for the current event and then play. */
  function exclusive(fn, queue = false) {
    if (busy && !queue) return busy;
    const prev = busy || Promise.resolve();
    const mine = prev.catch(() => {}).then(fn).finally(() => { if (busy === mine) busy = null; });
    busy = mine;
    return mine;
  }
  if (document.body) stage(); else addEventListener("DOMContentLoaded", stage);   // allocate the layer once, at rest

  /* ---------- drawing primitives ---------- */
  function glowStroke(ctx, path, rgb, alpha = 1, level = 2, width = 1) {
    if (alpha <= 0.01) return;
    ctx.save();
    ctx.globalCompositeOperation = "lighter";
    ctx.lineCap = "round"; ctx.lineJoin = "round";
    if (level >= 2) { ctx.lineWidth = width + 8; ctx.strokeStyle = `rgba(${rgb},${0.06 * alpha})`; ctx.stroke(path); }
    if (level >= 1) { ctx.lineWidth = width + 3; ctx.strokeStyle = `rgba(${rgb},${0.18 * alpha})`; ctx.stroke(path); }
    ctx.lineWidth = width; ctx.strokeStyle = `rgba(${rgb},${alpha})`; ctx.stroke(path);
    ctx.restore();
  }
  function P3(x, y, z, ry, rx, f = 700) {
    const cy = Math.cos(ry), sy = Math.sin(ry);
    const X = x * cy + z * sy; let Z = -x * sy + z * cy;
    const cx = Math.cos(rx), sx = Math.sin(rx);
    const Y = y * cx - Z * sx; Z = y * sx + Z * cx;
    const s = f / (f + Z);
    return [X * s, Y * s, Z];
  }
  function addPoly(pts, ox, oy, front, back) {
    for (let i = 1; i < pts.length; i++) {
      const a = pts[i - 1], b = pts[i];
      const p = (a[2] + b[2]) / 2 <= 0 ? front : back;
      p.moveTo(a[0] + ox, a[1] + oy); p.lineTo(b[0] + ox, b[1] + oy);
    }
  }
  function sphere(cx, cy, r, ry, rx, lat = 7, lon = 10) {
    const front = new Path2D(), back = new Path2D(), N = 48;
    for (let i = 1; i < lat; i++) {
      const ph = -Math.PI / 2 + Math.PI * i / lat, pts = [];
      for (let k = 0; k <= N; k++) { const t = 2 * Math.PI * k / N; pts.push(P3(r * Math.cos(ph) * Math.cos(t), r * Math.sin(ph), r * Math.cos(ph) * Math.sin(t), ry, rx)); }
      addPoly(pts, cx, cy, front, back);
    }
    for (let j = 0; j < lon; j++) {
      const th = Math.PI * j / lon, pts = [];
      for (let k = 0; k <= N; k++) { const ph = 2 * Math.PI * k / N; pts.push(P3(r * Math.cos(ph) * Math.cos(th), r * Math.sin(ph), r * Math.cos(ph) * Math.sin(th), ry, rx)); }
      addPoly(pts, cx, cy, front, back);
    }
    return { front, back };
  }
  function ring(cx, cy, r, hgt, ry, rx, arc = 1) {
    const front = new Path2D(), back = new Path2D(), pts = [], N = 72;
    for (let k = 0; k <= Math.round(N * arc); k++) { const t = 2 * Math.PI * k / N; pts.push(P3(r * Math.cos(t), hgt, r * Math.sin(t), ry, rx)); }
    addPoly(pts, cx, cy, front, back);
    return { front, back };
  }
  function floor(cx, cy, ry, rx, size, step, y0) {
    const p = new Path2D();
    for (let x = -size; x <= size; x += step) { const a = P3(x, y0, -size, ry, rx), b = P3(x, y0, size, ry, rx); p.moveTo(a[0] + cx, a[1] + cy); p.lineTo(b[0] + cx, b[1] + cy); }
    for (let z = -size; z <= size; z += step) { const a = P3(-size, y0, z, ry, rx), b = P3(size, y0, z, ry, rx); p.moveTo(a[0] + cx, a[1] + cy); p.lineTo(b[0] + cx, b[1] + cy); }
    return p;
  }
  function brackets(x, y, w, h, l) {
    const p = new Path2D();
    p.moveTo(x, y + l); p.lineTo(x, y); p.lineTo(x + l, y);
    p.moveTo(x + w - l, y); p.lineTo(x + w, y); p.lineTo(x + w, y + l);
    p.moveTo(x + w, y + h - l); p.lineTo(x + w, y + h); p.lineTo(x + w - l, y + h);
    p.moveTo(x + l, y + h); p.lineTo(x, y + h); p.lineTo(x, y + h - l);
    return p;
  }
  function dial(ctx, cx, cy, r, n, lit, litNew, alpha) {
    for (let i = 0; i < n; i++) {
      const a = -Math.PI / 2 + 2 * Math.PI * i / n, p = new Path2D();
      p.moveTo(cx + Math.cos(a) * r, cy + Math.sin(a) * r);
      p.lineTo(cx + Math.cos(a) * (r + (i % 5 ? 6 : 11)), cy + Math.sin(a) * (r + (i % 5 ? 6 : 11)));
      const on = i < lit, isNew = litNew && i === lit;
      glowStroke(ctx, p, isNew ? O : on ? O : ST, alpha * (isNew ? 1 : on ? 0.9 : 0.6), on || isNew ? 1 : 0, isNew ? 2.5 : 1.5);
    }
  }
  function reticle(ctx, cx, cy, r, rgb, alpha) {
    const p = new Path2D();
    p.arc(cx, cy, r, 0, Math.PI * 2);
    for (const a of [0, 90, 180, 270]) {
      const c = Math.cos(a * Math.PI / 180), s = Math.sin(a * Math.PI / 180);
      p.moveTo(cx + c * (r - 6), cy + s * (r - 6)); p.lineTo(cx + c * (r + 12), cy + s * (r + 12));
    }
    glowStroke(ctx, p, rgb, alpha, 1, 1.4);
    ctx.save(); ctx.setLineDash([2, 5]); glowStroke(ctx, (() => { const q = new Path2D(); q.arc(cx, cy, r + 8, 0, Math.PI * 2); return q; })(), rgb, alpha * 0.6, 0, 1); ctx.restore();
  }
  function label(ctx, s, x, y, rgb, alpha, size = 10, opts = {}) {
    if (alpha <= 0.01) return;
    ctx.save();
    ctx.font = `${opts.weight || 600} ${size}px ${opts.family || '"Martian Mono", Consolas, monospace'}`;
    if ("letterSpacing" in ctx) ctx.letterSpacing = opts.spacing || "0.12em";
    ctx.textAlign = opts.align || "left"; ctx.textBaseline = "middle";
    ctx.shadowColor = `rgba(${rgb},${0.85 * alpha})`; ctx.shadowBlur = opts.blur ?? 8;
    ctx.fillStyle = `rgba(${opts.core || rgb},${alpha})`;
    if ((opts.align || "left") === "left") {           // keep labels inside narrow windows (the widget)
      const W = ctx.canvas.width / Math.min(2, window.devicePixelRatio || 1);
      let tw = ctx.measureText(s).width;
      if (x + tw > W - 10) x = Math.max(10, W - 10 - tw);
      while (s.length > 4 && x + tw > W - 10) { s = s.slice(0, -2); tw = ctx.measureText(s + "…").width; if (x + tw <= W - 10) s += "…"; }
    }
    ctx.fillText(s, x, y);
    ctx.restore();
  }
  function veil(ctx, w, h, alpha, hole) {
    if (alpha <= 0.01) return;
    ctx.save();
    ctx.fillStyle = `rgba(5,10,7,${alpha})`;
    ctx.beginPath(); ctx.rect(0, 0, w, h);
    if (hole) ctx.rect(hole.left + hole.width, hole.top, -hole.width, hole.height);   // reversed: a hole
    ctx.fill("evenodd");
    ctx.restore();
  }
  function drawLayers(ctx, layers, rgb, alpha, level, width) {
    glowStroke(ctx, layers.back, rgb, alpha * 0.28, 0, width);
    glowStroke(ctx, layers.front, rgb, alpha, level, width);
  }
  /* On a transparent window, semi-transparent pixels outside the opaque modules are composited over white, so
     every event either draws inside the modules (clip) or opens its own opaque stage (a solid band that wipes
     open and closed — a cinematic cut instead of a fade). */
  function clipToModules(ctx) {
    ctx.beginPath();
    for (const m of document.querySelectorAll(".mod")) {
      if (!m.offsetParent) continue;
      const r = m.getBoundingClientRect();
      ctx.rect(r.left - 1, r.top - 1, r.width + 2, r.height + 2);
    }
    ctx.clip();
  }
  function openStage(ctx, w, h, open, band) {
    const hh = band ? Math.min(h, band) * open : Math.max(2, h * open);
    const y = (h - hh) / 2;
    ctx.beginPath(); ctx.rect(0, y, w, hh); ctx.clip();
    ctx.fillStyle = "#050A07"; ctx.fillRect(0, y, w, hh);
    if (open < 1 && hh > 2) {                     // the opening edges glow like a scan
      const e = new Path2D(); e.moveTo(0, y + 0.5); e.lineTo(w, y + 0.5); e.moveTo(0, y + hh - 0.5); e.lineTo(w, y + hh - 0.5);
      glowStroke(ctx, e, G, 0.9, 0, 1);
    }
  }
  const ready = () => (document.fonts && document.fonts.ready ? document.fonts.ready : Promise.resolve());
  const loaded = (img) => new Promise((r) => { if (img.complete) r(); else { img.onload = r; img.onerror = r; } });
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  function largestModule() {
    let best = null, area = 0;
    for (const m of document.querySelectorAll(".mod")) {
      if (!m.offsetParent) continue;
      const r = m.getBoundingClientRect();
      if (r.width * r.height > area) { area = r.width * r.height; best = r; }
    }
    return best || { left: 0, top: 0, width: innerWidth, height: innerHeight, right: innerWidth, bottom: innerHeight };
  }
  /* Reduced motion: the event as a fixed, opaque card centred inside a module (fades only, no movement).
     o: {within: DOMRect, kicker, title, sub, tone: "g" | "o", emblem, check, ms} */
  async function card(o) {
    const R = o.within || largestModule();
    const box = document.createElement("div");
    box.className = `fx-card tone-${o.tone || "g"}`;
    box.setAttribute("role", "status");
    if (o.badge) box.append(Emblems.badgeElement(o.badge, 56));
    else if (o.emblem !== undefined) box.append(Emblems.element(o.emblem, 56));
    else if (o.check) { const c = document.createElement("span"); c.className = "fx-card-check"; c.textContent = "✓"; box.append(c); }
    for (const [cls, text] of [["k", o.kicker], ["t", o.title], ["s", o.sub]]) {
      if (!text) continue;
      const e = document.createElement(cls === "t" ? "strong" : "span");
      e.className = "fx-card-" + cls; e.textContent = text; box.append(e);
    }
    box.style.left = R.left + R.width / 2 + "px";
    box.style.top = R.top + Math.min(R.height / 2, 240) + "px";
    box.style.maxWidth = Math.max(160, R.width - 24) + "px";
    document.body.append(box);
    await sleep(450 + readMs(renderedLines(box)));      // fade in, then one second per rendered line
    box.classList.add("out");
    await sleep(160);
    box.remove();
  }
  /* Lines of text actually rendered inside an element (wrapping included); glyph-only children do not count. */
  function renderedLines(root) {
    let n = 0;
    for (const e of root.querySelectorAll(".fx-card-k, .fx-card-t, .fx-card-s")) {
      const lh = parseFloat(getComputedStyle(e).lineHeight) || e.getBoundingClientRect().height || 1;
      n += Math.max(1, Math.round(e.getBoundingClientRect().height / lh));
    }
    return n;
  }
  function moduleOf(node) { const m = node && node.closest(".mod"); return m ? m.getBoundingClientRect() : largestModule(); }
  function check(ctx, cx, cy, size, k, rgb, width = 3) {     // a drawn check mark (k: 0→1 how much is drawn)
    const a = [cx - size * 0.5, cy], b = [cx - size * 0.12, cy + size * 0.38], c = [cx + size * 0.55, cy - size * 0.4];
    const l1 = Math.hypot(b[0] - a[0], b[1] - a[1]), l2 = Math.hypot(c[0] - b[0], c[1] - b[1]), d = (l1 + l2) * k;
    const p = new Path2D(); p.moveTo(...a);
    if (d <= l1) p.lineTo(a[0] + (b[0] - a[0]) * d / l1, a[1] + (b[1] - a[1]) * d / l1);
    else { p.lineTo(...b); p.lineTo(b[0] + (c[0] - b[0]) * (d - l1) / l2, b[1] + (c[1] - b[1]) * (d - l1) / l2); }
    glowStroke(ctx, p, rgb, 1, 2, width);
  }
  function burst(ctx, cx, cy, r0, k, rgb, n = 16, alpha = 1) {   // radial rays shooting out once (no particles)
    const p = new Path2D();
    for (let i = 0; i < n; i++) {
      const a = (i / n) * Math.PI * 2 + 0.2, len = (i % 2 ? 0.5 : 1) * r0 * 0.6;
      const s = r0 + r0 * 0.9 * out3(k), e = s + len * (1 - k * 0.6);
      p.moveTo(cx + Math.cos(a) * s, cy + Math.sin(a) * s); p.lineTo(cx + Math.cos(a) * e, cy + Math.sin(a) * e);
    }
    glowStroke(ctx, p, rgb, alpha * (1 - k), 2, 1.6);
  }

  /* ---------- EVENT 1 · SELLO DE HITO ---------- */
  const stamps = new Map();                        // row data-id → the seal left on it (session memory only)
  function putStamp(row, st, fresh) {
    row.querySelectorAll(":scope > .stamp").forEach((x) => x.remove());
    const s = document.createElement("span");
    s.className = "stamp" + (fresh ? "" : " kept");
    s.textContent = st.text; s.title = st.title;
    row.append(s);                                   // positioned by CSS on the row (widget and expanded)
  }
  function restamp(root = document) {               // called after the project list is re-rendered
    const now = Date.now();
    for (const [id, st] of stamps) {
      if (st.until < now) { stamps.delete(id); continue; }
      root.querySelectorAll(`[data-id="${id}"]`).forEach((row) => { if (row.matches(".project, .row")) putStamp(row, st, false); });
    }
  }
  /* Figma F8 «SELLO · F0–F5»: the instrument is built inside the module that holds the project row (never
     across the transparent gap between modules), over a perspective floor, and collapses into the stamp. */
  function seal(o) {
    return exclusive(async () => {
      const row = o.row;
      const stamp = () => {
        if (!row) return;
        // remembered for this session so a re-render keeps it (lab / dev triggers: a few seconds only)
        const id = row.dataset.id, until = Date.now() + (o.ephemeral ? 6000 : 12 * 3600e3);
        if (id) stamps.set(id, { text: `H${pad2(o.n)} ✓`, title: o.title ? `Hito alcanzado: ${o.title}` : "Hito alcanzado", until });
        if (row.isConnected) putStamp(row, stamps.get(id) || { text: `H${pad2(o.n)} ✓`, title: "Hito alcanzado" }, true);
        if (o.ephemeral) setTimeout(() => { stamps.delete(id); document.querySelectorAll(`[data-id="${id}"] > .stamp`).forEach((x) => x.remove()); }, 6000);
      };
      const verdict = o.ephemeral ? "VERIFICADO · HITO ALCANZADO" : "VERIFICADO · CONFIRMADO POR EL DUEÑO";
      if (reduced() || !row) {
        stamp();
        await card({ within: moduleOf(row), emblem: o.emblem, badge: o.badge, kicker: `HITO ${pad2(o.n)} · ALCANZADO`, title: o.name || "", sub: verdict, tone: "o" });
        return;
      }
      await ready();
      const R = row.getBoundingClientRect(), M = moduleOf(row);
      const em = row.querySelector(".emblem");
      const E = em ? em.getBoundingClientRect() : { left: R.left + 12, top: R.top + 12, width: 24, height: 24 };
      const img = o.badge ? Emblems.badgeImage(o.badge, 96) : Emblems.image(o.emblem, 192, { ink: "#EBF6EE", acc: "#FF8B2B" });
      await loaded(img);
      const halo = document.createElement("canvas");          // the emblem's bloom, blurred once (not per frame)
      halo.width = halo.height = 256;
      { const hc = halo.getContext("2d"); hc.filter = "blur(10px)"; if (img.naturalWidth) hc.drawImage(img, 32, 32, 192, 192); }
      const total = Math.max(o.total || o.n, o.n);
      // stage geometry: the larger free side of the module (below or above the row)
      const below = M.bottom - R.bottom, above = R.top - M.top, free = Math.max(below, above);
      const r = Math.max(42, Math.min(M.width * 0.21, Math.max(free, M.height * 0.5) * 0.3, 170));
      const cx = M.left + M.width * (M.width > 560 ? 0.6 : 0.5);
      const cy = free > r * 2.4 ? (below >= above ? R.bottom + below / 2 : M.top + above / 2) : M.top + M.height * 0.56;
      await run(1600, (ctx, t, s) => {
        const { w, h } = s;
        ctx.save(); clipToModules(ctx);
        // F2 isolation: everything but the row drops to ~25 %
        veil(ctx, w, h, 0.78 * (seg(t, 0.12, 0.24) - seg(t, 0.86, 1)), R);
        // F1 detection: a scan runs down the row, the lock-on brackets close on it
        const sc = seg(t, 0, 0.16);
        if (sc > 0 && sc < 1) {
          const y = R.top + R.height * out3(sc), p = new Path2D();
          p.moveTo(R.left - 8, y); p.lineTo(R.right + 8, y);
          const gr = ctx.createLinearGradient(0, y - 30, 0, y);
          gr.addColorStop(0, `rgba(${G},0)`); gr.addColorStop(1, `rgba(${G},.16)`);
          ctx.fillStyle = gr; ctx.fillRect(R.left - 8, y - 30, R.width + 16, 30);
          glowStroke(ctx, p, G, 1, 2, 1.5);
        }
        const bk = out3(seg(t, 0, 0.2)), padb = 40 * (1 - bk) + 3;
        glowStroke(ctx, brackets(R.left - padb, R.top - padb, R.width + 2 * padb, R.height + 2 * padb, 16), O, 1 - seg(t, 0.8, 0.9), 2, 2);
        reticle(ctx, E.left + E.width / 2, E.top + E.height / 2, E.width * 0.75 + 8 * (1 - seg(t, 0.12, 0.3)), O, seg(t, 0.1, 0.22) * (1 - seg(t, 0.36, 0.5)));
        // F2/F3: the technical space — a perspective floor and the outer dial
        const k = out3(seg(t, 0.2, 0.42)) * (1 - inout(seg(t, 0.86, 0.97)));
        const ry = 0.35 + s.live * 3.6, rx = 0.36;
        if (k > 0.01) {
          glowStroke(ctx, floor(cx, cy, 0.5 + s.live * 0.6, 0.5, r * 3.4, r * 0.34, r * 1.15), ST, 0.85 * k, 0, 1);
          dial(ctx, cx, cy, r * 1.72, Math.max(12, total * 4), Math.round(Math.max(0, o.n - 1) * 4 * seg(t, 0.3, 0.6)), t > 0.64, k);
        }
        // F3 construction: the wire sphere turns; one orbit per milestone already reached, the new one in orange
        const kb = out3(seg(t, 0.28, 0.5)) * (1 - inout(seg(t, 0.86, 0.97)));
        if (kb > 0.01) {
          const rr = r * kb;
          drawLayers(ctx, sphere(cx, cy, rr, ry, rx, 8, 12), G, 0.9 * kb, 1, 1.1);
          const n = Math.max(1, o.n);
          for (let i = 0; i < n; i++) {
            const isNew = i === n - 1, appear = isNew ? seg(t, 0.6, 0.7) : seg(t, 0.34 + i * 0.03, 0.46 + i * 0.03);
            if (appear <= 0) continue;
            const hgt = (rr * 0.8) - (i / Math.max(1, n - 1)) * rr * 1.6;
            const rad = rr * (1.2 + 0.1 * Math.sin(i * 1.7));
            drawLayers(ctx, ring(cx, cy, rad, hgt * 0.3, ry * 0.5, 0.95, appear), isNew ? O : G, (isNew ? 1 : 0.75) * kb, isNew ? 2 : 1, isNew ? 2.4 : 1.1);
          }
          // F4 verification: the equatorial ring locks in orange (HIGH)
          const lock = out3(seg(t, 0.64, 0.74));
          if (lock > 0) drawLayers(ctx, ring(cx, cy, rr * (1.55 - 0.15 * lock), 0, 0.1, 1.22), O, lock * kb, 2, 2.6);
          // the emblem (L drawing) on a lit plate, with its bloom
          if (img.naturalWidth) {
            const es = rr * 0.86 * out3(seg(t, 0.4, 0.6));
            if (es > 1) {
              ctx.save(); ctx.globalCompositeOperation = "lighter";
              const pl = ctx.createRadialGradient(cx, cy, 0, cx, cy, es * 0.72);
              pl.addColorStop(0, `rgba(${T1},${0.22 * kb})`); pl.addColorStop(1, `rgba(${T1},0)`);
              ctx.fillStyle = pl; ctx.beginPath(); ctx.arc(cx, cy, es * 0.72, 0, Math.PI * 2); ctx.fill();
              ctx.restore();
              ctx.save(); ctx.globalAlpha = kb; ctx.drawImage(img, cx - es / 2, cy - es / 2, es, es);
              ctx.globalCompositeOperation = "lighter"; ctx.globalAlpha = Math.min(1, 0.45 * kb * (t > 0.64 ? 1.7 : 1));
              const hs = es * 256 / 192; ctx.drawImage(halo, cx - hs / 2, cy - hs / 2, hs, hs); ctx.restore();
            }
          }
          reticle(ctx, cx, cy, rr * 0.62, O, seg(t, 0.5, 0.6) * (1 - seg(t, 0.84, 0.92)));
          label(ctx, `X ${Math.round(cx)} · Y ${Math.round(cy)} · ROT ${String(Math.round((ry * 57.3) % 360)).padStart(3, "0")}° · H ${pad2(o.n - 1)}→${pad2(o.n)}`,
                M.left + 16, M.bottom - 16, CY, 0.9 * kb, 9, { blur: 4 });
        }
        // F4 flash (HIGH, ≤ 250 ms)
        const fl = seg(s.live, 0.64, 0.68) - seg(s.live, 0.68, 0.84);   // transients run on live time: they end during the hold
        if (fl > 0) {
          const gr = ctx.createRadialGradient(cx, cy, 0, cx, cy, Math.max(M.width, M.height) * 0.8);
          gr.addColorStop(0, `rgba(${O},${0.22 * fl})`); gr.addColorStop(1, `rgba(${O},0)`);
          ctx.save(); ctx.globalCompositeOperation = "lighter"; ctx.fillStyle = gr; ctx.fillRect(M.left, M.top, M.width, M.height); ctx.restore();
        }
        if (s.live > 0.64 && s.live < 0.86) burst(ctx, cx, cy, r * 1.3, seg(s.live, 0.64, 0.86), O, 20, 0.9);
        const ly = M.bottom - 36;
        label(ctx, `HITO ${pad2(o.n)} · DETECTADO · ${(o.name || "").toUpperCase()}`, M.left + 16, ly, G, seg(t, 0.04, 0.12) * (1 - seg(t, 0.6, 0.66)), 10);
        label(ctx, verdict, M.left + 16, ly, O, seg(t, 0.64, 0.68) * (1 - seg(t, 0.9, 0.97)), 11, { blur: 14, core: "255,214,170" });
        // F5 confirmation and return: everything collapses into the seal on the row
        const c5 = seg(t, 0.86, 1);
        if (c5 > 0 && c5 < 1) {
          const tx = R.right - 40, ty = R.top + 42, x = cx + (tx - cx) * inout(c5), y = cy + (ty - cy) * inout(c5), sz = 44 * (1 - c5) + 10;
          ctx.save(); ctx.globalCompositeOperation = "lighter"; ctx.shadowColor = `rgba(${O},.95)`; ctx.shadowBlur = 22;
          ctx.fillStyle = `rgba(${O},${1 - c5 * 0.3})`; ctx.fillRect(x - sz / 2, y - sz / 4, sz, sz / 2); ctx.restore();
        }
        ctx.restore();
      }, { at: 0.72, ms: readMs(1) });                     // «VERIFICADO · …» fully visible → 1 line to read
      stamp();
    });
  }

  /* ---------- EVENT 2 · APERTURA DE FASE ---------- */
  function retract(on) {
    const mods = [...document.querySelectorAll(".mod")];
    const W = innerWidth / 2, H = innerHeight / 2;
    if (on) {
      document.body.classList.remove("fx-return");
      document.body.classList.add("fx-retract");
      for (const m of mods) {
        const r = m.getBoundingClientRect(), dx = r.left + r.width / 2 - W, dy = r.top + r.height / 2 - H;
        m.style.transform = `translate(${Math.sign(dx) * 46}px, ${Math.sign(dy) * 22}px) scale(.94)`;
      }
    } else {
      document.body.classList.replace("fx-retract", "fx-return");
      for (const m of mods) m.style.transform = "";
      setTimeout(() => document.body.classList.remove("fx-return"), 520);
    }
  }
  function phase(o) {
    return exclusive(async () => {
      const n = Math.max(1, o.n || 1), labels = o.labels || [];
      if (reduced()) { await card({ kicker: "FIN DE FASE", title: `Fase ${pad2(n + 1)} · abierta`, sub: o.title || "", tone: "o" }); return; }
      await ready();
      retract(true);
      let returned = false;
      // reading: the headline, the phase title and one label per milestone ring are on screen at the end
      const lines = 1 + (o.title ? 1 : 0) + n;
      await run(2600, (ctx, t, s) => {
        const { w, h } = s;
        const cx = w * 0.5, cy = h * 0.56, U = Math.min(w, h);
        openStage(ctx, w, h, out3(seg(t, 0.02, 0.14)) * (1 - inout(seg(t, 0.88, 0.99))));
        const ry = 0.2 + s.live * 1.7, rx = 0.42;
        const fA = seg(t, 0.15, 0.3) * (1 - seg(t, 0.84, 0.95));
        glowStroke(ctx, floor(cx, cy, ry, rx, U * 0.9, U * 0.09, U * 0.3), ST, fA, 0, 1);
        // the object: a spine and one ring per milestone actually reached
        const build = seg(t, 0.3, 0.62), objA = 1 - seg(t, 0.84, 0.95);
        if (build > 0) {
          const top = -U * 0.3, bottom = U * 0.28;
          const sp = new Path2D(), a = P3(0, bottom, 0, ry, rx), b = P3(0, bottom + (top - bottom) * out3(build), 0, ry, rx);
          sp.moveTo(cx + a[0], cy + a[1]); sp.lineTo(cx + b[0], cy + b[1]);
          glowStroke(ctx, sp, G, 0.7 * objA, 1, 1);
          for (let i = 0; i < n; i++) {
            const ap = seg(build, i / (n + 1), (i + 1) / (n + 1));
            if (ap <= 0) continue;
            const hgt = bottom - (i + 0.5) * ((bottom - top) / (n + 1.2));
            drawLayers(ctx, ring(cx, cy, U * (0.2 - i * 0.012), hgt, ry, rx, ap), G, 0.9 * objA, 1, 1.3);
            const lp = P3(U * (0.2 - i * 0.012), hgt, 0, ry, rx);
            label(ctx, `H${pad2(i + 1)} · ${(labels[i] || "hito alcanzado").toUpperCase().slice(0, 44)}`, Math.min(w - 12, cx + Math.abs(lp[0]) + 18), cy + lp[1], G, ap * objA * 0.95, 9, { blur: 4 });
          }
          drawLayers(ctx, sphere(cx, cy + top * 0.62, U * 0.11 * out3(build), ry, rx, 6, 9), G, 0.6 * objA, 0, 0.8);
        }
        // the new phase lights up
        const rev = seg(t, 0.62, 0.7) * objA;
        if (rev > 0) {
          const hgt = -U * 0.3;
          drawLayers(ctx, ring(cx, cy, U * 0.24, hgt, ry, rx, out3(seg(t, 0.62, 0.72))), O, rev, 2, 2.6);
          label(ctx, `FASE ${pad2(n + 1)} · ABIERTA`, Math.max(16, w * 0.08), h * 0.16, O, rev * (1 - seg(t, 0.9, 0.98)), Math.max(18, Math.min(34, w * 0.035)),
                { family: '"Space Grotesk", sans-serif', weight: 700, spacing: "0.01em", blur: 18, core: "255,200,150" });
          if (o.title) label(ctx, o.title.slice(0, 80), Math.max(16, w * 0.08), h * 0.16 + Math.max(22, Math.min(38, w * 0.04)), T1, 0.85 * rev * (1 - seg(t, 0.9, 0.98)), 12,
                             { family: '"Space Grotesk", sans-serif', weight: 400, spacing: "0", blur: 0 });
        }
        label(ctx, `ESPACIO TÉCNICO · ROT ${String(Math.round(ry * 57.3) % 360).padStart(3, "0")}° · ${n} HITOS · CALIBRADO`, 16, h - 18, CY, fA * 0.9, 9, { blur: 4 });
        if (!returned && t > 0.82) { returned = true; retract(false); }
      }, { at: 0.74, ms: readMs(lines) });
      if (!returned) retract(false);
    });
  }

  /* ---------- EVENT 3 · DETECCIÓN DE PROYECTO ---------- */
  function detect(o = {}) {
    return exclusive(async () => {
      if (reduced()) { await card({ kicker: "SEÑAL NUEVA", title: "Posible proyecto", sub: `${o.conversations || 3} conversaciones sin proyecto · tú decides`, tone: "o" }); return; }
      await ready();
      const k = Math.max(3, Math.min(7, o.signals || 3));
      let seed = 7; const rnd = () => ((seed = (seed * 9301 + 49297) % 233280) / 233280);
      const blips = Array.from({ length: k }, (_, i) => ({ a: (i / k) * Math.PI * 2 + rnd() * 0.6, d: 0.35 + rnd() * 0.5 }));
      await run(1800, (ctx, t, s) => {
        const { w, h } = s, cx = w / 2, cy = h / 2, R0 = Math.min(w, h) * 0.32;
        openStage(ctx, w, h, out3(seg(t, 0, 0.1)) * (1 - inout(seg(t, 0.9, 1))));
        const nz = (1 - seg(t, 0.25, 0.45)) * (1 - seg(t, 0.92, 1)), p = new Path2D();
        p.moveTo(0, cy);
        for (let x = 0; x <= w; x += 4) p.lineTo(x, cy + (rnd() - 0.5) * (60 * (1 - seg(t, 0.1, 0.5)) + 6));
        glowStroke(ctx, p, T3, nz, 0, 1);
        const ra = seg(t, 0.12, 0.25) * (1 - seg(t, 0.86, 0.96));
        const circ = new Path2D();
        for (const f of [1, 0.66, 0.33]) { circ.moveTo(cx + R0 * f, cy); circ.arc(cx, cy, R0 * f, 0, Math.PI * 2); }
        circ.moveTo(cx - R0, cy); circ.lineTo(cx + R0, cy); circ.moveTo(cx, cy - R0); circ.lineTo(cx, cy + R0);
        glowStroke(ctx, circ, G, 0.45 * ra, 0, 1);
        const sweep = -0.6 + seg(t, 0.12, 0.55) * Math.PI * 2.2, sw = new Path2D();
        sw.moveTo(cx, cy); sw.lineTo(cx + Math.cos(sweep) * R0, cy + Math.sin(sweep) * R0);
        glowStroke(ctx, sw, G, ra * (1 - seg(t, 0.55, 0.62)), 2, 1.6);
        const pts = blips.map((b) => [cx + Math.cos(b.a) * R0 * b.d, cy + Math.sin(b.a) * R0 * b.d]);
        pts.forEach(([x, y], i) => {
          const on = seg(t, 0.15 + i * 0.05, 0.2 + i * 0.05) * ra;
          if (on <= 0) return;
          ctx.save(); ctx.globalCompositeOperation = "lighter"; ctx.shadowColor = `rgba(${O},.9)`; ctx.shadowBlur = 10;
          ctx.fillStyle = `rgba(${O},${on})`; ctx.beginPath(); ctx.arc(x, y, 3.5, 0, Math.PI * 2); ctx.fill(); ctx.restore();
        });
        const tri = seg(t, 0.45, 0.62) * (1 - seg(t, 0.86, 0.96));
        if (tri > 0) {
          const c = pts.reduce((a, q) => [a[0] + q[0] / k, a[1] + q[1] / k], [0, 0]), tp = new Path2D();
          pts.forEach(([x, y]) => { tp.moveTo(x, y); tp.lineTo(x + (c[0] - x) * out3(tri), y + (c[1] - y) * out3(tri)); });
          glowStroke(ctx, tp, O, 0.75 * tri, 1, 1.2);
          const lk = seg(t, 0.62, 0.78), bs = 90 * (1 - lk) + 26;
          glowStroke(ctx, brackets(c[0] - bs, c[1] - bs, 2 * bs, 2 * bs, 12), O, lk * (1 - seg(t, 0.88, 0.97)), 2, 2);
        }
        label(ctx, t < 0.3 ? `SEÑAL · RUIDO · ${o.conversations || k} CONVERSACIONES` : t < 0.62 ? `TRIANGULANDO · ${k} ECOS SIN PROYECTO` : "SEÑAL ADQUIRIDA · POSIBLE PROYECTO",
              16, h - 22, t < 0.62 ? G : O, seg(t, 0.03, 0.1) * (1 - seg(t, 0.92, 1)), 10);
      }, { at: 0.8, ms: readMs(1) });                       // «SEÑAL ADQUIRIDA · POSIBLE PROYECTO» locked on
    });
  }

  /* ---------- SYSTEM WAKE ---------- */
  /* Figma F8 «WAKE · W0–W3»: W0 a phosphor line in an opaque band · W1 the line extends, ticks and counter ·
     W2 the modules materialise from the line (each one scanned once) · W3 «SISTEMA LISTO», light drops to LOW. */
  function wake() {
    return exclusive(async () => {
      if (reduced()) { await card({ title: "Sistema listo", tone: "g" }); return; }
      await ready();
      const mods = [...document.querySelectorAll(".mod")].filter((m) => m.offsetParent);
      document.body.classList.add("fx-wake");
      let shown = false;
      await run(1150, (ctx, t, s) => {
        const { w, h } = s, cy = h / 2, half = Math.max(14, (w * 0.44) * out3(seg(t, 0.06, 0.34)));
        // W0–W1 a full black stage (as in the prototype); from W2 it narrows to a band and the modules appear around it
        const band = h + (Math.min(h, 120) - h) * inout(seg(t, 0.36, 0.52));
        openStage(ctx, w, h, out3(seg(t, 0, 0.05)) * (1 - inout(seg(t, 0.84, 0.97))), band);
        const p = new Path2D(); p.moveTo(w / 2 - half, cy); p.lineTo(w / 2 + half, cy);
        glowStroke(ctx, p, G, 1 - seg(t, 0.72, 0.9), 2, 1.6);
        const tk = seg(t, 0.14, 0.3) * (1 - seg(t, 0.72, 0.9)), tp = new Path2D();
        for (let i = -12; i <= 12; i++) { const x = w / 2 + i * (half / 12); tp.moveTo(x, cy - (i % 4 ? 4 : 9)); tp.lineTo(x, cy + (i % 4 ? 4 : 9)); }
        glowStroke(ctx, tp, G, 0.75 * tk, 0, 1);
        const cal = Math.round(100 * seg(t, 0.12, 0.42));
        label(ctx, `CALIBRANDO · ${String(cal).padStart(3, "0")}`, w / 2 - half, cy - 24, G, tk, 9, { blur: 6 });
        const k = Math.min(mods.length, Math.round(mods.length * seg(t, 0.4, 0.66)));
        label(ctx, `MÓDULOS · ${k}/${mods.length}`, w / 2 + half, cy + 26, CY, seg(t, 0.38, 0.44) * (1 - seg(t, 0.72, 0.84)), 9, { align: "right", blur: 4 });
        if (!shown && t > 0.38) {                      // W2: the modules open from the line, one after another
          shown = true;
          mods.forEach((m, i) => { m.style.transitionDelay = `${i * 60}ms`; });
          document.body.classList.add("fx-waking");
          document.body.classList.remove("fx-wake");
        }
        label(ctx, "SISTEMA LISTO", w / 2, cy, G, seg(t, 0.66, 0.74) * (1 - seg(t, 0.86, 0.95)), 16,
              { align: "center", family: '"Space Grotesk", sans-serif', weight: 700, spacing: "0.08em", blur: 14, core: "210,255,220" });
      }, { at: 0.76, ms: readMs(1) });                      // «SISTEMA LISTO»
      mods.forEach((m) => { m.style.transitionDelay = ""; });
      document.body.classList.remove("fx-wake", "fx-waking");
    });
  }

  /* ---------- LEVEL 2 · DAILY REWARD: important / linked task, short sequence (~0.85 s) ----------
     Drawn inside the modules only, on the row the task occupied. Never claims project progress. */
  function flashBox(rect, cls, ms) {               // reduced motion: a state change + glow, no movement
    const b = document.createElement("div");
    b.className = "fx-flash " + cls;
    Object.assign(b.style, { left: rect.left + "px", top: rect.top + "px", width: rect.width + "px", height: rect.height + "px" });
    document.body.append(b);
    setTimeout(() => b.remove(), ms);
  }
  function taskReward(o) {
    return exclusive(async () => {
      const R = o.rect;
      if (!R) return;
      if (reduced()) { flashBox(R, "fx-flash-g", 600); await card({ within: R, title: o.label || "Tarea resuelta", tone: o.emblem !== undefined ? "o" : "g" }); return; }
      await ready();
      const img = o.badge ? Emblems.badgeImage(o.badge, 32)
        : o.emblem !== undefined ? Emblems.image(o.emblem, 96, { ink: "#EBF6EE", acc: "#FF8B2B" }) : null;
      if (img) await new Promise((r) => { if (img.complete) r(); else { img.onload = r; img.onerror = r; } });
      await run(850, (ctx, t, s) => {
        clipToModules(ctx);
        const cy = R.top + R.height / 2, x0 = R.left + 24;
        // 1. confirmation ring from the check box
        const rr = 6 + 70 * out3(seg(s.live, 0, 0.4)), ra = 1 - seg(s.live, 0.1, 0.5);
        const ring0 = new Path2D(); ring0.arc(x0, cy, rr, 0, Math.PI * 2);
        glowStroke(ctx, ring0, G, ra, 2, 1.5);
        // 2. a signal trace runs along the row and spikes once (the task resolved)
        const tr = seg(s.live, 0.05, 0.6), head = R.left + R.width * out3(tr), p = new Path2D();
        p.moveTo(R.left, cy);
        for (let x = R.left; x <= head; x += 3) {
          const d = x - (R.left + R.width * 0.38);
          p.lineTo(x, cy - (Math.abs(d) < 18 ? (18 - Math.abs(d)) * (d < 0 ? 0.9 : -0.6) : 0));
        }
        glowStroke(ctx, p, G, 1 - seg(s.live, 0.7, 0.95), 2, 1.4);
        // 3. the project's emblem (or the important mark) lights up at the right, inside a turning wire ring
        const ex = R.right - 34, k = out3(seg(t, 0.2, 0.45)) * (1 - seg(t, 0.8, 1));
        if (k > 0.01) {
          drawLayers(ctx, ring(ex, cy, 22 * k + 4, 0, 0.4 + s.live * 5, 1.1), O, k, 1, 1.2);
          if (img && img.naturalWidth) {
            ctx.save(); ctx.globalAlpha = k; ctx.drawImage(img, ex - 12 * k, cy - 12 * k, 24 * k, 24 * k);
            ctx.globalCompositeOperation = "lighter"; ctx.globalAlpha = 0.5 * k; ctx.drawImage(img, ex - 12 * k, cy - 12 * k, 24 * k, 24 * k); ctx.restore();
          } else {
            const dmd = new Path2D(); dmd.moveTo(ex, cy - 9 * k); dmd.lineTo(ex + 9 * k, cy); dmd.lineTo(ex, cy + 9 * k); dmd.lineTo(ex - 9 * k, cy); dmd.closePath();
            ctx.save(); ctx.globalCompositeOperation = "lighter"; ctx.fillStyle = `rgba(${O},${k})`; ctx.shadowColor = `rgba(${O},.9)`; ctx.shadowBlur = 14; ctx.fill(dmd); ctx.restore();
          }
        }
        label(ctx, o.label || "TAREA RESUELTA", R.left + 52, R.top + 10, o.emblem !== undefined ? O : G, seg(t, 0.15, 0.3) * (1 - seg(t, 0.82, 1)), 9, { blur: 6 });
      }, { at: 0.5, ms: readMs(1) });                       // the reward message
    });
  }

  /* ---------- LEVEL 2 strong · DÍA DESPEJADO: the last pending task of the day (~2.3 s) ----------
     The strongest everyday reward, in the same machine language as the seal: the queue of the day collapses,
     the desk dims around the tasks module, a closed instrument is built (sphere, floor, full dial), an orange
     ring locks with a burst, a check is drawn and «DÍA DESPEJADO» is named. It never claims project progress.
     It always plays when the queue empties (queued behind any running event, never dropped). */
  function dayClear(o) {
    return exclusive(async () => {
      const mod = o.module;
      if (!mod) return;
      const M = mod.getBoundingClientRect();
      const n = Math.max(1, o.count || 1), resolved = `COLA VACÍA · ${n} RESUELTA${n === 1 ? "" : "S"} HOY`;
      mod.classList.add("day-clear");
      setTimeout(() => mod.classList.remove("day-clear"), 2600);
      if (reduced()) { await card({ within: M, check: true, kicker: "TAREAS DE HOY", title: "Día despejado", sub: resolved, tone: "g" }); return; }
      await ready();
      const lines = Math.min(9, Math.max(4, n + 2));
      const U = Math.min(M.width, M.height);
      const r = Math.max(46, Math.min(U * 0.24, 150));
      const cx = M.left + M.width / 2, cy = M.top + Math.min(M.height * 0.42, 70 + r * 2.1);
      const titleSize = Math.max(24, Math.min(44, M.width * 0.085));
      await run(2300, (ctx, t, s) => {
        const { w, h } = s;
        ctx.save(); clipToModules(ctx);
        // the rest of the desk dims (inside the opaque modules only); the tasks module stays lit
        veil(ctx, w, h, 0.72 * (seg(t, 0.08, 0.2) - seg(t, 0.88, 1)), M);
        // the module is locked on
        const bk = out3(seg(t, 0, 0.18)), pad = 30 * (1 - bk) + 2;
        glowStroke(ctx, brackets(M.left - pad + 4, M.top - pad + 4, M.width + 2 * pad - 8, M.height + 2 * pad - 8, 22), G, 1 - seg(t, 0.86, 0.96), 2, 2);
        ctx.beginPath(); ctx.rect(M.left, M.top, M.width, M.height); ctx.clip();
        // the stage inside the module
        ctx.fillStyle = `rgba(5,10,7,${0.86 * seg(t, 0.14, 0.26) * (1 - seg(t, 0.9, 1))})`;
        ctx.fillRect(M.left, M.top, M.width, M.height);
        // 1. the queue: one line per task of the day collapses into the centre
        for (let i = 0; i < lines; i++) {
          const y0 = M.top + 84 + i * Math.min(42, (M.height - 120) / lines);
          const c = out3(seg(t, 0.03 * i, 0.26 + 0.03 * i)), y = y0 + (cy - y0) * c;
          const half = (M.width * 0.44) * (1 - c) + 2, q = new Path2D();
          q.moveTo(cx - half, y); q.lineTo(cx + half, y);
          glowStroke(ctx, q, G, (1 - seg(t, 0.34, 0.46)) * 0.95, 1, 1.5);
        }
        // 2. the closed instrument
        const k = out3(seg(t, 0.3, 0.5)) * (1 - inout(seg(t, 0.88, 0.98)));
        const ry = 0.4 + s.live * 3.2;
        if (k > 0.01) {
          glowStroke(ctx, floor(cx, cy, 0.4 + s.live * 0.5, 0.5, r * 3.2, r * 0.32, r * 1.15), ST, 0.8 * k, 0, 1);
          drawLayers(ctx, sphere(cx, cy, r * k, ry, 0.38, 8, 12), G, 0.9 * k, 1, 1.1);
          for (let i = 0; i < 3; i++) {
            const ap = seg(t, 0.38 + i * 0.05, 0.5 + i * 0.05);
            if (ap > 0) drawLayers(ctx, ring(cx, cy, r * k * (1.22 + i * 0.1), (i - 1) * r * 0.32, ry * 0.5, 0.95, ap), G, 0.75 * k, 1, 1.1);
          }
          const ticks = Math.max(24, n * 4);
          dial(ctx, cx, cy, r * 1.78, ticks, Math.round(ticks * seg(t, 0.36, 0.6)), false, k);
          // 3. lock: the orange ring snaps around the sphere
          const lock = out3(seg(t, 0.58, 0.66));
          if (lock > 0) drawLayers(ctx, ring(cx, cy, r * (1.62 - 0.16 * lock), 0, 0.1, 1.22), O, lock * k, 2, 2.8);
          // 4. the check is drawn in the core
          const ck = out3(seg(t, 0.6, 0.74));
          if (ck > 0) {
            ctx.save(); ctx.globalCompositeOperation = "lighter";
            const pl = ctx.createRadialGradient(cx, cy, 0, cx, cy, r * 0.62);
            pl.addColorStop(0, `rgba(${G},${0.28 * k})`); pl.addColorStop(1, `rgba(${G},0)`);
            ctx.fillStyle = pl; ctx.beginPath(); ctx.arc(cx, cy, r * 0.62, 0, Math.PI * 2); ctx.fill(); ctx.restore();
            check(ctx, cx, cy, r * 0.7, ck, T1, Math.max(3, r * 0.05));
          }
          label(ctx, `COLA · ${String(n).padStart(2, "0")}/${String(n).padStart(2, "0")} · ROT ${String(Math.round((ry * 57.3) % 360)).padStart(3, "0")}° · CERRADA`,
                M.left + 14, M.bottom - 16, CY, 0.9 * k, 9, { blur: 4 });
        }
        // HIGH flash + burst (≤ 300 ms)
        const fl = seg(s.live, 0.58, 0.62) - seg(s.live, 0.62, 0.8);   // transients on live time (end during the hold)
        if (fl > 0) {
          const gr = ctx.createRadialGradient(cx, cy, 0, cx, cy, Math.max(M.width, M.height) * 0.75);
          gr.addColorStop(0, `rgba(${G},${0.3 * fl})`); gr.addColorStop(1, `rgba(${G},0)`);
          ctx.save(); ctx.globalCompositeOperation = "lighter"; ctx.fillStyle = gr; ctx.fillRect(M.left, M.top, M.width, M.height); ctx.restore();
        }
        if (s.live > 0.58 && s.live < 0.86) { burst(ctx, cx, cy, r * 1.5, seg(s.live, 0.58, 0.86), G, 24, 1); burst(ctx, cx, cy, r * 1.9, seg(s.live, 0.62, 0.86), O, 12, 0.8); }
        // 5. the day is named
        const la = out3(seg(t, 0.64, 0.74)) * (1 - seg(t, 0.92, 1));
        const ty = Math.min(M.bottom - 70, cy + r * 1.78 + 26 + titleSize / 2);
        label(ctx, "DÍA DESPEJADO", cx, ty + (1 - la) * 10, G, la, titleSize,
              { align: "center", family: '"Space Grotesk", sans-serif', weight: 700, spacing: "0.03em", blur: 22, core: "220,255,228" });
        label(ctx, resolved, cx, ty + titleSize * 0.5 + 18, T1, la * 0.95, 10, { align: "center", blur: 4 });
        label(ctx, "TAREAS DE HOY · CERRADAS", cx, M.top + 50, G, seg(t, 0.06, 0.14) * (1 - seg(t, 0.6, 0.66)), 10, { align: "center" });
        ctx.restore();
      }, { at: 0.76, ms: readMs(2) });                      // «DÍA DESPEJADO» + «COLA VACÍA · N RESUELTAS HOY»
    }, true);
  }

  return { seal, phase, detect, wake, taskReward, dayClear, restamp, timeline, readMs, isBusy: () => !!busy };
})();
