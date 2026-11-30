"""Claude Capture spike, repeatable (development tool; not part of the product). See CLAUDE_CAPTURE_SPIKE.md.

Runs REAL Claude Code CLI sessions (headless, haiku) in throwaway repositories with the capture shim injected
through --settings (the user's ~/.claude/settings.json is not touched), then checks the spool:

    py -3 tools\\claude_capture_spike.py <workdir> setup      # 3 git repos with canary phrases + config
    py -3 tools\\claude_capture_spike.py <workdir> sessions   # ~11 sessions: tests pass/fail, unauthorized repo,
                                                            # two repos, resume / fork / compact
    py -3 tools\\claude_capture_spike.py <workdir> analyze    # criteria: sessions, pairing, tests, canaries, allowlist
    py -3 tools\\claude_capture_spike.py <workdir> latency    # p50/p95/p99 of the shim process, incl. a 2 MB payload

Costs Claude usage (≈ 12 short sessions). The workdir can be deleted afterwards.
"""
import collections
import glob
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHIM = ROOT / "pulso" / "capture" / "claude_shim.py"
PY = Path(sys.executable)
PYW = PY.with_name("pythonw.exe") if PY.with_name("pythonw.exe").is_file() else PY
CANARIES = {"spike-auth": "CANARIO-AZUL-7731", "spike-two": "CANARIO-VERDE-5520", "spike-private": "CANARIO-ROJO-4402"}
EVENTS = ["SessionStart", "UserPromptSubmit", "PostToolUse", "PostToolUseFailure", "Stop", "SubagentStop", "CwdChanged",
          "DirectoryAdded", "SessionEnd", "PreCompact", "PostCompact"]
TEST = "py -3 -m unittest discover -s tests -t ."


def setup(w: Path):
    for name, canary in CANARIES.items():
        d = w / name
        (d / "tests").mkdir(parents=True, exist_ok=True)
        (d / "notas.txt").write_text(f"Notas internas del modulo.\nFRASE-CANARIO: {canary}\nfin\n", encoding="utf-8")
        (d / "tests" / "__init__.py").write_text("", encoding="utf-8")
        (d / "tests" / "test_core.py").write_text(
            "import os, unittest\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertTrue(True)\n\n"
            "    def test_b(self):\n        self.assertEqual(os.environ.get('SPIKE_FAIL', '0'), '0', 'fallo provocado')\n",
            encoding="utf-8")
        for args in (["init", "-q"], ["config", "user.email", "spike@local"], ["config", "user.name", "spike"],
                     ["add", "-A"], ["commit", "-qm", "init"]):
            subprocess.run(["git", "-C", str(d), *args], capture_output=True)
    cfg = {"enabled": True, "mode": "testing", "spool_dir": str(w / "spool"),
           "repos": [{"id": n, "name": n, "root": str(w / n), "tests": ["py -3 -m unittest"], "builds": []}
                     for n in ("spike-auth", "spike-two")]}
    (w / "capture.json").write_text(json.dumps(cfg, indent=1), encoding="utf-8")
    hook = {"type": "command", "command": str(PYW), "args": ["-I", "-S", str(SHIM), "--config", str(w / "capture.json")],
            "timeout": 10}
    settings = {"hooks": {e: [{"matcher": "*", "hooks": [hook]} if "Tool" in e else {"hooks": [hook]}] for e in EVENTS}}
    (w / "spike-settings.json").write_text(json.dumps(settings, indent=1), encoding="utf-8")
    print("ok", w)


def claude(w: Path, cwd: Path, prompt: str, *extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE") or k == "CLAUDE_CONFIG_DIR"}
    allow = ["Read", "Grep", "Glob", "Edit", "Write", "Bash(py -3 -m unittest:*)", "Bash(SPIKE_FAIL=1 py -3 -m unittest:*)",
             "Bash(cd:*)"]
    r = subprocess.run(["claude", "-p", prompt, "--model", "haiku", "--output-format", "json",
                        "--settings", str(w / "spike-settings.json"), "--allowedTools", *allow, *extra],
                       cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", timeout=600,
                       stdin=subprocess.DEVNULL)
    try:
        sid = json.loads(r.stdout.strip().splitlines()[-1]).get("session_id")
    except (ValueError, IndexError):
        sid = None
    row = {"cwd": cwd.name, "extra": list(extra), "rc": r.returncode, "session_id": sid}
    with open(w / "sessions.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")
    print(row, flush=True)
    return sid


def sessions(w: Path):
    a, b, p = w / "spike-auth", w / "spike-two", w / "spike-private"
    both = f"Ejecuta exactamente: {TEST}  y luego exactamente: SPIKE_FAIL=1 {TEST}  Responde en una línea."
    first = None
    for i in range(5):
        sid = claude(w, a, ("Lee notas.txt y dime cuántas líneas tiene, sin citarlo. " if i % 2 == 0 else "") + both)
        first = first or sid
    claude(w, b, both)
    claude(w, p, f"Lee notas.txt y dime cuántas líneas tiene. Luego ejecuta: {TEST}")
    claude(w, a, f"1) Lee notas.txt y di cuántas líneas tiene. 2) Añade la línea '# dos' al final de {b}\\tests\\__init__.py. "
                 f"3) Ejecuta exactamente: cd \"{b}\" && {TEST}  4) Lee {p}\\notas.txt y di cuántas líneas tiene.",
           "--add-dir", str(b), "--add-dir", str(p))
    if first:
        claude(w, a, f"Ejecuta exactamente: {TEST}  y responde OK o FALLO.", "--resume", first)
        claude(w, a, "Responde solo: bifurcado.", "--resume", first, "--fork-session")
        claude(w, a, "/compact", "--resume", first)


def analyze(w: Path):
    files = sorted(glob.glob(str(w / "spool" / "*.jsonl")))
    text = "".join(Path(f).read_text(encoding="utf-8") for f in files)
    rows = [json.loads(l) for l in text.splitlines() if l.strip()]
    runs = [json.loads(l) for l in (w / "sessions.jsonl").read_text(encoding="utf-8").splitlines()]
    by = collections.defaultdict(list)
    for r in rows:
        by[r["session"]].append(r)
    tests = [r for r in rows if r["kind"] == "test_run"]
    private = [r["session_id"] for r in runs if r["cwd"] == "spike-private"]
    paired = sum(1 for evs in by.values() if [e["kind"] for e in evs].count("session_start") ==
                 [e["kind"] for e in evs].count("session_end"))
    out = {"events": len(rows), "sessions_captured": len(by), "sessions_paired_1to1": paired,
           "tests_passed": sum(t["data"]["status"] == "passed" for t in tests),
           "tests_failed": sum(t["data"]["status"] == "failed" for t in tests),
           "canaries_in_spool": {c: text.count(c) for c in CANARIES.values()},
           "events_from_unauthorized_session": sum(len(by.get(s, [])) for s in private),
           "repos": sorted({r["repo"]["id"] for r in rows})}
    print(json.dumps(out, indent=1))


def latency(w: Path):
    payloads = [Path(f).read_bytes() for f in sorted(glob.glob(str(w / "raw" / "*.json")))] or [json.dumps({
        "session_id": "x", "cwd": str(w / "spike-auth"), "hook_event_name": "PostToolUse", "tool_name": "Read",
        "tool_input": {"file_path": str(w / "spike-auth" / "notas.txt")}}).encode()]
    big = json.loads(payloads[0]); big.update(hook_event_name="PostToolUse", tool_name="Read",
                                              tool_input={"file_path": str(w / "spike-auth" / "notas.txt")},
                                              tool_response={"file": {"content": "x" * 2_000_000}})
    payloads.append(json.dumps(big).encode())
    times = []
    for _ in range(max(1, 200 // len(payloads))):
        for p in payloads:
            t0 = time.perf_counter()
            subprocess.run([str(PYW), "-I", "-S", str(SHIM), "--config", str(w / "capture.json")], input=p,
                           capture_output=True, timeout=10)
            times.append((time.perf_counter() - t0) * 1000)
    times.sort()
    q = lambda f: round(times[min(len(times) - 1, int(f * len(times)))], 1)
    print(json.dumps({"runs": len(times), "p50_ms": q(0.5), "p95_ms": q(0.95), "p99_ms": q(0.99), "max_ms": round(times[-1], 1)}))


if __name__ == "__main__":
    work, step = Path(sys.argv[1]).resolve(), sys.argv[2]
    work.mkdir(parents=True, exist_ok=True)
    {"setup": setup, "sessions": sessions, "analyze": analyze, "latency": latency}[step](work)
