"""Web Conversation Capture (shadow mode): the extension's permissions, the native host, the spool, ingestion,
status and the shadow guarantee. The browser side runs end to end in tools/web_capture_e2e.py (real Chrome);
here the engine also runs against the fixture page in headless Chrome when it is installed."""
import json
import os
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

from pulso import config, pulse, tasks, timeutil
from pulso.capture import install, web, web_host
from pulso.server import make_server
from tests.helpers import TempDataTest

ROOT = Path(__file__).resolve().parents[1]
EXT = ROOT / "extension" / "web-capture"
HOST = Path(web_host.__file__)
ORIGIN = f"chrome-extension://{install.EXTENSION_ID}/"


def msg(text="Hola, ¿qué tal?", role="user", source="chatgpt_web", conv="conv-0001", key="id:m1", **extra):
    return {"source": source, "role": role, "conversation": conv, "key": key, "text": text, "title": "Mi chat",
            "ts": 1792980000000, **extra}


class ExtensionManifestTest(unittest.TestCase):
    def setUp(self):
        self.m = json.loads((EXT / "manifest.json").read_text(encoding="utf-8"))

    def test_minimal_permissions_and_only_the_two_sites(self):
        sites = ["https://chatgpt.com/*", "https://claude.ai/*"]
        self.assertEqual(self.m["manifest_version"], 3)
        self.assertEqual(sorted(self.m["host_permissions"]), sorted(sites))
        self.assertEqual(sorted(self.m["permissions"]), ["alarms", "nativeMessaging", "storage"])
        self.assertEqual(sorted(u for cs in self.m["content_scripts"] for u in cs["matches"]), sorted(sites))
        raw = json.dumps(self.m)
        for forbidden in ("<all_urls>", "*://*/*", "tabs", "history", "cookies", "clipboard", "webRequest", "scripting",
                          "debugger", "downloads", "optional_host_permissions", "externally_connectable"):
            self.assertNotIn(forbidden, raw)

    def test_each_site_has_its_own_adapter(self):
        by = {cs["matches"][0]: cs["js"] for cs in self.m["content_scripts"]}
        self.assertEqual(by["https://chatgpt.com/*"], ["engine.js", "adapters/chatgpt.js"])
        self.assertEqual(by["https://claude.ai/*"], ["engine.js", "adapters/claude.js"])
        engine = (EXT / "engine.js").read_text(encoding="utf-8")
        self.assertIn('const HOSTS = ["chatgpt.com", "claude.ai"]', engine)       # second guard inside the engine
        for name in ("engine.js", "background.js", "adapters/chatgpt.js", "adapters/claude.js", "options.js"):
            src = (EXT / name).read_text(encoding="utf-8")
            for forbidden in ("fetch(", "XMLHttpRequest", "WebSocket", "navigator.clipboard", "outerHTML", "keydown",
                              "keypress", "captureVisibleTab", "document.cookie"):
                self.assertNotIn(forbidden, src, f"{name}: {forbidden}")

    def test_the_key_fixes_the_extension_id_the_host_allows(self):
        import base64
        import hashlib
        digest = hashlib.sha256(base64.b64decode(self.m["key"])).hexdigest()[:32]
        self.assertEqual("".join(chr(ord("a") + int(c, 16)) for c in digest), install.EXTENSION_ID)


class HostTest(unittest.TestCase):
    def setUp(self):
        self.data = Path(tempfile.mkdtemp(prefix="webcap-"))
        web.save(web.default_config(self.data, [ORIGIN]), self.data)

    def tearDown(self):
        shutil.rmtree(self.data, ignore_errors=True)

    def call(self, message, origin=ORIGIN, raw=None):
        """The host exactly as Chrome runs it: a process, a framed message on stdin, a framed reply on stdout."""
        body = raw if raw is not None else json.dumps(message).encode()
        r = subprocess.run([sys.executable, "-I", "-S", str(HOST), "--data-dir", str(self.data), origin, "--parent-window=0"],
                           input=struct.pack("=I", len(body)) + body, capture_output=True, timeout=20)
        n = struct.unpack("=I", r.stdout[:4])[0]
        self.assertEqual(r.returncode, 0)
        return json.loads(r.stdout[4:4 + n])

    def spool(self):
        rows = []
        for f in sorted((self.data / "web_spool").glob("web-*.jsonl")):
            rows += [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines()]
        return rows

    def batch(self, records, profile="personal", install_id="a1b2c3d4e5f60708", **kw):
        return self.call({"type": "batch", "profile": profile, "install": install_id, "records": records}, **kw)

    def test_a_message_is_minimized_redacted_and_spooled(self):
        r = self.batch([msg("Mi clave sk-abcdefghijklmnopqrst1234 y mi correo ana@empresa.com, token=xyz987secreto",
                            html="<div>página</div>", url="https://chatgpt.com/c/conv-0001", attachments=["a.pdf"])])
        self.assertEqual((r["ok"], r["accepted"]), (True, 1))
        [row] = self.spool()
        d = row["data"]
        self.assertEqual((row["src"], row["kind"], row["session"]), ("chatgpt_web", "message", "conv-0001"))
        self.assertEqual(set(d), {"profile", "install", "conversation", "title", "role", "text", "chars", "hash", "key", "captured_at"})
        dump = json.dumps(row)
        for leaked in ("sk-abcdefghijklmnop", "ana@empresa.com", "xyz987secreto", "<div>", "a.pdf", "https://"):
            self.assertNotIn(leaked, dump)
        self.assertEqual(d["profile"], "personal")

    def test_ids_are_stable_per_install_and_conversation(self):
        self.batch([msg()])
        self.batch([msg()])                                              # resent after a reload
        self.batch([msg()], profile="trabajo", install_id="ffffeeee00001111")
        a, b, c = self.spool()
        self.assertEqual(a["id"], b["id"])                              # same message → same id (deduplicated on ingest)
        self.assertNotEqual(a["id"], c["id"])                           # another Chrome profile is another identity

    def test_garbage_and_other_sources_never_reach_the_spool(self):
        bad = [msg(source="gmail_web"), msg(role="system"), msg(text="   "), msg(conv="../../etc"), msg(key="<script>"),
               msg(conv=None), "texto suelto", None, msg(source="claude_web", role="tool")]
        r = self.batch(bad)
        self.assertEqual((r["accepted"], r["rejected"]), (0, len(bad)))
        self.assertEqual(self.spool(), [])
        long = self.batch([msg("palabra " * 40_000)])
        self.assertEqual(long["accepted"], 1)
        self.assertEqual(len(self.spool()[0]["data"]["text"]), web_host.MAX_TEXT)

    def test_unknown_extension_profile_or_type_is_refused(self):
        self.assertEqual(self.batch([msg()], origin="chrome-extension://otraextensionaaaaaaaaaaaaaaaaaa/")["error"], "origin")
        self.assertEqual(self.batch([msg()], profile="Mi Perfil!")["error"], "profile")
        self.assertEqual(self.call({"type": "dump_everything", "profile": "personal", "install": "a1b2c3d4"})["error"], "type")
        self.assertFalse(self.call(None, raw=b"\xff\xfe no json")["ok"])
        self.assertEqual(self.spool(), [])

    def test_disabled_capture_or_site_stores_nothing(self):
        web.set_enabled(self.data, enabled=False)
        self.assertTrue(self.batch([msg()])["disabled"])
        web.set_enabled(self.data, enabled=True, sources={"claude_web": False})
        r = self.batch([msg(source="claude_web"), msg(key="id:m2")])
        self.assertEqual(r["accepted"], 1)
        self.assertEqual([x["src"] for x in self.spool()], ["chatgpt_web"])
        self.assertEqual(self.call({"type": "ping"})["sources"], {"chatgpt_web": True, "claude_web": False})

    def test_not_installed_means_nothing_is_written(self):
        web.config_path(self.data).unlink()
        self.assertEqual(self.batch([msg()])["error"], "not_configured")
        self.assertFalse((self.data / "web_spool").exists())

    def test_health_is_reported_without_content(self):
        r = self.call({"type": "health", "profile": "trabajo", "install": "a1b2c3d4e5f60708", "source": "claude_web",
                       "state": "degraded", "detail": "sin mensajes reconocibles", "version": "1.0.0", "html": "<b>x</b>"})
        self.assertEqual(r["accepted"], 1)
        [row] = self.spool()
        self.assertEqual((row["kind"], row["data"]["state"]), ("adapter_health", "degraded"))
        self.assertNotIn("<b>", json.dumps(row))


class IngestTest(TempDataTest):
    def setUp(self):
        super().setUp()
        self.data = Path(self.tmp)
        web.save(web.default_config(self.data, [ORIGIN]), self.data)
        self.spool_dir = self.data / "web_spool"
        self.spool_dir.mkdir()

    def write(self, records, profile="personal", install_id="a1b2c3d4e5f60708", name="web-2026-10-25.jsonl"):
        cfg = web.load(self.data)
        rows = [web_host.message_record(m, profile, install_id, cfg, 1792980000.0) for m in records]
        with open(self.spool_dir / name, "a", encoding="utf-8") as f:
            f.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))

    def test_ingest_is_idempotent_deduplicated_and_append_only(self):
        self.write([msg(), msg("Respuesta", role="assistant", key="id:m2")])
        self.write([msg()])                                              # the same message again (reload)
        with open(self.spool_dir / "web-2026-10-25.jsonl", "a", encoding="utf-8") as f:
            f.write('{"src": "chatgpt_web", "kind": "message", "id": "partial')   # half-written last line
        self.assertEqual(web.ingest(self.data)["inserted"], 2)
        self.assertEqual(web.ingest(self.data)["inserted"], 0)
        conn = sqlite3.connect(self.data / "evidence.db")
        with self.assertRaises(sqlite3.DatabaseError):
            conn.execute("DELETE FROM raw_evidence")
        conn.close()

    def test_status_counts_sites_profiles_and_conversations(self):
        self.write([msg(), msg("Respuesta", role="assistant", key="id:m2"), msg(conv="conv-0002", key="id:m3")])
        self.write([msg(source="claude_web", conv="cl-0001", key="h:abc")], profile="trabajo", install_id="ffffeeee00001111")
        web.ingest(self.data)
        st = web.status(self.data, host_installed=True)
        self.assertEqual((st["state"], st["label"]), ("shadow", "Activo — modo sombra"))
        self.assertEqual((st["messages"], st["conversations"]), (4, 3))
        self.assertEqual(st["sources"]["chatgpt_web"]["messages"], 3)
        self.assertEqual(st["sources"]["claude_web"]["messages"], 1)
        self.assertEqual(sorted(p["profile"] for p in st["profiles"]), ["personal", "trabajo"])
        self.assertEqual(st["last_message"]["source"], "chatgpt_web")
        self.assertNotIn("Hola", json.dumps(st))                       # the status never shows message text
        web.set_enabled(self.data, enabled=False)
        self.assertEqual(web.status(self.data, host_installed=True)["state"], "disabled")
        self.assertEqual(web.status(self.data, host_installed=False)["state"], "not_configured")

    def test_shadow_mode_changes_nothing_in_the_product(self):
        tasks.create(self.tconn, "Tarea real")
        before_day = json.dumps(pulse.recompute_day(self.conn, timeutil.today()), sort_keys=True, default=str)
        dump = lambda c: list(c.iterdump())
        before = (dump(self.conn), dump(self.tconn))
        self.write([msg("Vamos a crear el proyecto Tienda y el hito «lanzamiento» está terminado"),
                    msg("Tarea: llamar al cliente mañana", role="assistant", key="id:m2")])
        self.assertEqual(web.ingest(self.data)["inserted"], 2)
        self.assertEqual((dump(self.conn), dump(self.tconn)), before)
        self.assertEqual(json.dumps(pulse.recompute_day(self.conn, timeutil.today()), sort_keys=True, default=str), before_day)

    def test_claude_capture_status_does_not_count_web_messages(self):
        from pulso.capture import store
        self.write([msg()])
        web.ingest(self.data)
        store.save(store.default_config(self.data), self.data)
        self.assertEqual(store.status(self.data, hooks_installed=True)["events"], 0)


class WebCaptureApiTest(TempDataTest):
    def setUp(self):
        super().setUp()
        self.app, self.httpd = make_server(config.load_settings(), port=0)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        super().tearDown()

    def req(self, path, method="GET", body=None):
        r = urllib.request.Request(self.base + path, data=body, method=method, headers={"X-Pulso": "1"})
        with urllib.request.urlopen(r, timeout=10) as resp:
            return json.loads(resp.read())

    def test_status_and_turning_it_off(self):
        self.assertEqual(self.req("/api/web_capture")["state"], "not_configured")
        web.save(web.default_config(Path(self.tmp), [ORIGIN]), Path(self.tmp))
        st = self.req("/api/web_capture", "POST", json.dumps({"enabled": False}).encode())
        self.assertFalse(st["enabled"])
        self.assertFalse(web.load(Path(self.tmp))["enabled"])
        st = self.req("/api/web_capture", "POST", json.dumps({"enabled": True, "sources": {"claude_web": False}}).encode())
        self.assertEqual((st["enabled"], st["sources"]["claude_web"]["enabled"], st["sources"]["chatgpt_web"]["enabled"]),
                         (True, False, True))

    def test_settings_section_and_demo_rules(self):
        web_dir = ROOT / "pulso" / "web"
        app = (web_dir / "app.js").read_text(encoding="utf-8")
        self.assertIn('el("h4", {}, "Web Conversation Capture")', app)
        for text in ("Conversaciones capturadas", "Mensajes capturados", "Último mensaje", "Perfiles de Chrome detectados",
                     "Captura web activa", "sombra"):
            self.assertIn(text, app)
        demo = (web_dir / "demo.js").read_text(encoding="utf-8")
        self.assertIn('(path === "/api/claude_capture" || path === "/api/web_capture" || path === "/api/health") && method === "GET"', demo)


class InstallTest(unittest.TestCase):
    KEY = r"Software\BarrerappTest\NativeMessagingHosts"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="webinst-"))

    def tearDown(self):
        install.uninstall_web(self.KEY)
        import winreg
        for k in (self.KEY, r"Software\BarrerappTest"):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, k)
            except OSError:
                pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    @unittest.skipUnless(sys.platform == "win32", "Windows")
    def test_install_registers_the_host_for_the_extension_only(self):
        out = install.install_web(self.tmp / "data", home=self.tmp / "home", reg_key=self.KEY)
        manifest = json.loads(Path(out["host"]).read_text(encoding="utf-8"))
        self.assertEqual(manifest["allowed_origins"], [ORIGIN])
        self.assertEqual(manifest["type"], "stdio")
        bat = Path(manifest["path"]).read_text(encoding="utf-8")
        self.assertIn("-I -S", bat)
        self.assertIn(str(self.tmp / "data"), bat)
        self.assertTrue((self.tmp / "home" / "extension" / "manifest.json").is_file())   # stable copy to load in Chrome
        self.assertNotIn(str(ROOT).lower(), out["extension"].lower())
        self.assertTrue(install.web_installed(self.tmp / "data", reg_key=self.KEY))
        self.assertTrue(web.load(self.tmp / "data")["enabled"])
        self.assertTrue(install.uninstall_web(self.KEY))
        self.assertFalse(install.web_installed(self.tmp / "data", reg_key=self.KEY))


@unittest.skipUnless(shutil.which("node"), "node no disponible")
class AdapterRoutesTest(unittest.TestCase):
    """Conversation ids and titles per platform (the DOM side runs in real Chrome: tools/web_capture_e2e.py)."""

    def adapter(self, site, calls):
        js = ("const vm=require('vm');let A;const ctx={BarrerappCapture:{start:(a)=>{A=a;}}};vm.createContext(ctx);"
              "vm.runInContext(require('fs').readFileSync(process.argv[1],'utf8'),ctx);"
              "const out=JSON.parse(process.argv[2]).map(([k,v])=>k==='id'?A.conversationId({pathname:v}):A.title({title:v}));"
              "console.log(JSON.stringify([A.source,out]));")
        r = subprocess.run(["node", "-e", js, str(EXT / "adapters" / f"{site}.js"), json.dumps(calls)],
                           capture_output=True, text=True, encoding="utf-8", timeout=30)
        return json.loads(r.stdout)

    def test_chatgpt_routes_and_titles(self):
        src, out = self.adapter("chatgpt", [["id", "/c/6812a1b2-0c3d-8000-9e2f-0123456789ab"], ["id", "/"],
                                            ["id", "/g/g-p-abc123/c/6812a1b2-0c3d-8000-9e2f-0123456789ab"],
                                            ["id", "/gpts"], ["title", "Plan de lanzamiento"], ["title", "ChatGPT"]])
        self.assertEqual(src, "chatgpt_web")
        self.assertEqual(out, ["6812a1b2-0c3d-8000-9e2f-0123456789ab", None, "6812a1b2-0c3d-8000-9e2f-0123456789ab",
                               None, "Plan de lanzamiento", None])

    def test_claude_routes_and_titles(self):
        src, out = self.adapter("claude", [["id", "/chat/0a1b2c3d-4e5f-6789-abcd-ef0123456789"], ["id", "/new"],
                                           ["id", "/project/0a1b2c3d"], ["title", "Revisión del contrato - Claude"],
                                           ["title", "Claude"]])
        self.assertEqual(src, "claude_web")
        self.assertEqual(out, ["0a1b2c3d-4e5f-6789-abcd-ef0123456789", None, None, "Revisión del contrato", None])
