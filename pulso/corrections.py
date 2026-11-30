"""Append-only corrections. History is never rewritten; the latest correction per
(signal, dimension) wins, and an 'undo' correction cancels an earlier one."""
from collections import defaultdict

from . import timeutil

KINDS = {
    "set_project": "project",       # value: project id, or "" for "no pertenece a ningún proyecto"
    "not_progress": "progress",     # "esto no fue progreso"
    "confirm_progress": "progress",  # "esto sí fue progreso"
    "not_blocked": "blocked",       # "esto no estaba bloqueado"
    "not_scope": "scope",           # "esto no cambió el alcance"
    "undo": None,                   # value: correction id to cancel
}


def add(conn, signal_keys, kind, value=None, note=None, is_demo=False) -> list[int]:
    if kind not in KINDS:
        raise ValueError(f"Corrección desconocida: {kind}")
    ids = []
    for key in signal_keys:
        cur = conn.execute("INSERT INTO corrections(created_at, signal_key, kind, value, note, is_demo) "
                           "VALUES (?,?,?,?,?,?)",
                           (timeutil.now(), key, kind, None if value is None else str(value), note, int(is_demo)))
        ids.append(cur.lastrowid)
    conn.commit()
    return ids


def effective(conn) -> dict:
    """{signal_key: {dimension: (kind, value, correction_id)}}"""
    rows = [dict(r) for r in conn.execute("SELECT * FROM corrections ORDER BY id")]
    undone = {int(r["value"]) for r in rows if r["kind"] == "undo" and r["value"]}
    out = defaultdict(dict)
    for r in rows:
        dim = KINDS.get(r["kind"])
        if dim and r["id"] not in undone:
            out[r["signal_key"]][dim] = (r["kind"], r["value"], r["id"])
    return out
