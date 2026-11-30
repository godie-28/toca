"""Reconstruct a project's context from its conversations.

Each field is either *confirmed* (the user accepted/edited it), *proposed* (inferred from
a sentence the user wrote in ChatGPT, with a link to the source) or *unknown* (not enough
information — we never invent). The user's job is to accept or correct proposals.
"""
from . import analysis, projects as projects_mod
from .textutil import normalize


OBJECTIVE_CUTS = ["el objetivo es", "objetivo es", "la idea es", "quiero crear", "quiero construir", "quiero hacer",
                  "quiero lanzar", "quiero desarrollar", "quiero montar"]


def _after_marker(text: str, markers) -> str:
    """'El siguiente paso es tener X' → 'Tener X' (keeps the sentence if no clean cut)."""
    nt = normalize(text)
    for m in markers:
        i = nt.find(m)
        if i >= 0:
            rest = text[i + len(m):].strip(" :,-")
            if len(rest) >= 8:
                rest = rest.rstrip(".")
                return rest[0].upper() + rest[1:]
    return text.rstrip(".")


def _sentences(items, key):
    for it in items:
        for s in it["features"].get(key, []):
            yield it, s


def _field(value=None, status="unknown", source=None):
    return {"value": value, "status": status, "source": source}


def _src(it, s):
    return {"text": s["text"], "day": it["day"], "reference": it["reference"], "title": it["features"]["title"]}


def infer(conn, project: dict, items: list[dict]) -> dict:
    """items: this project's conversation-days up to the evaluated day, any order."""
    pid = project["id"]
    items = sorted(items, key=lambda i: i["ts"])
    facts = projects_mod.facts(conn, pid)
    dismissed = facts.get("dismissed", set())
    ms_all = projects_mod.milestones(conn, pid)
    current = next((m for m in reversed(ms_all) if m["status"] == "current"), None)
    reached = [m for m in ms_all if m["status"] == "reached"]
    since = max([m["reached_at"] for m in reached] or [0])

    ctx = {"name": _field(project["name"], "confirmed" if "name" in facts or project["origin"] == "manual"
                          or project["status"] != "candidate" else "proposed")}

    if "objective" in facts:
        ctx["objective"] = _field(facts["objective"]["value"], "confirmed")
    else:
        cand = [(it, s) for it, s in _sentences(items, "intent") if f"objective:{s['text']}" not in dismissed]
        ctx["objective"] = (_field(_after_marker(cand[0][1]["text"], OBJECTIVE_CUTS),
                                   "proposed", _src(*cand[0])) if cand else _field())

    if current:
        ctx["milestone"] = _field(current["title"], "confirmed")
        ctx["milestone"]["id"] = current["id"]
        ctx["milestone"]["started_at"] = current["started_at"]
    else:
        cand = [(it, s) for it, s in _sentences(items, "milestone_next")
                if it["ts"] > since and f"milestone:{s['text']}" not in dismissed]
        ctx["milestone"] = (_field(_after_marker(cand[-1][1]["text"], analysis.MILESTONE_NEXT_MARKERS), "proposed",
                                   _src(*cand[-1])) if cand else _field())
        if cand:
            ctx["milestone"]["started_at"] = since

    if current and current.get("criterion"):
        ctx["criterion"] = _field(current["criterion"], "confirmed")
    else:
        cand = [(it, s) for it, s in _sentences(items, "criterion")
                if it["ts"] > since and f"criterion:{s['text']}" not in dismissed]
        ctx["criterion"] = (_field(_after_marker(cand[-1][1]["text"], analysis.CRITERION_MARKERS), "proposed",
                                   _src(*cand[-1])) if cand else _field())

    ctx["decisions"] = [_src(it, s) for it, s in list(_sentences(items, "decisions"))[-3:]][::-1]
    ctx["last_activity"] = items[-1]["day"] if items else None
    ctx["milestones_reached"] = [{"title": m["title"], "reached_at": m["reached_at"]} for m in reached]

    start = (current or {}).get("started_at") or since
    ctx["reached_proposals"] = [
        _src(it, s) for it, s in _sentences(items, "milestone_reached")
        if it["ts"] > start and f"reached:{s['text']}" not in dismissed
    ] if ctx["milestone"]["value"] else []
    return ctx
