"""Claude Code hook shim for Barrerapp's Claude Capture (shadow mode). Standalone: standard library only.

Installed as a copy outside the repository (<LOCALAPPDATA>/Barrerapp/claude_capture/shim.py) and run by a
user-level hook in ~/.claude/settings.json:  pythonw -I -S shim.py --config <claude_capture.json>

It is deliberately dumb and silent. For every hook event it:
  1. reads the JSON payload from stdin (always drained, never echoed);
  2. checks the allowlist of authorized repositories (no repo → nothing is written, not even a counter);
  3. keeps only what is listed below, never a tool response: file contents, diffs, Read/Grep results,
     command output and environment never leave this process;
  4. redacts secrets and e-mails from the little free text it keeps;
  5. appends one JSON line to the local spool (<data>/claude_spool/claude-YYYY-MM-DD.jsonl);
  6. exits 0 with no output. No network, no analysis, no additionalContext, no blocking.

Kept, per event (schema 1):
  SessionStart source · SessionEnd reason · UserPromptSubmit the prompt (redacted, ≤ 2000 chars) ·
  Stop length + hash of the final message (not its text) · tool events: tool name, repo-relative path,
  line counts of an edit, and for Bash only the declared test/build command (normalized, redacted) with exit
  code and test counts parsed from the output — other commands keep only a hash and the exit code.
"""
import hashlib
import json
import os
import re
import sys
import time

SCHEMA, REDACTION = 1, 1
EVENTS = {"SessionStart", "SessionEnd", "UserPromptSubmit", "Stop", "SubagentStop", "PostToolUse",
          "PostToolUseFailure", "CwdChanged", "DirectoryAdded", "PreCompact", "PostCompact"}
READ_TOOLS = {"Read", "Grep", "Glob", "LS", "NotebookRead"}
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
SHELL_TOOLS = {"Bash", "PowerShell"}

_SECRETS = [
    (re.compile(r"(?i)\b(api[_-]?key|access[_-]?key|token|secret|passw(?:or)?d|pwd|cookie|session[_-]?key)"
                r"(\s*[=:]\s*)(\"[^\"]*\"|'[^']*'|[^\s\"']+)"), r"\1\2[REDACTADO]"),
    (re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=\-]{10,}"), r"\1 [REDACTADO]"),
    (re.compile(r"\b(sk|pk|rk)-[A-Za-z0-9_\-]{12,}"), "[REDACTADO]"),
    (re.compile(r"\b(ghp|gho|ghu|ghs|github_pat|xox[abprs]|glpat)[-_][A-Za-z0-9_\-]{10,}"), "[REDACTADO]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTADO]"),
    (re.compile(r"\beyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+"), "[REDACTADO]"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"), "[REDACTADO]"),
    (re.compile(r"\b[A-Za-z0-9+=_\-]{40,}\b"), "[REDACTADO]"),
    (re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"), "[email]"),
]


def redact(text: str) -> str:
    for rx, rep in _SECRETS:
        text = rx.sub(rep, text)
    return text


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:24]


def norm(p):
    """A comparable absolute path: C:/a/b (lower case) for Windows and Git-Bash (/c/a/b) spellings."""
    if not p or not isinstance(p, str):
        return None
    p = p.strip().strip('"').replace("\\", "/")
    m = re.match(r"^/([a-zA-Z])(/|$)", p)
    if m:
        p = m.group(1) + ":/" + p[3:]
    if not re.match(r"^[a-zA-Z]:/", p):
        return None
    parts = []
    for seg in p.split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            if len(parts) > 1:
                parts.pop()
            continue
        parts.append(seg)
    return "/".join(parts).lower()


def repo_of(path, repos):
    n = norm(path)
    if not n:
        return None, None
    best = None
    for r in repos:
        if n == r["_n"] or n.startswith(r["_n"] + "/"):
            if not best or len(r["_n"]) > len(best["_n"]):
                best = r
    if not best:
        return None, None
    return best, n[len(best["_n"]) + 1:] if n != best["_n"] else ""


_CD = re.compile(r"""^\s*cd\s+("[^"]+"|'[^']+'|\S+)\s*(&&|;)\s*""")
_ENV = re.compile(r"""^\s*(?:export\s+)?[A-Za-z_][A-Za-z0-9_]*=(?:"[^"]*"|'[^']*'|\S*)\s+""")
_ABS = re.compile(r"""(?:[a-zA-Z]:[\\/]|(?<![\w.])/[a-zA-Z]/)[^\s"'|;&<>]*""")


def split_command(cmd: str):
    """(cd target or None, the command without the leading cd and env assignments, first line only)."""
    cd = None
    m = _CD.match(cmd)
    if m:
        cd, cmd = m.group(1).strip("\"'"), cmd[m.end():]
    while True:
        m = _ENV.match(cmd)
        if not m:
            break
        cmd = cmd[m.end():]
    return cd, " ".join(cmd.split("\n", 1)[0].split())


def declared(cmd: str, repo) -> str | None:
    for kind in ("tests", "builds"):
        for prefix in repo.get(kind) or []:
            p = " ".join(prefix.split())
            if cmd == p or cmd.startswith(p + " ") or cmd.startswith(p + "\t"):
                return kind
    return None


def test_counts(text: str) -> dict:
    out = {}
    m = re.search(r"\bRan (\d+) tests?\b", text)
    if m:
        out["ran"] = int(m.group(1))
    m = re.search(r"\bFAILED \(([^)]*)\)", text)
    if m:
        for k, v in re.findall(r"(failures|errors|skipped|expected failures|unexpected successes)=(\d+)", m.group(1)):
            out[k.split()[0] if k != "unexpected successes" else "unexpected"] = int(v)
    elif re.search(r"(?m)^OK\b", text):
        out["ok"] = True
        m = re.search(r"(?m)^OK \(skipped=(\d+)\)", text)
        if m:
            out["skipped"] = int(m.group(1))
    for k, v in re.findall(r"(\d+) (passed|failed|errors?|skipped)\b", text):   # pytest summary
        out["py_" + v.rstrip("s")] = int(k)
    return out


def tool_record(d, repos, failed):
    tool = d.get("tool_name") or ""
    ti = d.get("tool_input") if isinstance(d.get("tool_input"), dict) else {}
    data = {"tool": tool[:60], "ok": not failed}
    if "duration_ms" in d:
        data["ms"] = d.get("duration_ms")
    if tool in SHELL_TOOLS:
        cmd = str(ti.get("command") or "")
        cd, short = split_command(cmd)
        repo, _ = repo_of(cd, repos) if cd else repo_of(d.get("cwd"), repos)
        if not repo:
            return None, None
        for p in _ABS.findall(cmd):                       # a command that names a path outside the allowlist
            if not repo_of(p, repos)[0]:
                return None, None
        err = str(d.get("error") or "") if failed else ""
        m = re.match(r"\s*Exit code (\d+)", err)
        data["exit"] = int(m.group(1)) if m else (0 if not failed else None)
        kind = declared(short, repo)
        if kind:
            resp = d.get("tool_response") if isinstance(d.get("tool_response"), dict) else {}
            output = err or (str(resp.get("stdout") or "") + "\n" + str(resp.get("stderr") or ""))
            counts = test_counts(output) if kind == "tests" else {}
            data.update(cmd=redact(short)[:200], counts=counts)
            bad = failed or counts.get("failures") or counts.get("errors") or counts.get("py_failed")
            data["status"] = "failed" if bad else "passed" if (counts.get("ok") or counts.get("py_passed") or
                                                                  (kind == "builds" and not failed)) else "unknown"
            return ("test_run" if kind == "tests" else "build_run"), (repo, "cd" if cd else "cwd", data)
        data["cmd_hash"] = sha(short)
        return "shell", (repo, "cd" if cd else "cwd", data)
    path = ti.get("file_path") or ti.get("notebook_path") or ti.get("path")
    if path:
        repo, rel = repo_of(path, repos)
        if not repo:
            return None, None                              # a file outside the authorized repositories
        data["path"] = rel[:300]
        if tool in EDIT_TOOLS:
            new = ti.get("content") if "content" in ti else ti.get("new_string") or ""
            old = ti.get("old_string") or ""
            if isinstance(ti.get("edits"), list):
                new = "\n".join(str(e.get("new_string") or "") for e in ti["edits"] if isinstance(e, dict))
                old = "\n".join(str(e.get("old_string") or "") for e in ti["edits"] if isinstance(e, dict))
            lines = lambda t: len(str(t).splitlines())
            data["lines_new"], data["lines_old"] = lines(new), lines(old)
            return "tool_edit", (repo, "path", data)
        return ("tool_read" if tool in READ_TOOLS else "tool_other"), (repo, "path", data)
    repo, _ = repo_of(d.get("cwd"), repos)
    if not repo:
        return None, None
    return ("tool_read" if tool in READ_TOOLS else "tool_other"), (repo, "cwd", data)


def build(d, cfg):
    ev = d.get("hook_event_name")
    if ev not in EVENTS:
        return None
    repos = []
    for r in cfg.get("repos") or []:
        n = norm(r.get("root"))
        if n:
            repos.append({**r, "_n": n})
    if not repos:
        return None
    if ev in ("PostToolUse", "PostToolUseFailure"):
        kind, hit = tool_record(d, repos, ev == "PostToolUseFailure")
        if not hit:
            return None
        repo, anchor, data = hit
    else:
        target = d.get("new_cwd") or d.get("directory") or d.get("path") if ev in ("CwdChanged", "DirectoryAdded") else None
        repo, rel = repo_of(target or d.get("cwd"), repos)
        if not repo:
            return None
        anchor, data = ("path" if target else "cwd"), {}
        if ev == "SessionStart":
            kind, data = "session_start", {"source": str(d.get("source") or "")[:20]}
        elif ev == "SessionEnd":
            kind, data = "session_end", {"reason": str(d.get("reason") or "")[:20]}
        elif ev == "UserPromptSubmit":
            text = str(d.get("prompt") or "")
            kept = _ABS.sub(lambda m: m.group(0) if repo_of(m.group(0), repos)[0] else "[ruta externa]", text[:2000])
            kind, data = "user_prompt", {"text": redact(kept), "len": len(text), "hash": sha(text)}
        elif ev == "Stop":
            msg = str(d.get("last_assistant_message") or "")
            kind, data = "turn_end", {"final_len": len(msg), "final_hash": sha(msg) if msg else None}
        elif ev == "SubagentStop":
            kind = "subagent_end"
        elif ev in ("CwdChanged", "DirectoryAdded"):
            kind, data = ("cwd_changed" if ev == "CwdChanged" else "dir_added"), {"rel": (rel or "")[:300]}
        else:
            kind, data = "compact", {"phase": "pre" if ev == "PreCompact" else "post",
                                     "trigger": str(d.get("trigger") or "")[:20]}
    sid = str(d.get("session_id") or "")[:64]
    ts = time.time()
    rec = {"v": SCHEMA, "rv": REDACTION, "src": "claude_code_hook", "ts": round(ts, 3), "ev": ev, "kind": kind,
           "session": sid, "prompt": str(d.get("prompt_id") or "")[:64] or None,
           "tool_use": str(d.get("tool_use_id") or "")[:64] or None,
           "repo": {"id": repo.get("id") or repo.get("name"), "anchor": anchor}, "data": data}
    rec["id"] = hashlib.sha256(f"{sid}|{ev}|{rec['tool_use'] or rec['prompt'] or ''}|{ts:.6f}".encode()).hexdigest()[:32]
    return rec


def append(spool_dir, line: bytes, prefix="claude"):
    os.makedirs(spool_dir, exist_ok=True)
    path = os.path.join(spool_dir, time.strftime(prefix + "-%Y-%m-%d.jsonl"))
    lock = os.open(os.path.join(spool_dir, ".lock"), os.O_RDWR | os.O_CREAT)
    try:
        try:
            import msvcrt
            msvcrt.locking(lock, msvcrt.LK_LOCK, 1)       # concurrent hooks (parallel tool calls) take turns
        except ImportError:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, line)
        finally:
            os.close(fd)
    finally:
        os.close(lock)                                    # closing releases the lock


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    raw = b""
    try:
        raw = sys.stdin.buffer.read() if sys.stdin else b""
    except Exception:
        pass
    cfg_path = argv[argv.index("--config") + 1] if "--config" in argv else None
    try:
        with open(cfg_path, encoding="utf-8") as f:
            cfg = json.load(f)
        if not cfg.get("enabled"):
            return 0
        rec = build(json.loads(raw.decode("utf-8", "replace") or "{}"), cfg)
        if rec:
            append(cfg["spool_dir"], (json.dumps(rec, ensure_ascii=False) + "\n").encode("utf-8"))
    except Exception as e:                                # never break Claude: note the error class only
        try:
            folder = os.path.dirname(cfg_path or "") or "."
            with open(os.path.join(folder, "claude_capture_errors.log"), "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {type(e).__name__}\n")
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    try:
        main()
    finally:
        os._exit(0)                                       # always 0, never any output
