"""Where Barrerapp keeps its history (the store) versus what must stay on this machine (local).

Two roots, decided by the owner on 2026-11-23:

    local  %LOCALAPPDATA%/Barrerapp/data         capture intake and machine state, always on C:
           claude_capture.json, web_capture.json  read by the Claude Code shim and the Chrome native host, which run
                                                  even when Barrerapp is closed: they must never depend on D:
           claude_spool/, web_spool/              the intake buffer: append-only JSONL, ingested into evidence.db by
                                                  offset (idempotent), so nothing is lost or duplicated while the
                                                  store is offline
           webview/, widget.json, shell.json,     window cache and geometry of this machine; logs
           barrerapp.log

    store  <unidad elegida>/Barrerapp/data       everything persistent and historical (PULSO_DATA_DIR)
           pulso.db, tasks.db, evidence.db, badges/, backups/, archive/, inbox/, settings.json, ui.json,
           depuracion_120d.json, control.db

The store is chosen by a pointer file, %LOCALAPPDATA%/Barrerapp/storage.json. Without a pointer the store is the local
folder (Barrerapp as it was before; tests and development use PULSO_DATA_DIR directly and never read the pointer).

A store is only *available* if its marker file (BARRERAPP_STORE.json, at the store root) exists and carries the same
store_id as the pointer, and the folder accepts writes. An unavailable store is never replaced by a new empty one:
nothing here creates the store folder except `init_store`, which the migration calls once.
"""
import json
import os
import time
import uuid
from pathlib import Path

MARKER = "BARRERAPP_STORE.json"
LAYOUT = 1


def local_root() -> Path:
    from . import perfil      # a family copy keeps its own folder (perfil.APP_DIR), never the owner's
    return Path(os.environ.get("BARRERAPP_LOCAL_ROOT") or Path(os.environ.get("LOCALAPPDATA") or Path.home()) / perfil.APP_DIR)


def local_data() -> Path:
    return local_root() / "data"


def pointer_path() -> Path:
    return local_root() / "storage.json"


def read_pointer() -> dict | None:
    p = pointer_path()
    if not p.is_file():
        return None
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) and d.get("store") and d.get("store_id") else None
    except (OSError, ValueError):
        return None


def _write_json_atomic(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def store_root(data: Path) -> Path:
    """The folder that holds the marker: the parent of the store's data folder."""
    return Path(data).parent


def init_store(data: Path, note="") -> dict:
    """Create a new store (marker + data folder). Refuses a folder that already belongs to another store."""
    data = Path(data)
    root = store_root(data)
    marker = root / MARKER
    if marker.is_file():
        m = json.loads(marker.read_text(encoding="utf-8"))
        if Path(m.get("data", "")).resolve() != data.resolve():
            raise RuntimeError(f"{root} ya contiene otro almacenamiento de Barrerapp")
        return m
    root.mkdir(parents=True, exist_ok=True)
    data.mkdir(parents=True, exist_ok=True)
    m = {"app": "Barrerapp", "store_id": uuid.uuid4().hex, "layout": LAYOUT, "data": str(data),
         "created_at": time.time(), "note": note}
    _write_json_atomic(marker, m)
    return m


def write_pointer(data: Path, store_id: str, previous: str | None = None, **extra) -> dict:
    d = {"store": str(data), "store_id": store_id, "since": time.time(), "previous": previous, **extra}
    _write_json_atomic(pointer_path(), d)
    return d


def clear_pointer(reason: str) -> Path | None:
    """Rollback helper: the pointer is kept as storage.json.retirado-<time> (never deleted)."""
    p = pointer_path()
    if not p.is_file():
        return None
    dst = p.with_name(f"storage.json.retirado-{time.strftime('%Y%m%d-%H%M%S')}")
    os.replace(p, dst)
    with (local_root() / "storage-history.log").open("a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} puntero retirado ({reason}) → {dst.name}\n")
    return dst


def check(data: Path, store_id: str | None) -> tuple[bool, str]:
    data = Path(data)
    marker = store_root(data) / MARKER
    try:
        if not marker.is_file():
            drive = data.drive or str(data)[:2]
            if drive and not Path(drive + "\\").exists():
                return False, f"La unidad {drive} no está conectada"
            return False, f"No se encuentra el almacenamiento en {store_root(data)}"
        m = json.loads(marker.read_text(encoding="utf-8"))
        if store_id and m.get("store_id") != store_id:
            return False, f"{store_root(data)} contiene otro almacenamiento (identificador distinto)"
        if not data.is_dir():
            return False, f"Falta la carpeta de datos {data}"
        probe = data / f".probe-{os.getpid()}"
        probe.write_bytes(b"ok")
        probe.unlink()
        return True, "ok"
    except OSError as e:
        return False, f"El almacenamiento no responde ({e.strerror or e})"
    except ValueError:
        return False, "El marcador del almacenamiento está dañado"


def resolve() -> dict:
    """{'mode': 'local'|'external', 'data': Path, 'local': Path, 'available': bool, 'reason': str, 'pointer': dict}"""
    ptr = read_pointer()
    local = local_data()
    if not ptr:
        return {"mode": "local", "data": local, "local": local, "available": True, "reason": "ok", "pointer": None}
    data = Path(ptr["store"])
    ok, reason = check(data, ptr["store_id"])
    return {"mode": "external", "data": data, "local": local, "available": ok, "reason": reason, "pointer": ptr}


def status() -> dict:
    r = resolve()
    out = {k: (str(v) if isinstance(v, Path) else v) for k, v in r.items()}
    if r["available"]:
        try:
            import shutil
            u = shutil.disk_usage(r["data"])
            out["free_gb"] = round(u.free / 2**30, 1)
        except OSError:
            pass
    return out
