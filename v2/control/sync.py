"""Control file ↔ Barrerapp: preview, apply (one transaction), undo, versions and safe write-back.

Three models are compared field by field:
    file   what the Markdown says now
    app    what Barrerapp records now (V1 projects, work units, Hoy, institutions + the control profile)
    base   the last state both agreed on (stored after every apply or write-back)

    file == app                      nothing to do
    base == app, file differs        the owner edited the file       → change towards Barrerapp (needs Aplicar)
    base == file, app differs        something changed in Barrerapp  → the file is rewritten (if untouched)
    all three differ                 conflict: the owner chooses, nothing is decided for them

Never destructive: removing a block or a unit from the file deletes nothing; «descartado»/«descartada» are state
changes recorded in V1's append-only logs. Merges use V1's merge (the source is kept as merged) and can be undone.
Material changes (create a project, change the state, scope or institution of an existing project, group under a
parent, merge, retire a unit) are never pre-selected. Applying the same file twice changes nothing.

control.db (in the store) keeps the profile (scope, portfolio state, purpose, relations, notes…), which file entity
maps to which V1 project, every apply with its inverse operations, and previous versions of the file.
"""
import copy
import hashlib
import json
import os
import sqlite3
import time
import unicodedata
from contextlib import contextmanager
from pathlib import Path

from pulso import db as pdb, institutions, projects, tasks, timeutil, workunits

from . import mdfile

PORTFOLIO_TO_V1 = {"en desarrollo": "active", "incubación": "someday", "reserva": "someday", "en espera": "waiting",
                   "pausado": "paused", "cerrado": "closed", "descartado": "discarded", "por revisar": None}
V1_TO_PORTFOLIO = {"active": "en desarrollo", "waiting": "en espera", "someday": "reserva", "paused": "pausado",
                   "closed": "cerrado", "discarded": "descartado", "not_project": "descartado", "candidate": "por revisar",
                   "deleted": "descartado"}
LIVE_PORTFOLIO = ("en desarrollo", "incubación", "reserva", "en espera", "pausado")
PROFILE = ("scope", "role", "state", "v1status", "nature", "purpose", "parent", "merge_into", "related", "aliases", "notes",
           "name", "institution")
FIELDS = ("name", "scope", "role", "state", "institution", "nature", "purpose", "parent", "merge_into", "related", "aliases",
          "notes")
MATERIAL = {"scope", "state", "institution", "parent", "merge_into"}
RECENT_DONE_DAYS = 30
HINTS = {"activate": "activo", "waiting": "en espera", "paused": "pausado", "someday": "algún día", "closed": "cerrado",
         "discard": "descartado", "not_project": "no es proyecto", "merge": "fusionado", "postpone": "pospuesto"}
LABELS = {"name": "nombre", "scope": "ámbito", "role": "tipo", "state": "estado", "institution": "institución", "nature": "naturaleza",
          "purpose": "propósito", "parent": "padre", "merge_into": "fusión", "related": "relacionados",
          "aliases": "alias", "notes": "notas", "title": "título", "today": "Hoy"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS entities (control_id TEXT PRIMARY KEY, project_id INTEGER, created_at REAL NOT NULL,
                                     retired_at REAL);
CREATE TABLE IF NOT EXISTS profile (id INTEGER PRIMARY KEY, control_id TEXT NOT NULL, field TEXT NOT NULL, value TEXT,
                                    apply_id INTEGER, origin TEXT NOT NULL, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS applies (id INTEGER PRIMARY KEY, at REAL NOT NULL, file_sha TEXT, origin TEXT NOT NULL,
                                    changes TEXT NOT NULL, undo TEXT NOT NULL, undone_at REAL);
CREATE TABLE IF NOT EXISTS versions (id INTEGER PRIMARY KEY, at REAL NOT NULL, sha TEXT NOT NULL, text TEXT NOT NULL,
                                     reason TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def norm(s) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return " ".join("".join(c if c.isalnum() else " " for c in s).split())


def v1_id(cid: str | None):
    if cid and (cid.startswith("project:") or cid.startswith("p:")):
        return int(cid.split(":", 1)[1])
    return None


class _NoCommit:
    """Lets V1's domain functions (which commit as they go) run inside one transaction."""

    def __init__(self, conn):
        self._c = conn

    def commit(self):
        pass

    def __getattr__(self, name):
        return getattr(self._c, name)


class Control:
    def __init__(self, data_dir: Path, file_path: Path, journal=None):
        self.data = Path(data_dir)
        self.file = Path(file_path)
        self.journal = journal                     # depurador journal (read-only hints for not-yet-created entities)
        self.cdb = sqlite3.connect(str(self.data / "control.db"), timeout=15, check_same_thread=False)
        self.cdb.row_factory = sqlite3.Row
        self.cdb.execute("PRAGMA journal_mode=WAL")
        self.cdb.executescript(SCHEMA)
        self.conn = pdb.connect(self.data / "pulso.db")
        self.tconn = tasks.connect(self.data / "tasks.db")

    def close(self):
        for c in (self.cdb, self.conn, self.tconn):
            c.close()

    # ---------------------------------------------------------------- control.db helpers
    def meta(self, key, default=None):
        r = self.cdb.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return json.loads(r[0]) if r and r[0] is not None else default

    def set_meta(self, key, value):
        self.cdb.execute("INSERT INTO meta(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                         (key, json.dumps(value, ensure_ascii=False)))

    def entities(self) -> dict:
        return {r["control_id"]: r["project_id"] for r in
                self.cdb.execute("SELECT * FROM entities WHERE retired_at IS NULL")}

    def profile(self, cid) -> dict:
        out = {}
        for r in self.cdb.execute("SELECT field, value FROM profile WHERE control_id=? ORDER BY id", (cid,)):
            out[r["field"]] = json.loads(r["value"]) if r["value"] is not None else None
        return out

    # ---------------------------------------------------------------- what Barrerapp records
    def _pid(self, cid):
        return v1_id(cid) or self.entities().get(cid)

    @contextmanager
    def _project_edit(self):
        """Commit project data and hierarchy together, including lazy bindings for older roots."""
        self.conn.execute("ATTACH DATABASE ? AS task_control", (str(self.data / "control.db"),))
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            yield _NoCommit(self.conn)
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        finally:
            self.conn.execute("DETACH DATABASE task_control")

    def _open_project_entity(self, cid):
        if not isinstance(cid, str) or cid not in self.entities():
            raise ValueError("Elige un proyecto disponible")
        e = self.entity(cid)
        if (not e or not e.get("name")
                or e.get("merge_into") or e.get("state") in ("cerrado", "descartado")
                or (self._pid(cid) and (not e.get("v1") or e["v1"]["status"] not in
                                       ("active", "waiting", "someday", "paused")))):
            raise ValueError("Ese proyecto ya no está disponible")
        return e

    def _open_mother(self, cid):
        e = self._open_project_entity(cid)
        if e.get("role") != "madre" or e.get("parent"):
            raise ValueError("Ese proyecto ya no está disponible")
        return e

    def _bind_mother(self, conn, e):
        cid = e["id"]
        if e["v1"]:
            return e["v1"]["project_id"]
        pid = projects.create_manual(conn, e["name"])
        status = PORTFOLIO_TO_V1.get(e.get("state")) or "active"
        if status != "active":
            projects.set_status(conn, pid, status, "vincular el proyecto")
        if e.get("institution"):
            institutions.declare(conn, pid, e["institution"])
        updated = conn.execute("UPDATE task_control.entities SET project_id=? WHERE control_id=? "
                               "AND project_id IS NULL AND retired_at IS NULL", (pid, cid))
        if updated.rowcount != 1:
            raise ValueError("Ese proyecto ya no está disponible")
        self._set_project_field(conn, cid, "v1status", status)
        return pid

    def _set_project_field(self, conn, cid, field, value):
        conn.execute("INSERT INTO task_control.profile(control_id, field, value, origin, at) "
                     "VALUES (?, ?, ?, 'app', ?)", (cid, field, json.dumps(value, ensure_ascii=False), time.time()))

    def project_for_mother(self, cid):
        """Give an existing root a task destination on first use, keeping its identity and children."""
        with self._project_edit() as conn:
            return self._bind_mother(conn, self._open_mother(cid))

    def rename_project(self, name, pid=None, mother_id=None):
        name = " ".join(str(name or "").split())
        if not name or len(name) > 80:
            raise ValueError("Escribe un nombre de entre 1 y 80 caracteres")
        if (pid is None) == (mother_id is None):
            raise ValueError("Elige un solo proyecto")
        with self._project_edit() as conn:
            items = self.app_model()["projects"]
            if mother_id is not None:
                source = self._open_mother(mother_id)
            else:
                pid = int(pid)
                source = next((e for e in items if (e.get("v1") or {}).get("project_id") == pid), None)
                if source is None:
                    raise ValueError("Ese proyecto ya no está disponible")
            if any(e["id"] != source["id"] and norm(e.get("name")) == norm(name) for e in items):
                raise ValueError(f"Ya tienes un proyecto llamado «{name}»")
            if source["name"] != name:
                if source["v1"]:
                    projects.rename(conn, source["v1"]["project_id"], name, source="app")
                else:
                    self._set_project_field(conn, source["id"], "name", name)

    def convert_project(self, cid, parent_id):
        if cid == parent_id:
            raise ValueError("Elige otro proyecto como destino")
        with self._project_edit() as conn:
            parent = self._open_mother(parent_id)
            if isinstance(cid, str) and cid in self.entities():
                existing = self.entity(cid)
                if existing and existing["role"] == "derivado" and existing["parent"] == parent_id:
                    return
            source = self._open_mother(cid)
            pid = self._bind_mother(conn, source)
            state = source.get("state")
            if state not in LIVE_PORTFOLIO:
                state = V1_TO_PORTFOLIO[projects.get(conn, pid)["status"]]
            for field, value in (("role", "derivado"), ("parent", parent_id),
                                 ("scope", parent["scope"]), ("state", state)):
                self._set_project_field(conn, cid, field, value)
            projects.log(conn, pid, "converted_to_branch", f"Tarea madre de {parent['name']}")

    def promote_branch(self, cid, parent_id):
        """Detach only this branch. Its units, descendants and history keep their existing IDs."""
        if not isinstance(parent_id, str) or not parent_id or cid == parent_id:
            raise ValueError("Elige una tarea madre dentro de un proyecto")
        with self._project_edit() as conn:
            source = self._open_project_entity(cid)
            if source["role"] == "madre" and source["parent"] is None:
                return  # The same conversion was already saved.
            if source["parent"] != parent_id or source.get("state") not in LIVE_PORTFOLIO:
                raise ValueError("La tarea madre cambió de ubicación o ya no está disponible")
            for field, value in (("parent", None), ("role", "madre"), ("scope", "madres")):
                self._set_project_field(conn, cid, field, value)
            if source["v1"]:
                projects.log(conn, source["v1"]["project_id"], "promoted_to_project", f"Proyecto independiente desde {parent_id}")

    def _units(self, pid):
        refs = workunits.today_refs(self.tconn)
        recent = timeutil.now() - RECENT_DONE_DAYS * 86400
        out = []
        for w in workunits.for_project(self.conn, pid):
            if w["state"] == "discarded" or (w["state"] in workunits.RESOLVED and (w["done_at"] or w["updated_at"]) < recent):
                continue
            out.append({"id": f"wu:{w['id']}", "title": w["title"], "state": w["state"], "today": w["id"] in refs})
        return out

    def entity(self, cid, declared=None, deleted_ok=False):
        """The app's view of one control entity, or None if Barrerapp knows nothing about it. A deleted V1 project is
        only seen when the file names it (it can be restored: deletion in V1 is a recorded state, nothing was lost)."""
        prof = self.profile(cid)
        pid = self._pid(cid)
        p = projects.get(self.conn, pid) if pid else None
        if p and p["status"] == "deleted" and not deleted_ok:
            p = None
        if not p and (cid not in self.entities() or not any(v is not None for v in prof.values())):
            return None                                    # unknown, or withdrawn by an undo
        e = {"id": cid, "scope": prof.get("scope") or "sin_clasificar"}
        for f in ("role", "nature", "purpose", "parent", "notes"):
            e[f] = prof.get(f)
        e["related"], e["aliases"] = prof.get("related") or [], prof.get("aliases") or []
        if p:
            e["name"] = p["name"]
            v1 = p["status"]
            if prof.get("v1status") == v1 and (prof.get("state") or prof.get("role") == "madre"):
                e["state"] = prof.get("state")
            else:
                e["state"] = V1_TO_PORTFOLIO.get(v1, prof.get("state") or "por revisar")
            inst = institutions.for_project(p, self.conn, declared)
            e["institution"] = inst.get("name") if inst.get("confirmed") else None
            target = self._pid(prof.get("merge_into")) if prof.get("merge_into") else None
            e["merge_into"] = prof.get("merge_into") if v1 == "merged" and p["merged_into"] == target else None
            e["units"] = self._units(p["id"])
            e["v1"] = {"project_id": p["id"], "status": v1}
        else:
            e.update(name=prof.get("name"), state=prof.get("state"), institution=prof.get("institution"),
                     merge_into=prof.get("merge_into"), units=[], v1=None)
        return e

    def app_model(self) -> dict:
        declared = institutions._declared(self.conn)
        order = self.meta("order", [])
        registered = self.entities()
        ids = [cid for cid in dict.fromkeys(order + list(registered)) if cid in registered]
        seen_pids, out = set(), []
        for cid in ids:
            e = self.entity(cid, declared)
            if e:
                out.append(e)
                if e["v1"]:
                    seen_pids.add(e["v1"]["project_id"])
        # live V1 projects the file has never mentioned (created or confirmed in Barrerapp) join the file
        for p in projects.list_projects(self.conn, ("active", "waiting", "someday", "paused")):
            if p["id"] not in seen_pids and not p["is_demo"]:
                e = self.entity(f"project:{p['id']}", declared)
                e["scope"] = "sin_clasificar"
                out.append(e)
        return {"projects": out, "pending": self.meta("pending", "")}

    def hint(self, cid):
        """What the depurador decided about a not-yet-created entity (display only)."""
        if not self.journal:
            return None
        d = self.journal.current().get(cid)
        return d and HINTS.get(d.get("action"), d.get("action"))

    # ---------------------------------------------------------------- reading the file
    def read_file(self) -> dict:
        if not self.file.is_file():
            return {"exists": False, "path": str(self.file)}
        text = self.file.read_text(encoding="utf-8")
        out = {"exists": True, "path": str(self.file), "sha": sha(text), "text": text,
               "modified": self.file.stat().st_mtime}
        try:
            out["model"] = mdfile.parse(text)
            out["errors"] = []
        except mdfile.ParseError as e:
            out["model"], out["errors"] = None, [{"line": n, "message": m} for n, m in e.errors]
        return out

    # ---------------------------------------------------------------- comparing
    def plan(self, model=None) -> dict:
        f = self.read_file() if model is None else {"exists": True, "model": model, "errors": []}
        if not f["exists"]:
            return {"ok": False, "errors": [{"line": 0, "message": "No hay archivo de control"}], "changes": []}
        if f["errors"]:
            return {"ok": False, "errors": f["errors"], "changes": [], "file": _strip(f)}
        fm = f["model"]
        app = {e["id"]: e for e in self.app_model()["projects"]}
        base_list = self.meta("base")
        base = {e["id"]: e for e in base_list["projects"]} if base_list else None
        changes, errors, warnings = [], [], []
        names = {norm(e["name"]): e["id"] for e in app.values() if e.get("name")}
        self._names = {e["id"]: e["name"] for e in app.values()} | {p["id"]: p["name"] for p in fm["projects"] if p["id"]}
        file_ids = {p["id"] for p in fm["projects"] if p["id"]}
        self._file_units = {u["id"]: p["id"] for p in fm["projects"] for u in p["units"] if u["id"]}
        for fp in fm["projects"]:
            cid = fp["id"]
            if cid is None:
                other = names.get(norm(fp["name"]))
                if other:
                    errors.append({"line": fp["line"], "message": f"«{fp['name']}» ya existe como {other}: usa ese id"})
                    continue
                if fp["state"] not in LIVE_PORTFOLIO:
                    errors.append({"line": fp["line"], "message": f"«{fp['name']}» es nuevo: para crearlo usa un estado "
                                   "en desarrollo, incubación, reserva, en espera o pausado"})
                    continue
                changes.append(self._create_change(fp, f"nuevo:{norm(fp['name'])}", None))
                continue
            a = app.get(cid) or self.entity(cid, deleted_ok=True)
            if a is None:
                if v1_id(cid):
                    errors.append({"line": fp["line"], "message": f"{cid} no existe en Barrerapp"})
                    continue
                changes.append(self._create_change(fp, cid, self.hint(cid)))
                continue
            if fp["units"] and not a["v1"] and fp["state"] not in LIVE_PORTFOLIO:
                errors.append({"line": fp["line"], "message": f"«{fp['name']}» no es un proyecto en Barrerapp: "
                               "sus unidades solo pueden existir si su estado lo crea (en desarrollo, incubación, "
                               "reserva, en espera, pausado)"})
                continue
            b = base.get(cid) if base else None
            if not a["v1"] and fp["state"] in LIVE_PORTFOLIO:      # registered entity that now becomes a project
                changes.append(self._create_change(fp, cid, self.hint(cid), registered=True))
                continue
            self._field_changes(fp, a, b, changes, errors)
            if a["v1"]:
                self._unit_changes(fp, a, b, changes, errors)
        for cid, a in app.items():
            if cid not in file_ids:
                if base and cid in base:
                    warnings.append(f"«{a['name']}» ({cid}) no está en el archivo. No se borra nada; volverá a "
                                    "aparecer al sincronizar. Para retirarlo usa «estado: descartado».")
                else:
                    changes.append({"key": f"{cid}|block", "entity": cid, "entity_name": a["name"], "kind": "block",
                                    "direction": "to_file", "material": False, "default": True,
                                    "label": f"Añadir al archivo «{a['name']}» (existe en Barrerapp)"})
        to_app = [c for c in changes if c["direction"] == "to_app"]
        conflicts = [c for c in changes if c["direction"] == "conflict"]
        to_file = [c for c in changes if c["direction"] == "to_file"]
        return {"ok": not errors, "errors": errors, "warnings": warnings, "changes": changes,
                "counts": {"to_app": len(to_app), "conflicts": len(conflicts), "to_file": len(to_file)},
                "file": _strip(f), "synced": self.meta("synced_sha") == f.get("sha")}

    def _create_change(self, fp, key, hint, registered=False):
        live = fp["state"] in LIVE_PORTFOLIO
        what = ("Crear el proyecto" if live else "Registrar") + f" «{fp['name']}»" + (
            f" · {fp['state']}" if fp["state"] else " · proyecto madre" if fp.get("role") == "madre" else "")
        if live and fp["units"]:
            what += f" · {len(fp['units'])} unidad(es)"
        if hint:
            what += f" (el depurador lo tenía como «{hint}»)"
        return {"key": f"{key}|create", "entity": fp["id"], "entity_name": fp["name"], "kind": "create",
                "direction": "to_app", "material": live, "default": not live, "label": what, "registered": registered,
                "to": {k: fp[k] for k in FIELDS} | {"units": fp["units"], "line": fp["line"]}}

    def _cmp(self, key, cid, name, field, fv, av, bv, has_base, material, changes, unit=None):
        if fv == av:
            return
        if not has_base or bv == av:
            direction = "to_app"
        elif bv == fv:
            direction = "to_file"
        else:
            direction = "conflict"
        label = f"{LABELS.get(field, field)}: {_show(av)} → {_show(fv)}" if direction != "to_file" else \
            f"{LABELS.get(field, field)} cambió en Barrerapp: {_show(fv)} → {_show(av)}"
        c = {"key": key, "entity": cid, "entity_name": name, "kind": "unit" if unit else "field", "field": field,
             "from": av, "to": fv, "direction": direction, "material": material and direction == "to_app",
             "default": direction == "to_app" and not material, "label": label}
        if unit:
            c["unit"] = unit
        changes.append(c)

    def _field_changes(self, fp, a, b, changes, errors):
        cid = fp["id"]
        for field in FIELDS:
            if field == "state" and fp.get("merge_into"):
                continue                                   # a merged entity has no state of its own
            fv, av = fp.get(field), a.get(field)
            if field in ("related", "aliases"):
                fv, av = fv or [], av or []
            bv = b.get(field) if b else None
            if b and field in ("related", "aliases"):
                bv = bv or []
            if field == "merge_into" and fv and a["v1"] and a["units"]:
                errors.append({"line": fp["line"], "message": f"«{fp['name']}» tiene unidades de trabajo: usa «padre» "
                               "en vez de fusionarlo"})
                continue
            material = field in MATERIAL and not (field == "scope" and av == "sin_clasificar")
            self._cmp(f"{cid}|{field}", cid, fp["name"], field, fv, av, bv, b is not None, material, changes)
            if field in ("parent", "merge_into") and changes and changes[-1]["key"] == f"{cid}|{field}":
                nm = lambda v: f"{self._names.get(v, v)} ({v})" if v else "—"   # noqa: E731
                c = changes[-1]
                c["label"] = (f"{LABELS[field]}: {nm(av)} → {nm(fv)}" if c["direction"] != "to_file"
                              else f"{LABELS[field]} cambió en Barrerapp: {nm(fv)} → {nm(av)}")
            if field == "state" and changes and changes[-1]["key"] == f"{cid}|state" and a.get("scope") == "trabajo":
                changes[-1]["default"] = False             # professional projects: always a deliberate choice

    def _unit_changes(self, fp, a, b, changes, errors):
        cid = fp["id"]
        app_units = {u["id"]: u for u in a["units"]}
        all_units = {f"wu:{w['id']}": w for w in workunits.for_project(self.conn, a["v1"]["project_id"])}
        base_units = {u["id"]: u for u in (b or {}).get("units", [])} if b else {}
        matched = set()
        for u in fp["units"]:
            uid = u["id"]
            if uid is None:                                 # no id yet: same title in this project = the same unit
                same = next((x for x in a["units"] if norm(x["title"]) == norm(u["title"]) and x["id"] not in matched),
                            None)
                if same:
                    uid = same["id"]
                    u = dict(u, id=uid)
                else:
                    changes.append({"key": f"{cid}|unit:new:{norm(u['title'])}", "entity": cid, "entity_name": fp["name"],
                                    "kind": "unit_create", "direction": "to_app", "material": False, "default": True,
                                    "label": f"Nueva unidad {mdfile.UNIT_LABEL[u['state']]}: {u['title']}"
                                    + (" · hoy" if u["today"] else ""), "to": u})
                    continue
            if uid not in all_units:
                w = workunits.get(self.conn, int(uid.split(":")[1]))
                if not w:
                    errors.append({"line": u["line"], "message": f"{uid} no existe en Barrerapp"})
                    continue
                src = projects.get(self.conn, w["project_id"])
                changes.append({"key": f"{cid}|{uid}|move", "entity": cid, "entity_name": fp["name"], "kind": "unit_move",
                                "direction": "to_app", "material": True, "default": False,
                                "unit": {"id": uid, "title": w["title"]}, "from": w["project_id"],
                                "label": f"Mover la unidad «{w['title']}» desde «{src['name'] if src else w['project_id']}» "
                                         "(la misma unidad, con su historial)"})
                all_units[uid] = w
            matched.add(uid)
            w = all_units[uid]
            au = app_units.get(uid) or {"id": uid, "title": w["title"], "state": w["state"],
                                        "today": w["id"] in workunits.today_refs(self.tconn)}
            if u["state"] == "verified" and au["state"] != "verified":
                errors.append({"line": u["line"], "message": "«verificada» solo la pone Barrerapp"})
                continue
            if au["state"] == "verified" and u["state"] != "verified":
                errors.append({"line": u["line"], "message": f"{uid} está verificada: no se cambia desde el archivo"})
                continue
            bu = base_units.get(uid)
            for field in ("title", "state", "today"):
                self._cmp(f"{cid}|{uid}|{field}", cid, fp["name"], field, u[field], au[field],
                          bu.get(field) if bu else None, bu is not None, False, changes,
                          unit={"id": uid, "title": au["title"]})
        for uid, au in app_units.items():
            if uid in matched or self._file_units.get(uid, cid) != cid:     # listed under another project: a move
                continue
            if uid in base_units:
                changes.append({"key": f"{cid}|{uid}|retire", "entity": cid, "entity_name": fp["name"],
                                "kind": "unit_retire", "direction": "to_app", "material": True, "default": False,
                                "unit": {"id": uid, "title": au["title"]},
                                "label": f"Quitaste del archivo la unidad «{au['title']}»: ¿descartarla? (no se borra)"})
            else:
                changes.append({"key": f"{cid}|{uid}|unit_block", "entity": cid, "entity_name": fp["name"],
                                "kind": "unit_block", "direction": "to_file", "material": False, "default": True,
                                "unit": {"id": uid, "title": au["title"]},
                                "label": f"Unidad creada en Barrerapp: «{au['title']}»"})

    # ---------------------------------------------------------------- applying
    def apply(self, selected: list[str], choices: dict | None = None, origin="owner") -> dict:
        """Apply the selected changes (keys from plan) in one transaction; conflicts need a choice (file|app)."""
        choices = choices or {}
        f = self.read_file()
        pl = self.plan()
        if not pl["ok"]:
            raise ValueError("El archivo tiene errores: no se aplica nada")
        fm = f["model"]
        by_key = {c["key"]: c for c in pl["changes"]}
        unknown = [k for k in selected if k not in by_key]
        if unknown:
            raise ValueError("Cambios que ya no existen (vuelve a previsualizar): " + ", ".join(unknown[:3]))
        todo = [by_key[k] for k in selected if by_key[k]["direction"] == "to_app"]
        todo += [by_key[k] for k, v in choices.items() if k in by_key and by_key[k]["direction"] == "conflict" and v == "file"]
        creating = {c["entity"] for c in todo if c["kind"] == "create"}
        for c in todo:                                    # a merge needs its target to be (or become) a project
            if c["kind"] == "field" and c["field"] == "merge_into" and c["to"]:
                if not self._pid(c["to"]) and c["to"] not in creating:
                    raise ValueError(f"Para fusionar «{c['entity_name']}» en {c['to']}, crea antes ese proyecto "
                                     "(marca también su creación)")
        undo, done_keys, profile_rows, today_ops = [], [], [], []
        conn = _NoCommit(self.conn)
        new_ids = {}                                      # file line → id assigned to a created entity
        order = {"create": 0, "field": 1, "unit_create": 2, "unit_move": 2, "unit": 3, "unit_retire": 4}

        def rank(c):
            if c.get("field") == "merge_into":
                return 2 if c["to"] else 0                 # un-merge before a state change, merge after everything
            return 1
        todo.sort(key=lambda c: (order.get(c["kind"], 9), rank(c)))
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            for c in todo:
                self._apply_one(conn, c, undo, profile_rows, today_ops, new_ids)
                done_keys.append(c["key"])
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            self.cdb.rollback()
            raise
        now = time.time()
        cur = self.cdb.execute("INSERT INTO applies(at, file_sha, origin, changes, undo) VALUES (?,?,?,?,?)",
                               (now, f["sha"], origin, json.dumps([by_key[k] for k in done_keys], ensure_ascii=False),
                                json.dumps(undo, ensure_ascii=False)))
        apply_id = cur.lastrowid
        for cid, field, value in profile_rows:
            prev = self.profile(cid).get(field, None)
            undo.append({"op": "profile", "cid": cid, "field": field, "old": prev})
            self.cdb.execute("INSERT INTO profile(control_id, field, value, apply_id, origin, at) VALUES (?,?,?,?,?,?)",
                             (cid, field, json.dumps(value, ensure_ascii=False), apply_id, origin, now))
        for op in today_ops:                               # tasks.db: after the projects transaction
            if op["add"]:
                t = workunits.do_today(self.conn, self.tconn, op["wid"])
                undo.append({"op": "today_add", "wid": op["wid"], "task": t["id"]})
            else:
                workunits.remove_today(self.tconn, op["wid"])
                undo.append({"op": "today_remove", "wid": op["wid"]})
        self.cdb.execute("UPDATE applies SET undo=? WHERE id=?", (json.dumps(undo, ensure_ascii=False), apply_id))
        # the file keeps the owner's order; ids of created things are written into it
        order_ids = []
        for p in fm["projects"]:
            p["id"] = p["id"] or new_ids.get(p["line"])
            if p["id"]:
                order_ids.append(p["id"])
            for u in p["units"]:
                u["id"] = u["id"] or new_ids.get(("unit", p["line"], u["line"]))
        self.set_meta("order", order_ids)
        self.set_meta("pending", fm.get("pending", ""))
        self.cdb.commit()
        return {"apply_id": apply_id, "applied": len(done_keys), **self._settle(fm, choices, f"aplicado #{apply_id}")}

    def _register(self, cid, pid):
        if cid not in self.entities():
            self.cdb.execute("INSERT OR REPLACE INTO entities(control_id, project_id, created_at, retired_at) "
                             "VALUES (?,?,?,NULL)", (cid, pid, time.time()))

    def _apply_one(self, conn, c, undo, prof, today_ops, new_ids):
        cid = c["entity"]
        if c["kind"] == "create":
            t = c["to"]
            if not cid:                                    # a brand-new project written with «id: nuevo»
                cid = None
            live = t["state"] in LIVE_PORTFOLIO
            pid = None
            if live:
                pid = projects.create_manual(conn, t["name"])
                projects.log(conn, pid, "created_from_control", cid or "nuevo")
                undo.append({"op": "created_project", "pid": pid})
                v1 = PORTFOLIO_TO_V1[t["state"]]
                if v1 != "active":
                    projects.set_status(conn, pid, v1, "archivo de control")
                if t["institution"]:
                    institutions.declare(conn, pid, t["institution"])
                if not cid:
                    cid = f"project:{pid}"
            new_ids[t["line"]] = cid
            if c.get("registered"):                        # known entity (profile only) that becomes a project now
                undo.append({"op": "entity_pid", "cid": cid, "old": self.entities().get(cid)})
                self.cdb.execute("UPDATE entities SET project_id=? WHERE control_id=? AND retired_at IS NULL", (pid, cid))
            else:
                self._register(cid, pid)
                undo.append({"op": "entity", "cid": cid})
            for field in ("scope", "role", "state", "nature", "purpose", "parent", "merge_into", "related", "aliases", "notes"):
                prof.append((cid, field, t[field] if field not in ("related", "aliases") else (t[field] or [])))
            if pid:
                prof.append((cid, "v1status", PORTFOLIO_TO_V1[t["state"]]))
            else:
                prof.append((cid, "name", t["name"]))
                prof.append((cid, "institution", t["institution"]))
            for u in t["units"] if pid else []:
                if u["id"]:                                # an existing unit placed under the new project: moved
                    self._move_unit(conn, int(u["id"].split(":")[1]), pid, undo, u, today_ops)
                    continue
                w = self._create_unit(conn, pid, u, undo, today_ops)
                new_ids[("unit", t["line"], u["line"])] = f"wu:{w['id']}"
            return
        pid = self._pid(cid)
        if cid not in self.entities():
            self._register(cid, v1_id(cid) or pid)
            undo.append({"op": "entity", "cid": cid})
        p = projects.get(conn, pid) if pid else None
        if c["kind"] == "field":
            field, value = c["field"], c["to"]
            if field == "name":
                if p:
                    undo.append({"op": "rename", "pid": pid, "old": p["name"]})
                    projects.rename(conn, pid, value, source="control")
                else:
                    prof.append((cid, "name", value))
            elif field == "state":
                v1 = PORTFOLIO_TO_V1.get(value)
                if p and v1 and p["status"] == "deleted":   # the owner brings a deleted project back
                    conn.execute("UPDATE projects SET status=?, deleted_at=NULL, updated_at=? WHERE id=?",
                                 (v1, timeutil.now(), pid))
                    projects.log(conn, pid, "restored", f"deleted → {v1} (archivo de control)")
                    undo.append({"op": "status", "pid": pid, "old": "deleted"})
                elif p and v1 and p["status"] != v1:
                    undo.append({"op": "status", "pid": pid, "old": p["status"]})
                    projects.set_status(conn, pid, v1, "archivo de control")
                prof.append((cid, "state", value))
                prof.append((cid, "v1status", projects.get(conn, pid)["status"] if p else None))
            elif field == "institution":
                if p:
                    prev = institutions.for_project(p, conn)
                    undo.append({"op": "institution", "pid": pid, "old": prev.get("name") if prev.get("confirmed") else None})
                    institutions.declare(conn, pid, value)
                else:
                    prof.append((cid, "institution", value))
            elif field == "merge_into":
                if value and p:
                    dst = self._pid(value)
                    if not dst:
                        raise ValueError(f"{value} todavía no es un proyecto en Barrerapp")
                    convs = projects.conversations_of(conn, pid)
                    undo.append({"op": "merge", "src": pid, "dst": dst, "old": p["status"], "convs": convs})
                    projects.merge(conn, pid, dst)
                elif not value and p and p["status"] == "merged":
                    self._unmerge(conn, p, cid, undo)
                prof.append((cid, "merge_into", value))
            else:
                prof.append((cid, field, value))
            return
        if c["kind"] == "unit_move":
            self._move_unit(conn, int(c["unit"]["id"].split(":")[1]), pid, undo)
            return
        if c["kind"] == "unit_create":
            w = self._create_unit(conn, pid, c["to"], undo, today_ops)
            new_ids[("unit", self._line_of(cid), c["to"]["line"])] = f"wu:{w['id']}"
            return
        if c["kind"] == "unit":
            wid = int(c["unit"]["id"].split(":")[1])
            w = workunits.get(conn, wid)
            if c["field"] == "title":
                undo.append({"op": "unit_title", "wid": wid, "old": w["title"]})
                workunits.rename(conn, wid, c["to"])
                workunits.sync_title(_NoCommit(self.tconn), wid, c["to"])
            elif c["field"] == "state":
                undo.append({"op": "unit_state", "wid": wid, "old": w["state"]})
                workunits.set_state(conn, wid, c["to"], "user", detail="archivo de control", commit=False)
            elif c["field"] == "today":
                today_ops.append({"wid": wid, "add": bool(c["to"])})
            return
        if c["kind"] == "unit_retire":
            wid = int(c["unit"]["id"].split(":")[1])
            w = workunits.get(conn, wid)
            undo.append({"op": "unit_state", "wid": wid, "old": w["state"]})
            workunits.set_state(conn, wid, "discarded", "user", detail="quitada del archivo de control", commit=False)
            today_ops.append({"wid": wid, "add": False})

    def _move_unit(self, conn, wid, pid, undo, u=None, today_ops=None):
        w = workunits.get(conn, wid)
        if not w:
            raise ValueError(f"wu:{wid} no existe en Barrerapp")
        undo.append({"op": "unit_move", "wid": wid, "old_pid": w["project_id"]})
        workunits.move(conn, wid, pid, detail="archivo de control", tconn=self.tconn, commit=False)
        if u and u["state"] != w["state"] and u["state"] != "verified":
            undo.append({"op": "unit_state", "wid": wid, "old": w["state"]})
            workunits.set_state(conn, wid, u["state"], "user", detail="archivo de control", commit=False)
        if u is not None and today_ops is not None:
            today_ops.append({"wid": wid, "add": bool(u["today"])})

    def _unmerge(self, conn, p, cid, undo):
        """V1 has no «unmerge»: the source becomes independent again and its own conversations come back to it."""
        dst = p["merged_into"]
        own = [r[0] for r in conn.execute("SELECT DISTINCT conversation_id FROM conversation_links WHERE project_id=?",
                                          (p["id"],))]
        now_links = projects.links(conn)
        back = [cv for cv in own if now_links.get(cv, (None,))[0] == dst]
        status = PORTFOLIO_TO_V1.get(self.profile(cid).get("state")) or "active"
        conn.execute("UPDATE projects SET status=?, merged_into=NULL, updated_at=? WHERE id=?", (status, timeutil.now(), p["id"]))
        for cv in back:
            projects.link(conn, cv, p["id"], "user")
        projects.log(conn, p["id"], "unmerged", f"vuelve a ser independiente de #{dst} (archivo de control)")
        projects.log(conn, dst, "unmerged_from", f"#{p['id']} vuelve a ser independiente")
        undo.append({"op": "remerge", "src": p["id"], "dst": dst, "old": "merged"})

    def _line_of(self, cid):
        f = self.read_file()
        return next((p["line"] for p in f["model"]["projects"] if p["id"] == cid), None) if f.get("model") else None

    def _create_unit(self, conn, pid, u, undo, today_ops):
        start = u["state"] if u["state"] in ("proposed", "committed") else "committed"
        w = workunits.create(conn, pid, u["title"], state=start, origin="user", commit=False)
        undo.append({"op": "unit_created", "wid": w["id"]})
        if u["state"] not in ("proposed", "committed"):
            workunits.set_state(conn, w["id"], u["state"], "user", detail="archivo de control", commit=False)
        if u["today"]:
            today_ops.append({"wid": w["id"], "add": True})
        return w

    def _settle(self, fm, choices, reason) -> dict:
        """After an apply: write the file back (ids, plus Barrerapp's side where it wins) and store the new base."""
        app = self.app_model()
        app_by = {e["id"]: e for e in app["projects"]}
        out = copy.deepcopy(fm)
        pl = self.plan(out)
        keep_file = {c["key"] for c in pl["changes"] if c["direction"] == "to_app"
                     or (c["direction"] == "conflict" and choices.get(c["key"]) != "app")}
        for c in pl["changes"]:
            if c["key"] in keep_file:
                continue
            fp = next((p for p in out["projects"] if p["id"] == c["entity"]), None)
            if c["kind"] == "block":
                _insert_block(out["projects"], _file_entity(app_by[c["entity"]]))
            elif fp is None:
                continue
            elif c["kind"] == "field":
                fp[c["field"]] = c["from"]
            elif c["kind"] == "unit":
                u = next((x for x in fp["units"] if x["id"] == c["unit"]["id"]), None)
                if u:
                    u[c["field"]] = c["from"]
            elif c["kind"] == "unit_block":
                au = next(x for x in app_by[c["entity"]]["units"] if x["id"] == c["unit"]["id"])
                fp["units"].append(dict(au))
        text = mdfile.render(out)
        clean = not keep_file
        self._write(text, reason)
        self.set_meta("base", _base(app))
        self.set_meta("synced_sha", sha(text) if clean else None)
        self.set_meta("order", [p["id"] for p in out["projects"] if p["id"]])
        self.cdb.commit()
        return {"file_written": True, "clean": clean, "outstanding": len(keep_file)}

    # ---------------------------------------------------------------- a branch added from the tree (+)
    def add_branch(self, parent_cid: str, name: str, role: str, state: str) -> dict:
        """The owner adds a branch under a mother or a branch, from the tree. A real V1 project (so it can hold units),
        registered in the control model with its parent; recorded as an apply (undoable); the file follows."""
        name = " ".join(str(name or "").split())
        if not name:
            raise ValueError("La rama necesita un nombre")
        if role not in mdfile.ROLES or role == "madre":
            raise ValueError("Tipo de rama no válido")
        if state not in LIVE_PORTFOLIO:
            raise ValueError("Estado no válido para una rama nueva")
        app = {e["id"]: e for e in self.app_model()["projects"]}
        parent = app.get(parent_cid)
        if not parent:
            raise ValueError("No encuentro el proyecto donde añadir la rama")
        if any(norm(e.get("name")) == norm(name) for e in app.values()):
            raise ValueError(f"Ya existe un proyecto llamado «{name}»")
        undo = []
        conn = _NoCommit(self.conn)
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            pid = projects.create_manual(conn, name)
            projects.log(conn, pid, "created_from_control", f"rama añadida desde el árbol bajo {parent_cid}")
            if PORTFOLIO_TO_V1[state] != "active":
                projects.set_status(conn, pid, PORTFOLIO_TO_V1[state], "rama nueva")
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        cid = f"project:{pid}"
        undo.append({"op": "created_project", "pid": pid})
        self._register(cid, pid)
        undo.append({"op": "entity", "cid": cid})
        now = time.time()
        change = {"key": f"{cid}|create", "entity": cid, "entity_name": name, "kind": "create", "direction": "to_app",
                  "material": True, "default": False, "label": f"Rama nueva desde el árbol «{name}» · {state} · bajo {parent['name']}"}
        cur = self.cdb.execute("INSERT INTO applies(at, file_sha, origin, changes, undo) VALUES (?,?,?,?,?)",
                               (now, None, "arbol", json.dumps([change], ensure_ascii=False), "[]"))
        apply_id = cur.lastrowid
        for field, value in (("scope", parent.get("scope") or "madres"), ("role", role), ("state", state),
                             ("v1status", PORTFOLIO_TO_V1[state]), ("parent", parent_cid), ("related", []), ("aliases", [])):
            undo.append({"op": "profile", "cid": cid, "field": field, "old": None})
            self.cdb.execute("INSERT INTO profile(control_id, field, value, apply_id, origin, at) VALUES (?,?,?,?,?,?)",
                             (cid, field, json.dumps(value, ensure_ascii=False), apply_id, "arbol", now))
        self.cdb.execute("UPDATE applies SET undo=? WHERE id=?", (json.dumps(undo, ensure_ascii=False), apply_id))
        order = self.meta("order", [])
        self.set_meta("order", _after_family(order, parent_cid, cid, {e["id"]: e.get("parent") for e in app.values()}))
        self.cdb.commit()
        return {"id": cid, "project_id": pid, "apply_id": apply_id}

    # ---------------------------------------------------------------- a project created from Mis proyectos (shared copy)
    def add_project(self, name: str) -> dict:
        """«Nuevo proyecto» (copies without the owner's profile, 2026-11-30): a top-level project that can hold its own
        tasks and parts (branches). A real V1 project registered as a root of the tree; recorded as an apply."""
        name = " ".join(str(name or "").split())
        if not name:
            raise ValueError("El proyecto necesita un nombre")
        if len(name) > 80:
            raise ValueError("El nombre es demasiado largo (máximo 80 letras)")
        app = {e["id"]: e for e in self.app_model()["projects"]}
        if any(norm(e.get("name")) == norm(name) for e in app.values()):
            raise ValueError(f"Ya tienes un proyecto llamado «{name}»")
        undo = []
        conn = _NoCommit(self.conn)
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            pid = projects.create_manual(conn, name)
            projects.log(conn, pid, "created_from_app", "proyecto creado desde Mis proyectos")
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        cid = f"project:{pid}"
        undo.append({"op": "created_project", "pid": pid})
        self._register(cid, pid)
        undo.append({"op": "entity", "cid": cid})
        now = time.time()
        change = {"key": f"{cid}|create", "entity": cid, "entity_name": name, "kind": "create", "direction": "to_app",
                  "material": True, "default": False, "label": f"Proyecto nuevo «{name}»"}
        cur = self.cdb.execute("INSERT INTO applies(at, file_sha, origin, changes, undo) VALUES (?,?,?,?,?)",
                               (now, None, "app", json.dumps([change], ensure_ascii=False), "[]"))
        apply_id = cur.lastrowid
        for field, value in (("scope", "madres"), ("role", "madre"), ("state", "en desarrollo"),
                             ("v1status", PORTFOLIO_TO_V1["en desarrollo"]), ("parent", None), ("related", []), ("aliases", [])):
            undo.append({"op": "profile", "cid": cid, "field": field, "old": None})
            self.cdb.execute("INSERT INTO profile(control_id, field, value, apply_id, origin, at) VALUES (?,?,?,?,?,?)",
                             (cid, field, json.dumps(value, ensure_ascii=False), apply_id, "app", now))
        self.cdb.execute("UPDATE applies SET undo=? WHERE id=?", (json.dumps(undo, ensure_ascii=False), apply_id))
        self.set_meta("order", self.meta("order", []) + [cid])
        self.cdb.commit()
        return {"id": cid, "project_id": pid, "apply_id": apply_id}

    # ---------------------------------------------------------------- write-back after changes made in Barrerapp
    def sync_from_app(self, reason="cambio en Barrerapp") -> dict:
        """If the file has no unapplied edits, rewrite it so it shows what Barrerapp records now. Otherwise leave it
        and report the pending update (and any conflict) — a manual edit is never overwritten."""
        f = self.read_file()
        if not f["exists"]:
            return {"state": "no_file"}
        if f["errors"]:
            return {"state": "invalid", "errors": f["errors"]}
        pl = self.plan()
        if pl["counts"]["to_file"] == 0 and pl["counts"]["to_app"] == 0 and pl["counts"]["conflicts"] == 0:
            if self.meta("synced_sha") != f["sha"]:
                self.set_meta("synced_sha", f["sha"])
                self.set_meta("base", _base(self.app_model()))
                self.cdb.commit()
            return {"state": "in_sync"}
        if self.meta("synced_sha") != f["sha"] or pl["counts"]["to_app"] or pl["counts"]["conflicts"]:
            return {"state": "pending", "counts": pl["counts"]}
        res = self._settle(f["model"], {}, reason)
        return {"state": "written", **res}

    def status(self) -> dict:
        f = self.read_file()
        st = {"path": str(self.file), "exists": f["exists"], "applies": self.history(5)}
        if f["exists"]:
            st.update(modified=f["modified"], sha=f["sha"], valid=not f["errors"], errors=f["errors"],
                      synced=self.meta("synced_sha") == f["sha"])
            if not f["errors"]:
                st["counts"] = self.plan()["counts"]
        return st

    # ---------------------------------------------------------------- undo, versions, replace
    def history(self, n=20) -> list[dict]:
        return [{"id": r["id"], "at": r["at"], "origin": r["origin"], "changes": len(json.loads(r["changes"])),
                 "undone_at": r["undone_at"],
                 "labels": [f"{c['entity_name']}: {c['label']}" for c in json.loads(r["changes"])][:12]}
                for r in self.cdb.execute("SELECT * FROM applies ORDER BY id DESC LIMIT ?", (n,))]

    def undo(self, apply_id: int) -> dict:
        r = self.cdb.execute("SELECT * FROM applies WHERE id=?", (apply_id,)).fetchone()
        if not r or r["undone_at"]:
            raise ValueError("Esa aplicación no existe o ya se deshizo")
        last = self.cdb.execute("SELECT MAX(id) FROM applies WHERE undone_at IS NULL").fetchone()[0]
        if last != apply_id:
            raise ValueError("Deshaz primero las aplicaciones posteriores")
        ops = json.loads(r["undo"])
        conn = _NoCommit(self.conn)
        kept, started = [], time.time()
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            for op in reversed(ops):
                why = self._touched_later(op, r["at"], started)
                if why:                                    # never revert what the owner did after this apply
                    kept.append(why)
                    op["kept"] = True
                    continue
                self._undo_one(conn, op)
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        now = time.time()
        kept_pids = {op["pid"] for op in ops if op["op"] == "created_project" and op.get("kept")}
        kept_cids = {cid for cid, pid in self.entities().items() if pid in kept_pids}
        for op in reversed(ops):
            if op.get("kept") or (op["op"] in ("entity", "entity_pid", "profile") and op.get("cid") in kept_cids):
                continue
            if op["op"] == "profile":
                self.cdb.execute("INSERT INTO profile(control_id, field, value, apply_id, origin, at) VALUES (?,?,?,?,?,?)",
                                 (op["cid"], op["field"], json.dumps(op["old"], ensure_ascii=False), apply_id,
                                  "undo", now))
            elif op["op"] == "entity":
                self.cdb.execute("UPDATE entities SET retired_at=? WHERE control_id=? AND retired_at IS NULL",
                                 (now, op["cid"]))
            elif op["op"] == "entity_pid":
                self.cdb.execute("UPDATE entities SET project_id=? WHERE control_id=? AND retired_at IS NULL",
                                 (op["old"], op["cid"]))
            elif op["op"] == "today_add":
                workunits.remove_today(self.tconn, op["wid"])
            elif op["op"] == "today_remove":
                w = workunits.get(self.conn, op["wid"])
                if w and w["state"] in workunits.OPEN:
                    workunits.do_today(self.conn, self.tconn, op["wid"])
        self.cdb.execute("UPDATE applies SET undone_at=? WHERE id=?", (now, apply_id))
        self.set_meta("base", _base(self.app_model()))
        self.set_meta("synced_sha", None)              # the file still says what was undone: it shows as pending
        self.cdb.commit()
        return {"undone": apply_id, "operations": len(ops) - len(kept), "kept": sorted(set(kept))}

    def _touched_later(self, op, since, until):
        """A reason to keep this operation's result: it was changed in Barrerapp after the apply."""
        def unit_changed(wid):
            return self.conn.execute("SELECT 1 FROM work_unit_log WHERE work_unit_id=? AND at > ? AND at < ?",
                                     (wid, since, until)).fetchone()
        k = op["op"]
        if k in ("unit_created", "unit_state", "unit_title", "unit_move") and unit_changed(op["wid"]):
            return f"unidad wu:{op['wid']} (la cambiaste después)"
        if k in ("today_add", "today_remove"):
            t = self.tconn.execute("SELECT 1 FROM tasks WHERE work_unit_id=? AND updated_at > ? AND updated_at < ? "
                                   "AND status != 'pending'", (op["wid"], since, until)).fetchone()
            if t or unit_changed(op["wid"]):
                return f"selección de Hoy de wu:{op['wid']}"
        if k == "created_project":
            later = self.conn.execute("SELECT 1 FROM work_units w JOIN work_unit_log l ON l.work_unit_id=w.id "
                                      "WHERE w.project_id=? AND l.at > ? AND l.at < ?", (op["pid"], since, until)).fetchone()
            if later:
                return f"proyecto #{op['pid']} (tiene trabajo posterior)"
        return None

    def _undo_one(self, conn, op):
        k = op["op"]
        if k == "rename":
            projects.rename(conn, op["pid"], op["old"], source="control-undo")
        elif k == "unit_move":
            workunits.move(conn, op["wid"], op["old_pid"], detail="deshecho desde el archivo de control",
                           tconn=self.tconn, commit=False)
        elif k == "remerge":
            projects.merge(conn, op["src"], op["dst"])
        elif k == "status" and op["old"] == "deleted":
            projects.delete(conn, op["pid"])
        elif k == "status":
            if op["old"] in ("candidate",):
                conn.execute("UPDATE projects SET status='candidate', updated_at=? WHERE id=?", (timeutil.now(), op["pid"]))
                projects.log(conn, op["pid"], "status", "deshecho desde el archivo de control → candidate")
            else:
                projects.set_status(conn, op["pid"], op["old"], "deshecho desde el archivo de control")
        elif k == "institution":
            institutions.declare(conn, op["pid"], op["old"])
        elif k == "created_project":
            projects.delete(conn, op["pid"])
            projects.log(conn, op["pid"], "deleted", "deshecho desde el archivo de control")
        elif k == "unit_created":
            if workunits.get(conn, op["wid"])["state"] != "discarded":
                workunits.set_state(conn, op["wid"], "discarded", "user", detail="deshecho desde el archivo de control",
                                    commit=False)
        elif k == "unit_state":
            workunits.set_state(conn, op["wid"], op["old"], "user", detail="deshecho desde el archivo de control",
                                commit=False)
        elif k == "unit_title":
            workunits.rename(conn, op["wid"], op["old"])
            workunits.sync_title(_NoCommit(self.tconn), op["wid"], op["old"])
        elif k == "merge":                                 # V1 has no «unmerge»: restore status and links explicitly
            conn.execute("UPDATE projects SET status=?, merged_into=NULL, updated_at=? WHERE id=?",
                         (op["old"], timeutil.now(), op["src"]))
            for cv in op["convs"]:
                projects.link(conn, cv, op["src"], "user")
            projects.log(conn, op["src"], "unmerged", f"deshecha la fusión con #{op['dst']} (archivo de control)")
            projects.log(conn, op["dst"], "unmerged_from", f"#{op['src']} vuelve a ser independiente")

    def versions(self, n=30) -> list[dict]:
        return [dict(r) | {"text": None, "bytes": len(r["text"])} for r in
                self.cdb.execute("SELECT id, at, sha, reason, text FROM versions ORDER BY id DESC LIMIT ?", (n,))]

    def _write(self, text, reason):
        """Atomic write; the text being replaced is kept as a version first."""
        if self.file.is_file():
            old = self.file.read_text(encoding="utf-8")
            if old == text:
                return
            self._keep_version(old, f"antes de: {reason}")
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_name(self.file.name + ".tmp")
        tmp.write_text(text, encoding="utf-8", newline="\n")
        os.replace(tmp, self.file)

    def _keep_version(self, text, reason):
        last = self.cdb.execute("SELECT sha FROM versions ORDER BY id DESC LIMIT 1").fetchone()
        if not last or last[0] != sha(text):
            self.cdb.execute("INSERT INTO versions(at, sha, text, reason) VALUES (?,?,?,?)",
                             (time.time(), sha(text), text, reason))
        self.cdb.commit()

    def replace(self, text: str, reason="reemplazado desde Barrerapp") -> dict:
        """Import / replace: the new text becomes the file (validated first); nothing is applied."""
        try:
            mdfile.parse(text)
        except mdfile.ParseError as e:
            return {"ok": False, "errors": [{"line": n, "message": m} for n, m in e.errors]}
        self._write(text.replace("\r\n", "\n"), reason)
        self.cdb.commit()
        return {"ok": True, **self.plan()}

    def restore_version(self, version_id: int) -> dict:
        r = self.cdb.execute("SELECT text FROM versions WHERE id=?", (version_id,)).fetchone()
        if not r:
            raise ValueError("Versión desconocida")
        self._write(r["text"], f"restaurada la versión #{version_id}")
        self.cdb.commit()
        return self.plan()


def _show(v):
    if v is None or v == "" or v == []:
        return "—"
    if isinstance(v, bool):
        return "sí" if v else "no"
    if isinstance(v, list):
        return ", ".join(x["id"] if isinstance(x, dict) else str(x) for x in v)
    if isinstance(v, str) and v in mdfile.UNIT_LABEL:
        return mdfile.UNIT_LABEL[v]
    if isinstance(v, str) and v in mdfile.SECTIONS:
        return mdfile.SECTIONS[v]
    s = str(v)
    return s if len(s) <= 90 else s[:87] + "…"


def _after_family(order, parent, new, parents):
    """Insert `new` right after the last member of `parent`'s family (the parent and its descendants)."""
    def inside(x):
        seen = set()
        while x and x not in seen:
            if x == parent:
                return True
            seen.add(x)
            x = parents.get(x)
        return False
    order = [x for x in order if x != new]
    idx = max((i for i, x in enumerate(order) if inside(x)), default=len(order) - 1)
    return order[:idx + 1] + [new] + order[idx + 1:]


def _insert_block(blocks, block):
    """A block written back from Barrerapp goes next to its family when it has a parent; otherwise at the end."""
    parents = {b["id"]: b.get("parent") for b in blocks if b.get("id")}
    parents[block["id"]] = block.get("parent")
    if block.get("parent") and block["parent"] in parents:
        ids = _after_family([b["id"] for b in blocks], block["parent"], block["id"], parents)
        at = ids.index(block["id"])
        blocks.insert(at, block)
    else:
        blocks.append(block)


def _file_entity(e):
    return {k: copy.deepcopy(e.get(k)) for k in FIELDS} | {"id": e["id"], "units": copy.deepcopy(e.get("units", [])),
                                                           "line": None}


def _base(app):
    return {"projects": [{k: v for k, v in e.items() if k != "v1"} for e in app["projects"]],
            "pending": app.get("pending", "")}


def _strip(f):
    return {k: v for k, v in f.items() if k not in ("model", "text")}
