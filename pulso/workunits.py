"""Work units (Barrerapp V1): PROJECT → WORK UNITS → TODAY.

A work unit is something real that has to be solved inside a project (not a micro task). States:

    proposed     a suggestion, not accepted yet (never part of the scope)
    committed    part of the current scope
    in_progress  committed and there is evidence of work on it
    done         the owner marked it finished (from the project or from Today)
    verified     done + strong additional evidence (tests / build / git) — never automatic from «done» alone
    discarded    no longer needed: leaves the current scope

Scope = committed + in_progress + done + verified; resolved = done + verified (progress.bar).
Every change is logged in work_unit_log (append-only): who/what changed it (origin) and why (evidence).

Today keeps references, never copies: a task in tasks.db may carry work_unit_id; its title is always read from the
work unit (single source of truth). Completing that task completes the work unit; removing it from Today leaves the
work unit untouched. Independent tasks (no work unit) never change any project.
"""
import json

from . import timeutil

STATES = ("proposed", "committed", "in_progress", "done", "verified", "discarded")
SCOPE = ("committed", "in_progress", "done", "verified")
OPEN = ("committed", "in_progress")
RESOLVED = ("done", "verified")
LABELS = {"proposed": "Propuesta", "committed": "Comprometida", "in_progress": "En curso", "done": "Hecha",
          "verified": "Verificada", "discarded": "Descartada"}
# automatic sources (capture batch) may only make these moves; everything else needs the owner
AUTOMATIC = {("committed", "in_progress")}


def _title(title) -> str:
    title = " ".join(str(title or "").split())
    if not title:
        raise ValueError("¿Qué hay que resolver?")
    return title[:200]


def _row(r):
    return dict(r) if r else None


def get(conn, wid):
    return _row(conn.execute("SELECT * FROM work_units WHERE id=?", (wid,)).fetchone())


def for_project(conn, pid, states=None) -> list[dict]:
    sql, args = "SELECT * FROM work_units WHERE project_id=?", [pid]
    if states:
        sql += " AND state IN (%s)" % ",".join("?" * len(states))
        args += list(states)
    return [dict(r) for r in conn.execute(sql + " ORDER BY position, id", args)]


def counts(conn, pid) -> dict:
    out = {s: 0 for s in STATES}
    for s, n in conn.execute("SELECT state, COUNT(*) FROM work_units WHERE project_id=? GROUP BY state", (pid,)):
        out[s] = n
    return out


def log(conn, wid, action, frm, to, origin, detail=None, evidence=None):
    conn.execute("INSERT INTO work_unit_log(work_unit_id, action, from_state, to_state, origin, detail, evidence, at) "
                 "VALUES (?,?,?,?,?,?,?,?)", (wid, action, frm, to, origin, detail,
                                              json.dumps(evidence, ensure_ascii=False) if evidence else None,
                                              timeutil.now()))


def history(conn, wid) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM work_unit_log WHERE work_unit_id=? ORDER BY id", (wid,))]


def create(conn, pid, title, state="committed", origin="user", proposal_key=None, is_demo=False, commit=True) -> dict:
    if state not in ("proposed", "committed"):
        raise ValueError("Una unidad nueva es propuesta o comprometida")
    now = timeutil.now()
    pos = conn.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM work_units WHERE project_id=?", (pid,)).fetchone()[0]
    cur = conn.execute("INSERT INTO work_units(project_id, title, state, origin, proposal_key, position, created_at, "
                       "updated_at, is_demo) VALUES (?,?,?,?,?,?,?,?,?)",
                       (pid, _title(title), state, origin, proposal_key, pos, now, now, int(is_demo)))
    log(conn, cur.lastrowid, "created", None, state, origin)
    if commit:
        conn.commit()
    return get(conn, cur.lastrowid)


def set_state(conn, wid, state, origin="user", detail=None, evidence=None, commit=True) -> dict:
    w = get(conn, wid)
    if not w:
        raise KeyError(wid)
    if state not in STATES:
        raise ValueError(f"Estado no válido: {state}")
    if origin != "user" and (w["state"], state) not in AUTOMATIC:
        raise PermissionError(f"Una fuente automática no puede pasar {w['state']} → {state}")
    if state == "verified" and w["state"] not in RESOLVED and origin == "user":
        raise ValueError("Solo una unidad hecha puede verificarse")
    if w["state"] == state:
        return w
    now = timeutil.now()
    done_at = now if state == "done" else (w["done_at"] if state == "verified" else None)
    conn.execute("UPDATE work_units SET state=?, updated_at=?, done_at=? WHERE id=?", (state, now, done_at, wid))
    log(conn, wid, "state", w["state"], state, origin, detail, evidence)
    if commit:
        conn.commit()
    return get(conn, wid)


def rename(conn, wid, title) -> dict:
    w = get(conn, wid)
    if not w:
        raise KeyError(wid)
    title = _title(title)
    conn.execute("UPDATE work_units SET title=?, updated_at=? WHERE id=?", (title, timeutil.now(), wid))
    log(conn, wid, "renamed", w["state"], w["state"], "user", f"{w['title']} → {title}")
    conn.commit()
    return get(conn, wid)


def move(conn, wid, pid, origin="user", detail=None, tconn=None, commit=True) -> dict:
    """The owner places the unit under another project: the same unit (id, state, history), logged; never a copy.
    A Hoy reference follows it (its project is the unit's)."""
    w = get(conn, wid)
    if not w:
        raise KeyError(wid)
    if w["project_id"] == pid:
        return w
    pos = conn.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM work_units WHERE project_id=?", (pid,)).fetchone()[0]
    conn.execute("UPDATE work_units SET project_id=?, position=?, updated_at=? WHERE id=?", (pid, pos, timeutil.now(), wid))
    log(conn, wid, "moved", w["state"], w["state"], origin,
        f"proyecto #{w['project_id']} → #{pid}" + (f" ({detail})" if detail else ""))
    if tconn is not None:
        tconn.execute("UPDATE tasks SET project_id=? WHERE work_unit_id=?", (pid, wid))
        tconn.commit()
    if commit:
        conn.commit()
    return get(conn, wid)


def complete(conn, wid, origin="user", via="project") -> dict:
    """The owner finished it (from the project or from Today): human evidence, never «verified» by itself."""
    w = get(conn, wid)
    if not w:
        raise KeyError(wid)
    if w["state"] in RESOLVED:
        return w
    return set_state(conn, wid, "done", origin, detail=f"completada desde {'Hoy' if via == 'today' else 'el proyecto'}",
                     evidence={"kind": "human", "via": via})


def reopen(conn, wid) -> dict:
    w = get(conn, wid)
    if not w or w["state"] not in RESOLVED:
        return w
    back = "in_progress" if conn.execute("SELECT 1 FROM work_unit_log WHERE work_unit_id=? AND to_state='in_progress'",
                                         (wid,)).fetchone() else "committed"
    return set_state(conn, wid, back, "user", detail="reabierta")


def note_activity(conn, wid, evidence) -> bool:
    """Capture saw work on it: committed → in_progress (the only automatic state change)."""
    w = get(conn, wid)
    if w and w["state"] == "committed":
        set_state(conn, wid, "in_progress", origin="capture", detail="evidencia de trabajo", evidence=evidence, commit=False)
        return True
    return False


def attach_evidence(conn, wid, evidence, commit=False):
    """Strong evidence (tests / build / git) attached to a work unit. Recorded, never a state change by itself.
    Once per piece of evidence: rebuilding the batch (flow.process full=True) does not attach it again."""
    for (prev,) in conn.execute("SELECT evidence FROM work_unit_log WHERE work_unit_id=? AND action='evidence'", (wid,)):
        if prev and json.loads(prev).get("evidence") == evidence.get("evidence"):
            return
    log(conn, wid, "evidence", None, None, "capture", evidence.get("summary"), evidence)
    if commit:
        conn.commit()


# ---------- Today (tasks.db) ----------------------------------------------------------------------------------------
def today_refs(tconn, include_future=False) -> dict:
    """Pending unit selections, optionally including tomorrow's plan."""
    query = "SELECT * FROM tasks WHERE status='pending' AND work_unit_id IS NOT NULL"
    when = "" if include_future else " AND (scheduled_for IS NULL OR scheduled_for<=?)"
    return {row["work_unit_id"]: dict(row) for row in tconn.execute(query + when, () if include_future else (timeutil.today(),))}


def do_today(conn, tconn, wid) -> dict:
    from . import tasks
    w = get(conn, wid)
    if not w or w["state"] not in OPEN:
        raise ValueError("Solo una unidad comprometida puede ir a Hoy")
    existing = today_refs(tconn, include_future=True).get(wid)
    if existing and (existing["scheduled_for"] or "") > timeutil.today():
        tasks.reschedule(tconn, [existing["id"]], False, timeutil.today())
        return tasks.get(tconn, existing["id"])
    if existing:
        return existing
    return tasks.create(tconn, w["title"], w["project_id"], work_unit_id=wid)


def remove_today(tconn, wid, include_future=False):
    from . import tasks
    t = today_refs(tconn, include_future=include_future).get(wid)
    if t:
        tasks.unselect(tconn, t["id"])


def sync_title(tconn, wid, title):
    tconn.execute("UPDATE tasks SET title=? WHERE work_unit_id=?", (title, wid))
    tconn.commit()


def decorate(conn, tasks_list) -> list[dict]:
    """Today references always show the work unit's current title, state and project (single source of truth)."""
    ids = [t["work_unit_id"] for t in tasks_list if t.get("work_unit_id")]
    units = {}
    if ids:
        for r in conn.execute("SELECT * FROM work_units WHERE id IN (%s)" % ",".join("?" * len(ids)), ids):
            units[r["id"]] = dict(r)
    for t in tasks_list:
        w = units.get(t.get("work_unit_id"))
        if w:
            t.update(title=w["title"], project_id=w["project_id"], work_unit_state=w["state"])
    return tasks_list
