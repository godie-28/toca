"""Local server for Barrerapp V2 (127.0.0.1 only, standard library, no external services).

    py -3 -m v2.server [--port 8790] [--no-open] [--page /hoy] [--sandbox]

    /hoy          Hoy · Trabajo · Mis proyectos · Ajustes, over the real data (the store named by the storage pointer)
    /depurador    project depurador (reads a snapshot; decisions go to its own journal)

--sandbox keeps the earlier prototype behaviour: Hoy over a disposable copy, with scenarios.
Every change made here goes through V1's domain code; afterwards the control file is rewritten if (and only if) it
has no unapplied manual edits — otherwise Ajustes → Archivo de control shows the pending update.
"""
import argparse
import json
import mimetypes
import os
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from . import paths

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
V1_WEB = ROOT / "pulso" / "web"
STATIC = {"/dep/": HERE / "depurador" / "web", "/hoy-assets/": HERE / "hoy" / "web", "/ui/": HERE / "ui",
          "/fonts/": V1_WEB / "fonts"}
THEMES = ("light", "dark")


def theme() -> str:
    """Light or dark (owner's choice, clicking the logo). Screen preference only: lives in the local cache, never in
    the data store, so it survives restarts (the app opens on a new port each time, so browser storage would not)."""
    try:
        t = json.loads((paths.cache() / "ui.json").read_text(encoding="utf-8")).get("theme")
    except (OSError, ValueError):
        t = None
    return t if t in THEMES else "light"


def SIMPLE_ATTR() -> str:
    """A copy without the owner's profile (family / public) is marked on the page: plain words, «Nuevo proyecto»,
    no Trabajo tab (it exists for the owner's workplaces)."""
    from pulso import perfil
    return (' data-simple="1"' if perfil.SENCILLO else "") + (' data-familia="1"' if perfil.FAMILIA else "")


def set_theme(t) -> str:
    if t not in THEMES:
        raise ValueError("tema desconocido")
    f = paths.cache() / "ui.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    try:
        cur = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cur = {}
    cur["theme"] = t
    f.write_text(json.dumps(cur), encoding="utf-8")
    return t


PAGES = {"/depurador": HERE / "depurador" / "web" / "index.html", "/hoy": HERE / "hoy" / "web" / "index.html"}
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("font/ttf", ".ttf")


def control_file() -> Path:
    if os.environ.get("BARRERAPP_CONTROL_FILE"):
        return Path(os.environ["BARRERAPP_CONTROL_FILE"])
    from pulso import perfil
    if perfil.FAMILIA:            # a family copy never reads or writes the owner's control file
        from pulso import storage
        return storage.local_root() / "BARRERAPP_CONTROL.md"
    return ROOT / "config" / "BARRERAPP_CONTROL.md"


class App:
    def __init__(self, sandbox=False):
        from .depurador import engine
        from .hoy.store import Store
        self.lock = threading.Lock()
        self.sandbox = sandbox
        self.engine = engine
        if not (paths.snapshot_dir() / "pulso.db").is_file():
            paths.take_snapshot()
        self.journal = engine.Journal(paths.journal_path())
        self._built = None
        self.data = None if sandbox else paths.real_data()
        self.store = Store(self.data)
        self.ctl = None
        if not sandbox:
            from .control.sync import Control
            self.ctl = Control(self.data, control_file(), journal=self.journal)

    # ------------------------------------------------------------------ depurador
    def built(self, fresh=False):
        if fresh or self._built is None:
            self._built = self.engine.build(paths.snapshot_dir(), self.journal, notes_dir=paths.home())
        return self._built

    def dep_state(self, fresh=False):
        b = self.built(fresh)
        return {"groups": b["groups"], "existing": b["existing"], "raw": b["raw"], "now": b["now"],
                "snapshot_at": paths.snapshot_time(), "decisions": self.journal.current(),
                "summary": self.journal.summary(b["groups"]), "actions": self.engine.ACTIONS,
                "roles": self.engine.ROLES, "institutions": self.institutions()}

    def institutions(self):
        """Known institutions (approved emblems + any the owner declared in V1), read-only from the snapshot."""
        import sqlite3
        from pulso import institutions
        c = sqlite3.connect(f"file:{paths.snapshot_dir() / 'pulso.db'}?mode=ro", uri=True)
        try:
            return [{"key": k, "name": n} for k, n in institutions.names(c).items()]
        finally:
            c.close()

    def dep(self, action, body):
        if action == "decide":
            g = next((g for g in self.built()["groups"] if g["key"] == body["key"]), None)
            if not g:
                raise KeyError(body["key"])
            self.journal.decide(g["key"], body["action"], body.get("target"), [m["key"] for m in g["members"]],
                                body.get("note"))
        elif action == "undo":
            row = self.journal.undo(body.get("key"))
            st = self.dep_state(fresh=True)
            st["undone"] = row["item_key"] if row else None
            return st
        elif action == "split":
            self.journal.decide(body["key"], "split", body["member"])
            return self.dep_state(fresh=True)
        elif action == "assign":
            for conv, target in body["assign"].items():
                self.journal.assign(conv, target, body.get("origin", "owner"))
            return self.dep_state(fresh=True)
        elif action == "edit":
            if not any(g["key"] == body["key"] for g in self.built()["groups"]):
                raise KeyError(body["key"])
            for field in self.engine.Journal.FIELDS:
                if field in body:
                    self.journal.edit(body["key"], field, body[field])
            return self.dep_state(fresh=True)
        elif action == "session":
            self.journal.new_session()
        elif action == "snapshot":
            paths.take_snapshot()
            return self.dep_state(fresh=True)
        else:
            raise KeyError(action)
        return self.dep_state()

    # ------------------------------------------------------------------ Hoy
    def _synced(self, out):
        """After a change made here: keep the control file in step (or report the pending update)."""
        if self.ctl:
            out["control_sync"] = self.ctl.sync_from_app()
        return out

    def _hoy_ctx(self):
        """Hoy shows only projects inside the six mother trees (presentation; nothing is changed)."""
        if not self.ctl:
            self.store.allowed = None
            return {}
        from . import app_api
        ctx = app_api.hoy_context(self.ctl)
        self.store.allowed = {int(k) for k in ctx["rel"]}
        self.store.daily_groups = {int(k) for k, r in ctx["rel"].items() if not r["is_mother"]}
        return ctx

    def hoy(self, action, body):
        if action in ("add", "edit_task", "new_unit") and "mother_id" in body:
            if not self.ctl or not isinstance(body["mother_id"], str) or "project_id" in body:
                raise ValueError("Elige un solo proyecto")
            if action == "edit_task":
                from pulso import tasks
                task = tasks.get(self.store.tconn, int(body["task_id"]))
                if not task or task["status"] != "pending":
                    raise ValueError("Esa tarea ya no está pendiente")
                if "at" in body:
                    from .hoy import rutinas
                    rutinas.clean_window(body["at"], body.get("until"))
            if (action != "edit_task" or "title" in body) and not str(body.get("title") or "").strip():
                raise ValueError("La tarea necesita un nombre")
            body = {**body, "project_id": self.ctl.project_for_mother(body["mother_id"])}
        ctx = self._hoy_ctx()
        out = self._hoy(action, body)
        st = out.get("state") if isinstance(out.get("state"), dict) else out
        if isinstance(st, dict) and "today" in st:
            st.update(ctx)
        return out

    def _hoy(self, action, body):
        s = self.store
        if action == "state":
            return s.state()
        if action == "do_today":
            out = s.do_today(body["work_unit_id"], commit_proposal=body.get("commit_proposal") is True)
        elif action == "add":
            out = s.add(body["title"], body.get("project_id"), body.get("label"), body.get("tomorrow", False))
        elif action == "schedule":
            from pulso import tasks
            tasks.reschedule(s.tconn, body["ids"], body["tomorrow"], body["day"])
            out = s.state()
        elif action == "seen_streak":
            with s.tconn:
                s.tconn.execute("UPDATE daily_reviews SET seen=1 WHERE earned=1 AND day=?", (body["day"],))
            return {"ok": True}
        elif action == "new_unit":
            out = s.new_unit(body["project_id"], body["title"], body.get("today", True))
        elif action == "routine":
            out = s.routine(body["key"], bool(body.get("done")), body.get("text"), bool(body.get("exact")), body.get("at"))
        elif action == "edit_task":
            return s.edit_task(body["task_id"], body.get("title"), body["project_id"] if "project_id" in body else ...,
                               body["at"] if "at" in body else ..., body.get("until"))
        elif action == "routine_set":
            return s.routine_set(body["key"], bool(body.get("on")))
        elif action == "routine_add":
            return s.routine_add(body.get("title"), body.get("icon"), body.get("at"), body.get("until"))
        elif action == "routine_time":
            return s.routine_time(body["key"], body.get("at"), body.get("until"))
        elif action == "routine_edit":
            return s.routine_edit(body["key"], body.get("title"), body.get("icon"))
        elif action == "routine_remove":
            return s.routine_remove(body["key"])
        elif action == "complete":
            out = s.complete(body["task_id"], self.completion_context)
        elif action == "undo_complete":
            out = s.undo_complete(body["task_id"])
        elif action == "remove":
            out = s.remove(body["task_id"])
        elif action == "focus":
            return s.focus(body["task_id"])
        elif action == "reorder":
            return s.reorder(body["ids"])
        elif action == "parallel":
            return s.parallel(body.get("task_id"))
        elif action == "sub_add":
            return s.add_subtask(body["task_id"], body["title"])
        elif action == "sub_set":
            return s.set_subtask(body["id"], body["status"])
        elif action == "reset":
            return s.reset(body.get("scenario", "real"))
        else:
            raise KeyError(action)
        return self._synced(out)

    # ------------------------------------------------------------------ Trabajo · Mis proyectos
    def app_state(self):
        from . import app_api
        if not self.ctl:
            return {"sandbox": True}
        from pulso import storage
        st = app_api.projects_view(self.ctl)
        st.update(tasks=app_api.loose_tasks(self.ctl), labels=app_api.labels(self.ctl), storage=storage.status(),
                  control=self.ctl.status(), capture=app_api.capture_status(self.data))
        from pulso import perfil
        st["simple"] = perfil.SENCILLO           # plain words, «Nuevo proyecto» (shared copies; the owner's by choice)
        st["accents"] = perfil.ACCENTS
        return st

    def completion_context(self, pid):
        from . import app_api
        return app_api.completion_context(self.ctl, pid) if self.ctl else {}

    def app(self, action, body):
        from . import app_api
        if not self.ctl:
            raise ValueError("Trabajo y Mis proyectos usan los datos reales (no en la copia de prueba)")
        from pulso import tasks, workunits
        reward = None
        fresh_unit = None
        if action == "complete_unit":
            w = workunits.get(self.ctl.conn, int(body["work_unit_id"]))
            if w and w["state"] not in workunits.RESOLVED:
                children = tasks.completed_children(self.ctl.tconn, {"id": 0, "work_unit_id": w["id"]})
                fresh_unit = w
        if action == "complete_task":
            task = tasks.get(self.store.tconn, int(body["task_id"]))
            if not task or task["work_unit_id"]:
                raise ValueError("Esa tarea no es independiente")
            reward = self.store.complete(task["id"], self.completion_context)["reward"]
        else:
            app_api.act(self.ctl, action, body)
            if fresh_unit:
                reward = self.store.completion_reward({"level": "media", "title": w["title"]},
                                                      w["project_id"], children, self.completion_context)
        out = self._synced({"reward": reward} if reward else {})
        out.update(self.app_state())
        return out

    # ------------------------------------------------------------------ control file
    def control(self, action, body):
        c = self.ctl
        if not c:
            raise ValueError("El archivo de control usa los datos reales")
        if action == "status":
            return c.status()
        if action == "plan":
            return c.plan()
        if action == "apply":
            return c.apply(body.get("selected", []), body.get("choices") or {})
        if action == "replace":
            return c.replace(body["text"])
        if action == "versions":
            return {"versions": c.versions()}
        if action == "restore":
            return c.restore_version(int(body["id"]))
        if action == "undo":
            return c.undo(int(body["apply_id"]))
        if action == "history":
            return {"applies": c.history(30)}
        if action == "text":
            f = c.read_file()
            return {"path": str(c.file), "text": f.get("text", "")}
        if action == "open":                         # the owner's own editor, on this machine
            if not c.file.is_file():
                raise ValueError("No hay archivo de control")
            os.startfile(str(c.file))                # noqa: S606 (local file chosen by the app, never by a page)
            return {"opened": str(c.file)}
        raise KeyError(action)


def make_handler(app: App):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body: bytes, ctype="application/json; charset=utf-8"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj, ensure_ascii=False, default=list).encode("utf-8"))

        def do_GET(self):
            path = urlparse(self.path).path
            if path == "/":
                self.send_response(302)
                self.send_header("Location", "/hoy")
                self.end_headers()
                return
            if path in PAGES:
                page = PAGES[path].read_bytes().replace(b'<html lang="es">',
                                                        f'<html lang="es" data-theme="{theme()}"{SIMPLE_ATTR()}>'.encode(), 1)
                return self._send(200, page, "text/html; charset=utf-8")
            try:
                with app.lock:
                    if path == "/api/dep/state":
                        return self._json(app.dep_state())
                    if path == "/api/dep/export":
                        st = app.dep_state()
                        return self._json({"note": "Decisiones del depurador. Todavía no se aplican a Barrerapp V1.",
                                           "decisions": st["decisions"], "edits": app.journal.edits(),
                                           "summary": st["summary"]})
                    if path == "/api/hoy/state":
                        return self._json(app.hoy("state", {}))
                    if path == "/api/app/state":
                        return self._json(app.app_state())
                    if path in ("/api/control/status", "/api/control/plan", "/api/control/versions",
                                "/api/control/history", "/api/control/text"):
                        return self._json(app.control(path.rsplit("/", 1)[1], {}))
            except (KeyError, ValueError, paths.StorageUnavailable) as e:
                return self._json({"error": str(e)}, 400)
            for prefix, root in STATIC.items():
                if path.startswith(prefix):
                    f = (root / path[len(prefix):]).resolve()
                    if root.resolve() in f.parents and f.is_file():
                        return self._send(200, f.read_bytes(), mimetypes.guess_type(f.name)[0] or "application/octet-stream")
            if path in ("/emblems.js", "/iconos.js", "/emblems_dueno.js"):
                f = V1_WEB / path[1:]
                # the owner's private emblems are absent in a shared copy: an empty script, not an error
                return self._send(200, f.read_bytes() if f.is_file() else b"/* sin emblemas propios */", "text/javascript")
            self._send(404, b"{}")

        def do_POST(self):
            path = urlparse(self.path).path
            port = self.server.server_address[1]
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n) if n else b""
            if self.headers.get("Origin") not in (None, f"http://127.0.0.1:{port}", f"http://localhost:{port}"):
                return self._json({"error": "origen no permitido"}, 403)      # only this page may change data
            body = json.loads(raw or b"{}")
            try:
                with app.lock:
                    if path == "/api/ui/theme":
                        return self._json({"theme": set_theme(body.get("theme"))})
                    if path.startswith("/api/dep/"):
                        return self._json(app.dep(path.rsplit("/", 1)[1], body))
                    if path.startswith("/api/hoy/"):
                        return self._json(app.hoy(path.rsplit("/", 1)[1], body))
                    if path.startswith("/api/app/"):
                        return self._json(app.app(path.rsplit("/", 1)[1], body))
                    if path.startswith("/api/control/"):
                        return self._json(app.control(path.rsplit("/", 1)[1], body))
            except (KeyError, ValueError, PermissionError, paths.StorageUnavailable) as e:
                return self._json({"error": str(e)}, 400)
            self._send(404, b"{}")
    return H


class _Server(ThreadingHTTPServer):
    allow_reuse_address = False        # on Windows reuse would let a second copy bind the same port silently
    daemon_threads = True


def start_background(port=0):
    """For the desktop app: the same server on 127.0.0.1 (a free port), in a daemon thread. Returns (url, app, srv)."""
    app = App()
    srv = _Server(("127.0.0.1", port), make_handler(app))
    threading.Thread(target=srv.serve_forever, daemon=True, name="barrerapp-v2").start()
    return f"http://127.0.0.1:{srv.server_address[1]}/", app, srv


def serve(port=8790, open_browser=True, page="/hoy", sandbox=False):
    url = f"http://127.0.0.1:{port}{page}"
    try:
        srv = _Server(("127.0.0.1", port), make_handler(None))
    except OSError:                       # already running (second double-click): just open the page
        if open_browser:
            webbrowser.open(url)
        return
    try:
        app = App(sandbox=sandbox)
    except paths.StorageUnavailable as e:
        print("Almacenamiento no disponible: " + str(e))
        print("Toca no abre otra base mientras tanto. Conecta la unidad y vuelve a abrir.")
        srv.server_close()
        raise SystemExit(2)
    except Exception:                     # leave a readable trace instead of a window that just disappears
        import traceback
        (paths.cache() / "server.log").write_text(traceback.format_exc(), encoding="utf-8")
        print("No se pudo iniciar Toca. Detalle en " + str(paths.cache() / "server.log"))
        srv.server_close()
        raise SystemExit(1)
    srv.RequestHandlerClass = make_handler(app)
    print(f"Toca funcionando en {url}" + (" (copia de prueba)" if sandbox else " · datos reales: " + str(app.data)))
    print("Deja esta ventana abierta mientras lo usas; ciérrala para detenerlo.")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--no-open", action="store_true")
    ap.add_argument("--page", default="/hoy")
    ap.add_argument("--sandbox", action="store_true", help="Hoy over a disposable copy (scenarios)")
    a = ap.parse_args()
    serve(a.port, not a.no_open, a.page, a.sandbox)
