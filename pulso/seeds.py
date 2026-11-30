"""Versioned bootstrap of the user's initial real projects.

Seeds are real local projects (not demo data). Only the name and the minimal description the
user provided are stored; objective, milestone, decisions and progress stay "por reconstruir"
until ChatGPT evidence is imported. Each seed is created at most once (tracked by seed_key), so a
seed the user deleted, paused or renamed is never recreated or overwritten.
To add seeds in the future: append entries and bump SEED_VERSION.

Retiring a seed (the owner said it is no longer a project) is a recorded state change, never an erasure
(AGENTS.md rule 7): the project goes to `deleted` with a log line, its evidence and links stay, and
discovery never proposes it again. A retired seed is still created on a clean install (and retired at
once) so every data folder ends in the same state.
"""
from . import db, perfil, projects, timeutil

SEED_VERSION = "2"

SEEDS = perfil.SEEDS          # the owner's first projects: pulso/perfil_dueno.py (empty in a shared copy)


def ensure(conn) -> list[int]:
    """Create missing seeds and apply retirements once. Returns the ids of live seeds created now."""
    existing = {r[0] for r in conn.execute("SELECT seed_key FROM projects WHERE seed_key IS NOT NULL")}
    created = []
    now = timeutil.now()
    for s in SEEDS:
        if s["key"] in existing or db.get_meta(conn, "seed:" + s["key"]):
            continue
        cur = conn.execute("INSERT INTO projects(name, status, origin, seed_key, hint, is_demo, created_at, updated_at) "
                           "VALUES (?, 'active', 'seed', ?, ?, 0, ?, ?)", (s["name"], s["key"], s["hint"], now, now))
        projects.log(conn, cur.lastrowid, "seeded", f"semilla v{SEED_VERSION}")
        db.set_meta(conn, "seed:" + s["key"], SEED_VERSION)
        if not s.get("retired"):
            created.append(cur.lastrowid)
    for s in SEEDS:
        if not s.get("retired") or db.get_meta(conn, "seed_retired:" + s["key"]):
            continue
        row = conn.execute("SELECT id, status FROM projects WHERE seed_key=?", (s["key"],)).fetchone()
        if row and row["status"] not in ("deleted", "merged"):
            projects.delete(conn, row["id"])
            projects.log(conn, row["id"], "retired", s["retired"])
        db.set_meta(conn, "seed_retired:" + s["key"], s["retired"])
    db.set_meta(conn, "seeds_version", SEED_VERSION)
    conn.commit()
    return created
