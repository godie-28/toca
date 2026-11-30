"""Current progress bar of a project: a snapshot of today's state, not a history.

    bar = resolved / committed   "of everything we consider necessary today, what part is solved?"

It is not speed, trend, days or a trajectory. History stays in the evidence; this is recomputed.

Unit: one *step*. A milestone is MILESTONE_STEPS steps (= pulse.BASE_SCOPE); each ChatGPT event is one.
  * ground truth: confirmed reached milestones are resolved; the open milestones it lists (current, next,
    unless "unknown") are committed but pending;
  * owner: milestones reached in Barrerapp after the ground truth date are resolved (each one closes an open
    ground-truth milestone if there is one left); the owner's current milestone is pending when no open one
    remains;
  * ChatGPT (inferred), dated after the ground truth and after the last reached milestone: progress +1
    resolved (never closes an open milestone by itself), scope_increase +SCOPE_WEIGHT committed,
    scope_reduction -SCOPE_WEIGHT committed (never below what is resolved).
A scope increase lowers the bar and a reduction raises it; resolved work is never removed.

Reading (what the UI must never confuse):
  measured     known: resolved / committed has a value (bar length; % only when solid)
  unmeasured   open committed scope is known but nothing resolved is measured against it: «sin medir»
  unknown      there is evidence (ground truth, owner or ChatGPT) but no committed scope: «desconocido»
  no_evidence  nothing at all for this project yet: «sin evidencia»
None of the last three is a 0: they draw no fill.

Confidence (no false precision):
  unknown    no committed scope, or nothing resolved measured against it: no fill (never a fake 0)
  estimated  some step is probable/provisional or inferred from ChatGPT: bar length only
  solid      every step is confirmed by the owner or the ground truth: bar + percentage rounded to tens
  * work units (V1): each committed / in progress / done / verified unit is one committed step; done and verified
    are resolved. Proposed units never add scope; discarded ones leave it. Owner decisions, so they count as confirmed.
Independent tasks are never an input; a Today reference completes its work unit, which is (AGENTS.md rules 8, 27).
"""
from . import timeutil

MILESTONE_STEPS = 4
SCOPE_WEIGHT = 2
OPEN_KINDS = ("milestone_current", "milestone_next")
LABELS = {"solid": "Confirmado", "estimated": "Estimado", "unknown": "Desconocido"}
READINGS = {"unmeasured": "Sin medir", "unknown": "Desconocido", "no_evidence": "Sin evidencia"}


def _n(n, one, many):
    return f"{n} {one if n == 1 else many}"


def _distinct(events, kind):
    return len({e["text"] for e in events if e["type"] == kind})


def bar(gt_items: list[dict], owner_milestones: list[dict], events: list[dict], day: str, units: dict | None = None) -> dict:
    known_on = max((i["known_on"] for i in gt_items), default=None)
    gt_reached = [i for i in gt_items if i["kind"] == "milestone_reached" and i["certainty"] == "confirmed"]
    gt_open = [i for i in gt_items if i["kind"] in OPEN_KINDS and i["certainty"] != "unknown"]
    gt_progress = [i for i in gt_items if i["kind"] == "progress" and i["certainty"] != "unknown"]

    after_gt = lambda d: not known_on or d > known_on
    reached_now = [m for m in owner_milestones if m["status"] == "reached" and m["reached_at"]
                   and timeutil.local_day(m["reached_at"]) <= day and after_gt(timeutil.local_day(m["reached_at"]))]
    current = next((m for m in reversed(owner_milestones) if m["status"] == "current"), None)
    open_left = gt_open[min(len(gt_open), len(reached_now)):]
    pending_owner = 1 if current and not open_left else 0

    since = max((m["reached_at"] for m in reached_now), default=0)
    later = [e for e in events if e["day"] <= day and after_gt(e["day"]) and e["ts"] > since]
    progress, up, down = (_distinct(later, k) for k in ("progress", "scope_increase", "scope_reduction"))

    reached = len(gt_reached) + len(reached_now)
    open_steps = len(open_left) + pending_owner
    milestones_resolved = MILESTONE_STEPS * reached
    committed = MILESTONE_STEPS * (reached + open_steps) + SCOPE_WEIGHT * (up - down)
    resolved = milestones_resolved + progress
    if open_steps:
        resolved = min(resolved, max(milestones_resolved, committed - 1))   # progress alone never closes a milestone
    units = units or {}
    wu_done = units.get("done", 0) + units.get("verified", 0)
    wu_open = units.get("committed", 0) + units.get("in_progress", 0)
    committed += wu_done + wu_open
    resolved += wu_done
    committed = max(committed, resolved)

    explain = []
    if reached:
        explain.append(_n(reached, "hito alcanzado y confirmado", "hitos alcanzados y confirmados") + (" (ground truth)" if not reached_now else ""))
    if open_left:
        cert = sorted({i["certainty"] for i in open_left})
        explain.append(_n(len(open_left), "hito abierto", "hitos abiertos") + f" según el ground truth ({', '.join(cert)})")
    if pending_owner:
        explain.append(f"Hito actual confirmado por ti: «{current['title']}»")
    if progress or up or down:
        explain.append(f"Inferido de ChatGPT: {progress} avances, {up} aumentos y {down} reducciones de alcance")
    if wu_done or wu_open:
        explain.append(f"Unidades de trabajo: {wu_done} resueltas de {wu_done + wu_open} comprometidas")

    if not (reached or open_steps or wu_open or wu_done) or (reached == 0 and progress == 0 and wu_done == 0):
        why = ("Sin hitos ni alcance comprometido conocidos." if not (reached or open_steps or wu_open) else
               "Hay alcance abierto, pero nada resuelto medido contra él.")
        if gt_progress and not reached:
            why += (f" El ground truth documenta {_n(len(gt_progress), 'avance', 'avances')}, pero sin hitos alcanzados "
                    "no se pueden medir.")
        if open_steps or wu_open:
            reading = "unmeasured"
        elif gt_items or owner_milestones or later:
            reading = "unknown"
        else:
            reading = "no_evidence"
            why = "Todavía no hay ninguna evidencia de este proyecto (ni ground truth, ni hitos, ni ChatGPT)."
        return {"state": "unknown", "confidence": "unknown", "label": READINGS[reading], "reading": reading,
                "fraction": None, "percent": None, "explain": explain + [why],
                "inputs": _inputs(reached, open_steps, progress, up, down, wu_done, wu_open)}

    solid = (all(i["certainty"] == "confirmed" for i in open_left) and not (progress or up or down))
    confidence = "solid" if solid else "estimated"
    fraction = resolved / committed
    return {"state": "known", "confidence": confidence, "label": LABELS[confidence], "reading": "measured",
            "fraction": round(fraction, 3), "percent": int(round(fraction * 10)) * 10 if solid else None,
            "explain": explain, "inputs": _inputs(reached, open_steps, progress, up, down, wu_done, wu_open)}


def _inputs(reached, open_steps, progress, up, down, wu_done=0, wu_open=0):
    return {"milestones_reached": reached, "milestones_open": open_steps, "progress_events": progress,
            "scope_increases": up, "scope_reductions": down, "units_resolved": wu_done, "units_open": wu_open}
