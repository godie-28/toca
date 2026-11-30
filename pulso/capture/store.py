"""Claude Capture, shadow mode: configuration, spool ingestion into raw evidence, git evidence and status.

    Claude Code hooks → shim (claude_shim.py) → <data>/claude_spool/*.jsonl (append-only, works with
    Barrerapp closed) → ingest() → <data>/evidence.db: raw_evidence (append-only, enforced by triggers)

Shadow mode means: evidence is stored, minimized, locally, and shown as a status in Ajustes. Nothing here
reads or writes pulso.db or tasks.db: no progress, pulse, milestones, scope, tasks or project states change.
Claude is context and claims, never proof of progress; git, declared tests/builds and the owner come later
(normalizer → work segments → project resolver → claims → evidence graph …), built on these rows.

Git evidence (source "git"): after a turn or a session ends in an authorized repository, a snapshot with HEAD,
branch, status counts, per-file numstat (relative paths and counts only — never the diff), a patch-id of the
working tree and recent commits (SHA, time, redacted subject). Declared build artifacts are hashed.
"""
import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path

from .. import config, db
from . import claude_shim

CONFIG_NAME, SPOOL_NAME, EVIDENCE_NAME = "claude_capture.json", "claude_spool", "evidence.db"
MODES = ("testing", "shadow")

EVIDENCE_MIGRATIONS = [
    """
    CREATE TABLE raw_evidence (
        evidence_id TEXT PRIMARY KEY,      -- stable id written by the shim (or derived for git)
        source TEXT NOT NULL,              -- claude_code_hook | git | build_artifact | agent_sdk
        session_id TEXT,
        prompt_id TEXT,
        ts REAL NOT NULL,                  -- when it happened (or was observed, for git)
        kind TEXT NOT NULL,                -- session_start | user_prompt | tool_edit | test_run | git_snapshot | …
        repo TEXT,                         -- authorized repository id (anchor), never a guess
        anchor TEXT,                       -- how the repo was attributed: path | cd | cwd
        payload TEXT NOT NULL,             -- minimized JSON
        schema_version INTEGER NOT NULL,
        redaction_version INTEGER NOT NULL,
        ingested_at REAL NOT NULL
    );
    CREATE INDEX raw_evidence_session ON raw_evidence(session_id, ts);
    CREATE INDEX raw_evidence_repo ON raw_evidence(repo, ts);
    CREATE TRIGGER raw_evidence_append_only_u BEFORE UPDATE ON raw_evidence BEGIN SELECT RAISE(ABORT, 'append-only'); END;
    CREATE TRIGGER raw_evidence_append_only_d BEFORE DELETE ON raw_evidence BEGIN SELECT RAISE(ABORT, 'append-only'); END;
    CREATE TABLE spool_offsets (file TEXT PRIMARY KEY, offset INTEGER NOT NULL, updated_at REAL NOT NULL);
    CREATE TABLE ingest_log (id INTEGER PRIMARY KEY, at REAL NOT NULL, inserted INTEGER NOT NULL, error TEXT);
    """,
]


# ---------- configuration -----------------------------------------------------------------------------------------
def config_path(data_dir=None) -> Path:
    return Path(data_dir or config.local_dir()) / CONFIG_NAME


def load(data_dir=None) -> dict | None:
    p = config_path(data_dir)
    if not p.is_file():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def save(cfg: dict, data_dir=None) -> dict:
    p = config_path(data_dir)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)                                   # the shim never reads a half-written file
    return cfg


def default_config(data_dir=None) -> dict:
    d = Path(data_dir or config.local_dir())
    return {"enabled": True, "mode": "testing", "spool_dir": str(d / SPOOL_NAME), "repos": []}


def repo_entry(root: str, name=None, tests=(), builds=(), artifacts=()) -> dict:
    root = str(Path(root).resolve())
    if not (Path(root) / ".git").exists():
        raise ValueError("Esa carpeta no es un repositorio git")
    name = (name or Path(root).name).strip()[:60]
    rid = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "repo"
    return {"id": rid, "name": name, "root": root, "tests": list(tests), "builds": list(builds), "artifacts": list(artifacts)}


def add_repo(path: str, data_dir=None) -> dict:
    cfg = load(data_dir) or default_config(data_dir)
    entry = repo_entry(path)
    if any(claude_shim.norm(r["root"]) == claude_shim.norm(entry["root"]) for r in cfg["repos"]):
        raise ValueError("Ese repositorio ya está autorizado")
    ids = {r["id"] for r in cfg["repos"]}
    while entry["id"] in ids:
        entry["id"] += "-2"
    cfg["repos"].append(entry)
    return save(cfg, data_dir)


def remove_repo(repo_id: str, data_dir=None) -> dict:
    """Stops future capture for that repository; evidence already stored stays (append-only)."""
    cfg = load(data_dir) or default_config(data_dir)
    cfg["repos"] = [r for r in cfg["repos"] if r["id"] != repo_id]
    return save(cfg, data_dir)


# ---------- evidence store ----------------------------------------------------------------------------------------
def connect(data_dir=None):
    return db.open_db(Path(data_dir or config.data_dir()) / EVIDENCE_NAME, EVIDENCE_MIGRATIONS)


def _insert(conn, rec, source="claude_code_hook") -> bool:
    cur = conn.execute(
        "INSERT OR IGNORE INTO raw_evidence(evidence_id, source, session_id, prompt_id, ts, kind, repo, anchor, payload, "
        "schema_version, redaction_version, ingested_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (rec["id"], rec.get("src") or source, rec.get("session"), rec.get("prompt"), rec["ts"], rec["kind"],
         (rec.get("repo") or {}).get("id"), (rec.get("repo") or {}).get("anchor"),
         json.dumps({"ev": rec.get("ev"), "tool_use": rec.get("tool_use"), **(rec.get("data") or {})}, ensure_ascii=False),
         rec.get("v", 1), rec.get("rv", 1), time.time()))
    return cur.rowcount == 1


def ingest(data_dir=None, git=True) -> dict:
    """Read new complete lines of every spool file (from its last offset) into raw_evidence. Idempotent."""
    cfg = load(data_dir)
    if not cfg:
        return {"inserted": 0, "configured": False}
    spool = Path(cfg.get("spool_dir") or Path(data_dir or config.local_dir()) / SPOOL_NAME)
    conn = connect(data_dir)
    inserted, touched, error = 0, {}, None
    try:
        for f in sorted(spool.glob("claude-*.jsonl")) if spool.is_dir() else []:
            row = conn.execute("SELECT offset FROM spool_offsets WHERE file=?", (f.name,)).fetchone()
            start = row[0] if row else 0
            with open(f, "rb") as fh:
                fh.seek(start)
                chunk = fh.read()
            end = chunk.rfind(b"\n") + 1                  # never a half-written last line
            for line in chunk[:end].splitlines():
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if _insert(conn, rec):
                    inserted += 1
                    if rec.get("kind") in ("turn_end", "session_end", "build_run") and rec.get("repo"):
                        touched.setdefault(rec["repo"]["id"], []).append(rec)
            conn.execute("INSERT INTO spool_offsets(file, offset, updated_at) VALUES (?,?,?) ON CONFLICT(file) DO UPDATE "
                         "SET offset=excluded.offset, updated_at=excluded.updated_at", (f.name, start + end, time.time()))
            conn.commit()
        if git:
            repos = {r["id"]: r for r in cfg.get("repos") or []}
            for rid, recs in touched.items():
                if rid in repos:
                    inserted += git_evidence(conn, repos[rid], recs)
    except Exception as e:                                 # recorded and shown as «Error» in Ajustes
        error = f"{type(e).__name__}: {e}"[:300]
    finally:
        conn.execute("INSERT INTO ingest_log(at, inserted, error) VALUES (?,?,?)", (time.time(), inserted, error))
        conn.commit()
        conn.close()
    return {"inserted": inserted, "configured": True, "error": error}


# ---------- git and artifacts --------------------------------------------------------------------------------------
def _git(root, *args, input=None):
    r = subprocess.run(["git", "-C", root, *args], capture_output=True, timeout=8, input=input,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else None


def git_snapshot(repo: dict) -> dict | None:
    root = repo["root"]
    head = (_git(root, "rev-parse", "HEAD") or "").strip()
    if not head:
        return None
    status = _git(root, "status", "--porcelain=v1") or ""
    counts = {"modified": 0, "added": 0, "deleted": 0, "untracked": 0, "renamed": 0}
    for line in status.splitlines():
        code = line[:2]
        key = "untracked" if code == "??" else "added" if "A" in code else "deleted" if "D" in code else \
              "renamed" if "R" in code else "modified"
        counts[key] += 1
    files = []
    for line in (_git(root, "diff", "--numstat", "HEAD") or "").splitlines()[:300]:
        parts = line.split("\t")
        if len(parts) == 3:
            files.append({"path": parts[2][:300], "added": None if parts[0] == "-" else int(parts[0]),
                          "removed": None if parts[1] == "-" else int(parts[1])})
    diff = subprocess.run(["git", "-C", root, "diff", "HEAD"], capture_output=True, timeout=8,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    patch_id = None
    if diff:                                               # the diff body never leaves this function
        pid = _git(root, "patch-id", "--stable", input=diff)
        patch_id = pid.split()[0] if pid else None
    commits = []
    for line in (_git(root, "log", "-n", "15", "--format=%H%x09%ct%x09%s") or "").splitlines():
        h, ct, subj = (line.split("\t", 2) + ["", ""])[:3]
        commits.append({"sha": h, "ts": int(ct or 0), "subject": claude_shim.redact(subj)[:120]})
    branch = (_git(root, "rev-parse", "--abbrev-ref", "HEAD") or "").strip()
    return {"head": head, "branch": branch, "status": counts, "files": files, "patch_id": patch_id, "commits": commits}


def git_evidence(conn, repo, recs) -> int:
    last = conn.execute("SELECT MAX(ts) FROM raw_evidence WHERE source='git' AND repo=?", (repo["id"],)).fetchone()[0]
    n = 0
    now = time.time()
    if not last or now - last > 60:
        snap = git_snapshot(repo)
        if snap:
            sessions = sorted({r.get("session") for r in recs if r.get("session")})
            rec = {"id": hashlib.sha256(f"git|{repo['id']}|{now:.3f}".encode()).hexdigest()[:32], "src": "git", "ts": now,
                   "kind": "git_snapshot", "session": sessions[-1] if sessions else None,
                   "repo": {"id": repo["id"], "anchor": "repo"}, "data": {**snap, "after_sessions": sessions}}
            n += _insert(conn, rec, "git")
    for r in recs:                                         # a passing declared build → hash its declared artifacts
        if r.get("kind") == "build_run" and (r.get("data") or {}).get("status") == "passed":
            for rel in repo.get("artifacts") or []:
                f = Path(repo["root"]) / rel
                if f.is_file():
                    digest = hashlib.sha256(f.read_bytes()).hexdigest()
                    rec = {"id": hashlib.sha256(f"artifact|{repo['id']}|{rel}|{digest}".encode()).hexdigest()[:32],
                           "src": "build_artifact", "ts": f.stat().st_mtime, "kind": "build_artifact",
                           "session": r.get("session"), "repo": {"id": repo["id"], "anchor": "repo"},
                           "data": {"path": rel, "sha256": digest, "bytes": f.stat().st_size}}
                    n += _insert(conn, rec, "build_artifact")
    conn.commit()
    return n


# ---------- status (Ajustes → Claude Capture) ----------------------------------------------------------------------
def status(data_dir=None, hooks_installed=None) -> dict:
    cfg = load(data_dir)
    if hooks_installed is None:
        from . import install
        hooks_installed = install.installed(data_dir)
    out = {"state": "not_configured", "label": "No configurado", "repos": [], "sessions": 0, "events": 0,
           "last_session": None, "last_event_at": None, "error": None, "hooks": bool(hooks_installed)}
    if not cfg:
        return out
    out["repos"] = [{"id": r["id"], "name": r["name"], "root": r["root"], "tests": r.get("tests") or [],
                     "builds": r.get("builds") or []} for r in cfg.get("repos") or []]
    ev = Path(data_dir or config.data_dir()) / EVIDENCE_NAME
    if ev.is_file():
        conn = connect(data_dir)
        try:
            out["events"] = conn.execute("SELECT COUNT(*) FROM raw_evidence WHERE source NOT IN ('chatgpt_web','claude_web')").fetchone()[0]
            out["sessions"] = conn.execute("SELECT COUNT(DISTINCT session_id) FROM raw_evidence "
                                           "WHERE source='claude_code_hook'").fetchone()[0]
            row = conn.execute("SELECT session_id, MAX(ts), repo FROM raw_evidence WHERE source='claude_code_hook' "
                               "GROUP BY session_id ORDER BY MAX(ts) DESC LIMIT 1").fetchone()
            if row:
                out["last_session"] = {"id": row[0][:8], "at": row[1], "repo": row[2]}
            out["last_event_at"] = conn.execute("SELECT MAX(ts) FROM raw_evidence WHERE source NOT IN ('chatgpt_web','claude_web')").fetchone()[0]
            err = conn.execute("SELECT error FROM ingest_log ORDER BY id DESC LIMIT 1").fetchone()
            out["error"] = err[0] if err and err[0] else None
        finally:
            conn.close()
    log = config_path(data_dir).parent / "claude_capture_errors.log"
    if log.is_file() and time.time() - log.stat().st_mtime < 24 * 3600:
        out["error"] = out["error"] or "El hook registró errores en las últimas 24 h"
    if not hooks_installed or not cfg.get("enabled"):
        return out
    if out["error"]:
        out["state"], out["label"] = "error", "Error"
    elif cfg.get("mode") == "shadow":
        out["state"], out["label"] = "shadow", "Activo — modo sombra"
    else:
        out["state"], out["label"] = "testing", "Probando"
    return out
