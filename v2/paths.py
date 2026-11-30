"""Where Barrerapp V2 reads and writes.

The real data is wherever the storage pointer says (pulso/storage.py: an external folder since the migration
of 2026-11-23, %LOCALAPPDATA%/Barrerapp/data before it).

    real data          <store>/data                     pulso.db, tasks.db, … (V2 writes here only through V1's domain
                                                        code: control file «Aplicar», Hoy/Trabajo/Mis proyectos)
    v2 home (history)  <store>/v2                       depurador.db (the owner's decisions, append-only), private
                                                        notes and proposals files
    v2 cache (local)   %LOCALAPPDATA%/Barrerapp/v2      snapshot/ (read-only copies for the depurador), prototipo/
                                                        (disposable sandbox), server.log

BARRERAPP_REAL_DATA, BARRERAPP_V2_HOME and BARRERAPP_V2_CACHE override the roots (tests use temporary folders); with
only BARRERAPP_V2_HOME set, the cache lives inside it (as before).
"""
import os
import shutil
import sqlite3
import time
from pathlib import Path

from pulso import perfil

_LOCAL = Path(os.environ.get("LOCALAPPDATA") or Path.home())


class StorageUnavailable(RuntimeError):
    pass


def _store() -> dict:
    from pulso import storage
    return storage.resolve()


def real_data() -> Path:
    if os.environ.get("BARRERAPP_REAL_DATA"):
        return Path(os.environ["BARRERAPP_REAL_DATA"])
    r = _store()
    if not r["available"]:
        raise StorageUnavailable(r["reason"])
    return Path(r["data"])


def home() -> Path:
    if os.environ.get("BARRERAPP_V2_HOME"):
        h = Path(os.environ["BARRERAPP_V2_HOME"])
    else:
        r = _store()
        if not r["available"]:
            raise StorageUnavailable(r["reason"])
        h = Path(r["data"]).parent / "v2" if r["mode"] == "external" else _LOCAL / perfil.APP_DIR / "v2"
    h.mkdir(parents=True, exist_ok=True)
    return h


def cache() -> Path:
    if os.environ.get("BARRERAPP_V2_CACHE"):
        c = Path(os.environ["BARRERAPP_V2_CACHE"])
    elif os.environ.get("BARRERAPP_V2_HOME"):
        c = Path(os.environ["BARRERAPP_V2_HOME"])
    else:
        c = _LOCAL / perfil.APP_DIR / "v2"
    c.mkdir(parents=True, exist_ok=True)
    return c


def snapshot_dir() -> Path:
    return cache() / "snapshot"


def journal_path() -> Path:
    return home() / "depurador.db"


def sandbox_dir() -> Path:
    return cache() / "prototipo"


def copy_db(src: Path, dst: Path):
    """Consistent copy of a (possibly live, WAL) database; the source is opened read-only."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(".tmp")
    if tmp.exists():
        tmp.unlink()
    s = sqlite3.connect(f"file:{src}?mode=ro", uri=True, timeout=15)
    d = sqlite3.connect(tmp)
    try:
        s.backup(d)
    finally:
        d.close()
        s.close()
    for extra in (dst.with_name(dst.name + "-wal"), dst.with_name(dst.name + "-shm")):
        if extra.exists():
            extra.unlink()
    tmp.replace(dst)


def take_snapshot() -> dict:
    """Refresh the read-only snapshot from the real data. Returns what was copied."""
    src, out = real_data(), snapshot_dir()
    out.mkdir(parents=True, exist_ok=True)
    copied = []
    for name in ("pulso.db", "tasks.db"):
        if (src / name).is_file():
            for attempt in range(5):          # V1 may be writing at that very moment: retry instead of failing
                try:
                    copy_db(src / name, out / name)
                    break
                except sqlite3.OperationalError:
                    if attempt == 4:
                        raise
                    time.sleep(1 + attempt)
            copied.append(name)
    if (src / "depuracion_120d.json").is_file():
        shutil.copy2(src / "depuracion_120d.json", out / "depuracion_120d.json")
        copied.append("depuracion_120d.json")
    stamp = time.time()
    (out / "TAKEN_AT").write_text(str(stamp), encoding="utf-8")
    return {"from": str(src), "to": str(out), "files": copied, "at": stamp}


def snapshot_time() -> float | None:
    f = snapshot_dir() / "TAKEN_AT"
    return float(f.read_text()) if f.is_file() else None
