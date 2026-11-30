"""ChatGPT export adapter, demo data and the local HTTP API end to end."""
import io
import json
import threading
import urllib.request
import zipfile
from pathlib import Path
from unittest import mock

from pulso import chatgpt, config, demo, projects, pulse, tasks, timeutil
from pulso.server import make_server
from tests.helpers import TempDataTest, conversation

FIXTURE = Path(__file__).parent / "fixtures" / "chatgpt_conversations.json"


def zip_bytes(convs, name="conversations.json"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(name, json.dumps(convs))
        z.writestr("chat.html", "<html></html>")
    return buf.getvalue()


class ChatGPTAdapterTest(TempDataTest):
    def test_fixture_export_parses(self):
        convs = chatgpt.parse_conversations(json.loads(FIXTURE.read_text(encoding="utf-8")))
        self.assertEqual(len(convs), 2)
        self.assertTrue(all(m["role"] in ("user", "assistant") for c in convs for m in c["messages"]))
        res = chatgpt.import_bytes(self.conn, FIXTURE.read_bytes())
        self.assertEqual(res["conversations"], 2)
        refs = {r[0] for r in self.conn.execute("SELECT reference FROM signals")}
        self.assertIn("https://chatgpt.com/c/fixture-impresoras", refs)

    def test_only_minimal_features_are_stored(self):
        long_text = "Compara impresoras 3D de resina. " + "contenido privado largo " * 200
        chatgpt.import_data(self.conn, [conversation("c1", "Impresoras 3D", [long_text])])
        meta = json.loads(self.conn.execute("SELECT metadata FROM signals").fetchone()[0])
        self.assertEqual(set(meta), {"v", "title", "keywords", "ideas", "conversation_id", "user_messages",
                                     "first_ts", "last_ts", "progress", "blockers", "decisions", "intent",
                                     "waiting", "milestone_next", "milestone_reached", "criterion", "scope_add",
                                     "scope_cut", "closing", "names", "analyzer", "provenance"})
        sentences = [s for k, v in meta.items() if isinstance(v, list) for s in v if isinstance(s, dict)]
        self.assertTrue(all(len(s["text"]) <= 240 for s in sentences))
        self.assertNotIn("contenido privado largo contenido", json.dumps(meta))

    def test_inbox_zip_is_imported_and_archived(self):
        (config.inbox_dir() / "export.zip").write_bytes(zip_bytes([conversation("c1", "Banner para cliente", ["medidas"])]))
        res = chatgpt.scan_inbox(self.conn, {"watch_downloads": False})
        self.assertEqual(res[0]["new_signals"], 1)
        self.assertFalse((config.inbox_dir() / "export.zip").exists())
        self.assertEqual(len(chatgpt.archived_exports()), 1)  # raw evidence kept for re-analysis
        self.assertEqual(chatgpt.scan_inbox(self.conn, {"watch_downloads": False}), [])

    def test_downloads_watch_only_matches_export_names_and_runs_once(self):
        dl = Path(self.tmp) / "Downloads"
        dl.mkdir()
        name = "a" * 64 + "-2026-10-20-10-00-00-abc.zip"
        (dl / name).write_bytes(zip_bytes([conversation("c1", "Banner para cliente", ["medidas"])]))
        (dl / "vacaciones.zip").write_bytes(zip_bytes([conversation("c2", "Otra", ["x"])]))
        with mock.patch.object(chatgpt, "_downloads_dir", return_value=dl):
            first = chatgpt.scan_inbox(self.conn, {"watch_downloads": True})
            second = chatgpt.scan_inbox(self.conn, {"watch_downloads": True})
        self.assertEqual(len(first), 1)
        self.assertEqual(second, [])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM signals").fetchone()[0], 1)
        self.assertTrue((dl / name).exists())  # never moves or deletes the user's files


class DemoTest(TempDataTest):
    def test_demo_needs_no_manual_projects_and_clears_cleanly(self):
        real = tasks.create(self.tconn, "Tarea real")
        demo.load(self.conn, self.tconn)
        out = pulse.recompute_day(self.conn, timeutil.today())
        names = {c["name"]: c["suggestion"] for c in out["candidates"]}
        self.assertEqual(names, {"Portonapp": "active", "Cabaña": "active", "Bitácora viajes": "active",
                                 "Riego huerto": "active", "Idea app de recetas": "waiting"})
        self.assertEqual(out["pulse"], [])
        ids = {c["name"]: c["id"] for c in out["candidates"]}
        for n in ("Portonapp", "Cabaña", "Bitácora viajes"):
            projects.decide(self.conn, ids[n], "confirm")
        projects.decide(self.conn, ids["Riego huerto"], "merge", ids["Cabaña"])
        projects.decide(self.conn, ids["Idea app de recetas"], "waiting")
        out = pulse.recompute_day(self.conn, timeutil.today())
        status = {p["name"]: p["status"] for p in out["pulse"]}
        self.assertEqual(status, {"Portonapp": "GREEN", "Cabaña": "ORANGE", "Bitácora viajes": "RED"})
        b = next(p for p in out["pulse"] if p["name"] == "Portonapp")
        self.assertEqual(b["position"]["trend"], "farther")  # progress + scope increase today
        titles = [o["title"] for o in out["other"]]
        self.assertIn("Investigación impresoras 3D", titles)
        self.assertIn("Banner para cliente Café Origen", titles)
        self.assertTrue(all(o["percent"] for o in out["other"]))
        demo.clear(self.conn, self.tconn)
        for t in ("signals", "projects", "conversation_links", "project_log", "project_facts", "milestones"):
            self.assertEqual(self.conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0], 0, t)
        self.assertEqual([t["id"] for t in tasks.list_pending(self.tconn)], [real["id"]])
        self.assertFalse(demo.has_demo(self.conn))


class ApiTest(TempDataTest):
    def setUp(self):
        super().setUp()
        settings = config.load_settings()
        self.app, self.httpd = make_server(settings, port=0)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        super().tearDown()

    def call(self, path, method="GET", data=None, headers=None):
        body = json.dumps(data).encode() if data is not None else (b"" if method != "GET" else None)
        h = {"X-Pulso": "1", "Content-Type": "application/json", **(headers or {})}
        req = urllib.request.Request(self.base + path, data=body, method=method, headers=h)
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())

    def test_routes_that_ignore_the_body_never_reset_the_connection(self):
        """Regression (flaky ConnectionResetError in test_task_flow_never_moves_the_bar_or_the_pulse): a route that
        does not use the request body must still read it, or closing the socket with unread bytes resets the
        connection on Windows and the client can lose the response."""
        padding = {"unused": "x" * 200_000}
        for i in range(25):
            t = self.call("/api/tasks", "POST", {"title": f"t{i}"})["pending"][-1]
            out = self.call(f"/api/tasks/{t['id']}/complete", "POST", padding)
            self.assertIn(t["id"], [h["id"] for h in out["history"]])

    def test_full_flow(self):
        raw = zip_bytes([conversation("c1", "Checkout tienda", ["Quiero lanzar mi tienda online."], days_ago=3),
                         conversation("c2", "Checkout tienda pagos", [
                             "El siguiente paso es tener el checkout con pagos funcionando."], days_ago=1),
                         conversation("c3", "Investigación impresoras 3D", ["Compara impresoras 3D"])])
        req = urllib.request.Request(self.base + "/api/import/chatgpt", data=raw, method="POST",
                                     headers={"X-Pulso": "1"})
        with urllib.request.urlopen(req, timeout=10) as r:
            self.assertEqual(json.loads(r.read())["discovery"]["new_candidates"], 1)
        day = self.call("/api/day")
        cand = day["candidates"][0]
        self.assertEqual(day["pulse"], [])
        self.call(f"/api/projects/{cand['id']}/decide", "POST", {"action": "confirm"})
        p = self.call("/api/day")["pulse"][0]
        self.assertEqual(p["context"]["milestone"]["status"], "proposed")
        self.call(f"/api/projects/{cand['id']}/accept", "POST", {"field": "milestone",
                                                                 "value": p["context"]["milestone"]["value"]})
        self.call(f"/api/projects/{cand['id']}/edit", "POST", {"field": "criterion", "value": "Un pago real completo"})
        p = self.call("/api/day")["pulse"][0]
        self.assertEqual((p["context"]["milestone"]["status"], p["context"]["criterion"]["value"]),
                         ("confirmed", "Un pago real completo"))
        out = self.call("/api/tasks", "POST", {"title": "Revisar textos", "project_id": cand["id"]})
        tid = out["pending"][0]["id"]
        self.assertEqual(out["pending"][0]["project_name"], p["name"])
        self.call("/api/tasks", "POST", {"title": "Segunda"})
        out = self.call(f"/api/tasks/{tid}", "PUT", {"title": "Revisar textos finales"})
        self.assertEqual(out["pending"][0]["title"], "Revisar textos finales")
        ids = [t["id"] for t in out["pending"]][::-1]
        out = self.call("/api/tasks/reorder", "POST", {"ids": ids})
        self.assertEqual([t["id"] for t in out["pending"]], ids)
        out = self.call(f"/api/tasks/{tid}/complete", "POST")
        self.assertEqual(out["history"][0]["id"], tid)
        self.assertEqual(self.call("/api/day")["pulse"][0]["status"], p["status"])  # task changed nothing
        raw = zip_bytes([conversation("c4", "Checkout tienda", ["Ya funciona el checkout con pagos."])])
        req = urllib.request.Request(self.base + "/api/import/chatgpt", data=raw, method="POST",
                                     headers={"X-Pulso": "1"})
        urllib.request.urlopen(req, timeout=10).read()
        self.assertEqual(self.call("/api/day")["pulse"][0]["status"], "GREEN")
        self.call(f"/api/projects/{cand['id']}/delete", "POST")
        day = self.call("/api/day")
        self.assertEqual(day["pulse"], [])
        self.assertEqual(self.call("/api/tasks")["history"][0]["project_name"], None)
        manual = self.call("/api/projects", "POST", {"name": "Proyecto manual"})
        self.assertEqual(manual["status"], "active")
        html = urllib.request.urlopen(self.base + "/", timeout=10).read().decode()
        self.assertIn('<span class="tag g">Hoy</span>', html)
        self.assertNotIn("LISTA MANUAL", html)

    def test_post_without_header_and_foreign_host_are_rejected(self):
        req = urllib.request.Request(self.base + "/api/tasks", data=b"{}", method="POST")
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req, timeout=10)
        self.assertEqual(e.exception.code, 403)
        req = urllib.request.Request(self.base + "/api/day", headers={"Host": "evil.example"})
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req, timeout=10)
        self.assertEqual(e.exception.code, 403)

