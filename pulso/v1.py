"""Barrerapp V1: the version marker and the one-time start of V1 (the owner's six active projects, 2026-10-26).

Identity before creation: an existing project with the same seed key or a clearly similar name is reused (renamed to
the owner's wording, its evidence kept), never duplicated. Other confirmed projects go to «en espera» (recorded, never
deleted); candidates stay candidates for the Depuración review. Runs once (meta v1:bootstrap); every change is logged.
"""
from . import db, flow, institutions, perfil, projects, timeutil, workunits

VERSION = "Barrerapp V1"
BUILD = "1.0.3"          # 1.0.3: captura web 1.0.6 (2026-10-26)

SIX = perfil.SIX              # the owner's six projects: pulso/perfil_dueno.py (empty in a shared copy)


def _similar(conn, name):
    want = flow.tokens(name)
    for p in projects.list_projects(conn, projects.LIVE + ("candidate",)):
        have = flow.tokens(p["name"])
        if want and have and len(want & have) / len(want | have) >= 0.6:
            return p
    return None


def ensure(conn) -> list[int]:
    if db.get_meta(conn, "v1:bootstrap"):
        return []
    now = timeutil.now()
    six = []
    for spec in SIX:
        row = conn.execute("SELECT * FROM projects WHERE seed_key=? AND status NOT IN ('merged','deleted')",
                           (spec["seed"],)).fetchone()
        p = projects.get(conn, row["id"]) if row else _similar(conn, spec["name"])
        if p:
            if p["name"] != spec["name"]:
                projects.rename(conn, p["id"], spec["name"], "owner_v1")
            if not p.get("seed_key"):
                conn.execute("UPDATE projects SET seed_key=? WHERE id=?", (spec["seed"], p["id"]))
            if p["status"] != "active":
                projects.set_status(conn, p["id"], "active", "cierre V1: proyecto activo del dueño")
            pid = p["id"]
        else:
            pid = conn.execute("INSERT INTO projects(name, status, origin, seed_key, is_demo, created_at, updated_at) "
                               "VALUES (?, 'active', 'v1', ?, 0, ?, ?)", (spec["name"], spec["seed"], now, now)).lastrowid
            projects.log(conn, pid, "created_v1", "proyecto activo declarado por el dueño (cierre V1)")
        if spec.get("institution") and not institutions.for_project(projects.get(conn, pid), conn)["confirmed"]:
            institutions.declare(conn, pid, spec["institution"])
        if spec.get("objective"):
            projects.set_fact(conn, pid, "objective", spec["objective"], "manual")
        for title in spec.get("units", []):
            workunits.create(conn, pid, title, "committed", origin="v1_seed", commit=False)
        six.append(pid)
    for p in projects.list_projects(conn, ["active"]):
        if p["id"] not in six and not p["is_demo"]:
            projects.set_status(conn, p["id"], "waiting", "cierre V1: solo los seis proyectos del dueño quedan activos")
    db.set_meta(conn, "v1:bootstrap", timeutil.today())
    conn.commit()
    return six
