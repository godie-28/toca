"""«Hoy» (Barrerapp V2): over the real data (default since 2026-11-23) or over a disposable sandbox copy.

Real mode works on the store's pulso.db / tasks.db through V1's domain code only; it has no scenarios and no reset.

The sandbox holds copies of pulso.db and tasks.db taken from the V2 snapshot; the prototype changes only those copies,
using V1's own domain code (pulso.workunits / pulso.tasks), so PROJECT → WORK UNIT → HOY keeps V1's rules:
«Hacer hoy» creates a reference (never a copy), completing it from Hoy completes the same work unit (human evidence,
never «verified»), removing it from Hoy leaves the unit untouched, independent tasks never change a project.

Scenarios rebuild the sandbox from the snapshot:
  real       the copy as it is
  vacio      Hoy without pending items (the empty state)
  en_marcha  three work units and one independent task already chosen for today
  textos     plus a demo project and tasks with very long texts (marked is_demo)
"""
import json
import os
import shutil
import time

from .. import paths
from . import rutinas

from pulso import db as pdb, institutions, jornadas, perfil, tasks, timeutil, workunits  # noqa: E402

SCENARIOS = {"real": "Copia de tus datos", "vacio": "Hoy vacío", "en_marcha": "Día en marcha",
             "textos": "Textos largos"}
LONG = ("Reconstruir el sistema de recepción de evidencias de las tres fuentes de captura y documentar, con ejemplos "
        "reales y casos límite, qué ocurre cuando una conversación cambia de proyecto a mitad de semana")


# Everyday routines (owner's request 2026-11-23): one tap puts them in Hoy (or logs them as already done), so even a
# shower gets registered here. Stored as ordinary loose tasks labelled «rutina:<key>» — never a project, never Trabajo.
ROUTINES = perfil.ROUTINES    # the owner's routines (pulso/perfil_dueno.py); a shared copy starts without any
ROUTINE_PREFIX = "rutina:"


class Store:
    def __init__(self, data_dir=None):
        """data_dir=None → the sandbox (scenarios, reset). A data folder → that real data, no reset."""
        self.daily_groups = set()
        self.real = data_dir is not None
        self.dir = paths.sandbox_dir() if not self.real else data_dir
        os.environ["PULSO_DATA_DIR"] = str(self.dir)     # any V1 helper that writes goes to this same folder
        self.dir.mkdir(parents=True, exist_ok=True)
        if not self.real and not (self.dir / "pulso.db").is_file():
            self.reset("real")
        else:
            self._open()

    # ------------------------------------------------------------ sandbox lifecycle
    def _open(self):
        self.conn = pdb.connect(self.dir / "pulso.db")
        self.tconn = tasks.connect(self.dir / "tasks.db")
        rutinas.ensure(self.tconn)                        # the person's routines (filled once, then theirs)
        f = self._meta_file()
        self.meta = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {"scenario": "real", "log": []}

    def _meta_file(self):
        # the reward log is screen state, not history: in real mode it lives in the local cache, never in the store
        return paths.cache() / "hoy_state.json" if self.real else self.dir / "state.json"

    def _save(self):
        self._meta_file().write_text(json.dumps(self.meta, ensure_ascii=False), encoding="utf-8")

    def close(self):
        for c in ("conn", "tconn"):
            if getattr(self, c, None):
                getattr(self, c).close()
                setattr(self, c, None)

    def reset(self, scenario="real"):
        if self.real:
            raise ValueError("Los escenarios solo existen en la copia de prueba")
        if scenario not in SCENARIOS:
            raise ValueError("Escenario desconocido")
        self.close()
        snap = paths.snapshot_dir()
        if not (snap / "pulso.db").is_file():
            paths.take_snapshot()
        for name in ("pulso.db", "tasks.db"):
            for suffix in ("", "-wal", "-shm"):
                f = self.dir / (name + suffix)
                if f.exists():
                    f.unlink()
            if (snap / name).is_file():
                shutil.copy2(snap / name, self.dir / name)
        self._open()
        self.meta = {"scenario": scenario, "log": [], "reset_at": time.time()}
        today = timeutil.now()
        for t in tasks.list_pending(self.tconn) + tasks.list_pending(self.tconn, tomorrow=True):  # every scenario starts from a clean Hoy
            if t["work_unit_id"]:
                tasks.unselect(self.tconn, t["id"])
            else:
                tasks.delete(self.tconn, t["id"])
        if scenario in ("en_marcha", "textos"):
            for p in self._proposals(3):
                workunits.do_today(self.conn, self.tconn, p["id"])
            tasks.create(self.tconn, "Responder a Carlos sobre el dominio temporal")
        if scenario == "textos":
            pid = self.conn.execute(
                "INSERT INTO projects(name, status, origin, is_demo, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                ("Proyecto de demostración con un nombre deliberadamente largo para comprobar cortes y legibilidad",
                 "active", "manual", 1, today, today)).lastrowid
            self.conn.commit()
            w = workunits.create(self.conn, pid, LONG, is_demo=True)
            workunits.create(self.conn, pid, "Unidad corta", is_demo=True)
            workunits.do_today(self.conn, self.tconn, w["id"])
            tasks.create(self.tconn, "Tarea independiente con un texto muy largo: " + LONG.lower(), is_demo=True)
        self._save()
        return self.state()

    # ------------------------------------------------------------ reading
    def _projects(self, statuses=("active",)):
        rows = self.conn.execute("SELECT * FROM projects WHERE status IN (%s) AND deleted_at IS NULL "
                                 "ORDER BY updated_at DESC" % ",".join("?" * len(statuses)), statuses).fetchall()
        declared = institutions._declared(self.conn)
        out = []
        for r in rows:
            p = dict(r)
            inst = institutions.for_project(p, self.conn, declared)
            c = workunits.counts(self.conn, p["id"])
            scope = sum(c[s] for s in workunits.SCOPE)
            resolved = sum(c[s] for s in workunits.RESOLVED)
            last = self.conn.execute("SELECT MAX(ts) FROM capture_context WHERE project_id=?", (p["id"],)).fetchone()[0]
            units = [dict(w, state_label=workunits.LABELS[w["state"]]) for w in
                     workunits.for_project(self.conn, p["id"], workunits.SCOPE)]
            out.append({"id": p["id"], "name": p["name"], "status": p["status"], "is_demo": p["is_demo"],
                        "institution": inst.get("key"), "institution_name": inst.get("name"),
                        "scope": scope, "resolved": resolved, "open": c["committed"] + c["in_progress"],
                        "last_activity": last, "units": units})
        return out

    def _proposals(self, n=3):
        """Up to n open work units of active projects: in progress first, then committed; never already in Hoy."""
        refs = workunits.today_refs(self.tconn, include_future=True)
        rows = self.conn.execute(
            "SELECT w.*, p.name AS project_name FROM work_units w JOIN projects p ON p.id=w.project_id "
            "WHERE p.status='active' AND p.deleted_at IS NULL AND w.state IN ('in_progress','committed') "
            "ORDER BY CASE w.state WHEN 'in_progress' THEN 0 ELSE 1 END, w.updated_at DESC, w.position").fetchall()
        allowed = getattr(self, "allowed", None)        # set by the server: only the six mother trees
        if allowed is not None:
            rows = [r for r in rows if r["project_id"] in allowed]
        out, seen = [], set()
        for r in rows:                                   # one per project first, so the three are varied
            if r["id"] in refs or r["project_id"] in seen:
                continue
            seen.add(r["project_id"])
            out.append(dict(r))
        for r in rows:
            if len(out) >= n:
                break
            if r["id"] not in refs and all(o["id"] != r["id"] for o in out):
                out.append(dict(r))
        return out[:n]

    def backlog(self) -> list[dict]:
        """Open work units waiting outside Hoy (proposed, committed, in progress), of the projects Hoy may show (the six
        mother trees when the server says so). Read-only; grouped by project in the page."""
        refs = workunits.today_refs(self.tconn, include_future=True)
        rows = self.conn.execute(
            "SELECT w.id, w.title, w.state, w.project_id FROM work_units w JOIN projects p ON p.id=w.project_id "
            "WHERE p.deleted_at IS NULL AND p.status IN ('active','waiting','someday','paused') "
            "AND w.state IN ('proposed','committed','in_progress') "
            "ORDER BY CASE w.state WHEN 'in_progress' THEN 0 WHEN 'committed' THEN 1 ELSE 2 END, w.updated_at DESC, w.position"
        ).fetchall()
        allowed = getattr(self, "allowed", None)
        return [dict(r) for r in rows if r["id"] not in refs and (allowed is None or r["project_id"] in allowed)]

    # ------------------------------------------------------------ routines: choose from the list, add your own
    def routine_set(self, key, on):
        rutinas.set_active(self.tconn, key, on)
        return self.state()

    def routine_add(self, title, icon=None, at=None, until=None):
        rutinas.add(self.tconn, title, icon, at, until)
        return self.state()

    def routine_time(self, key, at=None, until=None):
        rutinas.set_time(self.tconn, key, at, until)
        return self.state()

    def routine_edit(self, key, title=None, icon=None):
        rutinas.edit(self.tconn, key, title, icon)
        return self.state()

    def routine_remove(self, key):
        rutinas.remove(self.tconn, key)
        return self.state()

    def routine(self, key, done=False, text=None, exact=False, at=None):
        title = rutinas.filled_title(self.tconn, key, text, exact)   # «Reunión con…» + «Ana», or the whole sentence
        at, _ = rutinas.clean_window(at, None)                     # «Cita con…»: only the start is asked
        if not title:
            raise KeyError(key)
        t = tasks.create(self.tconn, title, None, label=ROUTINE_PREFIX + key)
        if at:
            tasks.set_time(self.tconn, t["id"], at)
        return self.complete(t["id"]) if done else self.state()

    # ------------------------------------------------------------ editing a task already in Hoy (2026-11-30)
    def edit_task(self, tid, title=None, project_id=..., at=..., until=None):
        """Name, project and time of a pending task. A project task is the project's unit itself: its name changes
        there too and changing the project moves the unit (same unit, logged). A loose task given a project becomes a
        new unit of it, still in Hoy. A project task cannot become loose here (it is quitted from Hoy instead)."""
        t = tasks.get(self.tconn, int(tid))
        if not t or t["status"] != "pending":
            raise KeyError(tid)
        wid = t["work_unit_id"]
        pid = t["project_id"] if project_id is ... else int(project_id or 0) or None
        if at is not ... or pid != t["project_id"]:
            start, end = rutinas.clean_window(t["at"] if at is ... else at, t["until"] if at is ... else until)
            if pid in self.daily_groups and start and end:
                def minutes(clock):
                    hours, mins = map(int, clock.split(":"))
                    return hours * 60 + mins
                if minutes(end) - minutes(start) > 240:
                    raise ValueError("Una Tarea Diaria dura hasta 4 horas. Reduce el horario o divídela en dos tareas.")
        if title is not None:
            if wid:
                w = workunits.rename(self.conn, wid, title)
                workunits.sync_title(self.tconn, wid, w["title"])
            else:
                tasks.update(self.tconn, t["id"], title=title)
        if project_id is not ...:
            pid = int(project_id) if project_id not in (None, "", 0) else None
            if pid and not self.conn.execute("SELECT 1 FROM projects WHERE id=? AND status NOT IN ('deleted','merged')", (pid,)).fetchone():
                raise ValueError("Ese proyecto no existe")
            if wid and pid is None:
                raise ValueError("Es una tarea de un proyecto: muévela a otro proyecto o quítala de Hoy toca")
            if wid and pid != t["project_id"]:
                workunits.move(self.conn, wid, pid, detail="editada desde Hoy", tconn=self.tconn)
            elif not wid and pid:
                cur = tasks.get(self.tconn, t["id"])
                w = workunits.create(self.conn, pid, cur["title"], state="committed", origin="hoy")
                self.tconn.execute("UPDATE tasks SET work_unit_id=?, project_id=?, label=NULL WHERE id=?", (w["id"], pid, t["id"]))
                self.tconn.execute("UPDATE subtasks SET work_unit_id=? WHERE task_id=? AND work_unit_id IS NULL",
                                   (w["id"], t["id"]))
                self.tconn.commit()
        if at is not ...:
            tasks.set_time(self.tconn, t["id"], start, end)
        return self.state()

    def _day_start(self):
        return timeutil.day_bounds(timeutil.today())[0]

    def state(self) -> dict:
        start = self._day_start()
        projects = self._projects()
        names = {p["id"]: p for p in projects}
        for p in self._projects(("waiting", "paused", "someday", "closed")):
            names.setdefault(p["id"], p)
        pending = workunits.decorate(self.conn, tasks.list_pending(self.tconn))
        tomorrow = workunits.decorate(self.conn, tasks.list_pending(self.tconn, tomorrow=True))
        done = [t for t in workunits.decorate(self.conn, tasks.history(self.tconn))
                if t["status"] == "done" and (t["closed_at"] or 0) >= start]
        for t in pending + tomorrow + done:
            p = names.get(t.get("project_id"))
            t["project_name"] = p["name"] if p else None
            t["institution"] = p["institution"] if p else None
            if t.get("work_unit_id") and p:
                t["project_scope"], t["project_resolved"] = p["scope"], p["resolved"]
        subs = tasks.subtasks_for(self.tconn, pending)
        for t in pending:
            t["subtasks"] = subs.get(t["id"], [])
        others = [{"id": p["id"], "name": p["name"], "status": p["status"], "institution": p["institution"]}
                  for p in self._projects(("waiting", "paused", "someday"))]
        return {"scenario": self.meta["scenario"], "scenarios": {} if self.real else SCENARIOS, "real": self.real,
                "now": timeutil.now(),
                "today": pending, "tomorrow": tomorrow, "parallel": self._parallel(pending), "done": done, "projects": projects,
                "others": others,
                "proposals": self._proposals() if not pending else [],
                "log": self.meta["log"][-30:], "streak": jornadas.streak(self.tconn),
                "backlog": self.backlog(), "routines": rutinas.active(self.tconn), "routine_catalog": rutinas.all_(self.tconn),
                "stats": {"done": len(done), "pending": len(pending),
                          "units_done": sum(1 for t in done if t.get("work_unit_id")),
                          "projects_advanced": len({t["project_id"] for t in done if t.get("work_unit_id")})}}

    # ------------------------------------------------------------ actions
    def do_today(self, wid, commit_proposal=False):
        if commit_proposal:
            w = workunits.get(self.conn, int(wid))
            if w and w["state"] == "proposed":
                workunits.set_state(self.conn, w["id"], "committed", "user", detail="elegida para Hoy toca")
        workunits.do_today(self.conn, self.tconn, int(wid))
        return self.state()

    def add(self, title, project_id=None, label=None, tomorrow=False):
        pid = int(project_id) if project_id else None
        if pid in self.daily_groups:
            with self.conn:
                unit = workunits.create(self.conn, pid, title, origin="hoy", commit=False)
                tasks.create(self.tconn, unit["title"], pid, work_unit_id=unit["id"], tomorrow=tomorrow)
        else:
            tasks.create(self.tconn, title, pid, label=label, tomorrow=tomorrow)
        return self.state()

    def new_unit(self, project_id, title, today=True):
        w = workunits.create(self.conn, int(project_id), title)
        if today:
            workunits.do_today(self.conn, self.tconn, w["id"])
        return self.state()

    def focus(self, tid):
        ids = [t["id"] for t in tasks.list_pending(self.tconn)]
        if self.meta.get("parallel") == int(tid):      # starting the parallel one alone: back to a single focus
            self._set_parallel(None)
        tasks.reorder(self.tconn, [int(tid)] + [i for i in ids if i != int(tid)])
        return self.state()

    # Two at once (owner's request 2026-11-25): while Claude or Codex finishes one task he works on another. The
    # second «Ahora» is a screen choice (hoy_state.json), never a change to a project; it ends when either is done.
    def _parallel(self, pending):
        pid = self.meta.get("parallel")
        ok = pid and len(pending) > 1 and pending[0]["id"] != pid and any(t["id"] == pid for t in pending)
        if pid and not ok:                             # done, removed or now first: the pairing is over
            self._set_parallel(None)
        return pid if ok else None

    def _set_parallel(self, tid):
        if self.meta.get("parallel") != tid:
            self.meta["parallel"] = tid
            self._save()

    def parallel(self, tid):
        """tid → it becomes the second «Ahora»; None → back to one."""
        if tid is not None:
            ids = [t["id"] for t in tasks.list_pending(self.tconn)]
            if int(tid) not in ids:
                raise KeyError(tid)
            if ids[0] == int(tid):                     # it was the first: the next one stays as the only focus
                raise ValueError("Esa tarea ya está en «Ahora»")
            tid = int(tid)
        self._set_parallel(tid)
        return self.state()

    def add_subtask(self, tid, title):
        tasks.add_subtask(self.tconn, int(tid), title)
        return self.state()

    def set_subtask(self, sid, status):
        tasks.set_subtask(self.tconn, int(sid), status)
        return self.state()

    def reorder(self, ids):
        """The owner's own order for Hoy (dragging cards up or down); the first one is «Ahora». A partial list never
        loses a task: the ones not named keep their place after it."""
        tasks.reorder(self.tconn, [int(i) for i in ids])
        return self.state()

    def remove(self, tid):
        t = tasks.get(self.tconn, int(tid))
        if t and t["work_unit_id"]:
            tasks.unselect(self.tconn, t["id"])
        elif t:
            tasks.delete(self.tconn, t["id"])
        return self.state()

    def completion_reward(self, reward, pid, child_count, context):
        if child_count:
            reward.update(level="cinematic", reason="mother_task", mother_name=reward["title"],
                          child_count=child_count)
        if context and pid:
            reward.update(context(pid))
        reward["at"] = timeutil.now()
        self.meta["log"].append({k: reward[k] for k in ("level", "title", "project_name", "at", "reason", "mother_name")
                                 if k in reward})
        self._save()
        return reward

    def complete(self, tid, context=None) -> dict:
        """Complete from Hoy and decide the reward level from what really changed."""
        t = tasks.get(self.tconn, int(tid))
        if not t or t["status"] != "pending":
            raise KeyError(tid)
        before = None
        if t["work_unit_id"]:
            w = workunits.get(self.conn, t["work_unit_id"])
            before = workunits.counts(self.conn, w["project_id"])
        child_count = tasks.completed_children(self.tconn, t)
        tasks.complete(self.tconn, t["id"])
        reward = {"level": "micro", "task_id": t["id"], "title": t["title"]}
        if t["work_unit_id"]:
            w = workunits.complete(self.conn, t["work_unit_id"], via="today")
            after = workunits.counts(self.conn, w["project_id"])
            scope = sum(after[s] for s in workunits.SCOPE)
            resolved = sum(after[s] for s in workunits.RESOLVED)
            p = self.conn.execute("SELECT name FROM projects WHERE id=?", (w["project_id"],)).fetchone()
            nxt = next((u for u in workunits.for_project(self.conn, w["project_id"], workunits.OPEN)), None)
            reward = {"level": "media", "task_id": t["id"], "title": w["title"], "project_id": w["project_id"],
                      "project_name": p["name"] if p else None, "scope": scope, "resolved": resolved,
                      "resolved_before": sum(before[s] for s in workunits.RESOLVED),
                      "next_unit": {"id": nxt["id"], "title": nxt["title"]} if nxt else None}
        self.completion_reward(reward, reward.get("project_id") or t["project_id"], child_count, context)
        st = self.state()
        return {"state": st, "reward": reward}

    def undo_complete(self, tid):
        t = tasks.get(self.tconn, int(tid))
        if t and t["status"] == "done":
            tasks.restore(self.tconn, t["id"])
            if t["work_unit_id"]:
                workunits.reopen(self.conn, t["work_unit_id"])
            self.meta["log"] = [e for e in self.meta["log"] if e.get("title") != t["title"]] if self.meta["log"] else []
            self._save()
        return self.state()
