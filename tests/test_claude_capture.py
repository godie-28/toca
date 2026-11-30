"""Claude Capture (shadow mode): the hook shim, the spool, ingestion, git evidence, install and the shadow guarantee.

Payload shapes mirror real Claude Code 2.1.310 hook payloads observed in the spike (CLAUDE_CAPTURE_SPIKE.md):
Read/Grep/Write carry file content in tool_input/tool_response, a failing Bash comes as PostToolUseFailure with
"Exit code N" + output in `error`, Stop carries last_assistant_message."""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from pulso import pulse, tasks, timeutil
from pulso.capture import claude_shim, install, store
from tests.helpers import TempDataTest

SHIM = Path(claude_shim.__file__)
CANARY = "CANARIO-TEST-91827"
SECRET = "sk-abcdefghijklmnopqrstuvwx1234"


def git_repo(root: Path, canary=CANARY) -> Path:
    root.mkdir(parents=True)
    run = lambda *a: subprocess.run(["git", "-C", str(root), *a], capture_output=True, check=True)
    run("init", "-q"); run("config", "user.email", "t@t"); run("config", "user.name", "t")
    (root / "notas.txt").write_text(f"privado\n{canary}\n", encoding="utf-8")
    run("add", "-A"); run("commit", "-qm", "init")
    return root


class ShimTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="capture-"))
        self.repo = git_repo(self.tmp / "repo-ok")
        self.other = git_repo(self.tmp / "repo-no", "CANARIO-AJENO-5555")
        self.spool = self.tmp / "spool"
        self.cfg = {"enabled": True, "mode": "shadow", "spool_dir": str(self.spool),
                    "repos": [{"id": "ok", "name": "ok", "root": str(self.repo), "tests": ["py -3 -m unittest"], "builds": []}]}
        self.cfg_path = self.tmp / "claude_capture.json"
        self.cfg_path.write_text(json.dumps(self.cfg), encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def base(self, ev, cwd=None, **kw):
        return {"session_id": "s-1", "transcript_path": str(self.tmp / "t.jsonl"), "cwd": str(cwd or self.repo),
                "prompt_id": "p-1", "hook_event_name": ev, **kw}

    def run_shim(self, payload, cfg=None):
        r = subprocess.run([sys.executable, "-I", "-S", str(SHIM), "--config", str(cfg or self.cfg_path)],
                           input=json.dumps(payload).encode() if not isinstance(payload, bytes) else payload,
                           capture_output=True, timeout=20)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))   # silent, never blocks Claude

    def spooled(self):
        return [json.loads(l) for f in sorted(self.spool.glob("*.jsonl")) for l in f.read_text(encoding="utf-8").splitlines()]

    def raw_text(self):
        return "".join(f.read_text(encoding="utf-8") for f in self.spool.glob("*.jsonl"))

    def test_file_content_never_reaches_the_spool(self):
        notas = str(self.repo / "notas.txt")
        self.run_shim(self.base("PostToolUse", tool_name="Read", tool_input={"file_path": notas}, tool_use_id="t1",
                                tool_response={"type": "text", "file": {"filePath": notas, "content": f"privado\n{CANARY}\n"}}))
        self.run_shim(self.base("PostToolUse", tool_name="Grep", tool_input={"pattern": CANARY, "path": notas}, tool_use_id="t2",
                                tool_response={"mode": "content", "content": f"notas.txt:2:{CANARY}", "numMatches": 1}))
        self.run_shim(self.base("PostToolUse", tool_name="Write", tool_use_id="t3",
                                tool_input={"file_path": str(self.repo / "nuevo.py"), "content": f"x = '{CANARY}'\ny = 2\n"},
                                tool_response={"type": "create", "content": f"x = '{CANARY}'\n"}))
        self.run_shim(self.base("PostToolUse", tool_name="Bash", tool_use_id="t4", tool_input={"command": "cat notas.txt"},
                                tool_response={"stdout": f"privado\n{CANARY}\n", "stderr": ""}))
        self.run_shim(self.base("Stop", last_assistant_message=f"El archivo dice {CANARY}"))
        rows = self.spooled()
        self.assertEqual(len(rows), 5)
        self.assertNotIn(CANARY, self.raw_text())
        self.assertNotIn("privado", self.raw_text())
        self.assertEqual([r["data"].get("path") for r in rows[:3]], ["notas.txt", "notas.txt", "nuevo.py"])
        self.assertEqual((rows[2]["data"]["lines_new"], rows[2]["data"]["lines_old"]), (2, 0))
        self.assertEqual(rows[3]["kind"], "shell")
        self.assertNotIn("cmd", rows[3]["data"])                      # undeclared command: hash only
        self.assertEqual(rows[4]["data"]["final_len"], len(f"El archivo dice {CANARY}"))

    def test_nothing_is_written_for_unauthorized_repositories(self):
        notas = str(self.other / "notas.txt")
        self.run_shim(self.base("SessionStart", cwd=self.other, source="startup"))
        self.run_shim(self.base("UserPromptSubmit", cwd=self.other, prompt="hola"))
        self.run_shim(self.base("PostToolUse", tool_name="Read", tool_input={"file_path": notas},
                                tool_response={"file": {"content": "CANARIO-AJENO-5555"}}))    # from an authorized cwd
        self.run_shim(self.base("PostToolUse", tool_name="Bash", tool_input={"command": f'cat "{notas}"'},
                                tool_response={"stdout": "CANARIO-AJENO-5555"}))
        self.run_shim(self.base("PostToolUse", tool_name="Bash", tool_input={"command": f'cd "{self.other}" && py -3 -m unittest'},
                                tool_response={"stdout": "OK"}))
        self.assertFalse(self.spool.exists() and list(self.spool.glob("*.jsonl")) and self.spooled())

    def test_declared_tests_pass_and_fail(self):
        self.run_shim(self.base("PostToolUse", tool_name="Bash", tool_use_id="a",
                                tool_input={"command": f'cd "{self.repo}" && py -3 -m unittest discover -s tests 2>&1 | tail -3'},
                                tool_response={"stdout": "..\r\n------\r\nRan 2 tests in 0.001s\r\n\r\nOK\r\n", "stderr": ""}))
        self.run_shim(self.base("PostToolUseFailure", tool_name="Bash", tool_use_id="b",
                                tool_input={"command": f"SECRET_TOKEN={SECRET} py -3 -m unittest discover -s tests"},
                                error=f"Exit code 1\n.F\nAssertionError: {CANARY}\nRan 2 tests in 0.002s\n\nFAILED (failures=1, errors=2)"))
        ok, bad = self.spooled()
        self.assertEqual((ok["kind"], ok["data"]["status"], ok["data"]["counts"], ok["data"]["exit"], ok["repo"]["anchor"]),
                         ("test_run", "passed", {"ran": 2, "ok": True}, 0, "cd"))
        self.assertEqual((bad["data"]["status"], bad["data"]["exit"], bad["data"]["counts"]),
                         ("failed", 1, {"ran": 2, "failures": 1, "errors": 2}))
        self.assertEqual(bad["data"]["cmd"], "py -3 -m unittest discover -s tests")   # env assignment (a secret) dropped
        self.assertNotIn(SECRET, self.raw_text())
        self.assertNotIn(CANARY, self.raw_text())

    def test_prompt_is_redacted(self):
        prompt = (f"usa api_key={SECRET} y Bearer abcdefghijklmnop12345, escribe a ana@example.com; "
                  f"mira {self.other}\\notas.txt y {self.repo}\\notas.txt")
        self.run_shim(self.base("UserPromptSubmit", prompt=prompt))
        text = self.spooled()[0]["data"]["text"]
        for leaked in (SECRET, "abcdefghijklmnop12345", "ana@example.com", str(self.other)):
            self.assertNotIn(leaked, text)
        self.assertIn("[ruta externa]", text)
        self.assertIn("[email]", text)
        self.assertIn(str(self.repo), text)                              # an authorized path may stay

    def test_garbage_missing_config_and_disabled_never_fail(self):
        self.run_shim(b"not json at all")
        self.run_shim(self.base("SessionStart"), cfg=self.tmp / "missing.json")
        off = self.tmp / "off.json"
        off.write_text(json.dumps({**self.cfg, "enabled": False}), encoding="utf-8")
        self.run_shim(self.base("SessionStart"), cfg=off)
        self.assertFalse(self.spool.exists())

    def test_parallel_hooks_append_whole_lines(self):
        payloads = [self.base("PostToolUse", tool_name="Read", tool_use_id=f"t{i}",
                              tool_input={"file_path": str(self.repo / f"f{i}.txt")}) for i in range(16)]
        threads = [threading.Thread(target=self.run_shim, args=(p,)) for p in payloads]
        for t in threads: t.start()
        for t in threads: t.join()
        rows = self.spooled()
        self.assertEqual(len(rows), 16)
        self.assertEqual(len({r["id"] for r in rows}), 16)

    def test_task_events_and_other_hooks_are_ignored(self):
        self.run_shim(self.base("TaskCreated", task={"subject": "tarea interna del agente"}))
        self.run_shim(self.base("TaskCompleted", task={"subject": "tarea interna del agente"}))
        self.run_shim(self.base("PreToolUse", tool_name="Read", tool_input={"file_path": str(self.repo / "x")}))
        self.assertFalse(self.spool.exists())


class IngestTest(TempDataTest):
    def setUp(self):
        super().setUp()
        self.repo = git_repo(Path(self.tmp) / "repo")
        cfg = store.default_config()
        cfg["repos"] = [store.repo_entry(str(self.repo), "Repo", tests=["py -3 -m unittest"], artifacts=["notas.txt"])]
        cfg["mode"] = "shadow"
        store.save(cfg)
        self.spool = Path(cfg["spool_dir"])
        self.spool.mkdir()

    def line(self, i, kind="tool_read", **data):
        return json.dumps({"v": 1, "rv": 1, "src": "claude_code_hook", "ts": 1000.0 + i, "ev": "PostToolUse", "kind": kind,
                           "session": "s-1", "prompt": "p", "tool_use": f"t{i}", "repo": {"id": "repo", "anchor": "path"},
                           "data": data, "id": f"{i:032d}"}) + "\n"

    def test_idempotent_and_partial_lines_wait(self):
        f = self.spool / "claude-2026-10-25.jsonl"
        f.write_text(self.line(1) + self.line(2) + self.line(3)[:30], encoding="utf-8")
        self.assertEqual(store.ingest(git=False)["inserted"], 2)
        self.assertEqual(store.ingest(git=False)["inserted"], 0)         # nothing twice
        f.write_text(self.line(1) + self.line(2) + self.line(3), encoding="utf-8")
        self.assertEqual(store.ingest(git=False)["inserted"], 1)         # the completed line arrives once
        conn = store.connect()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM raw_evidence").fetchone()[0], 3)
        with self.assertRaises(sqlite3.DatabaseError):
            conn.execute("UPDATE raw_evidence SET kind='x'")             # append-only
        with self.assertRaises(sqlite3.DatabaseError):
            conn.execute("DELETE FROM raw_evidence")
        conn.close()

    def test_shadow_mode_changes_nothing_in_the_product(self):
        tasks.create(self.tconn, "Tarea real")
        before_day = json.dumps(pulse.recompute_day(self.conn, timeutil.today()), sort_keys=True, default=str)
        dump = lambda c: list(c.iterdump())
        before = (dump(self.conn), dump(self.tconn))
        (self.spool / "claude-2026-10-25.jsonl").write_text(
            self.line(1, "test_run", status="passed", counts={"ran": 3, "ok": True}) +
            self.line(2, "turn_end") + self.line(3, "session_end"), encoding="utf-8")
        out = store.ingest()
        self.assertGreaterEqual(out["inserted"], 4)                     # 3 hook events + 1 git snapshot
        self.assertEqual((dump(self.conn), dump(self.tconn)), before)
        after_day = json.dumps(pulse.recompute_day(self.conn, timeutil.today()), sort_keys=True, default=str)
        self.assertEqual(after_day, before_day)

    def test_git_snapshot_has_paths_and_counts_never_content(self):
        (self.repo / "notas.txt").write_text(f"cambiado\n{CANARY}-NUEVO\n", encoding="utf-8")
        (self.repo / "otro.txt").write_text("nuevo\n", encoding="utf-8")
        snap = store.git_snapshot(store.load()["repos"][0])
        self.assertEqual(len(snap["head"]), 40)
        self.assertEqual(snap["status"]["modified"], 1)
        self.assertEqual(snap["status"]["untracked"], 1)
        self.assertEqual(snap["files"][0]["path"], "notas.txt")
        self.assertTrue(snap["patch_id"])
        self.assertNotIn(CANARY, json.dumps(snap))
        self.assertNotIn("cambiado", json.dumps(snap))

    def test_status_states(self):
        self.assertEqual(store.status(hooks_installed=False)["state"], "not_configured")
        st = store.status(hooks_installed=True)
        self.assertEqual((st["state"], st["label"]), ("shadow", "Activo — modo sombra"))
        self.assertEqual([r["name"] for r in st["repos"]], ["Repo"])
        cfg = store.load(); cfg["mode"] = "testing"; store.save(cfg)
        self.assertEqual(store.status(hooks_installed=True)["label"], "Probando")
        store.remove_repo("repo")
        self.assertEqual(store.load()["repos"], [])
        with self.assertRaises(ValueError):
            store.add_repo(str(Path(self.tmp)))                          # not a git repository


class InstallTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="capture-install-"))
        self.env = {k: os.environ.get(k) for k in ("CLAUDE_CONFIG_DIR", "LOCALAPPDATA")}
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.tmp / "claude")
        os.environ["LOCALAPPDATA"] = str(self.tmp / "local")
        (self.tmp / "claude").mkdir()
        self.user = {"permissions": {"allow": ["mcp__pencil"]}, "theme": "dark",
                     "hooks": {"PostToolUse": [{"matcher": "Write", "hooks": [{"type": "command", "command": "mine"}]}]}}
        install.settings_path().write_text(json.dumps(self.user), encoding="utf-8")
        self.data = self.tmp / "data"; self.data.mkdir()

    def tearDown(self):
        for k, v in self.env.items():
            if v is None: os.environ.pop(k, None)
            else: os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    @unittest.skipUnless((Path(__file__).resolve().parents[1] / ".git").exists(),
                         "necesita que la carpeta sea un repositorio git (una copia recién exportada aún no lo es)")
    def test_install_merges_and_uninstall_removes_only_ours(self):
        out = install.install(self.data, [install.barrerapp_repo()])
        s = json.loads(install.settings_path().read_text(encoding="utf-8"))
        self.assertEqual((s["theme"], s["permissions"]), ("dark", self.user["permissions"]))
        self.assertIn({"matcher": "Write", "hooks": [{"type": "command", "command": "mine"}]}, s["hooks"]["PostToolUse"])
        self.assertEqual(set(s["hooks"]), set(install.EVENTS))
        self.assertNotIn("TaskCreated", s["hooks"])
        self.assertTrue(install.installed(self.data))
        self.assertTrue(Path(out["shim"]).is_file() and str(self.tmp / "local") in out["shim"])
        self.assertNotIn(str(install.barrerapp_repo()["root"]).lower(), out["shim"].lower())   # shim lives outside the repo
        install.install(self.data, [install.barrerapp_repo()])           # idempotent: still one entry per event
        s = json.loads(install.settings_path().read_text(encoding="utf-8"))
        self.assertEqual(sum(install._ours(e) for e in s["hooks"]["SessionStart"]), 1)
        self.assertEqual(store.load(self.data)["mode"], "shadow")
        self.assertTrue(install.uninstall())
        s = json.loads(install.settings_path().read_text(encoding="utf-8"))
        self.assertEqual(s, self.user)
        self.assertFalse(install.installed(self.data))


class SourceRulesTest(unittest.TestCase):
    WEB = Path(__file__).resolve().parents[1] / "pulso" / "web"

    def test_demo_reads_capture_status_but_cannot_change_it(self):
        demo = (self.WEB / "demo.js").read_text(encoding="utf-8")
        self.assertIn('((path === "/api/claude_capture" || path === "/api/web_capture" || path === "/api/health") && method === "GET")) return undefined;', demo)
        self.assertNotIn("claude_capture_repo", demo)                    # writes fall through to the refusal

    def test_capture_never_touches_product_tables(self):
        src = "".join(p.read_text(encoding="utf-8") for p in (Path(store.__file__).parent).glob("*.py"))
        for table in ("daily_pulse", "milestones", "project_facts", "tasks", "projects", "ground_truth"):
            self.assertNotRegex(src, rf"(INSERT INTO|UPDATE|DELETE FROM) {table}\b")
        self.assertNotIn("urllib", src)
        self.assertNotIn("socket", src)

    @unittest.skipUnless(shutil.which("node"), "node no disponible")
    def test_reading_time_holds_one_second_per_line_after_the_build(self):
        js = ("const vm=require('vm');const ctx={document:{body:null,documentElement:{classList:{contains:()=>false}}},"
              "addEventListener(){},window:{},Emblems:{}};vm.createContext(ctx);"
              "vm.runInContext(require('fs').readFileSync(process.argv[1],'utf8')+';this.FX=FX;',ctx);"
              "const tl=ctx.FX.timeline(1000,{at:0.7,ms:ctx.FX.readMs(2)});"
              "console.log(JSON.stringify([tl.total,tl.t(350),tl.t(700),tl.t(1700),tl.t(2700),tl.t(2850),ctx.FX.readMs(3)]));")
        out = subprocess.run(["node", "-e", js, str(self.WEB / "fx.js")], capture_output=True, text=True, timeout=30)
        total, a, b, c, d, e, three = json.loads(out.stdout)
        self.assertEqual(total, 3000)                                    # build 1 s + 2 lines × 1 s
        self.assertAlmostEqual(a, 0.35)                                  # the build is not slowed down
        self.assertAlmostEqual(b, 0.7); self.assertAlmostEqual(c, 0.7); self.assertAlmostEqual(d, 0.7)   # held
        self.assertAlmostEqual(e, 0.85)                                  # then the exit plays
        self.assertEqual(three, 3000)
