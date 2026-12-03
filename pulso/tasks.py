"""Today: the local task list. Own database file, no imports from signals/pulse/episodes.

Two kinds of task (Barrerapp V1):
  * independent tasks (call, answer, invoice…): may reference a project purely for display; completing one never
    changes any project;
  * Today references to a work unit (work_unit_id): «Hacer hoy» on a committed work unit. Not a copy: the title shown
    is always the work unit's (workunits.decorate) and completing it completes the work unit (server). Removing it
    from Today («Quitar de hoy», unselect) deletes only the daily selection, never the work unit.

Completed and deleted tasks go to history. At the start of each week (Monday 00:00 local) the previous weeks'
history is archived: hidden from the interface but never deleted (archived_at; exports and backups keep it).
Pending tasks are never archived.
"""
from pathlib import Path

from . import config, db, jornadas, timeutil

MIGRATIONS = [
    """
    CREATE TABLE tasks (
        id INTEGER PRIMARY KEY,
        title TEXT NOT NULL,
        project_id INTEGER,
        position INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'done', 'deleted')),
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        closed_at REAL,
        is_demo INTEGER NOT NULL DEFAULT 0
    );
    """,
    # 2026-10-24: the owner can mark a task as important (only changes its feedback; never touches projects)
    "ALTER TABLE tasks ADD COLUMN important INTEGER NOT NULL DEFAULT 0;",
    # 2026-10-26 (V1): a task can be a Today reference to a work unit in pulso.db
    "ALTER TABLE tasks ADD COLUMN work_unit_id INTEGER;",
    # 2026-10-26 (QA): the weekly cleanup archives history instead of deleting it
    "ALTER TABLE tasks ADD COLUMN archived_at REAL;",
    # 2026-11-23 (V2): an optional work label (institution or client) for an independent task; never a project
    "ALTER TABLE tasks ADD COLUMN label TEXT;",
    # 2026-11-25 (V2): subtasks of a Hoy task (a checklist: «QA con GPT», «aplicarlo en Claude», «responsive»…).
    # When the task is a work unit's Hoy reference they belong to the unit (work_unit_id), so they survive
    # «Quitar de hoy» and come back the next time the unit is chosen. Removing one only marks it.
    """
    CREATE TABLE subtasks (
        id INTEGER PRIMARY KEY,
        task_id INTEGER NOT NULL,
        work_unit_id INTEGER,
        title TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'done', 'deleted')),
        position INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL,
        closed_at REAL
    );
    CREATE INDEX subtasks_task ON subtasks(task_id);
    CREATE INDEX subtasks_unit ON subtasks(work_unit_id);
    """,
    # 2026-11-30: daily routines belong to each person's data (not the code). A catalog of common ones to keep or
    # leave out, plus the person's own. A removed own routine is only marked (its past Hoy tasks keep their label).
    """
    CREATE TABLE routines (
        key TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        icon TEXT,
        active INTEGER NOT NULL DEFAULT 1,
        custom INTEGER NOT NULL DEFAULT 0,
        deleted INTEGER NOT NULL DEFAULT 0,
        position INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    );
    """,
    # 2026-11-30: a routine may have a time (HH:MM) and an end (optional): while it is that time, its icon shows on
    # Hoy's clock (e.g. «Comer» 12:00–14:00).
    """
    ALTER TABLE routines ADD COLUMN at TEXT;
    ALTER TABLE routines ADD COLUMN until TEXT;
    """,
    # 2026-11-30: a task in Hoy may have a time (an appointment at 17:00) and an optional end; while it is that time,
    # its icon shows on Hoy's clock. Set when a «Cita con…» goes to Hoy, or by editing the task.
    """
    ALTER TABLE tasks ADD COLUMN at TEXT;
    ALTER TABLE tasks ADD COLUMN until TEXT;
    """,
    """
    ALTER TABLE tasks ADD COLUMN scheduled_for TEXT;
    CREATE TABLE task_deferrals(day TEXT NOT NULL, task_id INTEGER NOT NULL, PRIMARY KEY(day, task_id));
    CREATE TABLE daily_reviews(day TEXT PRIMARY KEY, ready INTEGER NOT NULL DEFAULT 0,
                              earned INTEGER NOT NULL DEFAULT 0, seen INTEGER NOT NULL DEFAULT 0);
    INSERT INTO daily_reviews(day,earned,seen)
        SELECT DISTINCT date(closed_at,'unixepoch','localtime'),1,1 FROM tasks
        WHERE status='done' AND is_demo=0 AND closed_at IS NOT NULL
        AND date(closed_at,'unixepoch','localtime') < date('now','localtime');
    """,
]


def connect(path: Path | None = None):
    return db.open_db(path or config.tasks_db_path(), MIGRATIONS)


def _title(title) -> str:
    title = " ".join(str(title or "").split())
    if not title:
        raise ValueError("La tarea necesita un texto")
    return title[:300]


def get(conn, tid):
    r = conn.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
    return dict(r) if r else None


def create(conn, title, project_id=None, is_demo=False, important=False, work_unit_id=None, label=None, tomorrow=False) -> dict:
    now = timeutil.now()
    pos = conn.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM tasks WHERE status='pending'").fetchone()[0]
    label = " ".join(str(label or "").split())[:60] or None
    with jornadas.changing_plan(conn) as day:
        cur = conn.execute("INSERT INTO tasks(title, project_id, position, created_at, updated_at, is_demo, important, "
                           "work_unit_id, label, scheduled_for) VALUES (?,?,?,?,?,?,?,?,?,?)",
                           (_title(title), project_id or None, pos, now, now, int(is_demo), int(bool(important)),
                            work_unit_id, label, timeutil.shift_day(day, 1) if tomorrow else None))
    return get(conn, cur.lastrowid)


def update(conn, tid, title=None, project_id=..., important=None) -> dict:
    t = get(conn, tid)
    if not t:
        raise KeyError(tid)
    if title is not None:
        t["title"] = _title(title)
    if project_id is not ...:
        t["project_id"] = project_id or None
    if important is not None:
        t["important"] = int(bool(important))
    conn.execute("UPDATE tasks SET title=?, project_id=?, important=?, updated_at=? WHERE id=?",
                 (t["title"], t["project_id"], t["important"], timeutil.now(), tid))
    conn.commit()
    return get(conn, tid)


def set_time(conn, tid, at, until=None) -> dict:
    """A task's time (HH:MM) and optional end; at=None takes it away. Validated by the caller (v2/hoy/rutinas)."""
    if not conn.execute("UPDATE tasks SET at=?, until=?, updated_at=? WHERE id=?", (at, until if at else None, timeutil.now(), tid)).rowcount:
        raise KeyError(tid)
    conn.commit()
    return get(conn, tid)


def _close(conn, tid, status):
    now = timeutil.now()
    with jornadas.changing_plan(conn):
        if not conn.execute("UPDATE tasks SET status=?, closed_at=?, updated_at=? WHERE id=? AND status='pending'",
                            (status, now, now, tid)).rowcount:
            raise KeyError(tid)
    return get(conn, tid)


def completed_children(conn, task):
    children = subtasks_for(conn, [task])[task["id"]]
    if any(child["status"] == "open" for child in children):
        raise ValueError("Quedan subtareas pendientes. Márcalas en Hoy toca antes de completar la tarea madre.")
    return len(children)


def complete(conn, tid) -> dict:
    task = get(conn, tid)
    if task:
        completed_children(conn, task)
    return _close(conn, tid, "done")


def delete(conn, tid) -> dict:
    return _close(conn, tid, "deleted")


def unselect(conn, tid):
    """«Quitar de hoy»: only the daily selection disappears; the work unit stays in its project."""
    with jornadas.changing_plan(conn):
        if not conn.execute("DELETE FROM tasks WHERE id=? AND work_unit_id IS NOT NULL AND status='pending'", (tid,)).rowcount:
            raise KeyError(tid)


def restore(conn, tid) -> dict:
    pos = conn.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM tasks WHERE status='pending'").fetchone()[0]
    with jornadas.changing_plan(conn):
        if not conn.execute("UPDATE tasks SET status='pending', closed_at=NULL, scheduled_for=NULL, position=?, updated_at=? "
                            "WHERE id=? AND status!='pending' AND archived_at IS NULL", (pos, timeutil.now(), tid)).rowcount:
            raise KeyError(tid)
    return get(conn, tid)


def reorder(conn, ordered_ids: list[int]) -> list[dict]:
    pending = [t["id"] for t in list_pending(conn)]
    ids = [int(i) for i in ordered_ids if int(i) in pending]
    ids += [i for i in pending if i not in ids]  # never lose a task because of a partial list
    for pos, tid in enumerate(ids, start=1):
        conn.execute("UPDATE tasks SET position=? WHERE id=?", (pos, tid))
    conn.commit()
    return list_pending(conn)


def purge_history(conn, now=None) -> int:
    """Archive history (done/deleted) closed before this week's Monday: out of sight, never deleted. Pending tasks
    are never touched."""
    now = now if now is not None else timeutil.now()
    n = conn.execute("UPDATE tasks SET archived_at=? WHERE status IN ('done', 'deleted') AND closed_at < ? "
                     "AND archived_at IS NULL", (now, timeutil.week_start_ts(now))).rowcount
    conn.commit()
    return n


def list_pending(conn, tomorrow=False) -> list[dict]:
    day, _ = jornadas.clock()
    when = "scheduled_for=?" if tomorrow else "(scheduled_for IS NULL OR scheduled_for<=?)"
    return [dict(r) for r in conn.execute(f"SELECT * FROM tasks WHERE status='pending' AND {when} ORDER BY position,id",
                                          (timeutil.shift_day(day, 1) if tomorrow else day,))]


def reschedule(conn, ids, tomorrow, expected_day):
    with jornadas.changing_plan(conn) as day:
        if expected_day != day:
            raise ValueError("Cambió la fecha. Vuelve a revisar las tareas de hoy.")
        target = timeutil.shift_day(day, 1) if tomorrow else day
        for tid in set(map(int, ids)):
            task = get(conn, tid)
            if not task or task["status"] != "pending":
                raise ValueError("Una tarea ya no está pendiente. Vuelve a revisar la lista.")
            if tomorrow and not task["is_demo"] and (task["scheduled_for"] or day) <= day:
                conn.execute("INSERT OR IGNORE INTO task_deferrals VALUES (?,?)", (day, tid))
            elif not tomorrow:
                conn.execute("DELETE FROM task_deferrals WHERE day=? AND task_id=?", (day, tid))
            conn.execute("UPDATE tasks SET scheduled_for=?, updated_at=? WHERE id=?", (target, timeutil.now(), tid))


def _sub_owner(t) -> tuple[str, int]:
    return ("work_unit_id", t["work_unit_id"]) if t.get("work_unit_id") else ("task_id", t["id"])


def subtasks_for(conn, task_list) -> dict[int, list[dict]]:
    """{task id: [open and done subtasks, in order]} for the given tasks (deleted ones stay out of sight)."""
    out = {}
    for t in task_list:
        col, val = _sub_owner(t)
        out[t["id"]] = [dict(r) for r in conn.execute(
            f"SELECT id, title, status FROM subtasks WHERE {col}=? AND status!='deleted' ORDER BY position, id", (val,))]
    return out


def add_subtask(conn, tid, title) -> dict:
    t = get(conn, tid)
    if not t:
        raise KeyError(tid)
    col, val = _sub_owner(t)
    pos = conn.execute(f"SELECT COALESCE(MAX(position), 0) + 1 FROM subtasks WHERE {col}=?", (val,)).fetchone()[0]
    cur = conn.execute("INSERT INTO subtasks(task_id, work_unit_id, title, position, created_at) VALUES (?,?,?,?,?)",
                       (t["id"], t["work_unit_id"], _title(title), pos, timeutil.now()))
    conn.commit()
    return dict(conn.execute("SELECT * FROM subtasks WHERE id=?", (cur.lastrowid,)).fetchone())


def set_subtask(conn, sid, status) -> None:
    """open ↔ done (the check) or deleted (out of sight; the row stays)."""
    if status not in ("open", "done", "deleted"):
        raise ValueError("Estado de subtarea desconocido")
    closed = timeutil.now() if status != "open" else None
    if not conn.execute("UPDATE subtasks SET status=?, closed_at=? WHERE id=?", (status, closed, sid)).rowcount:
        raise KeyError(sid)
    conn.commit()


def history(conn) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM tasks WHERE status!='pending' AND archived_at IS NULL "
                                          "ORDER BY closed_at DESC")]
