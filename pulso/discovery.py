"""Project discovery from ChatGPT conversations.

Association priority for every conversation:
  1. an existing link (decided earlier by the user, a merge, or a previous discovery run);
  2. similarity to the history of an existing project/candidate (its linked conversations);
  3. otherwise it joins the pool of unassigned recent conversations, which is clustered.
A cluster becomes a *candidate* only when there are signs of continuity/intention; a
one-off conversation stays as plain activity. Candidates are never projects until the
user confirms them.

Similarity and verdicts are heuristic (no external AI). They live behind small functions
(similarity, suggest_name, verdict) so they can be swapped for a smarter engine.
"""
import json
import math
import re
from collections import Counter

from . import identity, projects, signals, timeutil
from .chatgpt import SIGNAL_TYPE
from .textutil import normalize, stem, tokens

LINK_THRESHOLD = 0.35        # conversation ↔ existing project
CLUSTER_THRESHOLD = 0.30     # conversation ↔ conversation
RECENT_DAYS = 90             # only recent conversations can spawn new candidates
MAX_NEW_CANDIDATES = 20

GENERIC_TITLE = {stem(w) for w in """ayuda ideas idea plan nueva nuevo dudas duda consulta pregunta revision revisar
mejoras mejora como sobre resumen analisis conversacion chat sin titulo general varios help question new""".split()}
RESEARCH_WORDS = ("investig", "research", "compar", "que es", "como funciona", "opciones", "mejor ", "recomend")

SUGGESTION_LABELS = {
    "active": "Parece activo", "waiting": "Parece aprobado, aún sin ejecución", "paused": "Parece pausado",
    "closed": "Parece terminado", "activity": "Parece actividad, no proyecto",
}
SUGGESTION_ORDER = ["active", "waiting", "paused", "closed", "activity"]


# ---- semantic helpers (replaceable) -----------------------------------------------------

def similarity(a: dict, b: dict) -> float:
    if not a or not b:
        return 0.0
    dot = sum(v * b.get(k, 0) for k, v in a.items())
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    return dot / (na * nb) if na and nb else 0.0


def suggest_name(titles_weighted: list[tuple[str, int]]) -> str:
    """Words shared by most titles, in the order of the most representative title."""
    titles = [t for t, _ in titles_weighted if t]
    if not titles:
        return "Proyecto sin nombre"
    best = max(titles_weighted, key=lambda tw: tw[1])[0]
    if len(titles) == 1:
        return best
    counts = Counter()
    for t in titles:
        counts.update({stem(w) for w in tokens(t)})
    common = {s for s, c in counts.items() if c >= max(2, math.ceil(0.6 * len(titles))) and s not in GENERIC_TITLE}
    words = []
    for w in best.split():
        nw = tokens(w)
        if nw and stem(nw[0]) in common and w not in words:
            words.append(w.strip(",.:;"))
    if not words:
        return best
    name = " ".join(words)
    return name[0].upper() + name[1:]


def verdict(stats: dict) -> tuple[bool, str, list[str]]:
    """(listable, suggestion, reasons) for a group of conversations."""
    days, n = stats["days"], stats["conversations"]
    c = stats["counts"]
    execution = c["progress"] + c["decisions"] + c["milestone_next"] + c["scope_add"] + c["milestone_reached"]
    intent, waiting = c["intent"], c["waiting"]
    idle_days = stats["idle_days"]
    reasons = []
    if days >= 2:
        reasons.append(f"Conversaciones en {days} días distintos")
    elif n >= 2:
        reasons.append(f"{n} conversaciones sobre lo mismo")
    if intent:
        reasons.append("Intención de producir algo")
    if c["progress"] or c["decisions"]:
        reasons.append("Decisiones o avances mencionados")
    if c["milestone_next"]:
        reasons.append("Planificación de siguientes pasos")
    if waiting:
        reasons.append("Se menciona como algo para más adelante")
    listable = days >= 2 or n >= 2 or (intent and (execution or waiting))
    research = stats["research_share"] >= 0.5
    if research and not intent and not execution:
        reasons.append("Parece investigación o consulta")
        return listable, "activity", reasons
    if c["closing"]:
        return listable, "closed", reasons + ["Se dio por terminado"]
    if waiting and not execution:
        return listable, "waiting", reasons
    score = 2 * (days >= 2) + (days >= 3) + (n >= 2) + min(intent, 2) + min(execution, 2)
    if score < 3:
        return listable, "activity", reasons
    if idle_days > 30:
        return listable, "paused", reasons + [f"Sin actividad desde hace {idle_days} días"]
    return listable, "active", reasons


# ---- data access ---------------------------------------------------------------------------

def conversation_index(conn) -> dict:
    """Aggregate conversation-day signals into conversations."""
    convs = {}
    for s in signals.for_range(conn, 0, 1e12, types=[SIGNAL_TYPE]):
        f = s["metadata"]
        cid = f.get("conversation_id")
        c = convs.setdefault(cid, {"id": cid, "title": f["title"], "keywords": Counter(), "days": set(),
                                   "first_ts": f["first_ts"], "last_ts": f["last_ts"], "messages": 0,
                                   "counts": Counter(), "is_demo": True, "names": set()})
        c["names"].update(f.get("names", []))
        c["keywords"].update(f.get("keywords", {}))
        c["days"].add(timeutil.local_day(s["ts"]))
        c["first_ts"] = min(c["first_ts"], f["first_ts"])
        c["last_ts"] = max(c["last_ts"], f["last_ts"])
        c["messages"] += f.get("user_messages", 0)
        c["is_demo"] = c["is_demo"] and bool(s["is_demo"])
        for cat in ("progress", "decisions", "intent", "waiting", "milestone_next", "milestone_reached",
                    "scope_add", "scope_cut", "closing", "blockers"):
            c["counts"][cat] += len(f.get(cat, []))
    return convs


def group_stats(convs: list[dict], now: float) -> dict:
    counts = Counter()
    for c in convs:
        counts.update(c["counts"])
    for cat in ("progress", "decisions", "intent", "waiting", "milestone_next", "milestone_reached",
                "scope_add", "closing"):
        counts.setdefault(cat, 0)
    days = set().union(*(c["days"] for c in convs))
    research = sum(1 for c in convs if any(w in normalize(c["title"]) for w in RESEARCH_WORDS))
    last = max(c["last_ts"] for c in convs)
    return {
        "conversations": len(convs), "days": len(days), "counts": counts,
        "first_day": min(days), "last_day": max(days), "idle_days": int((now - last) // 86400),
        "research_share": research / len(convs), "messages": sum(c["messages"] for c in convs),
    }


def _profile(conn, pid, convs_by_id, link_map, project):
    prof = Counter()
    for cid, (p, _) in link_map.items():
        if p == pid and cid in convs_by_id:
            prof.update(convs_by_id[cid]["keywords"])
    for w in tokens(project["name"]):
        prof[stem(w)] += 6
    for w in tokens(project.get("hint") or ""):
        prof[stem(w)] += 1   # the user's minimal description: a weak hint, never shown as fact
    return prof


def _phrase(text: str) -> str:
    return " " + " ".join(re.findall(r"[a-z0-9]+", normalize(text))) + " "


def _name_match(project, conv, names=None) -> bool:
    """Any of the project's names (current name or aliases) is mentioned."""
    return any(_one_name_match(n, conv) for n in (names or [project["name"]]))


def _one_name_match(name, conv) -> bool:
    """The name is mentioned: as a phrase in the title, as a proper name in the user's text
    ("De Crear"), or — for names made of distinctive words — all its words in the keywords."""
    project = {"name": name}
    phrase = _phrase(project["name"]).strip()
    if not phrase:
        return False
    if f" {phrase} " in _phrase(conv["title"]) or phrase in conv.get("names", ()):
        return True
    words = re.findall(r"[a-z0-9]+", normalize(project["name"]))
    toks = tokens(project["name"])
    if len(toks) != len(words) or not toks:  # contains ordinary/stop words: require the phrase
        return False
    stems_ = {stem(w) for w in toks} - GENERIC_TITLE
    if len(toks) == 1 and len(toks[0]) < 6:  # a short single word is too ambiguous
        return False
    return bool(stems_) and all(conv["keywords"].get(s_, 0) >= 1 for s_ in stems_)


def _describe(stats, suggestion, reasons, convs):
    top = sorted(convs, key=lambda c: -c["messages"])[:6]
    return {**{k: stats[k] for k in ("conversations", "days", "first_day", "last_day", "idle_days", "messages")},
            "suggestion_label": SUGGESTION_LABELS[suggestion], "reasons": reasons,
            "titles": [c["title"] for c in top]}


def run(conn, now: float | None = None) -> dict:
    now = now or timeutil.now()
    convs = conversation_index(conn)
    link_map = projects.links(conn)
    targets = [p for p in projects.list_projects(conn, projects.VISIBLE)]
    profiles = {p["id"]: _profile(conn, p["id"], convs, link_map, p) for p in targets}
    alias_map = {p["id"]: sorted(identity.aliases(conn, p["id"])) for p in targets}

    linked_existing = 0
    pool = []
    for cid, c in convs.items():
        if cid in link_map:
            continue
        best, best_score, best_named = None, 0.0, False
        for p in targets:
            named = _name_match(p, c, alias_map[p["id"]])
            score = similarity(c["keywords"], profiles[p["id"]]) + (0.5 if named else 0)
            if score > best_score:
                best, best_score, best_named = p, score, named
        if best and best_score >= LINK_THRESHOLD:
            method, conf = ("name", 0.85) if best_named else ("similarity", round(min(0.8, best_score), 2))
            projects.link(conn, cid, best["id"], "auto", c["is_demo"], method, conf)
            profiles[best["id"]].update(c["keywords"])
            linked_existing += 1
        elif c["last_ts"] >= now - RECENT_DAYS * 86400:
            pool.append(c)

    # cluster the pool (single link)
    parent = list(range(len(pool)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i in range(len(pool)):
        for j in range(i + 1, len(pool)):
            if similarity(pool[i]["keywords"], pool[j]["keywords"]) >= CLUSTER_THRESHOLD:
                parent[find(i)] = find(j)
    groups = {}
    for i, c in enumerate(pool):
        groups.setdefault(find(i), []).append(c)

    created, activities = [], []
    ranked = []
    for group in groups.values():
        stats = group_stats(group, now)
        listable, suggestion, reasons = verdict(stats)
        if listable:
            ranked.append((SUGGESTION_ORDER.index(suggestion), -stats["days"], -stats["messages"], group, stats,
                           suggestion, reasons))
    ranked.sort(key=lambda r: r[:3])
    known = identity.identity_index(conn)  # includes rejected/deleted: never re-proposed
    for *_, group, stats, suggestion, reasons in ranked[:MAX_NEW_CANDIDATES]:
        is_demo = all(c["is_demo"] for c in group)
        if suggestion == "activity":
            # recurring topic that is not a project: an independent activity, not a candidate.
            name = min(group, key=lambda c: c["first_ts"])["title"]  # original wording
        else:
            name = suggest_name([(c["title"], c["messages"]) for c in group])
        same = known.get(identity.canonical_key(name))
        if same:  # never propose a duplicate of a known project/topic (same identity)
            for c in group:
                projects.link(conn, c["id"], same, "auto", c["is_demo"], "identity", 0.7)
            linked_existing += len(group)
            continue
        desc = _describe(stats, suggestion, reasons, group)
        if suggestion == "activity":
            pid = projects.create_candidate(conn, name, suggestion, desc, is_demo)
            conn.execute("UPDATE projects SET status='not_project' WHERE id=?", (pid,))
            projects.log(conn, pid, "auto_activity", "actividad independiente (no proyecto)", is_demo)
            activities.append(pid)
        else:
            pid = projects.create_candidate(conn, name, suggestion, desc, is_demo)
            created.append(pid)
        known[identity.canonical_key(name)] = pid
        for c in group:
            projects.link(conn, c["id"], pid, "auto", c["is_demo"], "cluster", 0.6)

    # refresh the verdict of candidates still waiting for a decision
    link_map = projects.links(conn)
    for p in projects.list_projects(conn, ["candidate"]):
        group = [convs[cid] for cid, (pid, _) in link_map.items() if pid == p["id"] and cid in convs]
        if group:
            stats = group_stats(group, now)
            _, suggestion, reasons = verdict(stats)
            conn.execute("UPDATE projects SET suggestion=?, discovery=? WHERE id=?",
                         (suggestion, json.dumps(_describe(stats, suggestion, reasons, group), ensure_ascii=False), p["id"]))
    conn.commit()
    return {"new_candidates": len(created), "new_activities": len(activities), "linked_to_existing": linked_existing}
