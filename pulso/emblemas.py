"""The emblem a person chooses for a project (2026-11-30).

An emblem is either an icon of the library shipped with the app («ico:NAME», pulso/web/iconos.js, Lucide) or the key of
an institution emblem (the owner's approved marks). The choice is the person's: it is never inferred. It is recorded
append-only in project_emblems (the latest row wins); choosing «none» records NULL and the project goes back to its
default (its institution's emblem, or the neutral mark).
"""
import re

from . import perfil, timeutil

ICON = re.compile(r"^ico:[a-z0-9][a-z0-9-]{0,39}$")


def valid(emblem) -> bool:
    return emblem is None or bool(ICON.match(str(emblem))) or emblem in perfil.INSTITUTIONS


def choose(conn, project_id: int, emblem):
    emblem = (str(emblem).strip() or None) if emblem is not None else None
    if not valid(emblem):
        raise ValueError("Ese emblema no existe")
    if not conn.execute("SELECT 1 FROM projects WHERE id=?", (int(project_id),)).fetchone():
        raise KeyError(project_id)
    conn.execute("INSERT INTO project_emblems(project_id, emblem, created_at) VALUES (?,?,?)",
                 (int(project_id), emblem, timeutil.now()))
    conn.commit()


def current(conn) -> dict:
    """project_id → chosen emblem (only projects whose latest choice is not «none»)."""
    out = {}
    for pid, emblem in conn.execute("SELECT project_id, emblem FROM project_emblems ORDER BY id"):
        out[pid] = emblem
    return {pid: e for pid, e in out.items() if e}


def for_project(conn, project_id) -> str | None:
    r = conn.execute("SELECT emblem FROM project_emblems WHERE project_id=? ORDER BY id DESC LIMIT 1",
                     (int(project_id),)).fetchone()
    return r[0] if r else None
