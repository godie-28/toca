"""Local web server (127.0.0.1 only) + background workers."""
import json
import logging
import mimetypes
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import (backup, badges, chatgpt, config, corrections, db, demo, depuracion, discovery, export, flow, freshness,
               institutions, projects, pulse, tasks, timeutil, trajectory_review, ui_prefs, v1, workunits)
from .capture import store as capture
from .capture import web as web_capture
from .collector import CollectorThread

log = logging.getLogger("pulso.server")
mimetypes.add_type("font/ttf", ".ttf")
mimetypes.add_type("font/woff2", ".woff2")
WEB = Path(__file__).parent / "web"
MAX_UPLOAD = 1024 * 1024 * 1024


class App:
    def __init__(self, settings):
        self.settings = settings
        self.stop_event = threading.Event()
        self.collector = None
        self.last_import = None
        self.httpd = None
        self.on_shell = None  # set by the desktop shell: (action, data) -> state; show/hide/compact/expanded/on_top
        self.on_quit = None  # set by the desktop shell: close the window when the backend is stopped
        self.last_sync = None
        self._sync_lock = threading.Lock()

    def start_workers(self, collector=True):
        if collector and self.settings.get("collector_enabled", True):
            self.collector = CollectorThread(self.settings, self.stop_event)
            self.collector.start()
        threading.Thread(target=self._inbox_loop, daemon=True, name="inbox").start()
        threading.Thread(target=self._capture_loop, daemon=True, name="capture-flow").start()

    SYNC_EVERY = 90          # seconds between batches while open (only new evidence is processed)

    def _capture_loop(self):
        """V1 flow: at startup and then every SYNC_EVERY s, ingest both spools (Claude Code, Web Capture) and run the
        batch (flow.sync) that updates recent context and proposals. One automatic backup per day."""
        while not self.stop_event.is_set():
            try:
                backup.run()
            except Exception:
                log.exception("automatic backup failed")
            self.sync_now()
            self.stop_event.wait(self.SYNC_EVERY)

    def sync_now(self):
        with self._sync_lock:
            try:
                conn = db.connect()
                try:
                    self.last_sync = flow.sync(conn)
                finally:
                    conn.close()
            except Exception:
                log.exception("capture flow failed")
            return self.last_sync

    def _inbox_loop(self):
        while not self.stop_event.is_set():
            try:
                conn = db.connect()
                try:
                    res = chatgpt.scan_inbox(conn, self.settings)
                    if res:
                        self.last_import = {"at": time.time(), "results": res}
                finally:
                    conn.close()
            except Exception:
                log.exception("inbox scan failed")
            self.stop_event.wait(60)

    def status(self):
        c = self.collector
        return {
            "collector": {"running": bool(c and c.is_alive()), "last_sample": c and c.last_sample,
                          "error": c and c.error},
            "inbox": str(config.inbox_dir()),
            "watch_downloads": bool(self.settings.get("watch_downloads")),
            "last_import": self.last_import,
            "data_dir": str(config.data_dir()),
        }

    def shutdown(self):
        self.stop_event.set()
        if self.collector:
            self.collector.join(timeout=10)
        if self.httpd:
            threading.Thread(target=self.httpd.shutdown, daemon=True).start()


def _project_names(conn):
    """Only confirmed projects can be shown next to a task."""
    return {p["id"]: p["name"] for p in projects.list_projects(conn, projects.LIVE)}


def _review_due(tconn, pending):
    from . import jornadas
    day, evening = jornadas.clock()
    return evening and any(not t["is_demo"] for t in pending) and not tconn.execute(
        "SELECT 1 FROM daily_reviews WHERE day=? AND earned=1", (day,)).fetchone()


def _task_payload(conn, tconn):
    """Today: pending tasks (independent + references to work units, always with the unit's current title),
    history, and up to three suggestions (never added automatically)."""
    tasks.purge_history(tconn)
    names = _project_names(conn)
    def deco(t):
        t["project_name"] = names.get(t["project_id"])
        return t
    pending = workunits.decorate(conn, tasks.list_pending(tconn))
    history = workunits.decorate(conn, tasks.history(tconn))
    review_due = _review_due(tconn, pending)
    return {"pending": [deco(t) for t in pending], "history": [deco(t) for t in history], "review_due": review_due,
            "suggestions": flow.suggest_today(conn, tconn)}


def _project_extras(conn, tconn, entry):
    """Work units, proposals and recent captured context of one project entry (expanded view)."""
    pid = entry["project_id"]
    refs = workunits.today_refs(tconn)
    units = workunits.for_project(conn, pid)
    for w in units:
        w["in_today"] = w["id"] in refs
        w["label"] = workunits.LABELS[w["state"]]
    entry["units"] = units
    entry["proposals"] = flow.project_proposals(conn, pid)
    entry["capture"] = flow.project_context(conn, pid)
    if entry.get("status") == pulse.NONE and entry["capture"]["last_activity"]:
        # the pulse reads the imported ChatGPT history only; never say «no evidence» next to live captured activity
        entry["reason"] = ("El pulso usa el historial importado de ChatGPT. Lo capturado en vivo (ChatGPT, Claude y "
                           "Claude Code) está en «Contexto reciente».")
    return entry


def _health(conn):
    """Ajustes → Fuentes: one discreet line per source. «degradado» only when a source really stopped working."""
    from .capture import install
    web = web_capture.status()
    cc = capture.status()
    ext_version = install.extension_version()
    out = []
    for src, name in (("chatgpt_web", "ChatGPT web"), ("claude_web", "Claude web")):
        s = web["sources"][src]
        h = s.get("health") or {}
        if not web["host"]:
            state, detail = "off", "Host no instalado"
        elif not s["enabled"]:
            state, detail = "off", "Desactivado en Ajustes"
        elif h.get("state") == "degraded":
            state, detail = "degraded", "La página cambió: la extensión no reconoce los mensajes"
        elif h.get("version") and ext_version and h["version"] != ext_version:
            state, detail = "degraded", f"Recarga la extensión en Chrome (usa {h['version']}, instalada {ext_version})"
        elif not s["messages"] and not h:
            state, detail = "waiting", "Sin datos todavía"
        else:
            state, detail = "ok", f"{s['messages']} mensajes"
        out.append({"key": src, "name": name, "state": state, "detail": detail, "last": s.get("last_at")})
    cc_state = {"shadow": "ok", "testing": "ok", "error": "degraded"}.get(cc["state"], "off")
    out.append({"key": "claude_code", "name": "Claude Code", "state": cc_state,
                "detail": f"{cc['sessions']} sesiones · {len(cc['repos'])} repos autorizados" if cc_state != "off" else cc["label"],
                "last": cc.get("last_event_at")})
    dep = depuracion.summary(conn)
    out.append({"key": "zip", "name": "ZIP histórico",
                "state": "ok" if dep.get("available") else "off",
                "detail": (f"Analizado: {dep['conversations']} conversaciones de {dep['window_days']} días" if dep.get("scanned")
                           else "Disponible, sin analizar" if dep.get("available") else "No encontrado"),
                "last": dep.get("scanned_at")})
    return {"version": v1.VERSION, "build": v1.BUILD, "sources": out, "sync": flow.last_sync(conn),
            "backup": backup.status()}


def _draft(text, conn=None):
    """«¿Qué quieres lograr?» → a proposal (name, objective, institution if clear, a few work units). Rules only."""
    import re as _re
    text = " ".join(str(text or "").split())[:400].rstrip(".!¡¿? ")
    if len(text) < 4:
        raise ValueError("Escribe qué quieres lograr")
    first = _re.split(r"[.;:!?]\s", text + " ")[0].strip()          # the name comes from the first sentence only
    core = _re.sub(r"(?i)^(necesito|quiero|tengo que|hay que|vamos a|voy a)\s+", "", first).rstrip(".")
    name = core[:1].upper() + core[1:]
    name = _re.sub(r"(?i)^(crear|hacer|preparar|terminar|desarrollar|diseñar)\s+(el|la|los|las|un|una)\s+", "", name)
    # the institution only when it is clear: one the owner already named, or a proper name right after «para»
    known = {v.lower(): v for v in institutions.names(conn).values()}
    inst = next((v for k, v in known.items() if _re.search(r"(?<!\w)" + _re.escape(k) + r"(?!\w)", text.lower())), None)
    m = _re.search(r"\b[Pp]ara\s+([A-ZÁÉÍÓÚÑ][\w.&-]+(?:\s+[A-ZÁÉÍÓÚÑ][\w.&-]+)?)", first)
    # deadline / reason clauses are not part of the name («… antes de diciembre»)
    name = _re.split(r"(?i)\s+(?:antes del?|porque|con el fin de|a fin de|de modo que)\s+", name)[0].strip(" ,")

    def shorter(full, cut):                                       # never leave a name of one or two words
        return cut if len(cut.split()) >= 3 else full
    if m:
        name = shorter(name, _re.sub(r"\s+[Pp]ara\s+" + _re.escape(m.group(1)) + r"\b", "", name).strip())
        inst = inst or known.get(m.group(1).lower(), m.group(1))
    name = shorter(name, _re.split(r"(?i)\s+para\s+", name)[0].strip(" ,"))   # «… para clientes»
    if len(name) > 60:                                            # whole words, no dangling «de» / «con»
        name = _re.sub(r"(?i)(\s+(?:de|del|con|y|e|o|para|en|a|el|la|los|las|un|una|sobre))+$", "",
                       name[:61].rsplit(" ", 1)[0].rstrip(" ,"))
    name = name[:1].upper() + name[1:]
    units = []
    low = flow.fold(text)
    if _re.search(r"\b(sitio|web|pagina|landing)\b", low):
        units = ["Definir estructura y contenido", "Diseño de las páginas principales", "Desarrollo y publicación"]
    elif _re.search(r"\b(propuesta|presupuesto|cotizacion)\b", low):
        units = ["Entender la necesidad", "Redactar la propuesta", "Enviar y acordar"]
    elif _re.search(r"\b(entrega|entregar)\b", low):
        units = ["Preparar la entrega", "Revisar con el cliente", "Entregar"]
    return {"name": name, "objective": text, "institution": inst, "units": units}


class Handler(BaseHTTPRequestHandler):
    app: App = None
    server_version = "PulsoLocal"

    def log_message(self, fmt, *args):
        log.debug(fmt, *args)

    # --- helpers -------------------------------------------------------------
    def _send(self, code, body, ctype="application/json; charset=utf-8", headers=None):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _body(self):
        """The request body, read once. Every request reads it completely before answering: closing a socket
        with unread bytes makes Windows send a reset that can destroy the response before the client reads it."""
        if getattr(self, "_raw", None) is not None:
            return self._raw
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_UPLOAD:
            raise ValueError("Archivo demasiado grande")
        self._raw = self.rfile.read(n) if n else b""
        return self._raw

    def _json(self):
        raw = self._body()
        return json.loads(raw.decode("utf-8")) if raw else {}

    def _host_ok(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost")

    # --- dispatch ------------------------------------------------------------
    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PUT(self):
        self._dispatch("PUT")

    def _reject(self, msg):
        self.close_connection = True
        try:
            self._body()  # drain so the client sees the 403 instead of a connection reset
        except ValueError:
            pass
        self._send(403, {"error": msg})

    def _dispatch(self, method):
        self._raw = None
        if not self._host_ok():
            return self._reject("forbidden")
        url = urlparse(self.path)
        if method == "GET" and not url.path.startswith("/api/"):
            return self._static(url.path)
        if method != "GET" and self.headers.get("X-Pulso") != "1":
            return self._reject("missing X-Pulso header")
        try:
            self._body()                       # drained before routing, whether the route uses it or not
        except ValueError as e:
            self.close_connection = True
            return self._send(400, {"error": str(e)})
        conn = db.connect()
        tconn = tasks.connect()
        try:
            result = self._route(method, url.path, parse_qs(url.query), conn, tconn)
            self._send(200, result)
        except (KeyError, LookupError):
            self._send(404, {"error": "no encontrado"})
        except ValueError as e:
            self._send(400, {"error": str(e)})
        except Exception as e:
            log.exception("request failed")
            self._send(500, {"error": str(e)})
        finally:
            conn.close()
            tconn.close()

    def _static(self, path):
        m = re.fullmatch(r"/badges/([0-9a-f]{64})/([\w.]+)", path)
        if m:                     # owner badges from the data folder: images only, nothing can run
            f = badges.file_for(m.group(1), m.group(2))
            if not f:
                return self._send(404, b"not found", "text/plain")
            return self._send(200, f.read_bytes(), "image/svg+xml" if f.suffix == ".svg" else "image/png",
                              {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
                               "X-Content-Type-Options": "nosniff"})
        name = "index.html" if path in ("", "/") else path.lstrip("/").removeprefix("static/")
        f = (WEB / name).resolve()
        if name == "emblems_dueno.js" and not f.is_file():   # shared copy: no private emblems, not an error
            return self._send(200, b"/* sin emblemas propios */", "text/javascript; charset=utf-8")
        if WEB.resolve() not in f.parents or not f.is_file():
            return self._send(404, b"not found", "text/plain")
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        self._send(200, f.read_bytes(), ctype)

    def _route(self, method, path, q, conn, tconn):
        app = self.app
        m = re.fullmatch(r"/api/(\w+)(?:/(\d+))?(?:/(\w+))?", path)
        if not m:
            raise KeyError(path)
        res, rid, action = m.group(1), m.group(2) and int(m.group(2)), m.group(3)

        if path == "/api/widget_tasks" and method == "GET":
            pending = workunits.decorate(conn, tasks.list_pending(tconn))
            names = _project_names(conn)
            rel = {}
            hoy_app = getattr(self.server, "hoy_app", None)
            if hoy_app and hoy_app.ctl and Path(hoy_app.data).resolve() == config.data_dir().resolve():
                from v2.app_api import hoy_context
                with hoy_app.lock:
                    rel = hoy_context(hoy_app.ctl)["rel"]
            for t in pending:
                owner = rel.get(str(t["project_id"]), {})
                t["daily"] = bool(owner and not owner["is_mother"])
                t["root_id"] = owner.get("mother") or t["project_id"]
                t["root_name"] = owner.get("mother_name") or names.get(t["project_id"])
                t["parent_name"] = owner.get("name") if t["daily"] else None
            return {"today": timeutil.today(), "pending": pending, "review_due": _review_due(tconn, pending)}
        if res == "day" and method == "GET":
            day = (q.get("date") or [timeutil.today()])[0]
            out = pulse.recompute_day(conn, day)
            for entry in out["pulse"] + out["others"]:
                _project_extras(conn, tconn, entry)
            out["version"] = v1.VERSION
            out["has_demo"] = demo.has_demo(conn)
            out["today"] = timeutil.today()
            out["has_chatgpt"] = bool(conn.execute(
                "SELECT 1 FROM signals WHERE type=? LIMIT 1", (chatgpt.SIGNAL_TYPE,)).fetchone())
            out["live_capture"] = conn.execute(                 # newest ChatGPT / Claude web message (Web Capture)
                "SELECT MAX(ts) FROM capture_context WHERE source IN ('chatgpt_web','claude_web')").fetchone()[0]
            return out
        if res == "status":
            return app.status()
        if res == "ui" and rid is None:   # remembered interface preferences (view, density, wake, motion)
            return ui_prefs.update(self._json()) if method == "POST" else ui_prefs.load()
        if res == "discover" and method == "POST":
            return discovery.run(conn)
        if res == "projects":
            if method == "GET" and rid is None:
                return [dict(p, status_label=projects.STATUS_LABELS[p["status"]])
                        for p in projects.list_projects(conn, projects.VISIBLE)]
            if method == "GET" and rid:
                p = projects.get(conn, rid) or {}
                if not p:
                    raise KeyError(rid)
                return {**p, "history": projects.history(conn, rid), "milestones": projects.milestones(conn, rid)}
            if method == "POST" and rid is None:
                d = self._json()
                pid = projects.create_manual(conn, d.get("name"), d.get("objective"))
                if d.get("institution"):
                    institutions.declare(conn, pid, d["institution"])
                for title in (d.get("units") or [])[:8]:
                    if str(title).strip():
                        workunits.create(conn, pid, title, "committed", commit=False)
                conn.commit()
                return projects.get(conn, pid)
            if method == "POST" and rid and action:
                if not projects.get(conn, rid):
                    raise KeyError(rid)
                if action == "institution":          # the owner declares (or clears) the institution
                    return institutions.declare(conn, rid, self._json().get("name"))
                return self._project_action(conn, rid, action, self._json())
        if res == "institutions" and method == "GET":
            live = projects.list_projects(conn, projects.LIVE)
            cur = badges.current(conn)
            return [{"key": k, "name": n, "projects": institutions.members(conn, k, live),
                     "badge": cur.get(("institution", k))} for k, n in institutions.names(conn).items()]
        if res == "claude_capture" and method == "GET":    # status only; shadow mode changes nothing else
            return capture.status()
        if res == "claude_capture_repo" and method == "POST":
            d = self._json()
            if d.get("action") == "add":
                capture.add_repo(str(d.get("path") or "").strip().strip('"'))
            elif d.get("action") == "remove":
                capture.remove_repo(str(d.get("id") or ""))
            else:
                raise ValueError("Acción no válida")
            return capture.status()
        if res == "web_capture" and method == "GET":       # status only; shadow mode changes nothing else
            if web_capture.load():
                web_capture.ingest()
            return web_capture.status()
        if res == "web_capture" and method == "POST":      # turn the whole capture or one site on / off
            d = self._json()
            src = d.get("sources") if isinstance(d.get("sources"), dict) else None
            web_capture.set_enabled(enabled=d.get("enabled") if isinstance(d.get("enabled"), bool) else None, sources=src)
            return web_capture.status()
        if res == "badges" and method == "POST":   # upload (raw body) and assign to a project or an institution
            target = (q.get("target") or [""])[0]
            key = (q.get("key") or [""])[0]
            if target == "project" and not projects.get(conn, int(key or 0)):
                raise KeyError(key)
            if target == "institution" and key not in institutions.names(conn):
                raise ValueError("Institución desconocida")
            raw = self._body()
            asset = badges.store(conn, raw, (q.get("name") or [""])[0])
            badges.assign(conn, target, key, asset["id"])
            return {"ok": True, "badge": badges.current(conn).get((target, key))}
        if res == "badge_remove" and method == "POST":   # back to the placeholder; the file stays (it may be shared)
            d = self._json()
            target, key = d.get("target"), str(d.get("key") or "")
            if target == "project" and not projects.get(conn, int(key or 0)):
                raise KeyError(key)
            badges.assign(conn, target, key, None)
            return {"ok": True}
        if path == "/api/conversations/link" and method == "POST":
            d = self._json()
            cid = d.get("conversation_id")
            if not cid:
                raise ValueError("Falta la conversación")
            pid = d.get("project_id")
            projects.link(conn, cid, int(pid) if pid else None, "user")
            conn.commit()
            return {"ok": True}
        if res == "corrections" and method == "POST":
            d = self._json()
            keys = [k for k in d.get("signal_keys", []) if isinstance(k, str)]
            if not keys:
                raise ValueError("Sin señales para corregir")
            return {"ids": corrections.add(conn, keys, d.get("kind"), d.get("value"), d.get("note"))}
        if res == "tasks":
            if method == "GET":
                return _task_payload(conn, tconn)
            t = tasks.get(tconn, rid) if rid else None
            if rid and not t:
                raise KeyError(rid)
            if method == "POST" and rid is None and action is None:
                d = self._json()
                tasks.create(tconn, d.get("title"), d.get("project_id"), important=bool(d.get("important")))
            elif method == "PUT" and rid:
                d = self._json()
                if t["work_unit_id"] and d.get("title"):        # one source of truth: the work unit's title
                    w = workunits.rename(conn, t["work_unit_id"], d["title"])
                    workunits.sync_title(tconn, w["id"], w["title"])
                tasks.update(tconn, rid, title=None if t["work_unit_id"] else d.get("title"),
                             **({"project_id": d["project_id"]} if "project_id" in d and not t["work_unit_id"] else {}),
                             **({"important": bool(d["important"])} if "important" in d else {}))
            elif method == "POST" and rid and action in ("complete", "delete", "restore", "unselect"):
                hoy_app = getattr(self.server, "hoy_app", None)
                if action == "complete" and hoy_app and hoy_app.data and Path(hoy_app.data).resolve() == config.data_dir().resolve():
                    with hoy_app.lock:
                        result = hoy_app.hoy("complete", {"task_id": rid})
                    return {**_task_payload(conn, tconn), "reward": result["reward"]}
                if action == "restore" and t["work_unit_id"]:   # one Today reference per work unit, never two
                    w = workunits.get(conn, t["work_unit_id"])
                    if t["work_unit_id"] in workunits.today_refs(tconn):
                        raise ValueError("Esta unidad ya está en Hoy")
                    if not w or w["state"] in ("proposed", "discarded"):
                        raise ValueError("Esta unidad ya no está comprometida")
                if action == "unselect":
                    tasks.unselect(tconn, rid)                  # «Quitar de hoy»: the work unit stays
                else:
                    getattr(tasks, action)(tconn, rid)
                if t["work_unit_id"] and action == "complete":   # completing the reference completes the unit
                    workunits.complete(conn, t["work_unit_id"], via="today")
                elif t["work_unit_id"] and action == "restore":
                    workunits.reopen(conn, t["work_unit_id"])
            elif method == "POST" and path == "/api/tasks/reorder":
                tasks.reorder(tconn, self._json().get("ids", []))
            else:
                raise KeyError(path)
            return _task_payload(conn, tconn)
        if res == "work_units":
            if method == "POST" and rid is None:
                d = self._json()
                pid = int(d.get("project_id") or 0)
                if not projects.get(conn, pid):
                    raise KeyError(pid)
                return workunits.create(conn, pid, d.get("title"), "proposed" if d.get("state") == "proposed" else "committed")
            if method == "POST" and rid and action:
                w = workunits.get(conn, rid)
                if not w:
                    raise KeyError(rid)
                d = self._json()
                if action == "today":
                    workunits.do_today(conn, tconn, rid)
                elif action == "untoday":
                    workunits.remove_today(tconn, rid)
                elif action == "complete":
                    workunits.complete(conn, rid)
                    ref = workunits.today_refs(tconn, include_future=True).get(rid)
                    if ref:
                        tasks.complete(tconn, ref["id"])
                elif action == "reopen":
                    workunits.reopen(conn, rid)
                elif action in ("commit", "discard", "verify"):
                    workunits.set_state(conn, rid, {"commit": "committed", "discard": "discarded", "verify": "verified"}[action])
                    if action == "discard":
                        workunits.remove_today(tconn, rid, include_future=True)
                elif action == "rename":
                    w = workunits.rename(conn, rid, d.get("title"))
                    workunits.sync_title(tconn, rid, w["title"])
                else:
                    raise KeyError(action)
                return {"unit": workunits.get(conn, rid), "today": _task_payload(conn, tconn)}
        if res == "proposals" and method == "POST":
            d = self._json()
            key, act = str(d.get("key") or ""), d.get("action")
            prop = conn.execute("SELECT * FROM proposals WHERE key=?", (key,)).fetchone()
            if not prop:
                raise KeyError(key)
            if act == "accept" and prop["kind"] in ("work_unit", "today"):
                workunits.create(conn, prop["project_id"], prop["title"], "committed", origin="proposal", proposal_key=key)
            elif act == "verify" and prop["kind"] == "verify":
                wid = json.loads(prop["detail"]).get("work_unit_id")
                workunits.set_state(conn, wid, "verified", detail="evidencia fuerte confirmada por el dueño")
            elif act in ("create", "waiting", "someday") and prop["kind"] == "project":
                pid = projects.create_manual(conn, prop["title"])
                if act != "create":
                    projects.set_status(conn, pid, act)
            elif act not in ("ignore", "dismiss", "not_project"):
                raise ValueError("Acción no válida")
            flow.decide(conn, key, {"accept": "accepted", "create": "created"}.get(act, act))
            return {"ok": True}
        if res == "suggestions" and method == "POST":       # «Hacer hoy» / «Ignorar» on a suggestion for today
            d = self._json()
            key = str(d.get("key") or "")
            if d.get("action") == "today":
                wid = d.get("work_unit_id")
                if not wid and d.get("proposal_key"):
                    prop = conn.execute("SELECT * FROM proposals WHERE key=?", (d["proposal_key"],)).fetchone()
                    if not prop:
                        raise KeyError(key)
                    wid = workunits.create(conn, prop["project_id"], prop["title"], "committed", origin="proposal",
                                           proposal_key=prop["key"])["id"]
                    flow.decide(conn, prop["key"], "accepted")
                workunits.do_today(conn, tconn, int(wid))
            elif d.get("action") == "ignore":
                flow.decide(conn, key, "ignored")
            else:
                raise ValueError("Acción no válida")
            return _task_payload(conn, tconn)
        if res == "project_draft" and method == "POST":
            return _draft(self._json().get("text"), conn)
        if res == "candidates" and method == "GET":         # capture proposals + the Depuración batch
            off = int((q.get("offset") or ["0"])[0])
            return {"capture": flow.open_proposals(conn, kinds=("project",)), "depuracion": depuracion.summary(conn, offset=off)}
        if res == "depuracion" and method == "POST":
            d = self._json()
            if d.get("action") == "scan":
                out = depuracion.run(conn)
                dep = conn.execute("SELECT id FROM projects WHERE seed_key='v1:depuracion'").fetchone()
                if dep:
                    for w in workunits.for_project(conn, dep["id"], ("committed",))[:2]:   # analyse + detect: evidence of work
                        workunits.note_activity(conn, w["id"], {"source": "zip", "conversations": out.get("conversations")})
                    conn.commit()
                return out
            return depuracion.decide(conn, str(d.get("id") or ""), d.get("decision"))
        if res == "health" and method == "GET":
            return _health(conn)
        if res == "sync" and method == "POST":
            return app.sync_now() or {}
        if path == "/api/import/chatgpt" and method == "POST":
            out = chatgpt.import_bytes(conn, self._body())
            app.last_import = {"at": time.time(), "results": [out]}
            return out
        if path == "/api/import/scan" and method == "POST":
            return {"results": chatgpt.scan_inbox(conn, app.settings)}
        if path == "/api/demo/clear" and method == "POST":
            demo.clear(conn, tconn)
            return {"ok": True}
        if path == "/api/demo/load" and method == "POST":
            if not demo.has_demo(conn):
                demo.load(conn, tconn)
            return {"ok": True}
        if path == "/api/export" and method == "POST":
            return {"folder": str(export.export_all(conn, tconn))}
        if res == "shell" and rid is None:
            if not app.on_shell or (method == "GET") != (action in (None, "state")):
                raise KeyError(path)
            return app.on_shell(action or "state", self._json() if method == "POST" else {})
        if res == "trajectory_review" and method == "GET":   # prototype review surface: read-only
            return trajectory_review.review(conn)
        if res == "freshness":
            return freshness.state(conn)
        if path == "/api/shutdown" and method == "POST":
            if app.on_quit:   # after a moment, so this response reaches the caller before the process exits
                threading.Timer(0.3, app.on_quit).start()
            else:
                app.shutdown()
            return {"ok": True}
        raise KeyError(path)


def _project_action(self, conn, pid, action, d):
    if action == "decide":
        projects.decide(conn, pid, d.get("action"), d.get("target_id"))
    elif action == "status":
        projects.set_status(conn, pid, d.get("status"))
    elif action == "delete":
        projects.delete(conn, pid)
    elif action == "rename":
        projects.rename(conn, pid, d.get("name"))
    elif action in ("accept", "edit"):
        field, value = d.get("field"), (d.get("value") or "").strip()
        if not value:
            raise ValueError("Valor vacío")
        source = "accepted" if action == "accept" else "edited"
        if field == "objective":
            projects.set_fact(conn, pid, "objective", value, source)
        elif field == "milestone":
            projects.set_milestone(conn, pid, value, source=source)
        elif field == "criterion":
            if not projects.current_milestone(conn, pid) and d.get("milestone"):
                projects.set_milestone(conn, pid, d["milestone"], source="accepted")
            projects.set_criterion(conn, pid, value, source)
        elif field == "name":
            projects.rename(conn, pid, value, source)
        else:
            raise ValueError("Campo desconocido")
    elif action == "dismiss":
        if d.get("field") not in ("objective", "milestone", "criterion", "reached"):
            raise ValueError("Campo desconocido")
        projects.set_fact(conn, pid, d["field"], d.get("value"), "dismissed")
    elif action == "reach":
        projects.reach_milestone(conn, pid, d.get("title"), evidence=d.get("evidence"))
    else:
        raise KeyError(action)
    p = projects.get(conn, pid)
    return dict(p, status_label=projects.STATUS_LABELS[p["status"]])


Handler._project_action = _project_action


def make_server(settings, port=None):
    app = App(settings)
    handler = type("BoundHandler", (Handler,), {"app": app})
    httpd = ThreadingHTTPServer(("127.0.0.1", port if port is not None else settings["port"]), handler)
    httpd.daemon_threads = True
    app.httpd = httpd
    return app, httpd
