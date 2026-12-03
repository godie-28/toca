"""Trabajo · Mis proyectos (Barrerapp V2) over the real data, through V1's domain code.

Separate on purpose: portfolio state (the control profile) · work-unit state · selection for Hoy · verified progress ·
history. Choosing «Hacer hoy» creates a reference; committing a proposal is the owner's explicit act; completing a unit
is human evidence («hecha»), never «verificada»; independent tasks never create or change projects.
"""
import sqlite3
import time
from pathlib import Path

from pulso import emblemas, institutions, perfil, projects, tasks, workunits

from .control.sync import V1_TO_PORTFOLIO, norm as ctl_norm

PORTFOLIO_ORDER = ("en desarrollo", "incubación", "en espera", "pausado", "reserva", "por revisar", "cerrado", "descartado")
SCOPE_TITLES = {"madres": "Proyectos madre", "trabajo": "Trabajo", "mis_proyectos": "Mis proyectos", "herramientas": "Herramientas personales",
                "candidatos": "Sin contexto suficiente", "sin_clasificar": "Sin clasificar"}


LIVE = ("en desarrollo", "incubación", "en espera", "pausado", "reserva")


def badge_index(ctl):
    return institutions._declared(ctl.conn), {ctl_norm(n): k for k, n in institutions.names(ctl.conn).items()}


def badge_key(ctl, e, idx=None):
    """The single badge rule for every screen (Hoy, Trabajo, Mis proyectos): an entity shows the approved emblem of the
    institution the owner declared for it; otherwise None (the screens draw one neutral placeholder). Never inferred
    from names, never chosen per screen."""
    declared, by_name = idx or badge_index(ctl)
    pid = e["v1"]["project_id"] if e.get("v1") else None
    if pid:
        chosen = emblemas.for_project(ctl.conn, pid)        # the person's own choice comes first
        if chosen:
            return chosen
        row = ctl.conn.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
        inst = institutions.for_project(dict(row), ctl.conn, declared) if row else {}
        return inst.get("key") if inst.get("confirmed") else None
    return by_name.get(ctl_norm(e.get("institution"))) if e.get("institution") else None


def projects_view(ctl) -> dict:
    """Every entity of the control model, with its units and Hoy selection, grouped the way the screens need."""
    model = ctl.app_model()
    refs = workunits.today_refs(ctl.tconn)
    idx = badge_index(ctl)
    out = []
    for e in model["projects"]:
        if not e.get("name") and not e.get("v1"):        # a deleted project's leftover registration: nothing to show
            continue
        p = dict(e)
        pid = e["v1"]["project_id"] if e.get("v1") else None
        p["project_id"] = pid
        p["institution_key"] = badge_key(ctl, e, idx)
        p["emblem"] = emblemas.for_project(ctl.conn, pid) if pid else None
        if pid:
            c = workunits.counts(ctl.conn, pid)
            p["scope_units"] = sum(c[s] for s in workunits.SCOPE)
            p["resolved"] = sum(c[s] for s in workunits.RESOLVED)
            units = []
            for w in workunits.for_project(ctl.conn, pid):
                if w["state"] == "discarded":
                    continue
                units.append({"id": w["id"], "title": w["title"], "state": w["state"], "label": workunits.LABELS[w["state"]],
                              "today": w["id"] in refs, "done_at": w["done_at"]})
            p["units"] = units
            last = ctl.conn.execute("SELECT MAX(ts) FROM capture_context WHERE project_id=?", (pid,)).fetchone()[0]
            p["last_activity"] = last
        else:
            p.update(scope_units=0, resolved=0, units=[], last_activity=None)
        out.append(p)
    by_pid = {p["project_id"]: p for p in out if p["project_id"]}
    for t in ctl.tconn.execute("SELECT id, project_id, title, closed_at FROM tasks WHERE status='done' "
                               "AND work_unit_id IS NULL AND project_id IS NOT NULL AND is_demo=0"):
        if t["project_id"] in by_pid:
            by_pid[t["project_id"]].setdefault("done_tasks", []).append(dict(t))
    by_id = {p["id"]: p for p in out}
    for p in out:
        p["children"] = [c["id"] for c in out if c.get("parent") == p["id"]]
        p["merged_here"] = [c["id"] for c in out if c.get("merge_into") == p["id"]]
        p["related_names"] = [{"id": r["id"], "note": r.get("note"), "name": by_id[r["id"]]["name"] if r["id"] in by_id else r["id"]}
                              for r in p.get("related") or []]
    # Counts include the whole task history, including archived and tomorrow's loose tasks.
    loose = {row[0]: row[1:] for row in ctl.tconn.execute(
        "SELECT project_id, SUM(status='pending'), SUM(status='done') FROM tasks "
        "WHERE work_unit_id IS NULL AND project_id IS NOT NULL AND is_demo=0 "
        "AND status IN ('pending','done') GROUP BY project_id")}
    history = {row[0] for row in ctl.conn.execute("SELECT DISTINCT project_id FROM work_units")}
    history.update(row[0] for row in ctl.tconn.execute(
        "SELECT DISTINCT project_id FROM tasks WHERE project_id IS NOT NULL AND work_unit_id IS NULL AND is_demo=0"))

    def totals(p, visited):
        has_history = p["project_id"] in history
        pending, done = loose.get(p["project_id"], (0, 0))
        for unit in p["units"]:
            if unit["state"] in workunits.RESOLVED:
                done += 1
            else:
                pending += 1
        for cid in p["children"]:
            child = by_id[cid]
            if cid in visited or child.get("merge_into") or child.get("state") == "descartado":
                continue
            child_pending, child_done, child_history = totals(child, visited | {cid})
            has_history |= child_history
            if child.get("state") in LIVE:
                pending += child_pending
            done += child_done
        return pending, done, has_history

    for p in out:
        pending, done, p["has_task_history"] = totals(p, {p["id"]})
        p["task_progress"] = {"pending": pending, "done": done}
    mothers = [p["id"] for p in out if p.get("role") == "madre" and not p.get("parent")]
    return {"projects": out, "order": PORTFOLIO_ORDER, "scopes": SCOPE_TITLES, "mothers": mothers,
            "institution_emblems": [{"key": k, "name": n} for k, n in perfil.INSTITUTIONS.items()]}


def completion_context(ctl, pid):
    """Celebrate the nearest finished task group, while its top-level project stays open."""
    if not pid:
        return {}
    view = projects_view(ctl)
    by_id = {p["id"]: p for p in view["projects"]}
    p = next((p for p in by_id.values() if p["project_id"] == pid), None)
    group = None
    seen = set()
    while p and p.get("parent"):
        if p["id"] in seen or p.get("merge_into") or p.get("state") not in LIVE:
            return {}
        seen.add(p["id"])
        progress = p["task_progress"]
        if not group and progress["done"] and not progress["pending"]:
            group = p
        p = by_id.get(p["parent"])
    if not p or p["id"] not in view["mothers"]:
        return {}
    result = {}
    if group:
        result.update(level="cinematic", reason="mother_task", mother_name=group["name"],
                      child_count=group["task_progress"]["done"], child_kind="daily", project_name=p["name"])
    if p["task_progress"]["done"] and not p["task_progress"]["pending"]:
        result["current_project"] = p["name"]
    return result


def loose_tasks(ctl) -> list[dict]:
    # routines (shower, coffee…) live in Hoy only, never in Trabajo
    return [t for t in tasks.list_pending(ctl.tconn) if not t["work_unit_id"] and not (t["label"] or "").startswith("rutina:")]


WORK_LABELS = perfil.WORK_LABELS              # the owner's workplaces (pulso/perfil_dueno.py; none in a shared copy)
WORK_LABEL_ENTITY = perfil.WORK_LABEL_ENTITY


def hoy_context(ctl) -> dict:
    """What Hoy may show as «your projects»: only live entities inside the six mother trees (presentation filter;
    nothing is changed). V1 project id → its entity, mother, badge and state; work labels → their entity's badge."""
    model = ctl.app_model()["projects"]
    E = {e["id"]: e for e in model}
    idx = badge_index(ctl)
    mothers = {e["id"] for e in model if e.get("role") == "madre" and not e.get("parent")}

    def root(cid):
        seen = set()
        while cid in E and E[cid].get("parent") and cid not in seen:
            seen.add(cid)
            cid = E[cid]["parent"]
        return cid
    by_pid = {}
    # Older portfolios have root entries that have never held a task of their own.
    unlinked_mothers = [{"cid": e["id"], "name": e["name"]} for e in model
                        if e["id"] in mothers and e.get("name") and not e.get("v1")
                        and not e.get("merge_into") and e.get("state") not in ("cerrado", "descartado")
                        and not ctl._pid(e["id"])]
    for e in model:
        if not e.get("v1") or e.get("merge_into"):
            continue
        r = root(e["id"])
        if r not in mothers or (e["id"] != r and e.get("state") not in LIVE):
            continue
        by_pid[str(e["v1"]["project_id"])] = {"cid": e["id"], "name": e["name"], "mother": r, "mother_name": E[r]["name"],
                                              "parent": e.get("parent"), "is_mother": e["id"] == r, "state": e.get("state"), "role": e.get("role"),
                                              "badge": badge_key(ctl, e, idx)}
    labels = {lab: badge_key(ctl, E[cid], idx) if cid in E else None for lab, cid in WORK_LABEL_ENTITY.items()}
    return {"rel": by_pid, "unlinked_mothers": unlinked_mothers, "label_badges": labels,
            "live_total": sum(1 for v in by_pid.values() if not v["is_mother"])}


def labels(ctl) -> list[str]:
    return list(WORK_LABELS)


def capture_status(data_dir: Path) -> dict:
    """Last captured event per source (read-only)."""
    ev = Path(data_dir) / "evidence.db"
    out = {}
    if not ev.is_file():
        return out
    c = sqlite3.connect(f"file:{ev}?mode=ro", uri=True, timeout=5)
    try:
        for src, n, last in c.execute("SELECT source, COUNT(*), MAX(ts) FROM raw_evidence GROUP BY source"):
            out[src] = {"events": n, "last": last}
        r = c.execute("SELECT at, error FROM ingest_log ORDER BY id DESC LIMIT 1").fetchone()
        out["_ingest"] = {"at": r[0], "error": r[1]} if r else None
    finally:
        c.close()
    return out


def act(ctl, action, body) -> dict:
    if action == "do_today":
        workunits.do_today(ctl.conn, ctl.tconn, int(body["work_unit_id"]))
    elif action == "remove_today":
        workunits.remove_today(ctl.tconn, int(body["work_unit_id"]))
    elif action == "commit_unit":                      # the owner turns a proposal into a commitment
        w = workunits.get(ctl.conn, int(body["work_unit_id"]))
        if not w or w["state"] != "proposed":
            raise ValueError("Solo una propuesta se compromete")
        workunits.set_state(ctl.conn, w["id"], "committed", "user", detail="comprometida por el dueño")
        if body.get("today"):
            workunits.do_today(ctl.conn, ctl.tconn, w["id"])
    elif action == "complete_unit":
        wid = int(body["work_unit_id"])
        workunits.complete(ctl.conn, wid, via="project")
        t = workunits.today_refs(ctl.tconn, include_future=True).get(wid)
        if t:
            tasks.complete(ctl.tconn, t["id"])
    elif action == "reopen_unit":
        workunits.reopen(ctl.conn, int(body["work_unit_id"]))
    elif action == "add_unit":
        state = body.get("state", "proposed")
        pid = body.get("project_id")
        if "mother_id" in body:
            if pid is not None or not str(body.get("title") or "").strip() or state not in ("proposed", "committed"):
                raise ValueError("Revisa el proyecto y la tarea")
            pid = ctl.project_for_mother(body["mother_id"])
        w = workunits.create(ctl.conn, int(pid), body["title"], state=state)
        if body.get("today") and state == "committed":
            workunits.do_today(ctl.conn, ctl.tconn, w["id"])
    elif action == "add_branch":                       # the (+) in the tree: a branch under a mother or a branch
        return ctl.add_branch(body["parent_id"], body.get("name"), body.get("role", "derivado"), body.get("state", "incubación"))
    elif action == "set_emblem":                       # the person chooses a project's emblem (None = default)
        emblemas.choose(ctl.conn, int(body["project_id"]), body.get("emblem"))
    elif action == "add_project":                      # «Nuevo proyecto» in Mis proyectos (copies to share)
        return ctl.add_project(body.get("name"))
    elif action == "rename_project":
        pid = int(body["project_id"])
        name = " ".join(str(body.get("name") or "").split())
        if not name:
            raise ValueError("El nombre no puede quedar vacío")
        others = [e for e in ctl.app_model()["projects"] if (e.get("v1") or {}).get("project_id") != pid]
        if any(ctl_norm(e.get("name")) == ctl_norm(name) for e in others):
            raise ValueError(f"Ya tienes un proyecto llamado «{name}»")
        projects.rename(ctl.conn, pid, name, source="app")
    elif action == "delete_project":                   # recorded state, nothing erased (its history stays)
        pid = int(body["project_id"])
        for w in workunits.for_project(ctl.conn, pid):
            workunits.remove_today(ctl.tconn, w["id"], include_future=True)
        projects.delete(ctl.conn, pid)
        # its place in Mis proyectos goes too (the control registry keeps the row, marked retired)
        ctl.cdb.execute("UPDATE entities SET retired_at=? WHERE project_id=? AND retired_at IS NULL", (time.time(), pid))
        ctl.cdb.commit()
    elif action == "discard_unit":                     # «Eliminar tarea» (shared copy): recorded as discarded, kept in history
        wid = int(body["work_unit_id"])
        workunits.remove_today(ctl.tconn, wid, include_future=True)
        workunits.set_state(ctl.conn, wid, "discarded", "user", detail="eliminada desde Mis proyectos")
    elif action == "add_task":
        tasks.create(ctl.tconn, body["title"], label=body.get("label"))
    elif action == "complete_task":
        t = tasks.get(ctl.tconn, int(body["task_id"]))
        if not t or t["work_unit_id"]:
            raise ValueError("Esa tarea no es independiente")
        tasks.complete(ctl.tconn, t["id"])
    else:
        raise KeyError(action)
    return {"at": time.time()}


__all__ = ["projects_view", "loose_tasks", "labels", "capture_status", "act", "V1_TO_PORTFOLIO"]
