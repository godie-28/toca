"""Web Conversation Capture, shadow mode: configuration, spool ingestion and status (Ajustes).

    extension/web-capture (Chrome, chatgpt.com + claude.ai only) → native host (web_host.py)
    → <data>/web_spool/web-*.jsonl → ingest() → <data>/evidence.db · raw_evidence
      (source chatgpt_web | claude_web, session_id = conversation id, kind message | adapter_health)

Shadow mode: messages are stored, minimized and redacted, for analysis later. Nothing here reads or writes
pulso.db or tasks.db: no project, progress, pulse, milestone, task or state changes. No semantic analysis,
no API, no network.
"""
import json
import time
from pathlib import Path

from .. import config
from . import store, web_host

SOURCE_LABELS = {"chatgpt_web": "ChatGPT", "claude_web": "Claude web"}


def config_path(data_dir=None) -> Path:
    return Path(data_dir or config.local_dir()) / web_host.CONFIG_NAME


def load(data_dir=None) -> dict | None:
    p = config_path(data_dir)
    if not p.is_file():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def save(cfg: dict, data_dir=None) -> dict:
    p = config_path(data_dir)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp.replace(p)
    return cfg


def default_config(data_dir=None, origins=()) -> dict:
    d = Path(data_dir or config.local_dir())
    return {"enabled": True, "mode": "shadow", "spool_dir": str(d / web_host.SPOOL_NAME),
            "sources": {s: True for s in web_host.SOURCES}, "allowed_origins": list(origins)}


def set_enabled(data_dir=None, enabled=None, sources=None) -> dict:
    cfg = load(data_dir)
    if not cfg:
        raise ValueError("La captura web no está instalada")
    if enabled is not None:
        cfg["enabled"] = bool(enabled)
    for s, on in (sources or {}).items():
        if s in web_host.SOURCES:
            cfg.setdefault("sources", {})[s] = bool(on)
    return save(cfg, data_dir)


def ingest(data_dir=None) -> dict:
    """New complete lines of every web spool file into raw_evidence (INSERT OR IGNORE: idempotent, deduplicated)."""
    cfg = load(data_dir)
    if not cfg:
        return {"inserted": 0, "configured": False}
    spool = Path(cfg.get("spool_dir") or Path(data_dir or config.local_dir()) / web_host.SPOOL_NAME)
    conn = store.connect(data_dir)
    inserted, error = 0, None
    try:
        for f in sorted(spool.glob("web-*.jsonl")) if spool.is_dir() else []:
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
                if rec.get("src") in web_host.SOURCES and rec.get("kind") in ("message", "adapter_health"):
                    inserted += store._insert(conn, rec)
            conn.execute("INSERT INTO spool_offsets(file, offset, updated_at) VALUES (?,?,?) ON CONFLICT(file) DO UPDATE "
                         "SET offset=excluded.offset, updated_at=excluded.updated_at", (f.name, start + end, time.time()))
            conn.commit()
    except Exception as e:
        error = f"{type(e).__name__}: {e}"[:300]
    finally:
        conn.execute("INSERT INTO ingest_log(at, inserted, error) VALUES (?,?,?)", (time.time(), inserted, error))
        conn.commit()
        conn.close()
    return {"inserted": inserted, "configured": True, "error": error}


def status(data_dir=None, host_installed=None) -> dict:
    cfg = load(data_dir)
    if host_installed is None:
        from . import install
        host_installed = install.web_installed(data_dir)
    out = {"state": "not_configured", "label": "No instalado", "enabled": False, "host": bool(host_installed),
           "mode": "shadow", "sources": {s: {"label": l, "enabled": False, "messages": 0, "last_at": None, "health": None}
                                          for s, l in SOURCE_LABELS.items()},
           "profiles": [], "conversations": 0, "messages": 0, "last_message": None, "error": None}
    if not cfg:
        return out
    out["enabled"] = bool(cfg.get("enabled"))
    for s in SOURCE_LABELS:
        out["sources"][s]["enabled"] = out["enabled"] and bool((cfg.get("sources") or {}).get(s, True))
    if (Path(data_dir or config.data_dir()) / store.EVIDENCE_NAME).is_file():
        conn = store.connect(data_dir)
        try:
            q = "source IN ('chatgpt_web','claude_web')"
            out["messages"] = conn.execute(f"SELECT COUNT(*) FROM raw_evidence WHERE {q} AND kind='message'").fetchone()[0]
            out["conversations"] = conn.execute(
                f"SELECT COUNT(DISTINCT source || '|' || json_extract(payload,'$.install') || '|' || session_id) "
                f"FROM raw_evidence WHERE {q} AND kind='message'").fetchone()[0]
            for s, n, last in conn.execute(f"SELECT source, COUNT(*), MAX(ts) FROM raw_evidence WHERE {q} AND kind='message' "
                                           "GROUP BY source"):
                out["sources"][s].update(messages=n, last_at=last)
            profiles = {}
            for s, prof, inst, kind, n, last in conn.execute(
                    f"SELECT source, json_extract(payload,'$.profile'), json_extract(payload,'$.install'), kind, COUNT(*), "
                    f"MAX(ts) FROM raw_evidence WHERE {q} GROUP BY 1,2,3,4"):
                p = profiles.setdefault((prof, inst), {"profile": prof, "install": inst[:6], "sources": {}, "messages": 0,
                                                       "last_at": None})
                p["sources"].setdefault(s, {"messages": 0, "health": None})
                if kind == "message":
                    p["messages"] += n
                    p["sources"][s]["messages"] += n
                p["last_at"] = max(p["last_at"] or 0, last)
            for s, prof, inst, payload in conn.execute(
                    f"SELECT source, json_extract(payload,'$.profile'), json_extract(payload,'$.install'), payload FROM raw_evidence "
                    f"WHERE {q} AND kind='adapter_health' ORDER BY ts"):
                h = json.loads(payload)
                health = {"state": h.get("state"), "detail": h.get("detail"), "version": h.get("version")}
                if (prof, inst) in profiles:
                    profiles[(prof, inst)]["sources"][s]["health"] = health
                out["sources"][s]["health"] = health
            out["profiles"] = sorted(profiles.values(), key=lambda p: -(p["last_at"] or 0))
            row = conn.execute(f"SELECT source, json_extract(payload,'$.profile'), json_extract(payload,'$.role'), ts "
                               f"FROM raw_evidence WHERE {q} AND kind='message' ORDER BY ts DESC LIMIT 1").fetchone()
            if row:
                out["last_message"] = {"source": row[0], "profile": row[1], "role": row[2], "at": row[3]}
        finally:
            conn.close()
    log = config_path(data_dir).parent / "web_capture_errors.log"
    if log.is_file() and time.time() - log.stat().st_mtime < 24 * 3600:
        out["error"] = "El host registró errores en las últimas 24 h"
    if not host_installed:
        out["state"], out["label"] = "not_configured", "No instalado"
    elif not out["enabled"]:
        out["state"], out["label"] = "disabled", "Desactivado"
    elif out["error"]:
        out["state"], out["label"] = "error", "Error"
    elif any((v["health"] or {}).get("state") == "degraded" for v in out["sources"].values() if v["enabled"]):
        out["state"], out["label"] = "degraded", "Degradado — revisa la extensión"
    else:
        out["state"], out["label"] = "shadow", "Activo — modo sombra"
    return out
