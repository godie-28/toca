"use strict";
/* Project emblems. Two kinds of key:
   * «ico:NAME» — an icon from the library chosen by the person for that project (iconos.js, Lucide, ISC);
   * an institution key — a drawn emblem registered with Emblems.register (the owner's approved institution marks
     live in emblems_dueno.js, which is private: not published and not in the family edition).
   Anything else draws the neutral split rule. Drawn emblems use a 96-unit grid; each size is its own drawing
   (L ≥ 40 px, M ≥ 28, S ≥ 20, XS below): thicker cuts and fewer details as the emblem gets smaller.
   Colours come from CSS: --emb-ink (silhouette) and --emb-acc (accent; equal to the ink in monochrome). */
const Emblems = (() => {
  const R = (x1, y1, x2, y2) => [[x1, y1], [x2, y1], [x2, y2], [x1, y2]];
  const DM = (cx, cy, r) => [[cx, cy - r], [cx + r, cy], [cx, cy + r], [cx - r, cy]];
  const circ = (cx, cy, r, n = 48) => Array.from({ length: n }, (_, i) => [cx + r * Math.cos(2 * Math.PI * i / n), cy + r * Math.sin(2 * Math.PI * i / n)]);
  const ell = (cx, cy, rx, ry, n = 48) => Array.from({ length: n }, (_, i) => [cx + rx * Math.cos(2 * Math.PI * i / n), cy + ry * Math.sin(2 * Math.PI * i / n)]);
  const rot = (pts, deg, cx = 48, cy = 48) => {
    const a = deg * Math.PI / 180, c = Math.cos(a), s = Math.sin(a);
    return pts.map(([x, y]) => [cx + (x - cx) * c - (y - cy) * s, cy + (x - cx) * s + (y - cy) * c]);
  };
  const arm = (ang, r0, r1, w, cx = 48, cy = 48) => {
    const a = ang * Math.PI / 180, dx = Math.cos(a), dy = Math.sin(a), nx = -dy * w / 2, ny = dx * w / 2;
    const p0 = [cx + dx * r0, cy + dy * r0], p1 = [cx + dx * r1, cy + dy * r1];
    return [[p0[0] + nx, p0[1] + ny], [p1[0] + nx, p1[1] + ny], [p1[0] - nx, p1[1] - ny], [p0[0] - nx, p0[1] - ny]];
  };

  const SPECS = {
    none: (sz) => {                      // no confirmed institution: a split rule, never an invented emblem
      const t = sz === "XS" ? 12 : 8;
      return { ink: [{ add: [R(12, 48 - t / 2, 40, 48 + t / 2)] }, { add: [R(56, 48 - t / 2, 84, 48 + t / 2)] }], acc: [] };
    },
  };
  const NAMES = { none: "Sin emblema" };
  /* Another drawn emblem (key, (size) → {ink, acc}, name). Used by the owner's private file. */
  function register(key, spec, name) { SPECS[key] = spec; if (name) NAMES[key] = name; }
  const isIcon = (key) => typeof key === "string" && key.startsWith("ico:");
  const iconMarkup = (key, px, colors) => {
    const name = key.slice(4);
    if (typeof icono !== "function" || !ICONOS[name]) return null;
    const svg = icono(name, px);
    // the line icon takes the ink colour through «color» (works with CSS variables and in a data: image)
    return colors && colors.ink ? svg.replace("<svg ", `<svg style="color:${colors.ink}" `) : svg;
  };

  const sizeFor = (px) => (px >= 40 ? "L" : px >= 28 ? "M" : px >= 20 ? "S" : "XS");
  const d = (p) => "M" + p.map((q) => q[0].toFixed(2) + " " + q[1].toFixed(2)).join("L") + "Z";
  let uid = 0;

  /* SVG markup. colors: {ink, acc} (CSS values); default: CSS variables. */
  function markup(key, px, colors = {}) {
    if (isIcon(key)) { const m = iconMarkup(key, px, colors); if (m) return m; key = "none"; }
    const spec = (SPECS[key] || SPECS.none)(sizeFor(px));
    const ink = colors.ink || "var(--emb-ink, #EBF6EE)", acc = colors.acc || "var(--emb-acc, #FF8B2B)";
    let defs = "", body = "";
    const layer = (ops, fill, role) => {
      for (const o of ops) {
        if (o.sub && o.sub.length) {
          const id = "emb" + (++uid);
          defs += `<mask id="${id}" maskUnits="userSpaceOnUse" x="0" y="0" width="96" height="96"><rect width="96" height="96" fill="#000"/>`
            + o.add.map((p) => `<path d="${d(p)}" fill="#fff"/>`).join("") + o.sub.map((p) => `<path d="${d(p)}" fill="#000"/>`).join("") + "</mask>";
          body += `<rect class="${role}" width="96" height="96" fill="${fill}" mask="url(#${id})"/>`;
        } else {
          body += o.add.map((p) => `<path class="${role}" d="${d(p)}" fill="${fill}"/>`).join("");
        }
      }
    };
    layer(spec.ink, ink, "silueta");
    layer(spec.acc, acc, "acento");
    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 96 96" width="${px}" height="${px}" aria-hidden="true">`
      + (defs ? `<defs>${defs}</defs>` : "") + body + "</svg>";
  }

  /* A DOM element: <span class="emblem e-KEY">svg</span> */
  function element(key, px, label) {
    const k = SPECS[key] || isIcon(key) ? key : "none";
    const box = document.createElement("span");
    box.className = `emblem e-${isIcon(k) ? "ico" : k}`;
    box.style.width = box.style.height = px + "px";
    box.innerHTML = markup(k, px);
    if (label) { box.setAttribute("role", "img"); box.setAttribute("aria-label", label); }
    return box;
  }

  /* An Image for canvas events (explicit colours; CSS variables do not reach a data URL). */
  function image(key, px, colors) {
    const img = new Image();
    let svg = markup(SPECS[key] || isIcon(key) ? key : "none", px, colors);
    if (isIcon(key) && !/xmlns=/.test(svg)) svg = svg.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ');
    img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg);
    return img;
  }

  /* Owner badges (uploaded SVG/PNG copied into Barrerapp's storage). Always an <img>: an SVG shown as an image
     can never run anything. PNG: the smallest prepared size that covers px × devicePixelRatio. */
  function badgeSrc(b, px) {
    if (b.kind === "svg") return b.base + "mark.svg";
    const need = px * Math.min(2, window.devicePixelRatio || 1);
    const size = (b.sizes || []).find((s) => s >= need) || (b.sizes || []).slice(-1)[0];
    return b.base + (size ? `px${size}.png` : "original.png");
  }
  function badgeElement(b, px, label) {
    const box = document.createElement("span");
    box.className = "emblem e-badge";
    box.style.width = box.style.height = px + "px";
    const img = document.createElement("img");
    img.src = badgeSrc(b, px); img.alt = ""; img.draggable = false; img.decoding = "async";
    box.append(img);
    if (label) { box.setAttribute("role", "img"); box.setAttribute("aria-label", label); }
    return box;
  }
  /* The mark of a project entry: its badge (own or institutional) or the approved emblem / placeholder. */
  function of(p, px, label) {
    if (p && p.badge) return badgeElement(p.badge, px, label);
    if (p && p.emblem) return element(p.emblem, px, label);           // chosen by the person for this project
    return element(p && p.institution && p.institution.key, px, label);
  }
  function badgeImage(b, px) { const img = new Image(); img.src = badgeSrc(b, px); return img; }

  return { element, image, markup, sizeFor, of, badgeElement, badgeImage, register, isIcon, NAMES,
           get KEYS() { return Object.keys(SPECS); }, geo: { R, DM, circ, ell, rot, arm } };
})();
