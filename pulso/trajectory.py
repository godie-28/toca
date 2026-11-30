"""Provisional, ordinal trajectory of a project. No percentages, no numeric position.

The trajectory is a staircase of *steps*, not a measure:
  * confirmed milestones from the ground truth, in the order the source lists them (it gives no dates,
    so they are placed by order, not by time);
  * then dated evidence inferred from ChatGPT after the ground truth's date (it complements the ground
    truth, never rewrites it): progress steps up, a committed scope increase steps down (the milestone
    moved away), a scope reduction steps up.
The step heights only encode "towards / away from the milestone"; they are never shown as numbers.

Direction (what the widget says):
  closer   recent inferred movement is net towards the milestone, or (with no newer evidence) the
           ground truth documents reached milestones and is recent
  farther  recent inferred movement is net away (scope grew more than progress)
  stable   recent inferred evidence, but it neither approaches nor moves away
  unknown  anything else; never guessed
"""
from . import timeutil

STEP = {"progress": 1, "scope_reduction": 1, "scope_increase": -1}
MILESTONE_STEP = 2
WINDOW_DAYS = 14
LABELS = {"closer": "Se acerca", "farther": "Se aleja", "stable": "Estable", "unknown": "Desconocido"}


def build(gt_items: list[dict], events: list[dict], day: str, window: int = WINDOW_DAYS) -> dict:
    gt = [i for i in gt_items if i["certainty"] != "unknown"]
    known_on = max((i["known_on"] for i in gt_items), default=None)
    reached = sorted((i for i in gt if i["kind"] == "milestone_reached" and i["certainty"] == "confirmed"),
                     key=lambda i: i["seq"])
    target = next((i for i in sorted(gt, key=lambda i: i["seq"]) if i["kind"] == "milestone_current"), None)

    level = 0
    points = [{"level": 0, "kind": "start", "text": None, "source": None, "date": None}]
    for m in reached:
        level += MILESTONE_STEP
        points.append({"level": level, "kind": "milestone", "text": m["text"], "source": "ground_truth",
                       "date": m["event_date"]})
    later = [e for e in events if e["type"] in STEP and e["day"] <= day and (not known_on or e["day"] > known_on)]
    for e in sorted(later, key=lambda e: e["ts"]):
        level += STEP[e["type"]]
        points.append({"level": level, "kind": e["type"], "text": e["text"], "source": "chatgpt", "date": e["day"]})

    recent = [e for e in later if timeutil.days_between(e["day"], day) < window]
    if recent:
        net = sum(STEP[e["type"]] for e in recent)
        direction = "closer" if net > 0 else "farther" if net < 0 else "stable"
        basis = "inferred"
        reason = (f"{sum(e['type'] == 'progress' for e in recent)} avances y "
                  f"{sum(e['type'] == 'scope_increase' for e in recent)} aumentos de alcance inferidos de ChatGPT "
                  f"en los últimos {window} días.")
    elif reached and known_on and timeutil.days_between(known_on, day) < window:
        direction, basis = "closer", "ground_truth"
        reason = (f"{len(reached)} hitos confirmados alcanzados en orden (ground truth al {known_on}); "
                  "el hito actual sigue abierto.")
    elif reached:
        direction, basis = "unknown", "ground_truth"
        reason = f"Hitos confirmados hasta el {known_on}; sin evidencia nueva desde entonces."
    else:
        direction, basis = "unknown", "none"
        reason = ("Sin hitos confirmados ni movimiento fechado: no se puede decir si se acerca o se aleja."
                  if gt_items else "Sin evidencia todavía.")
    return {
        "direction": direction, "label": LABELS[direction], "basis": basis, "reason": reason,
        "points": points, "known_on": known_on,
        "target": target and {"text": target["text"], "certainty": target["certainty"], "source": "ground_truth"},
        "scope_changes": {"ground_truth": sum(i["kind"] == "scope_change" for i in gt),
                          "chatgpt": sum(e["type"] in ("scope_increase", "scope_reduction") for e in later)},
        "has_shape": len(points) > 1,
    }
