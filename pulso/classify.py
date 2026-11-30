"""Assign ChatGPT conversation-days to projects and derive project events.

Project assignment priority: per-signal user correction > conversation link (user,
merge or discovery). No keyword configuration is involved: links come from discovery
(discovery.py) and from the user's confirmations/corrections.

Events (all conservative; only the user's own sentences count):
  progress         progress statement that relates to the current/proposed milestone
  scope_increase   committed decision to add necessary work (ideas never count)
  scope_reduction  committed decision to remove work
  decision         a decision was stated
  blocker          a blocker/risk was stated
  milestone_signal the user said a milestone was reached (needs confirmation)
"""
from . import corrections as corrections_mod
from . import projects as projects_mod
from . import signals, timeutil
from .chatgpt import SIGNAL_TYPE
from .textutil import stems

GENERIC_MILESTONE = stems("primera version prototipo funcional tener listo lista conseguir que con para del una los las")


def milestone_terms(title: str | None, criterion: str | None = None) -> set:
    return stems(f"{title or ''} {criterion or ''}") - GENERIC_MILESTONE


def load_items(conn, start_ts, end_ts, corr=None, link_map=None) -> list[dict]:
    corr = corrections_mod.effective(conn) if corr is None else corr
    link_map = projects_mod.links(conn) if link_map is None else link_map
    items = []
    for s in signals.for_range(conn, start_ts, end_ts, types=[SIGNAL_TYPE]):
        f = s["metadata"]
        cid = f.get("conversation_id")
        c = corr.get(s["dedup_key"], {})
        pid, source = link_map.get(cid, (None, None))
        if "project" in c:
            v = c["project"][1]
            pid, source = (int(v) if v else None), "user"
        items.append({"key": s["dedup_key"], "ts": s["ts"], "day": timeutil.local_day(s["ts"]),
                      "reference": s["reference"], "conversation_id": cid, "features": f, "project_id": pid,
                      "link_source": source, "corr": c, "is_demo": bool(s["is_demo"])})
    return items


def item_events(item: dict, mterms: set) -> dict:
    """Events of one conversation-day for its project, given the milestone vocabulary."""
    f, c = item["features"], item["corr"]
    progress, claims = [], []
    for s in f.get("progress", []):
        hit = stems(s["text"]) & mterms
        (progress if hit else claims).append({**s, "matched": sorted(hit)} if hit else s)
    if "progress" in c:
        if c["progress"][0] == "not_progress":
            claims += progress
            progress = []
        elif not progress:
            progress = [{"text": "Confirmado manualmente como progreso", "marker": "corrección", "manual": True}]
    scope_add, scope_cut = list(f.get("scope_add", [])), list(f.get("scope_cut", []))
    if "scope" in c:
        scope_add, scope_cut = [], []
    return {
        "progress": progress, "claims": claims,
        "blockers": [] if "blocked" in c else list(f.get("blockers", [])),
        "scope_increase": scope_add, "scope_reduction": scope_cut,
        "decision": list(f.get("decisions", [])),
        "milestone_signal": list(f.get("milestone_reached", [])),
    }


EVENT_TYPES = ("progress", "scope_increase", "scope_reduction", "decision", "blocker", "milestone_signal")


def flat_events(item: dict, ev: dict) -> list[dict]:
    out = []
    mapping = {"progress": "progress", "scope_increase": "scope_increase", "scope_reduction": "scope_reduction",
               "decision": "decision", "blockers": "blocker", "milestone_signal": "milestone_signal"}
    for k, t in mapping.items():
        for e in ev[k]:
            out.append({"type": t, "text": e["text"], "day": item["day"], "ts": item["ts"],
                        "reference": item["reference"], "signal_key": item["key"],
                        "title": item["features"]["title"], "manual": e.get("manual", False)})
    return out
