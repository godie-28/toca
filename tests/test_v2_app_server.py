"""V2 server over a temporary real-mode store: Hoy, Trabajo, Mis proyectos and the control file endpoints."""
import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

DOC = """# Barrerapp — Archivo de control

<!-- barrerapp-control esquema=1 -->

## Mis proyectos

### Sitio
- id: project:{site}
- estado: en desarrollo
- institución: sin confirmar
- unidades:
  - [ ] comprometida · Validar arquitectura
  - [ ] propuesta · Elegir hero
"""


class ServerTest(unittest.TestCase):
    KEYS = ("BARRERAPP_REAL_DATA", "BARRERAPP_V2_HOME", "BARRERAPP_CONTROL_FILE", "PULSO_DATA_DIR")

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="bv2srv-"))
        self.saved = {k: os.environ.get(k) for k in self.KEYS}
        data = self.tmp / "data"
        data.mkdir()
        from pulso import db, projects, tasks
        c = db.connect(data / "pulso.db")
        self.site = projects.create_manual(c, "Sitio")
        c.close()
        tasks.connect(data / "tasks.db").close()
        self.file = self.tmp / "control.md"
        self.file.write_text(DOC.format(site=self.site), encoding="utf-8")
        os.environ.update(BARRERAPP_REAL_DATA=str(data), BARRERAPP_V2_HOME=str(self.tmp / "v2"),
                          BARRERAPP_CONTROL_FILE=str(self.file))
        from v2 import server
        self.app = server.App()
        self.srv = server._Server(("127.0.0.1", 0), server.make_handler(self.app))
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.app.ctl.close()
        self.app.store.close()
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    def get(self, path):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}") as r:
            return json.loads(r.read())

    def post(self, path, body, origin=None):
        h = {"Content-Type": "application/json"}
        if origin:
            h["Origin"] = origin
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", json.dumps(body).encode(), h, method="POST")
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())

    def test_convert_project_keeps_identity_hierarchy_agenda_and_history(self):
        def named(st, name):
            return next(p for p in st["projects"] if p["name"] == name)

        def add(name):
            return named(self.post("/api/app/add_project", {"name": name}), name)

        source, target = add("Portada"), add("Editorial")
        cid, dest = source["id"], target["id"]
        pid = source["project_id"]
        branch = named(self.post("/api/app/add_branch", {"name": "Imprenta", "parent_id": cid}), "Imprenta")
        for title, owner, tomorrow in (("Medidas", pid, False), ("Entrega", pid, True),
                                       ("Boceto", pid, False), ("Papel", branch["project_id"], False)):
            self.post("/api/hoy/add", {"title": title, "project_id": owner, "tomorrow": tomorrow})
        before = self.get("/api/hoy/state")
        done = next(t for t in before["today"] if t["title"] == "Boceto")
        self.post("/api/hoy/complete", {"task_id": done["id"]})
        before = self.get("/api/hoy/state")

        for name in ("  ", "editorial", "a" * 81):
            with self.assertRaises(urllib.error.HTTPError):
                self.post("/api/app/rename_project", {"mother_id": cid, "name": name})
        self.post("/api/app/rename_project", {"mother_id": cid, "name": "Nueva  portada"})
        for invalid in (cid, branch["id"], "desconocido", None):
            with self.assertRaises(urllib.error.HTTPError):
                self.post("/api/app/convert_project", {"id": cid, "parent_id": invalid})
        self.assertIn(cid, self.get("/api/app/state")["mothers"])
        for _ in range(2):
            st = self.post("/api/app/convert_project", {"id": cid, "parent_id": dest})
        moved = named(st, "Nueva portada")
        self.assertNotIn(cid, st["mothers"])
        self.assertEqual((moved["id"], moved["project_id"], moved["role"], moved["parent"]), (cid, pid, "derivado", dest))
        self.assertEqual(moved["children"], [branch["id"]])
        self.assertEqual(named(st, "Editorial")["children"], [cid])
        self.assertEqual(moved["task_progress"], {"pending": 3, "done": 1})
        with self.assertRaises(urllib.error.HTTPError):
            self.post("/api/app/convert_project", {"id": dest, "parent_id": cid})
        after = self.get("/api/hoy/state")
        for day in ("today", "tomorrow", "done"):
            def ids(st):
                return sorted((t["id"], t["title"], t["work_unit_id"], t["project_id"]) for t in st[day])
            self.assertEqual(ids(before), ids(after))
        for owner in (pid, branch["project_id"]):
            rel = after["rel"][str(owner)]
            self.assertEqual(rel["mother"], dest)
            self.assertFalse(rel["is_mother"])

    def test_promote_existing_branch_with_history_and_descendants(self):
        root, cid = "madre:editorial", "claude:taller"
        self.file.write_text(DOC.format(site=self.site) + """
## Proyectos madre

### Editorial
- id: madre:editorial
- tipo: madre
- institución: sin confirmar

### Taller
- id: claude:taller
- tipo: línea
- estado: en espera
- padre: madre:editorial
- institución: sin confirmar
""", encoding="utf-8")
        plan = self.get("/api/control/plan")
        self.post("/api/control/apply", {"selected": [c["key"] for c in plan["changes"] if c["direction"] == "to_app"]})
        def by_id(st):
            return {p["id"]: p for p in st["projects"]}
        pid = by_id(self.get("/api/app/state"))[cid]["project_id"]
        for name, parent in (("Impresión", cid), ("Catálogo", root)):
            self.post("/api/app/add_branch", {"name": name, "parent_id": parent})
        branch = next(p for p in self.get("/api/app/state")["projects"] if p["name"] == "Impresión")
        for title, owner, tomorrow in (("Prueba", pid, False), ("Papel", branch["project_id"], True), ("Boceto", pid, False)):
            self.post("/api/hoy/add", {"title": title, "project_id": owner, "tomorrow": tomorrow})
        task = next(t for t in self.get("/api/hoy/state")["today"] if t["title"] == "Boceto")
        self.post("/api/hoy/complete", {"task_id": task["id"]})
        before = by_id(self.get("/api/app/state"))
        agenda = self.get("/api/hoy/state")
        for source, parent in ((cid, cid), (cid, branch["id"]), ("ausente", root), (cid, None)):
            with self.assertRaises(urllib.error.HTTPError):
                self.post("/api/app/promote_branch", {"id": source, "parent_id": parent})
        self.assertEqual(by_id(self.get("/api/app/state"))[cid]["parent"], root)
        for _ in range(2):
            st = self.post("/api/app/promote_branch", {"id": cid, "parent_id": root})
        after = by_id(st)
        self.assertEqual(st["mothers"].count(cid), 1)
        self.assertIn(root, st["mothers"])
        self.assertEqual((after[cid]["parent"], after[cid]["role"]), (None, "madre"))
        for key in ("name", "project_id", "state", "units", "children", "task_progress", "has_task_history"):
            self.assertEqual(after[cid][key], before[cid][key], key)
        self.assertEqual(after[cid]["task_progress"], {"done": 1, "pending": 2})
        self.assertEqual(after[root]["children"], [i for i in before[root]["children"] if i != cid])
        updated = self.get("/api/hoy/state")
        for day in ("today", "tomorrow", "done"):
            self.assertEqual([(t["id"], t["work_unit_id"], t["project_id"], t["title"]) for t in agenda[day]],
                             [(t["id"], t["work_unit_id"], t["project_id"], t["title"]) for t in updated[day]])
        self.assertTrue(updated["rel"][str(pid)]["is_mother"])
        self.assertEqual(updated["rel"][str(branch["project_id"])]["mother"], cid)
        from v2.control.sync import Control
        ctl = Control(self.app.ctl.data, self.file)
        try:
            persisted = ctl.entity(cid)
            self.assertIsNone(persisted["parent"])
            self.assertEqual(persisted["state"], "en espera")
            file_project = next(p for p in ctl.read_file()["model"]["projects"] if p["id"] == cid)
            self.assertEqual((file_project["role"], file_project["parent"]), ("madre", None))
        finally:
            ctl.close()
        st = self.post("/api/app/convert_project", {"id": cid, "parent_id": root})
        self.assertEqual(by_id(st)[cid]["project_id"], pid)
        self.assertIn(cid, by_id(st)[root]["children"])

    def test_convert_legacy_root_without_original_project_id(self):
        cid = "madre:taller"
        self.file.write_text(DOC.format(site=self.site) + """
## Proyectos madre

### Taller
- id: madre:taller
- tipo: madre
- institución: sin confirmar
""", encoding="utf-8")
        plan = self.get("/api/control/plan")
        self.post("/api/control/apply", {"selected": [c["key"] for c in plan["changes"] if c["direction"] == "to_app"]})
        target = self.post("/api/app/add_project", {"name": "Estudio"})
        dest = next(p["id"] for p in target["projects"] if p["name"] == "Estudio")
        renamed = self.post("/api/app/rename_project", {"mother_id": cid, "name": "Mi taller"})
        self.assertIsNone(next(p["project_id"] for p in renamed["projects"] if p["id"] == cid))
        with self.assertRaises(urllib.error.HTTPError):
            self.post("/api/app/convert_project", {"id": cid, "parent_id": "ausente"})
        moved = self.post("/api/app/convert_project", {"id": cid, "parent_id": dest})
        item = next(p for p in moved["projects"] if p["id"] == cid)
        self.assertEqual((item["state"], item["name"], item["parent"]), ("en desarrollo", "Mi taller", dest))
        self.assertTrue(item["project_id"])
        st = self.post("/api/hoy/add", {"project_id": item["project_id"], "title": "Probar la mesa"})
        self.assertEqual(st["rel"][str(item["project_id"])]["mother"], dest)
        self.assertIn(dest, self.file.read_text(encoding="utf-8"))
        from v2.control.sync import Control
        ctl = Control(self.app.ctl.data, self.file)
        try:
            self.assertEqual(ctl.entity(cid)["parent"], dest)
            self.assertEqual(ctl.entity(cid)["v1"]["project_id"], item["project_id"])
        finally:
            ctl.close()

    def test_daily_tasks_limit_and_project_history(self):
        def project(st,name):
            return next(p for p in st["projects"] if p["name"] == name)
        root = project(self.post("/api/app/add_project", {"name": "Estudio"}), "Estudio")
        group = project(self.post("/api/app/add_branch", {"name": "Portada", "parent_id": root["id"]}), "Portada")
        st = self.post("/api/hoy/add", {"project_id": group["project_id"], "title": "Tintas", "tomorrow": True})
        task = next(t for t in st["tomorrow"] if t["title"] == "Tintas")
        self.assertTrue(task["work_unit_id"])
        edit = {"task_id": task["id"], "at": "09:15"}
        self.post("/api/hoy/edit_task", {**edit, "until": "13:15"})
        with self.assertRaises(urllib.error.HTTPError):
            self.post("/api/hoy/edit_task", {**edit, "until": "13:16", "title": "Cambio inválido"})
        saved = self.get("/api/hoy/state")["tomorrow"][0]
        self.assertEqual((saved["title"], saved["until"]), ("Tintas", "13:15"))
        st = self.post("/api/hoy/add", {"title":"Una tarea suelta"})
        loose = next(t for t in st["today"] if not t["project_id"])
        self.post("/api/hoy/edit_task", {"task_id":loose["id"], "at":"07:00", "until":"12:00"})
        with self.assertRaises(urllib.error.HTTPError):
            self.post("/api/hoy/edit_task", {"task_id":loose["id"], "project_id":group["project_id"]})
        tree = self.post("/api/app/complete_unit", {"work_unit_id": task["work_unit_id"]})
        self.assertEqual(project(tree, "Portada")["task_progress"], {"done": 1, "pending": 0})
        proposed = self.post("/api/app/add_unit", {"project_id":group["project_id"], "title":"Prueba de papel", "state":"proposed"})
        wid = next(u["id"] for u in project(proposed, "Portada")["units"] if u["title"] == "Prueba de papel")
        with self.assertRaises(urllib.error.HTTPError):
            self.post("/api/hoy/do_today", {"work_unit_id": wid})
        st = self.post("/api/hoy/do_today", {"work_unit_id": wid, "commit_proposal": True})
        self.assertEqual(len([t for t in st["today"] if t["work_unit_id"] == wid]), 1)

    def test_mother_task_celebrates_in_its_open_project(self):
        def entity(st, name):
            return next(p for p in st["projects"] if p["name"] == name)
        root = entity(self.post("/api/app/add_project", {"name": "Editorial"}), "Editorial")
        self.assertEqual(root["task_progress"], {"done": 0, "pending": 0})
        group = entity(self.post("/api/app/add_branch", {"parent_id": root["id"], "name": "Nueva portada"}), "Nueva portada")
        def add(owner, title, state):
            st = self.post("/api/app/add_unit", {"project_id": owner["project_id"], "title": title, "state": state})
            return next(u["id"] for u in entity(st, owner["name"])["units"] if u["title"] == title)
        later = add(root, "Siguiente edición", "committed")
        first = add(group, "Boceto", "committed")
        last = add(group, "Color", "proposed")
        finish = lambda w: self.post("/api/app/complete_unit", {"work_unit_id": w})
        self.assertNotEqual(finish(first)["reward"]["level"], "cinematic")
        self.post("/api/app/commit_unit", {"work_unit_id": last, "today": True})
        tid = next(t["id"] for t in self.get("/api/hoy/state")["today"] if t["work_unit_id"] == last)
        r = self.post("/api/hoy/complete", {"task_id": tid})["reward"]
        self.assertEqual((r["level"], r["mother_name"], r["project_name"], r["child_count"]),
                         ("cinematic", "Nueva portada", "Editorial", 2))
        self.assertNotIn("current_project", r)
        self.assertNotIn("reward", finish(last))
        self.post("/api/app/reopen_unit", {"work_unit_id": last})
        self.assertEqual(finish(last)["reward"]["mother_name"], "Nueva portada")
        st = finish(later)
        self.assertEqual(st["reward"]["current_project"], "Editorial")
        self.assertNotEqual(st["reward"]["level"], "cinematic")
        self.assertEqual(entity(st, "Editorial")["task_progress"], {"done": 3, "pending": 0})
        self.assertIn(root["id"], st["mothers"])
        add(root, "Otro número", "committed")
        self.assertEqual(entity(self.get("/api/app/state"), "Editorial")["task_progress"]["pending"], 1)

    def test_project_remembers_archived_work_and_counts_tomorrow(self):
        from pulso import tasks
        root = next(p for p in self.post("/api/app/add_project", {"name": "Estudio"})["projects"] if p["name"] == "Estudio")
        pid = root["project_id"]
        def read():
            return next(p for p in self.get("/api/app/state")["projects"] if p["id"] == root["id"])
        self.assertFalse(read()["has_task_history"])
        conn = self.app.store.tconn
        old = tasks.create(conn, "Una tarea antigua", project_id=pid)
        tasks.complete(conn, old["id"])
        with conn:
            conn.execute("UPDATE tasks SET archived_at=closed_at WHERE id=?", (old["id"],))
        self.assertTrue(read()["has_task_history"])
        self.assertEqual(read()["task_progress"], {"done": 1, "pending": 0})
        tasks.create(conn, "Para mañana", project_id=pid, tomorrow=True)
        self.assertEqual(read()["task_progress"], {"done": 1, "pending": 1})

    def test_checklist_survives_assignment_and_rewards_the_named_task(self):
        root = next(p for p in self.post("/api/app/add_project", {"name": "Taller"})["projects"] if p["name"] == "Taller")
        task = self.post("/api/hoy/add", {"title": "Preparar mesa"})["today"][0]
        sid = self.post("/api/hoy/sub_add", {"task_id": task["id"], "title": "Limpiar"})["today"][0]["subtasks"][0]["id"]
        moved = self.post("/api/hoy/edit_task", {"task_id": task["id"], "project_id": root["project_id"]})["today"][0]
        action = {"work_unit_id": moved["work_unit_id"]}
        with self.assertRaises(urllib.error.HTTPError):
            self.post("/api/app/complete_unit", action)
        self.post("/api/hoy/sub_set", {"id": sid, "status": "done"})
        r = self.post("/api/app/complete_unit", action)["reward"]
        self.assertEqual((r["mother_name"], r["child_count"], r["current_project"]), ("Preparar mesa", 1, "Taller"))

    def test_each_project_can_choose_its_emblem(self):
        """2026-11-30: an icon of the library (or none) per project; it wins over the institution emblem everywhere."""
        st = self.post("/api/app/add_project", {"name": "Casa"})
        casa = next(p for p in st["projects"] if p["name"] == "Casa")
        self.assertIsNone(casa["emblem"])
        st = self.post("/api/app/set_emblem", {"project_id": casa["project_id"], "emblem": "ico:house"})
        casa = next(p for p in st["projects"] if p["id"] == casa["id"])
        self.assertEqual((casa["emblem"], casa["institution_key"]), ("ico:house", "ico:house"))
        self.assertEqual(self.get("/api/hoy/state")["rel"][str(casa["project_id"])]["badge"], "ico:house")   # Hoy too
        for bad in ("<svg>", "ico:../x", "inventada"):
            with self.assertRaises(urllib.error.HTTPError):
                self.post("/api/app/set_emblem", {"project_id": casa["project_id"], "emblem": bad})
        st = self.post("/api/app/set_emblem", {"project_id": casa["project_id"], "emblem": None})   # back to default
        casa = next(p for p in st["projects"] if p["id"] == casa["id"])
        self.assertEqual((casa["emblem"], casa["institution_key"]), (None, None))
        from pulso import db
        c = db.connect(self.tmp / "data" / "pulso.db")
        self.assertEqual(c.execute("SELECT COUNT(*) FROM project_emblems").fetchone()[0], 2)        # history kept
        c.close()

    def test_routines_are_chosen_from_a_list_and_your_own_can_be_added(self):
        """2026-11-30: the person keeps the routines they want, adds their own (name + icon), removes their own."""
        from pulso import perfil
        st = self.get("/api/hoy/state")
        keys = {r["key"] for r in st["routine_catalog"]}
        self.assertTrue({"ducha", "cafe", "plantas", "perro", "agua"} <= keys)
        on = [r["key"] for r in st["routines"]]
        # the owner keeps his own (plus «Comer», which he asked for); a shared copy starts with the usual few
        self.assertEqual(on, [k for k, _ in perfil.ROUTINES] + ["comer"] if perfil.ROUTINES else ["ducha", "cafe", "plantas", "comer"])
        st = self.post("/api/hoy/routine_set", {"key": "agua", "on": True})
        self.assertIn("agua", [r["key"] for r in st["routines"]])
        st = self.post("/api/hoy/routine_set", {"key": "ducha", "on": False})
        self.assertNotIn("ducha", [r["key"] for r in st["routines"]])
        self.assertIn("ducha", [r["key"] for r in st["routine_catalog"]])                       # still in the list
        st = self.post("/api/hoy/routine_add", {"title": "Pasear a Luna", "icon": "dog"})
        mine = next(r for r in st["routines"] if r["title"] == "Pasear a Luna")
        self.assertEqual((mine["icon"], mine["custom"]), ("dog", True))
        with self.assertRaises(urllib.error.HTTPError):                                         # same name twice
            self.post("/api/hoy/routine_add", {"title": "pasear a luna"})
        with self.assertRaises(urllib.error.HTTPError):                                         # list ones only switch off
            self.post("/api/hoy/routine_remove", {"key": "cafe"})
        st = self.post("/api/hoy/routine", {"key": mine["key"]})                                 # one tap → Hoy
        self.assertIn("Pasear a Luna", [t["title"] for t in st["today"]])
        st = self.post("/api/hoy/routine_edit", {"key": mine["key"], "title": "Pasear a Luna y a Sol", "icon": "footprints"})
        self.assertIn(("Pasear a Luna y a Sol", "footprints"), [(r["title"], r["icon"]) for r in st["routines"]])
        st = self.post("/api/hoy/routine_remove", {"key": mine["key"]})
        self.assertNotIn(mine["key"], [r["key"] for r in st["routine_catalog"]])

    def test_routine_times_and_routines_that_ask_for_the_rest(self):
        """2026-11-30: «Comer» 12:00–14:00 comes ready; any routine can get a time; «Reunión con…» asks who."""
        st = self.get("/api/hoy/state")
        comer = next(r for r in st["routines"] if r["key"] == "comer")
        self.assertEqual((comer["at"], comer["until"], comer["icon"]), ("12:00", "14:00", "utensils"))
        for k in ("reunion", "banco", "llamar", "compra"):
            self.assertIn(k, [r["key"] for r in st["routine_catalog"]])
        st = self.post("/api/hoy/routine_time", {"key": "banco", "at": "09:30"})
        self.assertIn(("09:30", None), [(r["at"], r["until"]) for r in st["routine_catalog"] if r["key"] == "banco"])
        for bad in ({"at": "25:00"}, {"at": "13:00", "until": "12:00"}, {"until": "12:00"}):
            with self.assertRaises(urllib.error.HTTPError):
                self.post("/api/hoy/routine_time", {"key": "banco", **bad})
        st = self.post("/api/hoy/routine_time", {"key": "banco", "at": None})             # time taken away
        self.assertIn((None, None), [(r["at"], r["until"]) for r in st["routine_catalog"] if r["key"] == "banco"])
        self.post("/api/hoy/routine_set", {"key": "reunion", "on": True})
        st = self.post("/api/hoy/routine", {"key": "reunion", "text": "Ana"})
        self.assertIn("Reunión con Ana", [t["title"] for t in st["today"]])
        # the app sends the whole sentence as written (the person may rewrite it entirely): kept verbatim
        self.post("/api/hoy/routine_set", {"key": "cita", "on": True})
        st = self.post("/api/hoy/routine", {"key": "cita", "text": "Dentista a las 17:00", "exact": True})
        self.assertIn("Dentista a las 17:00", [t["title"] for t in st["today"]])
        st = self.post("/api/hoy/routine_edit", {"key": "cita", "title": "Cita médica con…"})          # any name can change
        self.assertIn("Cita médica con…", [r["title"] for r in st["routines"]])
        st = self.post("/api/hoy/routine_add", {"title": "Clase de inglés", "icon": "graduation-cap", "at": "18:00", "until": "19:00"})
        self.assertIn(("Clase de inglés", "18:00", "19:00"), [(r["title"], r["at"], r["until"]) for r in st["routines"]])

    def test_a_task_in_hoy_can_be_edited(self):
        """2026-11-30: name, project and time of a task already in Hoy; a loose task given a project becomes its unit."""
        st = self.post("/api/hoy/add", {"title": "Crear piloto de maquina"})
        t = next(x for x in st["today"] if x["title"] == "Crear piloto de maquina")
        st = self.post("/api/hoy/edit_task", {"task_id": t["id"], "title": "Crear piloto de máquina"})
        self.assertIn("Crear piloto de máquina", [x["title"] for x in st["today"]])
        st = self.post("/api/hoy/edit_task", {"task_id": t["id"], "at": "17:00", "until": "18:30"})
        t = next(x for x in st["today"] if x["id"] == t["id"])
        self.assertEqual((t["at"], t["until"]), ("17:00", "18:30"))
        with self.assertRaises(urllib.error.HTTPError):
            self.post("/api/hoy/edit_task", {"task_id": t["id"], "at": "18:00", "until": "17:00"})
        casa = next(p for p in self.post("/api/app/add_project", {"name": "Taller"})["projects"] if p["name"] == "Taller")
        st = self.post("/api/hoy/edit_task", {"task_id": t["id"], "project_id": casa["project_id"]})        # loose → project
        t = next(x for x in st["today"] if x["id"] == t["id"])
        self.assertEqual((t["project_id"], bool(t["work_unit_id"])), (casa["project_id"], True))
        app = self.get("/api/app/state")
        self.assertIn("Crear piloto de máquina", [u["title"] for p in app["projects"] if p["id"] == casa["id"] for u in p["units"]])
        st = self.post("/api/hoy/edit_task", {"task_id": t["id"], "title": "Piloto de máquina v2"})       # renames the unit
        app = self.get("/api/app/state")
        self.assertIn("Piloto de máquina v2", [u["title"] for p in app["projects"] if p["id"] == casa["id"] for u in p["units"]])
        with self.assertRaises(urllib.error.HTTPError):                                                  # unit → loose: no
            self.post("/api/hoy/edit_task", {"task_id": t["id"], "project_id": None})
        self.post("/api/hoy/routine_set", {"key": "cita", "on": True})
        st = self.post("/api/hoy/routine", {"key": "cita", "text": "Cita con la dentista", "exact": True, "at": "17:00"})
        cita = next(x for x in st["today"] if x["title"] == "Cita con la dentista")
        self.assertEqual((cita["at"], cita["until"]), ("17:00", None))                                   # start only

    def test_new_project_from_mis_proyectos_with_its_own_tasks(self):
        """Shared copy (2026-11-30): «Nuevo proyecto» creates a root that holds tasks; rename, delete task, delete."""
        st = self.post("/api/app/add_project", {"name": "  Arreglar   la casa "})
        casa = next(p for p in st["projects"] if p["name"] == "Arreglar la casa")
        self.assertEqual(casa["role"], "madre")
        self.assertIsNone(casa.get("parent"))
        self.assertIn(casa["id"], st["mothers"])
        with self.assertRaises(urllib.error.HTTPError):                     # same name twice
            self.post("/api/app/add_project", {"name": "arreglar la casa"})
        with self.assertRaises(urllib.error.HTTPError):                     # empty name
            self.post("/api/app/add_project", {"name": "   "})
        st = self.post("/api/app/add_unit", {"project_id": casa["project_id"], "title": "Pintar", "state": "committed"})
        st = self.post("/api/app/add_unit", {"project_id": casa["project_id"], "title": "Error", "state": "committed"})
        casa = next(p for p in st["projects"] if p["id"] == casa["id"])
        self.assertEqual([u["title"] for u in casa["units"]], ["Pintar", "Error"])
        hoy = self.get("/api/hoy/state")                                     # its tasks wait in Hoy's list
        self.assertIn(str(casa["project_id"]), hoy["rel"])
        self.assertTrue(hoy["rel"][str(casa["project_id"])]["is_mother"])
        self.assertEqual({b["title"] for b in hoy["backlog"]}, {"Pintar", "Error"})
        err = next(u for u in casa["units"] if u["title"] == "Error")
        self.post("/api/app/do_today", {"work_unit_id": err["id"]})
        st = self.post("/api/app/discard_unit", {"work_unit_id": err["id"]})  # also leaves Hoy
        casa = next(p for p in st["projects"] if p["id"] == casa["id"])
        self.assertEqual([u["title"] for u in casa["units"]], ["Pintar"])
        self.assertNotIn("Error", [t["title"] for t in self.get("/api/hoy/state")["today"]])
        with self.assertRaises(urllib.error.HTTPError):                     # a name already in use
            self.post("/api/app/rename_project", {"project_id": casa["project_id"], "name": "Sitio"})
        st = self.post("/api/app/rename_project", {"project_id": casa["project_id"], "name": "Casa nueva"})
        self.assertIn("Casa nueva", [p["name"] for p in st["projects"]])
        st = self.post("/api/app/delete_project", {"project_id": casa["project_id"]})
        self.assertNotIn(casa["id"], [p["id"] for p in st["projects"]])
        self.assertNotIn(casa["id"], st["mothers"])
        self.assertEqual(self.get("/api/hoy/state")["backlog"], [])

    def test_assign_task_to_existing_mother_without_a_project_id(self):
        cid = "madre:taller"
        self.file.write_text(DOC.format(site=self.site) + """
## Proyectos madre

### Taller
- id: madre:taller
- tipo: madre
- institución: sin confirmar
""", encoding="utf-8")
        plan = self.get("/api/control/plan")
        self.post("/api/control/apply", {"selected": [c["key"] for c in plan["changes"] if c["direction"] == "to_app"]})
        self.assertIn({"cid": cid, "name": "Taller"}, self.get("/api/hoy/state")["unlinked_mothers"])
        tree = self.get("/api/app/state")
        self.assertIsNone(next(p["project_id"] for p in tree["projects"] if p["id"] == cid))
        st = self.post("/api/hoy/add", {"title": "Preparar mesa"})
        tid = next(t["id"] for t in st["today"] if t["title"] == "Preparar mesa")
        st = self.post("/api/hoy/edit_task", {"task_id": tid, "mother_id": cid})
        t = next(t for t in st["today"] if t["id"] == tid)
        pid = t["project_id"]
        self.assertTrue(t["work_unit_id"])
        self.assertEqual(t["project_name"], "Taller")
        self.assertTrue(st["rel"][str(pid)]["is_mother"])
        self.assertNotIn(cid, [m["cid"] for m in st["unlinked_mothers"]])
        self.post("/api/hoy/new_unit", {"title": "Preparar herramientas", "mother_id": cid, "today": False})
        tree = self.get("/api/app/state")
        roots = [p for p in tree["projects"] if p["name"] == "Taller"]
        self.assertEqual([(p["id"], p["project_id"], p["state"]) for p in roots], [(cid, pid, None)])
        self.assertEqual({u["title"] for u in roots[0]["units"]}, {"Preparar mesa", "Preparar herramientas"})

    def test_control_preview_apply_then_screens_keep_the_file_in_step(self):
        st = self.get("/api/control/status")
        self.assertTrue(st["valid"])
        self.assertFalse(st["synced"])
        pl = self.get("/api/control/plan")
        keys = [c["key"] for c in pl["changes"] if c["direction"] == "to_app"]
        r = self.post("/api/control/apply", {"selected": keys})
        self.assertTrue(r["clean"])
        app = self.get("/api/app/state")
        site = next(p for p in app["projects"] if p["id"] == f"project:{self.site}")
        prop = next(u for u in site["units"] if u["state"] == "proposed")
        # proposals never go to Hoy; committing is explicit; the file follows
        with self.assertRaises(urllib.error.HTTPError):
            self.post("/api/app/do_today", {"work_unit_id": prop["id"]})
        r = self.post("/api/app/commit_unit", {"work_unit_id": prop["id"], "today": True})
        self.assertEqual(r["control_sync"]["state"], "written")
        self.assertIn("comprometida · hoy · Elegir hero", self.file.read_text(encoding="utf-8"))
        hoy = self.get("/api/hoy/state")
        self.assertTrue(hoy["real"])
        self.assertEqual([t["title"] for t in hoy["today"]], ["Elegir hero"])
        done = self.post("/api/hoy/complete", {"task_id": hoy["today"][0]["id"]})
        self.assertNotEqual(done["reward"]["level"], "cinematic", "1 of 2 committed units is not «alcance completo»")
        self.assertIn("[x] hecha · Elegir hero", self.file.read_text(encoding="utf-8"))
        # an independent work task with a label: never a project
        r = self.post("/api/app/add_task", {"title": "Enviar factura", "label": "Mi Empresa"})
        self.assertEqual([(t["title"], t["label"]) for t in r["tasks"]], [("Enviar factura", "Mi Empresa")])
        self.assertEqual(len(r["projects"]), 1)

    def test_manual_edit_pending_is_not_overwritten_by_screen_changes(self):
        pl = self.get("/api/control/plan")
        self.post("/api/control/apply", {"selected": [c["key"] for c in pl["changes"] if c["direction"] == "to_app"]})
        text = self.file.read_text(encoding="utf-8").replace("### Sitio", "### Sitio personal")
        self.file.write_text(text, encoding="utf-8")
        site = next(p for p in self.get("/api/app/state")["projects"] if p["name"] == "Sitio")
        u = next(x for x in site["units"] if x["state"] == "committed")
        r = self.post("/api/app/do_today", {"work_unit_id": u["id"]})
        self.assertEqual(r["control_sync"]["state"], "pending")
        self.assertIn("### Sitio personal", self.file.read_text(encoding="utf-8"))

    def test_invalid_replace_is_refused_and_other_origins_cannot_write(self):
        r = self.post("/api/control/replace", {"text": "# nada"})
        self.assertFalse(r["ok"])
        self.assertIn("### Sitio", self.file.read_text(encoding="utf-8"))
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.post("/api/app/add_task", {"title": "x"}, origin="https://chatgpt.com")
        self.assertEqual(e.exception.code, 403)

    def test_sandbox_scenarios_are_refused_on_real_data(self):
        with self.assertRaises(urllib.error.HTTPError):
            self.post("/api/hoy/reset", {"scenario": "vacio"})


if __name__ == "__main__":
    unittest.main()
