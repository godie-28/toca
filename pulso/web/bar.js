"use strict";
/* Shared readings for the widget and the full view.

   progressBar(b): current progress = resolved / committed scope today (progress.py). A snapshot, not a
   history. Calibrated cells; the green fill is the only lit part (glow MEDIUM). The orange mark is the
   committed limit. A rounded percentage appears only when every step is confirmed (b.percent).
   The three non-readings never draw a fill and never look like 0:
     unmeasured  «SIN MEDIR»      open scope known, nothing resolved measured against it (dashed track + limit)
     unknown     «DESCONOCIDO ?»  evidence without a known scope (dashed track, no limit)
     no_evidence «SIN EVIDENCIA»  nothing at all yet (faint dotted line)

   pulseReading(p): the daily pulse as a system reading (shape first, colour second), separate from the bar. */
const READING_LABEL = { unmeasured: "Sin medir", unknown: "Desconocido ?", no_evidence: "Sin evidencia" };

function progressBar(b, cls) {
  const box = document.createElement("span");
  const known = b && b.state === "known";
  const reading = known ? "measured" : (b && b.reading) || "unknown";
  box.className = `pbar r-${reading} ${known ? "c-" + b.confidence : "unknown"}${cls ? " " + cls : ""}`;
  box.title = !known ? `Progreso: ${READING_LABEL[reading] || "Desconocido"}`
    : b.percent !== null ? `Progreso actual: ${b.percent} % (confirmado)` : "Progreso actual (estimado)";
  box.setAttribute("role", "img");
  box.setAttribute("aria-label", box.title);
  const track = document.createElement("span");
  track.className = "track";
  box.append(track);
  if (known) {
    const fill = document.createElement("span");
    fill.className = "fill";
    fill.dataset.fraction = String(b.fraction);
    fill.style.width = (Math.round(b.fraction * 1000) / 10) + "%";
    track.append(fill);
  }
  if (known || reading === "unmeasured") {
    const lim = document.createElement("span");
    lim.className = "limit";
    track.append(lim);
  }
  const lab = document.createElement("span");
  lab.className = "plabel";
  lab.textContent = known ? (b.percent !== null ? `${b.percent} %` : "") : READING_LABEL[reading] || "Desconocido";
  if (lab.textContent) box.append(lab);
  return box;
}

/* Snap fills to whole cells (8 px pitch) once the bars are in the layout. One read pass, one write pass. */
function snapBars(root) {
  const fills = [...(root || document).querySelectorAll(".pbar .fill")];
  const widths = fills.map((f) => f.parentNode.clientWidth);
  fills.forEach((f, i) => {
    const cells = Math.floor((widths[i] + 2) / 8);
    if (!cells) return;
    const k = Math.max(1, Math.round(Number(f.dataset.fraction) * cells));
    f.style.width = Math.min(widths[i], k * 8 - 2) + "px";
  });
}

const PULSE = {
  GREEN: { key: "progress", label: "Progreso" },
  YELLOW: { key: "activity", label: "Actividad" },
  ORANGE: { key: "attention", label: "Atención" },
  RED: { key: "stalled", label: "Detenido" },
  NONE: { key: "none", label: "Sin evidencia" },
};
const PULSE_PATH = {
  progress: "M1 11H8V8H14V5H20V2H33",                       // stepped climb: verified progress
  activity: "M1 7C4 3 7 3 9 7S14 11 17 7 22 3 25 7 30 11 33 7", // wave: movement without clear progress
  attention: "M1 8H9L12 2L15 11L18 4L21 8H33",              // irregular spike: risk / needs attention
  blocker: "M1 7H12M22 7H33M14 4L20 10M20 4L14 10",          // cut signal: blocked
  stalled: "M1 7H33",                                        // flat line: no expected movement
  none: "M1 7H33",                                           // dotted (CSS): no evidence
};

function pulseInfo(p) {
  const base = PULSE[p.status] || PULSE.NONE;
  let { key, label } = base;
  if (p.status === "ORANGE" && (p.evidence || []).some((e) => e.type === "blocker")) { key = "blocker"; label = "Bloqueo"; }
  if (p.status === "NONE" && p.ground_truth) label = "Sin pulso diario";
  if (p.stale) label += " · datos atrasados";
  return { key, label };
}

function pulseReading(p, withLabel = true) {
  const { key, label } = pulseInfo(p);
  const box = document.createElement("span");
  box.className = `pulse p-${key}${p.stale ? " stale" : ""}`;
  box.setAttribute("role", "img");
  box.setAttribute("aria-label", "Pulso: " + label);
  box.title = (p.reason || label) + (p.stale ? ` (según datos hasta ${p.as_of})` : "");
  box.innerHTML = `<svg viewBox="0 0 34 14" width="34" height="14" aria-hidden="true"><path d="${PULSE_PATH[key]}"/></svg>`;
  if (withLabel) {
    const l = document.createElement("span");
    l.className = "plab";
    l.textContent = label;
    box.append(l);
  }
  return box;
}

function institutionLabel(p) {
  const i = p.institution || {};
  return i.confirmed ? i.name : i.label || "Sin institución confirmada";
}
