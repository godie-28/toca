"""Project lifecycle. Projects are normally *discovered* from ChatGPT (see discovery.py) and
the user only approves or corrects. Nothing here destroys history: status changes, merges
and deletions are recorded in project_log; conversation links and user facts are
append-only (latest row wins)."""
import json

from . import timeutil

STATUSES = ("candidate", "active", "waiting", "someday", "paused", "closed", "discarded", "not_project", "merged", "deleted")
LIVE = ("active", "waiting", "someday", "paused", "closed")          # confirmed projects
VISIBLE = ("candidate",) + LIVE + ("discarded", "not_project")
STATUS_LABELS = {
    "candidate": "Detectado", "active": "Activo", "waiting": "En espera", "someday": "Algún día", "paused": "Pausado",
    "closed": "Cerrado", "discarded": "Descartado", "not_project": "No es proyecto", "merged": "Unido",
    "deleted": "Eliminado",
}
# Decisions available on a candidate and the status each one produces.
DECISIONS = {"confirm": "active", "not_project": "not_project", "waiting": "waiting", "someday": "someday",
             "paused": "paused", "closed": "closed", "discard": "discarded"}


def _row(r):
    if not r:
        return None
    d = dict(r)
    d["discovery"] = json.loads(d.get("discovery") or "{}")
    return d


def get(conn, pid):
    return _row(conn.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone())


def list_projects(conn, statuses=None) -> list[dict]:
    sql, args = "SELECT * FROM projects", []
    if statuses:
        sql += " WHERE status IN (%s)" % ",".join("?" * len(statuses))
        args = list(statuses)
    return [_row(r) for r in conn.execute(sql + " ORDER BY id", args)]


def log(conn, pid, action, detail=None, is_demo=False):
    conn.execute("INSERT INTO project_log(project_id, action, detail, created_at, is_demo) VALUES (?,?,?,?,?)",
                 (pid, action, detail, timeutil.now(), int(is_demo)))


def history(conn, pid) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM project_log WHERE project_id=? ORDER BY id", (pid,))]


def create_candidate(conn, name, suggestion, discovery, is_demo=False) -> int:
    now = timeutil.now()
    cur = conn.execute("INSERT INTO projects(name, status, suggestion, origin, discovery, is_demo, created_at, "
                       "updated_at) VALUES (?, 'candidate', ?, 'discovered', ?, ?, ?, ?)",
                       (name, suggestion, json.dumps(discovery, ensure_ascii=False), int(is_demo), now, now))
    log(conn, cur.lastrowid, "discovered", name, is_demo)
    return cur.lastrowid


def create_manual(conn, name, objective=None, created_at=None, is_demo=False) -> int:
    name = " ".join(str(name or "").split())
    if not name:
        raise ValueError("El proyecto necesita un nombre")
    now = created_at or timeutil.now()
    cur = conn.execute("INSERT INTO projects(name, status, origin, is_demo, created_at, updated_at) "
                       "VALUES (?, 'active', 'manual', ?, ?, ?)", (name, int(is_demo), now, now))
    pid = cur.lastrowid
    log(conn, pid, "created_manually", name, is_demo)
    if objective:
        set_fact(conn, pid, "objective", objective, "manual")
    conn.commit()
    return pid


def _adopt(conn, p):
    """The owner decided about this project as it was shown: its automatically linked conversations
    become durable owner evidence, so a later re-analysis cannot silently move them elsewhere or
    resurrect a rejected/deleted topic as a new candidate."""
    for cid, (lpid, source) in links(conn).items():
        if lpid == p["id"] and source == "auto":
            link(conn, cid, p["id"], "confirmed", p["is_demo"])


def set_status(conn, pid, status, detail=None):
    p = get(conn, pid)
    if not p or p["status"] in ("merged", "deleted"):
        raise KeyError(pid)
    if status not in STATUSES or status in ("merged", "deleted", "candidate"):
        raise ValueError(f"Estado no válido: {status}")
    _adopt(conn, p)
    conn.execute("UPDATE projects SET status=?, updated_at=? WHERE id=?", (status, timeutil.now(), pid))
    log(conn, pid, "status", f"{p['status']} → {status}" + (f" ({detail})" if detail else ""), p["is_demo"])
    conn.commit()


def decide(conn, pid, action, target_id=None):
    """Quick decision on a discovered candidate (or any visible project)."""
    if action == "merge":
        return merge(conn, pid, target_id)
    if action not in DECISIONS:
        raise ValueError(f"Decisión desconocida: {action}")
    set_status(conn, pid, DECISIONS[action], "decisión del usuario")


def merge(conn, source_id, target_id):
    """Fold source into target. Conversations follow; the source is kept as 'merged' for history."""
    src, dst = get(conn, source_id), get(conn, int(target_id or 0))
    if not src or not dst or src["id"] == dst["id"] or dst["status"] in ("merged", "deleted"):
        raise ValueError("No se puede unir con ese proyecto")
    for conv in conversations_of(conn, source_id):
        link(conn, conv, dst["id"], "merge", src["is_demo"])
    now = timeutil.now()
    conn.execute("UPDATE projects SET status='merged', merged_into=?, updated_at=? WHERE id=?",
                 (dst["id"], now, source_id))
    log(conn, source_id, "merged_into", f"{dst['name']} (#{dst['id']})", src["is_demo"])
    log(conn, dst["id"], "merged_from", f"{src['name']} (#{src['id']})", dst["is_demo"])
    conn.commit()


def delete(conn, pid):
    """Remove from the product. Evidence (signals), links, facts and logs are kept, so the
    deletion is recorded and its conversations are never rediscovered as a new candidate."""
    p = get(conn, pid)
    if not p or p["status"] == "deleted":
        raise KeyError(pid)
    _adopt(conn, p)
    now = timeutil.now()
    conn.execute("UPDATE projects SET status='deleted', deleted_at=?, updated_at=? WHERE id=?", (now, now, pid))
    log(conn, pid, "deleted", f"estado previo: {p['status']}", p["is_demo"])
    conn.commit()


def rename(conn, pid, name, source="edited"):
    name = " ".join(str(name or "").split())
    if not name:
        raise ValueError("El proyecto necesita un nombre")
    p = get(conn, pid)
    conn.execute("UPDATE projects SET name=?, updated_at=? WHERE id=?", (name, timeutil.now(), pid))
    set_fact(conn, pid, "name", name, source)
    log(conn, pid, "renamed", f"{p['name']} → {name}", p["is_demo"])
    conn.commit()


# ---- user facts (accepted / corrected inferences) ----------------------------------------

def set_fact(conn, pid, field, value, source):
    conn.execute("INSERT INTO project_facts(project_id, field, value, source, created_at, is_demo) "
                 "VALUES (?,?,?,?,?, (SELECT is_demo FROM projects WHERE id=?))",
                 (pid, field, value, source, timeutil.now(), pid))
    conn.commit()


def facts(conn, pid) -> dict:
    out = {}
    for r in conn.execute("SELECT * FROM project_facts WHERE project_id=? ORDER BY id", (pid,)):
        if r["source"] == "dismissed":
            out.setdefault("dismissed", set()).add(f"{r['field']}:{r['value']}")
        else:
            out[r["field"]] = {"value": r["value"], "source": r["source"]}
    return out


# ---- milestones ----------------------------------------------------------------------------

def current_milestone(conn, pid):
    r = conn.execute("SELECT * FROM milestones WHERE project_id=? AND status='current' ORDER BY id DESC LIMIT 1",
                     (pid,)).fetchone()
    return dict(r) if r else None


def milestones(conn, pid) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM milestones WHERE project_id=? ORDER BY id", (pid,))]


def set_milestone(conn, pid, title, criterion=None, source="accepted", started_at=None):
    title = " ".join(str(title or "").split())
    if not title:
        raise ValueError("El hito necesita un texto")
    p = get(conn, pid)
    cur = current_milestone(conn, pid)
    if cur:
        conn.execute("UPDATE milestones SET status='replaced' WHERE id=?", (cur["id"],))
    started = started_at or (cur["started_at"] if cur else None) or _milestone_start(conn, pid)
    conn.execute("INSERT INTO milestones(project_id, title, criterion, source, started_at, is_demo) "
                 "VALUES (?,?,?,?,?,?)", (pid, title, criterion or None, source, started, p["is_demo"]))
    log(conn, pid, "milestone_set", title, p["is_demo"])
    conn.commit()


def set_criterion(conn, pid, criterion, source="accepted"):
    cur = current_milestone(conn, pid)
    if not cur:
        raise ValueError("Primero acepta o escribe el hito")
    conn.execute("UPDATE milestones SET criterion=? WHERE id=?", (criterion, cur["id"]))
    log(conn, pid, "criterion_set", criterion, get(conn, pid)["is_demo"])
    conn.commit()


def reach_milestone(conn, pid, title=None, at=None, evidence=None):
    """Record that the current milestone was reached. The project then continues toward the next one."""
    p = get(conn, pid)
    cur = current_milestone(conn, pid)
    if not cur:
        if not title:
            raise ValueError("No hay hito actual")
        set_milestone(conn, pid, title, source="accepted")
        cur = current_milestone(conn, pid)
    reached = at or timeutil.now()
    conn.execute("UPDATE milestones SET status='reached', reached_at=?, evidence=? WHERE id=?",
                 (reached, json.dumps(evidence or {}, ensure_ascii=False), cur["id"]))
    log(conn, pid, "milestone_reached", cur["title"], p["is_demo"])
    conn.commit()


def _milestone_start(conn, pid):
    last = conn.execute("SELECT MAX(reached_at) FROM milestones WHERE project_id=? AND status='reached'",
                        (pid,)).fetchone()[0]
    return last or 0  # from the beginning of the project's history


DURABLE_LINK_SOURCES = ("user", "merge", "confirmed")


# ---- conversation links -----------------------------------------------------------------------

def link(conn, conversation_id, project_id, source, is_demo=False, method=None, confidence=None):
    """source: auto (analyzer, disposable) | user | merge | confirmed (owner decisions, durable).
    method/confidence record how an automatic link was made (name, similarity, identity, cluster)."""
    if source in DURABLE_LINK_SOURCES:
        confidence = 1.0 if confidence is None else confidence
        method = method or source
    conn.execute("INSERT INTO conversation_links(conversation_id, project_id, source, created_at, is_demo, method, "
                 "confidence) VALUES (?,?,?,?,?,?,?)", (conversation_id, project_id, source, timeutil.now(),
                                                         int(is_demo), method, confidence))


def links(conn) -> dict:
    """{conversation_id: (project_id or None, source)} with merges resolved."""
    merged = {r[0]: r[1] for r in conn.execute("SELECT id, merged_into FROM projects WHERE merged_into IS NOT NULL")}
    out = {}
    for r in conn.execute("SELECT conversation_id, project_id, source FROM conversation_links ORDER BY id"):
        pid, seen = r[1], set()
        while pid in merged and pid not in seen:
            seen.add(pid)
            pid = merged[pid]
        out[r[0]] = (pid, r[2])
    return out


def conversations_of(conn, pid) -> list[str]:
    return [c for c, (p, _) in links(conn).items() if p == pid]
