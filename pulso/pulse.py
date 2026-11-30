"""Daily projections, fully recomputable from signals + links + corrections + user facts.

Two separate questions per active project:

* MOVEMENT (daily color): "what happened recently?"
    GREEN   verifiable progress inside the expected-movement window
    ORANGE  a blocker/risk in the window, activity without progress for >= 3W, or no movement for >= W
    YELLOW  activity without sufficient evidence of progress
    RED     no movement for >= 2W days
  W (cadence) is inferred from the project's own history (median gap between active days),
  and absence is measured only up to the latest ChatGPT data available (never "no data = RED").

* POSITION: "where are we relative to the currently committed scope of the milestone?"
    required = BASE_SCOPE + 2·scope_increases − 2·scope_reductions   (since the milestone started)
    resolved = progress events (capped below required until the milestone is reached)
    position = resolved / required   → relative, not a completion percentage
  Progress and a scope increase on the same day are both recorded; the position can move
  away from the milestone while the day is still GREEN. No work is ever "lost".
  This numeric position is an internal placeholder (BASE_SCOPE is arbitrary) and is NOT shown:
  the UI shows progress.bar (current resolved vs. committed scope, ground truth + owner + ChatGPT);
  trajectory.build (ordinal history) is kept internally and is no longer drawn.
"""
import json
import statistics

from . import (badges, classify, context, corrections, episodes as episodes_mod, freshness, ground_truth,
               institutions, progress, projects as projects_mod, timeutil, trajectory, workunits)

LOOKBACK_DAYS = 120
BASE_SCOPE = 4
SCOPE_WEIGHT = 2
DEFAULT_CADENCE = 3
GREEN, YELLOW, ORANGE, RED = "GREEN", "YELLOW", "ORANGE", "RED"
NONE = "NONE"          # no evidence yet: neutral, never red by default
TRAJECTORY_DAYS = 14


def cadence(project, items) -> int:
    if project.get("cadence_days"):
        return max(1, int(project["cadence_days"]))
    days = sorted({i["day"] for i in items})
    gaps = [timeutil.days_between(a, b) for a, b in zip(days, days[1:])]
    if len(gaps) < 2:
        return DEFAULT_CADENCE
    return max(1, min(7, round(statistics.median(gaps))))


def evaluate(project, day, items, events, horizon) -> dict:
    w = cadence(project, items)
    ref = min(day, horizon) if horizon else day
    note = f" (datos de ChatGPT hasta {horizon})" if horizon and horizon < day else ""
    in_window = lambda d: d <= day and timeutil.days_between(d, ref) < w
    window_items = [i for i in items if in_window(i["day"])]
    win_ev = [e for e in events if in_window(e["day"])]
    progress = [e for e in win_ev if e["type"] == "progress"]
    scope_up = [e for e in win_ev if e["type"] == "scope_increase"]
    base = {"cadence_days": w}
    if progress:
        extra = " También aumentó el alcance." if scope_up else ""
        return {**base, "status": GREEN, "reason": "Progreso verificable relacionado con el hito." + extra,
                "evidence": progress + scope_up}
    blockers = [e for e in win_ev if e["type"] == "blocker"]
    if blockers:
        return {**base, "status": ORANGE, "reason": "Se mencionó un bloqueo o riesgo y no hay progreso posterior.",
                "evidence": blockers}
    progress_days = [e["day"] for e in events if e["type"] == "progress" and e["day"] <= day]
    if window_items:
        since = max(progress_days) if progress_days else min(i["day"] for i in items)
        stale = timeutil.days_between(since, ref)
        activity = [{"type": "activity", "text": None, "day": i["day"], "title": i["features"]["title"],
                     "reference": i["reference"], "signal_key": i["key"]} for i in window_items]
        if stale >= 3 * w:
            what = "desde el último progreso" if progress_days else "sin progreso registrado"
            return {**base, "status": ORANGE, "evidence": activity + scope_up,
                    "reason": f"Actividad sin progreso durante {stale} días ({what}).{note}"}
        reason = "Hubo actividad, pero todavía sin evidencia clara de progreso."
        if scope_up:
            reason = "Hubo actividad y aumentó el alcance, pero sin evidencia clara de progreso."
        return {**base, "status": YELLOW, "reason": reason + note, "evidence": activity + scope_up}
    last = max([i["day"] for i in items if i["day"] <= day], default=None)
    if last is None:
        return {**base, "status": NONE, "evidence": [],
                "reason": "Todavía sin evidencia: se reconstruirá cuando importes conversaciones de ChatGPT."}
    gap = timeutil.days_between(last, ref)
    last_ev = [e for e in events if e["day"] == last][:1]
    if gap < 2 * w:
        return {**base, "status": ORANGE, "evidence": last_ev,
                "reason": f"Sin movimiento en {gap} días; su ritmo habitual es cada {w}.{note}"}
    return {**base, "status": RED, "evidence": last_ev,
            "reason": f"Sin el movimiento esperado: {gap} días sin actividad (ritmo habitual: cada {w}).{note}"}


def position(events, ctx, upto_day) -> dict:
    """Relative position toward the current milestone, as of the end of upto_day."""
    start = ctx["milestone"].get("started_at") or 0
    win = [e for e in events if e["ts"] > start and e["day"] <= upto_day]
    n = lambda t: len({e["text"] for e in win if e["type"] == t})
    progress, up, down = n("progress"), n("scope_increase"), n("scope_reduction")
    required = max(1, BASE_SCOPE + SCOPE_WEIGHT * (up - down))
    resolved = min(progress, required - 1)
    return {"resolved": resolved, "required": required, "position": round(resolved / required, 3),
            "progress_events": progress, "scope_increases": up, "scope_reductions": down}


def _band(p):
    if p >= 1:
        return "hito alcanzado"
    return "lejos del hito" if p < 0.34 else "a medio camino" if p < 0.67 else "cerca del hito"


def project_state(conn, p, items, day, horizon) -> dict:
    """Context + events + movement + position for one confirmed project."""
    ctx = context.infer(conn, p, [i for i in items if i["day"] <= day])
    mterms = classify.milestone_terms(ctx["milestone"]["value"], ctx["criterion"]["value"])
    events = []
    for it in items:
        if it["day"] <= day:
            events += classify.flat_events(it, classify.item_events(it, mterms))
    events.sort(key=lambda e: e["ts"])
    pos = position(events, ctx, day)
    prev = position(events, ctx, timeutil.shift_day(day, -1))
    pos.update({"milestone": ctx["milestone"]["value"], "milestone_status": ctx["milestone"]["status"],
                "band": _band(pos["position"]), "previous": prev["position"],
                "trend": "closer" if pos["position"] > prev["position"] else
                         "farther" if pos["position"] < prev["position"] else "same"})
    pos["series"] = []
    for k in range(TRAJECTORY_DAYS - 1, -1, -1):
        d = timeutil.shift_day(day, -k)
        pt = position(events, ctx, d)
        pos["series"].append({"day": d, "position": pt["position"],
                              "progress": sum(1 for e in events if e["day"] == d and e["type"] == "progress"),
                              "scope": sum(1 for e in events if e["day"] == d and e["type"] == "scope_increase")})
    if any(timeutil.local_day(m["reached_at"]) == day for m in ctx["milestones_reached"]):
        pos.update({"position": 1.0, "band": _band(1.0), "trend": "closer"})
    last_progress = next((e for e in reversed(events) if e["type"] == "progress"), None)
    ctx["last_progress"] = last_progress
    ctx["situation"] = _situation(ctx, events, day)
    return {"context": ctx, "events": events, "position": pos}


def _situation(ctx, events, day):
    parts = []
    if ctx["last_activity"]:
        gap = timeutil.days_between(ctx["last_activity"], day)
        parts.append("Actividad hoy" if gap == 0 else "Última actividad ayer" if gap == 1
                     else f"Última actividad hace {gap} días")
    else:
        parts.append("Sin actividad registrada")
    lp = ctx.get("last_progress")
    if lp:
        parts.append(f"último progreso el {lp['day']}")
    blockers = [e for e in events if e["type"] == "blocker"]
    if blockers and (not lp or blockers[-1]["ts"] > lp["ts"]):
        parts.append("hay un bloqueo mencionado sin resolver")
    return "; ".join(parts) + "."


def recompute_day(conn, day: str) -> dict:
    """Rebuild every projection of one day (episodes, pulse, events, position) from evidence."""
    timeutil.day_bounds(day)
    corr = corrections.effective(conn)
    link_map = projects_mod.links(conn)
    start, _ = timeutil.day_bounds(timeutil.shift_day(day, -LOOKBACK_DAYS))
    _, day_end = timeutil.day_bounds(day)
    items = classify.load_items(conn, start, day_end, corr, link_map)
    # Absence is only measured up to what the semantic source covers (freshness.py): delayed data
    # must never masquerade as "nothing happened today".
    horizon = freshness.horizon_day(conn, day) or max((i["day"] for i in items), default=None)
    fresh = freshness.state(conn, day)
    all_projects = projects_mod.list_projects(conn)
    by_id = {p["id"]: p for p in all_projects}
    by_project = {}
    for it in items:
        by_project.setdefault(it["project_id"], []).append(it)

    now = timeutil.now()
    for t in ("daily_pulse", "project_events", "project_position"):
        conn.execute(f"DELETE FROM {t} WHERE day=?", (day,))
    pulse, others = [], []
    declared, cur_badges = institutions._declared(conn), badges.current(conn)   # owner decisions, read once

    def inst_of(p):
        return institutions.for_project(p, conn, declared)

    def badge_of(p):
        r = badges.resolve(p, inst_of(p), cur_badges)
        return {"badge": r["badge"], "badges": {"own": r["own"], "institution": r["institution"]}}

    for p in all_projects:
        if p["status"] not in projects_mod.LIVE or timeutil.local_day(p["created_at"]) > day:
            continue
        p_items = by_project.get(p["id"], [])
        st = project_state(conn, p, p_items, day, horizon)
        today_events = [e for e in st["events"] if e["day"] == day]
        for e in today_events:
            conn.execute("INSERT INTO project_events(day, project_id, type, text, reference, signal_key, computed_at) "
                         "VALUES (?,?,?,?,?,?,?)", (day, p["id"], e["type"], e["text"], e["reference"],
                                                    e["signal_key"], now))
        pos = st["position"]
        conn.execute("INSERT INTO project_position(day, project_id, milestone, resolved, required, position, "
                     "computed_at) VALUES (?,?,?,?,?,?,?)", (day, p["id"], pos["milestone"], pos["resolved"],
                                                             pos["required"], pos["position"], now))
        gt_items = ground_truth.for_project(conn, p["id"])
        gt = ground_truth.summary(gt_items)
        entry = {"project_id": p["id"], "name": p["name"], "project_status": p["status"], "hint": p.get("hint"),
                 "subtitle": gt and gt["subtitle"], "ground_truth": gt,
                 "institution": inst_of(p),
                 **badge_of(p),
                 "progress": progress.bar(gt_items, projects_mod.milestones(conn, p["id"]), st["events"], day,
                                          workunits.counts(conn, p["id"])),
                 "trajectory": trajectory.build(gt_items, st["events"], day),
                 "origin": p["origin"], "has_evidence": bool(p_items),
                 "status_label": projects_mod.STATUS_LABELS[p["status"]], "is_demo": bool(p["is_demo"]),
                 "context": st["context"], "position": pos, "today_events": today_events,
                 "history": projects_mod.history(conn, p["id"])[-8:]}
        if p["status"] == "active":
            r = evaluate(p, day, p_items, st["events"], horizon)
            if r["status"] == NONE and gt:
                r["reason"] = ("Sin pulso diario: lo que sabemos (ground truth) no tiene fechas y todavía no hay "
                               "conversaciones de ChatGPT con fecha asociadas a este proyecto.")
            conn.execute("INSERT INTO daily_pulse(day, project_id, status, reason, evidence, computed_at) "
                         "VALUES (?,?,?,?,?,?)", (day, p["id"], r["status"], r["reason"],
                                                   json.dumps(r["evidence"], ensure_ascii=False), now))
            pulse.append({**entry, **r, "as_of": horizon, "stale": bool(horizon and horizon < day)})
        else:
            others.append(entry)

    eps = episodes_mod.build_day(conn, day, [i for i in items if i["day"] == day], by_id)
    conn.commit()
    candidates = [{"id": p["id"], "name": p["name"], "suggestion": p["suggestion"], "discovery": p["discovery"],
                   "is_demo": bool(p["is_demo"])} for p in all_projects if p["status"] == "candidate"]
    candidates.sort(key=lambda c: ["active", "waiting", "paused", "closed", "activity"].index(c["suggestion"] or "activity"))
    rejected = [{"id": p["id"], "name": p["name"], "project_status": p["status"],
                 "status_label": projects_mod.STATUS_LABELS[p["status"]]}
                for p in all_projects if p["status"] in ("discarded", "not_project")]
    return {
        "day": day, "pulse": pulse, "others": others, "candidates": candidates, "rejected": rejected,
        "other": episodes_mod.other_activities(eps), "chatgpt_until": horizon, "freshness": fresh,
        "episodes": [{k: e[k] for k in ("episode_key", "kind", "title", "project_id", "attention_s", "details")}
                     for e in eps if e["kind"] not in ("meeting", "unlabeled")],
    }
