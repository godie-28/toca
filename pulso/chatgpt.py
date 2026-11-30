"""ChatGPT historical import (official export) — thin facade over the source abstraction.

The domain depends on `sources.SemanticRecord` + `ingest`, not on ZIP files. This module keeps
the convenience entry points (import_data / import_bytes / scan_inbox) and the inbox/Downloads
watcher. Every imported archive is kept unchanged in data/archive/ (local only): it is the raw
evidence that a future analyzer can re-read (see reanalysis.py).
"""
import hashlib
import re
from pathlib import Path

from . import config, db, ingest
from .ingest import SIGNAL_TYPE  # noqa: F401  (re-exported for the rest of the domain)
from .sources.chatgpt_export import ChatGPTExportSource, load_bytes, parse_conversations  # noqa: F401

EXPORT_NAME_RE = re.compile(r"^([0-9a-f]{32,64}-\d{4}-\d{2}-\d{2}.*|.*chatgpt.*)\.zip$", re.I)


def archive_dir() -> Path:
    d = config.data_dir() / "archive"
    d.mkdir(parents=True, exist_ok=True)
    return d


def import_data(conn, data, is_demo=False, discover=True) -> dict:
    """Import already-parsed export JSON (used by tests and the demo)."""
    return ingest.ingest(conn, ChatGPTExportSource(data=data).read(), is_demo=is_demo, discover=discover)


def import_bytes(conn, raw: bytes, name: str = "", keep_archive=True) -> dict:
    batch = ChatGPTExportSource(raw=raw, origin=name or "upload").read()
    if keep_archive:
        sha = batch.provenance["sha1"]
        target = archive_dir() / f"{sha}{'.zip' if raw[:2] == b'PK' else '.json'}"
        if not target.exists():
            target.write_bytes(raw)
    return ingest.ingest(conn, batch)


def load_export_bytes(raw: bytes, name: str = ""):
    return load_bytes(raw)[0]


def _downloads_dir() -> Path:
    return Path.home() / "Downloads"


def scan_inbox(conn, settings: dict | None = None) -> list[dict]:
    """Import pending exports from data/inbox (archived, then removed from the inbox) and, if
    enabled, ChatGPT-export-looking zips in Downloads (never moved or deleted; remembered)."""
    settings = settings or config.load_settings()
    results = []
    inbox = config.inbox_dir()
    for f in sorted(inbox.iterdir()):
        if f.is_file() and f.suffix.lower() in (".zip", ".json"):
            try:
                res = import_bytes(conn, f.read_bytes(), f.name)
                res["file"] = f.name
                f.unlink()  # a byte-identical copy is in data/archive/
            except Exception as e:  # keep the file for inspection
                res = {"file": f.name, "error": str(e)}
            results.append(res)
    if settings.get("watch_downloads"):
        dl = _downloads_dir()
        if dl.is_dir():
            for f in dl.iterdir():
                if not (f.is_file() and EXPORT_NAME_RE.match(f.name)):
                    continue
                st = f.stat()
                fp = hashlib.sha1(f"{f.name}|{st.st_size}|{int(st.st_mtime)}".encode()).hexdigest()
                if db.get_meta(conn, "seen_export:" + fp):
                    continue
                try:
                    res = import_bytes(conn, f.read_bytes(), f.name)
                    res["file"] = "Descargas (exportación ChatGPT)"
                except Exception:
                    res = None  # not a ChatGPT export: ignore silently, never inspect again
                db.set_meta(conn, "seen_export:" + fp, "1")
                if res:
                    results.append(res)
    return results


def archived_exports() -> list[Path]:
    return sorted(archive_dir().glob("*.zip")) + sorted(archive_dir().glob("*.json"))


__all__ = ["SIGNAL_TYPE", "import_data", "import_bytes", "scan_inbox", "parse_conversations", "archived_exports"]
