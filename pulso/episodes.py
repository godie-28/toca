"""Signals -> episodes for one day.

Topics come only from ChatGPT (conversation titles / keywords). Application sessions
never name a topic: they only add approximate attention to a nearby semantic episode,
or fall into "Sin tema identificado". Meeting-type apps form a "Reuniones" episode
(a kind of activity, not a topic).
"""
import json

from . import signals, timeutil
from .textutil import jaccard, normalize, stems

PROXIMITY_S = 15 * 60
SECONDS_PER_MESSAGE = 90
MIN_UNLABELED_S = 5 * 60

KIND_LABELS = {"project": "Proyecto", "research": "Investigación", "exploration": "Exploración",
               "task": "Trabajo puntual", "meeting": "Reunión", "unlabeled": "Sin tema identificado"}

_RESEARCH = ("investig", "research", "compar", "analisis", "mejor ", "opciones", "que es", "como funciona")
_EXPLORATION = ("idea", "explor", "brainstorm", "concepto", "posible")


def _kind_from_title(title: str) -> str:
    t = normalize(title)
    if any(w in t for w in _RESEARCH):
        return "research"
    if any(w in t for w in _EXPLORATION):
        return "exploration"
    return "task"


def _cluster_unlinked(items):
    clusters = []
    for it in sorted(items, key=lambda i: -i["features"].get("user_messages", 0)):
        topic = stems(it["features"]["title"])
        top = set(list(it["features"]["keywords"])[:6])
        for c in clusters:
            if jaccard(topic, c["topic"]) >= 0.4 or len(top & c["top"]) >= 3:
                c["items"].append(it)
                break
        else:
            clusters.append({"topic": topic, "top": top, "items": [it]})
    return [c["items"] for c in clusters]


def _semantic_episode(day, kind, title, project_id, items, label=None):
    feats = [i["features"] for i in items]
    return {
        "day": day, "kind": kind, "title": title, "project_id": project_id, "label": label,
        "start_ts": min(f["first_ts"] for f in feats), "end_ts": max(f["last_ts"] for f in feats),
        "signal_keys": sorted(i["key"] for i in items),
        "message_estimate_s": sum(f.get("user_messages", 0) for f in feats) * SECONDS_PER_MESSAGE,
        "app_s": 0.0,
        "details": {
            "conversations": [{"title": f["title"], "reference": i["reference"], "messages": f.get("user_messages", 0),
                               "signal_key": i["key"], "conversation_id": i["conversation_id"],
                               "project_id": i["project_id"], "corrected": sorted(i["corr"])}
                              for i, f in zip(items, feats)],
        },
    }


# Status of the linked project → how its work is shown when it is not an active project.
OTHER_LABELS = {"waiting": "Proyecto en espera", "paused": "Proyecto pausado", "closed": "Proyecto terminado"}


def build_day(conn, day: str, day_items: list[dict], projects: dict) -> list[dict]:
    """projects: {id: project}. Work on active projects becomes a project episode; work on any
    other known topic (waiting, paused, not a project...) is "other activity". Conversations of a
    candidate awaiting the user's decision are shown only behind the candidates indicator, so the
    same work never appears twice."""
    episodes = []
    by_project = {}
    unlinked = []
    for it in day_items:
        p = projects.get(it["project_id"])
        if p and p["status"] == "candidate":
            continue
        if p and p["status"] not in ("deleted", "merged"):
            by_project.setdefault(p["id"], []).append(it)
        else:
            unlinked.append(it)
    for pid, its in by_project.items():
        p = projects[pid]
        if p["status"] == "active":
            episodes.append(_semantic_episode(day, "project", p["name"], pid, its))
        else:
            kind = "project_other" if p["status"] in OTHER_LABELS else _kind_from_title(p["name"])
            episodes.append(_semantic_episode(day, kind, p["name"], pid, its, OTHER_LABELS.get(p["status"])))
    for its in _cluster_unlinked(unlinked):
        title = its[0]["features"]["title"]
        episodes.append(_semantic_episode(day, _kind_from_title(title), title, None, its))

    # Attribute app time (approximate attention) without ever using app names as topics.
    start, end = timeutil.day_bounds(day)
    meeting = {"day": day, "kind": "meeting", "title": "Reuniones", "project_id": None, "app_s": 0.0, "label": None,
               "start_ts": None, "end_ts": None, "signal_keys": [], "message_estimate_s": 0, "details": {}}
    unlabeled = dict(meeting, kind="unlabeled", title="Sin tema identificado", signal_keys=[])
    semantic = list(episodes)
    for s in signals.for_range(conn, start, end, types=["app_session"]):
        dur = s["duration_s"] or 0
        s_end = s["ts"] + dur
        target = meeting if s["metadata"].get("kind") == "meeting" else None
        if target is None:
            best, best_gap = None, None
            for ep in semantic:
                gap = max(ep["start_ts"] - s_end, s["ts"] - ep["end_ts"], 0)
                if gap <= PROXIMITY_S and (best_gap is None or gap < best_gap):
                    best, best_gap = ep, gap
            target = best or unlabeled
        target["app_s"] += dur
        target["start_ts"] = s["ts"] if target["start_ts"] is None else min(target["start_ts"], s["ts"])
        target["end_ts"] = s_end if target["end_ts"] is None else max(target["end_ts"], s_end)
        target["signal_keys"].append(s["dedup_key"])
    if meeting["app_s"] > 0:
        episodes.append(meeting)
    if unlabeled["app_s"] >= MIN_UNLABELED_S:
        episodes.append(unlabeled)

    for ep in episodes:
        ep["attention_s"] = max(ep["app_s"], ep["message_estimate_s"])
        ep["episode_key"] = signals.make_key(day, ep["kind"], ep["project_id"], *sorted(ep["signal_keys"]))

    now = timeutil.now()
    conn.execute("DELETE FROM episodes WHERE day=?", (day,))
    for ep in episodes:
        conn.execute("INSERT INTO episodes(day, episode_key, kind, title, project_id, start_ts, end_ts, attention_s, "
                     "signal_keys, details, computed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (day, ep["episode_key"], ep["kind"], ep["title"], ep["project_id"], ep["start_ts"], ep["end_ts"],
                      ep["attention_s"], json.dumps(ep["signal_keys"]), json.dumps(ep["details"], ensure_ascii=False),
                      now))
    conn.commit()
    return episodes


def _rounded_shares(values, step=5):
    """Approximate percentages in multiples of `step` that add up to 100 (largest remainder)."""
    total = sum(values)
    units = 100 // step
    raw = [v / total * units for v in values]
    shares = [int(r) for r in raw]
    for i in sorted(range(len(raw)), key=lambda i: raw[i] - shares[i], reverse=True)[:units - sum(shares)]:
        shares[i] += 1
    return [s * step for s in shares]


def other_activities(episodes: list[dict]) -> list[dict]:
    """Episodes that are not work on an active project, with approximate attention share."""
    others = [e for e in episodes if e["kind"] != "project"]
    total = sum(e["attention_s"] for e in others)
    show_pct = total >= 10 * 60 and len(others) > 1
    pcts = _rounded_shares([e["attention_s"] for e in others]) if show_pct else [None] * len(others)
    out = []
    for e, pct in zip(others, pcts):
        out.append({"title": e["title"], "kind": e["kind"],
                    "kind_label": e.get("label") or KIND_LABELS.get(e["kind"], ""),
                    "percent": pct or None, "episode_key": e["episode_key"]})
    out.sort(key=lambda o: (o["kind"] == "unlabeled", -(o["percent"] or 0)))
    return out
