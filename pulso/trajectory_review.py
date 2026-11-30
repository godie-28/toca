"""Trajectory prototype, round 2: one normalized event model, two models of the route to the next milestone
(A «camino de hitos», B «distancia pendiente»). Round 1's four variants were discarded as the main visual language.

This is an evaluation surface, not product state. It only *reads*: the ground truth table, the stored
ChatGPT project events and the synthetic fixtures. Nothing here is written to the database.

Normalized event (the only input every variant receives):
  id            stable id ("gt:<project>:<kind>:<seq>", "chatgpt:<row id>", "syn:<fixture>:<n>")
  order         global presentation order (1..n); never a date
  step          events that happened together share a step (sequential clusters only)
  cluster       cluster id; a cluster is either "sequential" (order known) or "interleave_unknown"
                (each kind keeps its own documented order, but how kinds interleave is unknown)
  type          milestone | progress | scope_increase | scope_reduction | scope_change | blocker | unblocked | activity
  effect        closer | farther | none | unknown | reached   (relative to the current committed milestone)
  status        confirmed | probable | provisional | inferred | synthetic
  chronology    ordered (explicit order) | listed (list order, interleaving unknown) | dated | relative (synthetic
                day offsets) | unknown
  phase         index of the milestone phase the event belongs to, or None when it cannot be placed
  provenance    where it comes from (source file + version + section + item, ChatGPT reference, or "synthetic")

Rules: real events never get dates they do not have (a ground truth event has date None); synthetic fixtures
are flagged and never touch real projects; no model outputs a percentage or a numeric position for display
(the relative lengths below are layout values for the renderer, never shown).
"""
import json
from pathlib import Path

from . import ground_truth, projects as projects_mod, timeutil

FIXTURES_FILE = Path(__file__).resolve().parent / "data" / "trajectory_fixtures_synthetic.json"
VARIANTS = ("milestone_route", "remaining_distance")
VARIANT_LABELS = {"milestone_route": "A · Camino de hitos", "remaining_distance": "B · Distancia pendiente"}
ROUND2_FIXTURES = ("progreso-y-alcance-mismo-paso", "reduccion-alcance", "estancamiento-largo", "hito-nueva-etapa")
ROUTE_STEP = 0.75      # each moving event scales the pending stretch by this factor (layout only; never reaches zero)
EFFECT = {"progress": "closer", "scope_reduction": "closer", "scope_increase": "farther", "scope_change": "unknown",
          "blocker": "none", "unblocked": "none", "activity": "none", "milestone": "reached"}
STEP = {"closer": 1, "farther": -1}
TYPE_LABELS = {"milestone": "Hito alcanzado", "progress": "Avance", "scope_increase": "Alcance aumentó",
               "scope_reduction": "Alcance se redujo", "scope_change": "Cambio de alcance (efecto sin clasificar)",
               "blocker": "Bloqueo", "unblocked": "Bloqueo resuelto", "activity": "Actividad sin progreso"}
STATUS_LABELS = {"confirmed": "confirmado", "probable": "probable", "provisional": "provisional",
                 "inferred": "inferido de ChatGPT", "synthetic": "sintético"}
CHRONOLOGY_LABELS = {
    "ordered": "orden explícito en la fuente (sin fecha)",
    "listed": "orden de la lista de la fuente; cómo se intercala con hitos y alcance es desconocido (sin fecha)",
    "dated": "fecha de la conversación de ChatGPT",
    "relative": "día relativo de un caso sintético",
    "unknown": "orden desconocido",
}
DIRECTION_LABELS = {"closer": "Se acerca", "farther": "Se aleja", "stable": "Estable",
                    "unknown": "Sin suficiente evidencia", "milestone": "Hito alcanzado"}
GAP_DAYS = 14          # a quiet stretch at least this long is drawn as a gap (dated/synthetic only)
STALL_STEPS = 3        # this many activity-only steps after the last movement reads as "stalled"
STALL_DAYS = 30
CHATGPT_TYPES = {"progress": "progress", "scope_increase": "scope_increase", "scope_reduction": "scope_reduction",
                 "blocker": "blocker"}


# ---------------------------------------------------------------- normalized histories

def _classify_scope_change(text):
    """Literal wording only: «Se añadió…» is an added commitment. Anything else stays unclassified."""
    if text.startswith("Se añadió"):
        return "scope_increase", "derivado del texto literal («Se añadió…»)"
    return "scope_change", "el texto no dice si amplía o reduce el alcance: sin clasificar"


def real_history(conn, project: dict) -> dict:
    """Ground truth (+ later dated ChatGPT events) of one real project as a normalized history. Read-only."""
    items = ground_truth.for_project(conn, project["id"])
    known = [i for i in items if i["certainty"] != "unknown"]
    known_on = max((i["known_on"] for i in items), default=None)
    sub = next((i for i in known if i["kind"] == "subtitle"), None)
    events, clusters = [], []
    gt_ids = []

    def gt_event(it, type_, chronology, section, extra=None):
        ev = {"id": f"gt:{project['id']}:{it['kind']}:{it['seq']}", "type": type_, "text": it["text"],
              "status": it["certainty"], "chronology": chronology, "date": it["event_date"], "t": None,
              "synthetic": False, "cluster": "documented", "step": None,
              "provenance": {"source": "ground_truth", "ref": it["source_ref"], "version": it["source_version"],
                             "known_on": it["known_on"], "section": section, "item": it["seq"]}}
        ev.update(extra or {})
        events.append(ev)
        gt_ids.append(ev["id"])

    by = lambda k: sorted((i for i in known if i["kind"] == k), key=lambda i: i["seq"])
    for it in by("milestone_reached"):
        gt_event(it, "milestone", "ordered", "Hitos alcanzados")
    for it in by("progress"):
        gt_event(it, "progress", "listed", "Progreso ya conseguido")
    for it in by("scope_change"):
        type_, basis = _classify_scope_change(it["text"])
        gt_event(it, type_, "listed", "Cambios de alcance ya decididos", {"effect_basis": basis})
    if gt_ids:
        clusters.append({"id": "documented", "kind": "interleave_unknown", "event_ids": list(gt_ids),
                         "label": f"Documentado en el ground truth (cierto al {known_on})",
                         "note": "Cada tipo conserva el orden de la fuente (los hitos están numerados). La fuente no "
                                 "da fechas ni dice cómo se intercalan avances, cambios de alcance e hitos."})

    # Dated ChatGPT evidence after the ground truth's date complements it (stored projections, read-only).
    rows = conn.execute("SELECT id, day, type, text, reference FROM project_events WHERE project_id=? AND day>? "
                        "ORDER BY day, id", (project["id"], known_on or "")).fetchall()
    seen, later = set(), []
    for r in rows:
        if r["type"] not in CHATGPT_TYPES or (r["day"], r["type"], r["text"]) in seen:
            continue
        seen.add((r["day"], r["type"], r["text"]))
        later.append({"id": f"chatgpt:{r['id']}", "type": CHATGPT_TYPES[r["type"]], "text": r["text"],
                      "status": "inferred", "chronology": "dated", "date": r["day"], "t": None, "synthetic": False,
                      "cluster": "chatgpt", "step": r["day"],
                      "provenance": {"source": "chatgpt", "reference": r["reference"], "day": r["day"]}})
    if later:
        events += later
        clusters.append({"id": "chatgpt", "kind": "sequential", "event_ids": [e["id"] for e in later],
                         "label": "Inferido de ChatGPT (con fecha)", "note": "Propuestas automáticas, a confirmar."})

    targets = [{"text": i["text"], "certainty": i["certainty"], "source": "ground_truth"} for i in by("milestone_current")]
    nxt = [{"text": i["text"], "certainty": i["certainty"], "source": "ground_truth"} for i in by("milestone_next")]
    unknown = [ground_truth.LABELS[i["kind"]] for i in items if i["certainty"] == "unknown"]
    return _finish({
        "key": f"real:{project['id']}", "name": project["name"], "synthetic": False,
        "kind_label": "Real · ground truth" + (" + ChatGPT" if later else ""),
        "subtitle": sub and {"text": sub["text"], "certainty": sub["certainty"]},
        "description": None, "known_on": known_on, "events": events, "clusters": clusters,
        "current_target": targets[0] if targets else None, "next_target": nxt[0] if nxt else None,
        "unknown": unknown,
        "chronology_note": ("Sin fechas por evento: se respeta el orden de la fuente y se muestra en bloque lo que no "
                            "se puede ordenar." if gt_ids else "Sin eventos documentados."),
    })


def load_fixtures(path: Path = FIXTURES_FILE) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("synthetic") is not True:
        raise ValueError("synthetic fixtures file must declare synthetic: true")
    return data


def synthetic_history(fx: dict) -> dict:
    events, seq_ids, unordered_ids = [], [], []
    n = 0
    for step in fx["steps"]:
        for e in step["events"]:
            n += 1
            ev = {"id": f"syn:{fx['key']}:{n}", "type": e["type"], "text": e["text"], "status": "synthetic",
                  "certainty": e.get("certainty", "confirmed"), "date": None, "t": step.get("t"),
                  "chronology": "relative" if step.get("t") is not None else "unknown", "synthetic": True,
                  "cluster": "synthetic" if step.get("t") is not None else "unordered",
                  "step": step.get("t"), "provenance": {"source": "synthetic", "fixture": fx["key"],
                                                        "file": FIXTURES_FILE.name}}
            events.append(ev)
            (seq_ids if step.get("t") is not None else unordered_ids).append(ev["id"])
    clusters = []
    if unordered_ids:
        clusters.append({"id": "unordered", "kind": "interleave_unknown", "event_ids": unordered_ids,
                         "label": "Orden desconocido (sintético)", "note": "Eventos sin momento conocido."})
    if seq_ids:
        clusters.append({"id": "synthetic", "kind": "sequential", "event_ids": seq_ids,
                         "label": "Secuencia sintética", "note": "Días relativos de un caso inventado para probar."})
    targets = fx.get("targets") or []
    return _finish({
        "key": f"syn:{fx['key']}", "name": fx["name"], "synthetic": True, "kind_label": "SINTÉTICO",
        "subtitle": None, "description": fx["description"], "known_on": None, "events": events,
        "clusters": clusters, "targets": targets,
        "current_target": None, "next_target": None, "unknown": [],
        "chronology_note": "Caso sintético: días relativos inventados para probar la representación.",
        "expect": fx.get("expect"),
    })


def _finish(h: dict) -> dict:
    """Order, steps, phases, gaps and the shared reading (summary) of a history."""
    order = {}
    for c in h["clusters"]:
        for eid in c["event_ids"]:
            order[eid] = len(order) + 1
    for e in h["events"]:
        e["order"] = order[e["id"]]
        e["effect"] = EFFECT[e["type"]]
        e.setdefault("effect_basis", None)
        e["type_label"] = TYPE_LABELS[e["type"]]
        e["status_label"] = STATUS_LABELS[e["status"]]
        e["chronology_label"] = CHRONOLOGY_LABELS[e["chronology"]]
    h["events"].sort(key=lambda e: e["order"])
    by_id = {e["id"]: e for e in h["events"]}

    # Steps inside sequential clusters (same step value = happened together).
    for c in h["clusters"]:
        steps = []
        if c["kind"] == "sequential":
            for eid in c["event_ids"]:
                key = by_id[eid]["step"]
                if not steps or steps[-1]["key"] != key:
                    steps.append({"key": key, "event_ids": []})
                steps[-1]["event_ids"].append(eid)
        c["steps"] = steps

    # Phases: an ordered milestone closes a phase. Events in an interleave_unknown cluster cannot be placed
    # in a phase (except the milestones themselves, whose order is explicit).
    milestones = [e for e in h["events"] if e["type"] == "milestone"]
    phase = 0
    for c in h["clusters"]:
        if c["kind"] == "interleave_unknown":
            for eid in c["event_ids"]:
                e = by_id[eid]
                if e["type"] == "milestone":
                    e["phase"] = phase
                    phase += 1
                else:
                    e["phase"] = None
        else:
            for s in c["steps"]:
                for eid in s["event_ids"]:
                    by_id[eid]["phase"] = phase
                if any(by_id[eid]["type"] == "milestone" for eid in s["event_ids"]):
                    phase += 1
    h["current_phase"] = phase
    targets = h.pop("targets", None)
    if targets is not None:   # synthetic: targets listed in order
        h["phase_targets"] = [{"text": t, "certainty": "synthetic", "source": "synthetic"} for t in targets]
        h["current_target"] = h["phase_targets"][phase] if phase < len(targets) else None
        h["next_target"] = h["phase_targets"][phase + 1] if phase + 1 < len(targets) else None
    else:
        h["phase_targets"] = [{"text": m["text"], "certainty": m["status"], "source": "ground_truth"} for m in milestones]
        h["phase_targets"] += [t for t in (h["current_target"], h["next_target"]) if t]

    h["gaps"] = _gaps(h, by_id)
    h["summary"] = _summary(h, by_id)
    return h


def _when(e):
    if e["t"] is not None:
        return e["t"]
    if e["date"]:
        return timeutil.days_between("2000-01-01", e["date"])
    return None


def _gaps(h, by_id):
    out = []
    for c in h["clusters"]:
        for a, b in zip(c["steps"], c["steps"][1:]):
            ta, tb = _when(by_id[a["event_ids"][0]]), _when(by_id[b["event_ids"][0]])
            if ta is not None and tb is not None and tb - ta >= GAP_DAYS:
                out.append({"after": a["event_ids"][-1], "before": b["event_ids"][0], "days": tb - ta})
    return out


def _net(events):
    return sum(STEP.get(e["effect"], 0) for e in events)


def _summary(h, by_id):
    """The comprehension answers every variant must make readable (computed once, shared)."""
    seq_steps = [s for c in h["clusters"] if c["kind"] == "sequential" for s in c["steps"]]
    phase = h["current_phase"]
    reached = [e for e in h["events"] if e["type"] == "milestone"]
    in_phase = [[by_id[i] for i in s["event_ids"]] for s in seq_steps
                if by_id[s["event_ids"][0]]["phase"] == phase and not any(by_id[i]["type"] == "milestone" for i in s["event_ids"])]
    latest_step = [by_id[i] for i in seq_steps[-1]["event_ids"]] if seq_steps else []
    latest = {"progress": any(e["type"] == "progress" for e in latest_step),
              "scope_increased": any(e["type"] == "scope_increase" for e in latest_step),
              "scope_reduced": any(e["type"] == "scope_reduction" for e in latest_step),
              "milestone": any(e["type"] == "milestone" for e in latest_step),
              "relative": None}
    if latest_step:
        n = _net(latest_step)
        latest["relative"] = ("closer" if n > 0 else "farther" if n < 0 else
                              "stable" if any(e["effect"] in STEP for e in latest_step) else "none")

    moving_idx = [i for i, st in enumerate(in_phase) if any(e["effect"] in STEP for e in st)]
    blocked = False
    if not moving_idx:
        if reached and not in_phase:
            direction, reason = "milestone", ("Hito alcanzado; la nueva etapa todavía no tiene evidencia propia."
                                              if not h["synthetic"] else "Hito alcanzado; nueva etapa sin eventos todavía.")
        else:
            direction, reason = "unknown", "No hay movimiento ordenado en la etapa actual: no se puede decir si se acerca o se aleja."
    else:
        last = moving_idx[-1]
        trailing = in_phase[last + 1:]
        t_last = _when(in_phase[last][0])
        t_end = _when(in_phase[-1][0])
        open_block = [e for st in in_phase[last:] for e in st if e["type"] in ("blocker", "unblocked")]
        blocked = bool(open_block) and open_block[-1]["type"] == "blocker"
        if len(trailing) >= STALL_STEPS or (t_last is not None and t_end is not None and t_end - t_last >= STALL_DAYS):
            direction, reason = "stable", "Hay actividad, pero sin avance ni cambio de alcance desde hace tiempo (estancado)."
        elif blocked:
            direction, reason = "stable", "Hay un bloqueo sin resolver después del último movimiento."
        else:
            n = _net(in_phase[last])
            direction = "closer" if n > 0 else "farther" if n < 0 else "stable"
            reason = {"closer": "El último paso con movimiento acerca al hito actual.",
                      "farther": "El último paso amplió el alcance comprometido más de lo que avanzó.",
                      "stable": "En el último paso el avance y el aumento de alcance se compensan."}[direction]
    phase_events = [e for st in in_phase for e in st]
    return {
        "direction": direction, "direction_label": DIRECTION_LABELS[direction], "reason": reason, "blocked": blocked,
        "moving": direction in ("closer", "farther") or (direction == "milestone"),
        "progress_happened": any(e["type"] == "progress" for e in h["events"]),
        "scope_increased": any(e["type"] == "scope_increase" for e in h["events"]),
        "scope_reduced": any(e["type"] == "scope_reduction" for e in h["events"]),
        "milestones_reached": len(reached),
        "current_phase": {"progress": sum(e["type"] == "progress" for e in phase_events),
                          "scope_increase": sum(e["type"] == "scope_increase" for e in phase_events),
                          "scope_reduction": sum(e["type"] == "scope_reduction" for e in phase_events)},
        "latest": latest,
        "unplaced": sum(1 for e in h["events"] if e.get("phase") is None),
        "counts": {t: sum(e["type"] == t for e in h["events"]) for t in TYPE_LABELS},
    }


# ---------------------------------------------------------------- round 2: the route to the next milestone

def _walk(h):
    """Yield ("block", cluster, events) for interleave_unknown clusters and ("step", step, events) otherwise."""
    by_id = {e["id"]: e for e in h["events"]}
    for c in h["clusters"]:
        if c["kind"] == "interleave_unknown":
            yield "block", c, [by_id[i] for i in c["event_ids"]]
        else:
            for s in c["steps"]:
                yield "step", s, [by_id[i] for i in s["event_ids"]]


def _plural(n, one, many):
    return f"{n} {one if n == 1 else many}"


def _step_explain(evs, moved):
    p = sum(e["type"] == "progress" for e in evs)
    up = sum(e["type"] == "scope_increase" for e in evs)
    down = sum(e["type"] == "scope_reduction" for e in evs)
    unk = sum(e["type"] == "scope_change" for e in evs)
    parts = []
    if p:
        parts.append(_plural(p, "avance", "avances"))
    if up:
        parts.append(_plural(up, "aumento de alcance", "aumentos de alcance"))
    if down:
        parts.append(_plural(down, "reducción de alcance", "reducciones de alcance"))
    if unk:
        parts.append(_plural(unk, "cambio de alcance sin clasificar", "cambios de alcance sin clasificar"))
    if any(e["type"] == "blocker" for e in evs):
        parts.append("bloqueo")
    if any(e["type"] == "unblocked" for e in evs):
        parts.append("bloqueo resuelto")
    if any(e["type"] == "activity" for e in evs) and not parts:
        parts.append("actividad sin avance")
    result = {"closer": "la distancia se acorta", "farther": "la distancia se alarga",
              "stable": "se compensan: la distancia no cambia", "none": "la distancia no cambia"}[moved]
    return (", ".join(parts) or "sin eventos") + " → " + result


def _leg(index, target):
    return {"index": index, "status": "current", "target": target, "milestone_event": None, "steps": [],
            "event_ids": [], "measured": False}


def route(h):
    """The shared reading of both round-2 models: closed legs (milestones behind), the current leg toward the next
    milestone, and the events that cannot be placed in any leg.

    Inside a leg every moving event changes the pending stretch by the same proportional step (ROUTE_STEP): progress
    moves "you" forward, a committed scope increase pushes the milestone away, a reduction pulls it closer, a milestone
    closes the leg and the next one starts again at the same unmeasured length. `traveled`/`pending` are relative
    layout lengths for the renderer (1.0 = a new leg); they are never shown and are not a measure of work."""
    targets = h["phase_targets"]
    legs = [_leg(0, h["current_target"] if h["current_phase"] == 0 else (targets[0] if targets else None))]
    unplaced = []
    traveled, pending = 0.0, 1.0

    def close(milestone):
        nonlocal traveled, pending
        leg = legs[-1]
        leg.update(status="reached", milestone_event=milestone["id"],
                   target={"text": milestone["text"], "certainty": milestone["status"],
                           "source": "synthetic" if milestone["synthetic"] else "ground_truth"}
                   if not h["synthetic"] else (targets[leg["index"]] if leg["index"] < len(targets) else None))
        i = leg["index"] + 1
        legs.append(_leg(i, h["current_target"] if i == h["current_phase"] else
                         (targets[i] if i < len(targets) else None)))
        traveled, pending = 0.0, 1.0

    for kind, unit, evs in _walk(h):
        if kind == "block":                     # interleaving unknown: milestones close legs, the rest stays unplaced
            for e in evs:
                if e["type"] == "milestone":
                    close(e)
                else:
                    unplaced.append(e["id"])
            continue
        before, t_before = pending, traveled
        for e in sorted(evs, key=lambda e: e["type"] != "progress"):   # progress first: it is travel, scope is not
            if e["type"] == "progress":
                traveled += pending * (1 - ROUTE_STEP)
                pending *= ROUTE_STEP
            elif e["type"] == "scope_reduction":
                pending *= ROUTE_STEP
            elif e["type"] == "scope_increase":
                pending /= ROUTE_STEP
        moving = [e for e in evs if e["effect"] in STEP]
        moved = ("closer" if pending < before - 1e-9 else "farther" if pending > before + 1e-9 else
                 "stable" if moving else "none")
        leg = legs[-1]
        ids = [e["id"] for e in evs if e["type"] != "milestone"]
        if ids:
            leg["steps"].append({"event_ids": ids, "types": sorted({e["type"] for e in evs if e["type"] != "milestone"}),
                                 "moved": moved, "traveled": [round(t_before, 4), round(traveled, 4)],
                                 "pending": [round(before, 4), round(pending, 4)],
                                 "uncertain": any(e["type"] == "scope_change" for e in evs),
                                 "blocked": any(e["type"] == "blocker" for e in evs),
                                 "explain": _step_explain([e for e in evs if e["type"] != "milestone"], moved)})
        leg["event_ids"] += ids
        leg["measured"] = leg["measured"] or bool(moving)
        for e in evs:
            if e["type"] == "milestone":
                close(e)
    legs[-1]["target"] = legs[-1]["target"] or h["current_target"]
    current = legs[-1]
    current["traveled"] = round(traveled, 4)
    current["pending"] = round(pending, 4)
    moving_steps = [s for s in current["steps"] if s["moved"] != "none"]
    current["last_move"] = moving_steps[-1] if moving_steps else None
    return {"legs": legs, "unplaced": unplaced, "next": h["next_target"], "state": _route_state(h, current),
            "explain": _route_explain(h, legs, unplaced)}


STATE_LABELS = {"closer": "se acerca", "farther": "se aleja", "stalled": "detenido", "blocked": "bloqueado",
                "new_leg": "tramo nuevo", "unmeasured": "sin medir"}


def _route_state(h, current):
    s = h["summary"]
    if s["direction"] in ("closer", "farther"):
        key = s["direction"]
    elif s["direction"] == "stable":
        key = "blocked" if s["blocked"] else "stalled"
    elif s["direction"] == "milestone":
        key = "new_leg"
    else:
        key = "unmeasured"
    return {"key": key, "label": STATE_LABELS[key], "reason": s["reason"]}


def _target_text(t):
    if not t:
        return "hito desconocido"
    cert = {"confirmed": "", "synthetic": ""}.get(t["certainty"], f" ({t['certainty']})")
    return f"«{t['text']}»{cert}"


def _route_explain(h, legs, unplaced):
    """Detailed explanation shown on click (never inside the drawing)."""
    lines = []
    reached = [l for l in legs if l["status"] == "reached"]
    current = legs[-1]
    if reached:
        lines.append(f"Detrás: {_plural(len(reached), 'hito alcanzado', 'hitos alcanzados')} — "
                     + "; ".join(_target_text(l["target"]) for l in reached) + ".")
    lines.append(f"Tramo actual: hacia {_target_text(current['target'])}.")
    counts = {t: sum(e["type"] == t for e in h["events"] if e["id"] in set(current["event_ids"]))
              for t in ("progress", "scope_increase", "scope_reduction", "scope_change", "activity", "blocker")}
    if current["measured"]:
        bits = [b for b in (counts["progress"] and _plural(counts["progress"], "avance", "avances"),
                            counts["scope_increase"] and _plural(counts["scope_increase"], "aumento de alcance",
                                                                 "aumentos de alcance"),
                            counts["scope_reduction"] and _plural(counts["scope_reduction"], "reducción de alcance",
                                                                  "reducciones de alcance"),
                            counts["scope_change"] and _plural(counts["scope_change"], "cambio de alcance sin clasificar",
                                                               "cambios de alcance sin clasificar")) if b]
        lines.append("En este tramo: " + ", ".join(bits) + ".")
        lm = current["last_move"]
        lines.append(f"Último cambio: {lm['explain']}.")
    elif reached:
        lines.append("Este tramo todavía no tiene evidencia propia: no se puede decir cuánto queda.")
    else:
        lines.append("No hay eventos ordenados en este tramo: la distancia no se puede medir.")
    s = h["summary"]
    if s["direction"] == "stable":
        lines.append(s["reason"])
    if unplaced:
        lines.append(f"{_plural(len(unplaced), 'evento documentado', 'eventos documentados')} sin situar: la fuente no "
                     "dice entre qué hitos ocurrieron, así que no acortan ni alargan ningún tramo.")
    if h["next_target"]:
        lines.append(f"Después: {_target_text(h['next_target'])}.")
    lines.append("Las longitudes son relativas: cada avance o cambio de alcance mueve el mismo paso proporcional; "
                 "el tamaño real del trabajo es desconocido. Sin porcentajes ni fechas.")
    return lines


def milestone_route(h, r):
    """Model A: the whole route. Milestones behind, you on the current leg, the next milestone ahead."""
    ids = [i for l in r["legs"] for i in l["event_ids"] + ([l["milestone_event"]] if l["milestone_event"] else [])]
    return {"variant": "milestone_route", "legs": r["legs"], "next": r["next"], "unplaced": r["unplaced"],
            "state": r["state"], "event_ids": ids + r["unplaced"]}


def remaining_distance(h, r):
    """Model B: only what is left. The gap between you and the next milestone, and how each step changed it."""
    current = r["legs"][-1]
    closed = [{"target": l["target"], "milestone_event": l["milestone_event"], "event_ids": l["event_ids"]}
              for l in r["legs"][:-1]]
    rows = [{"start": True, "pending": 1.0, "moved": "none", "event_ids": [], "types": [],
             "after_milestone": bool(closed), "explain": "inicio del tramo (longitud sin medir)"}]
    rows += [{"start": False, "pending": s["pending"][1], "before": s["pending"][0], "moved": s["moved"],
              "event_ids": s["event_ids"], "types": s["types"], "uncertain": s["uncertain"], "blocked": s["blocked"],
              "explain": s["explain"]} for s in current["steps"]]
    lm = current.get("last_move")
    ids = [i for c in closed for i in c["event_ids"] + [c["milestone_event"]]] + current["event_ids"]
    return {"variant": "remaining_distance", "closed": closed, "target": current["target"], "next": r["next"],
            "measured": current["measured"], "rows": rows,
            "now": {"pending": current["pending"], "before": lm["pending"][0] if lm else None,
                    "moved": lm["moved"] if lm else "none"},
            "unplaced": r["unplaced"], "state": r["state"], "event_ids": ids + r["unplaced"]}


RENDER = {"milestone_route": milestone_route, "remaining_distance": remaining_distance}


def with_variants(h: dict) -> dict:
    r = route(h)
    return {**h, "route_explain": r["explain"], "variants": {v: RENDER[v](h, r) for v in VARIANTS}}


def review(conn) -> dict:
    """Everything the review page needs. Real projects first (Barrerapp leading), then the round-2 synthetic cases."""
    real = [p for p in projects_mod.list_projects(conn, ["active"]) if not p["is_demo"]]
    real.sort(key=lambda p: (p.get("seed_key") != "barrerapp", p["id"]))
    fx = load_fixtures()
    by_key = {f["key"]: f for f in fx["fixtures"]}
    return {"variants": [{"key": v, "label": VARIANT_LABELS[v]} for v in VARIANTS],
            "real": [with_variants(real_history(conn, p)) for p in real],
            "synthetic": [with_variants(synthetic_history(by_key[k])) for k in ROUND2_FIXTURES],
            "synthetic_note": fx["note"]}
