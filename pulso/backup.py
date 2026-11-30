"""Automatic local backups and basic recovery (Barrerapp V1).

    <data>/backups/auto/AAAA-MM-DD/   pulso.db, tasks.db, evidence.db (consistent SQLite copies), settings and capture
                                      configuration (*.json), badges/, MANIFEST.json (sha256 of every file)

One backup per day (at startup and while Barrerapp stays open). Rotation: the newest KEEP_DAILY days plus one per week
for KEEP_WEEKLY more weeks; older automatic backups are removed (migration backups in <data>/backups/ are untouched).

Recovery: at startup a database that fails SQLite's quick_check is moved aside to <data>/backups/broken-<time>/ (never
deleted) and replaced by the newest backup copy that passes the check. `py -3 -m pulso restore [--from DIR]` restores
everything from a backup (the current files are moved aside first). The capture spools are not in backups: they stay
where they are and are ingested again (deduplicated) after a restore.
"""
import datetime
import hashlib
import json
import shutil
import sqlite3
import time
from pathlib import Path

from . import config

DBS = ("pulso.db", "tasks.db", "evidence.db")
CONFIGS = ("settings.json", "ui.json", "widget.json", "claude_capture.json", "web_capture.json", "depuracion_120d.json")
LOCAL_CONFIGS = ("widget.json", "claude_capture.json", "web_capture.json")   # machine-local (storage.py)
KEEP_DAILY, KEEP_WEEKLY = 7, 4


def _config_home(data: Path, name: str) -> Path:
    """Capture configuration and window state live in the local folder when the store is elsewhere."""
    if name in LOCAL_CONFIGS and data.resolve() == config.data_dir().resolve():
        local = config.local_dir()
        if local.resolve() != data.resolve():
            return local
    return data


def base(data_dir=None) -> Path:
    return Path(data_dir or config.data_dir()) / "backups" / "auto"


def _copy_db(src: Path, dst: Path):
    s = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
    d = sqlite3.connect(dst)
    try:
        s.backup(d)
    finally:
        d.close()
        s.close()


def run(data_dir=None, now=None, force=False) -> Path | None:
    data = Path(data_dir or config.data_dir())
    day = datetime.date.fromtimestamp(now or time.time()).isoformat()
    target = base(data) / day
    if target.exists() and not force:
        return None
    tmp = base(data) / f".{day}.tmp"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    for name in DBS:
        if (data / name).is_file():
            _copy_db(data / name, tmp / name)
    for name in CONFIGS:
        src = _config_home(data, name) / name
        if src.is_file():
            shutil.copy2(src, tmp / name)
    if (data / "badges").is_dir():
        shutil.copytree(data / "badges", tmp / "badges")
    manifest = {"created_at": time.time(), "files": {}}
    for f in sorted(tmp.rglob("*")):
        if f.is_file():
            manifest["files"][str(f.relative_to(tmp)).replace("\\", "/")] = hashlib.sha256(f.read_bytes()).hexdigest()
    (tmp / "MANIFEST.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    if target.exists():
        shutil.rmtree(target)
    tmp.rename(target)
    rotate(data)
    return target


def backups(data_dir=None) -> list[Path]:
    b = base(data_dir)
    return sorted((p for p in b.iterdir() if p.is_dir() and not p.name.startswith(".")), reverse=True) if b.is_dir() else []


def rotate(data_dir=None) -> list[str]:
    keep, weeks, removed, weekly = set(), set(), [], 0
    for i, p in enumerate(backups(data_dir)):
        try:
            d = datetime.date.fromisoformat(p.name)
        except ValueError:
            continue
        week = d.isocalendar()[:2]
        if i < KEEP_DAILY:
            keep.add(p)
            weeks.add(week)
        elif week not in weeks and weekly < KEEP_WEEKLY:   # the newest backup of each older week
            keep.add(p)
            weeks.add(week)
            weekly += 1
    for p in backups(data_dir):
        if p not in keep:
            shutil.rmtree(p)
            removed.append(p.name)
    return removed


def ok(path: Path) -> bool:
    try:
        c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            return c.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        finally:
            c.close()
    except sqlite3.DatabaseError:
        return False


def _aside(data: Path, names) -> Path:
    folder = data / "backups" / f"broken-{time.strftime('%Y%m%d-%H%M%S')}"
    folder.mkdir(parents=True, exist_ok=True)
    for n in names:
        for f in (data / n, data / (n + "-wal"), data / (n + "-shm")):
            if f.exists():
                shutil.move(str(f), str(folder / f.name))
    return folder


def recover_if_broken(data_dir=None) -> dict:
    """Startup check: a damaged database is set aside (kept) and replaced by the newest good backup copy."""
    data = Path(data_dir or config.data_dir())
    out = {}
    for name in DBS:
        f = data / name
        if not f.is_file() or ok(f):
            continue
        good = next((b / name for b in backups(data) if (b / name).is_file() and ok(b / name)), None)
        folder = _aside(data, [name])
        if good:
            shutil.copy2(good, f)
        out[name] = {"moved_to": str(folder), "restored_from": str(good.parent) if good else None}
    if out:
        with (data / "backups" / "RECOVERY.log").open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {json.dumps(out, ensure_ascii=False)}\n")
    return out


def restore(data_dir=None, source=None) -> dict:
    """Full manual restore from a backup folder (default: the newest). Current files are moved aside, not deleted."""
    data = Path(data_dir or config.data_dir())
    src = Path(source) if source else next(iter(backups(data)), None)
    if not src or not src.is_dir():
        raise FileNotFoundError("No hay backups automáticos")
    # machine-local capture configuration is never overwritten by a restore when the store lives elsewhere
    names = [n for n in DBS + CONFIGS if (src / n).is_file() and _config_home(data, n) == data]
    folder = _aside(data, names + (["badges"] if (src / "badges").is_dir() else []))
    for n in names:
        shutil.copy2(src / n, data / n)
    if (src / "badges").is_dir():
        shutil.copytree(src / "badges", data / "badges")
    return {"from": str(src), "previous_files": str(folder), "restored": names}


def status(data_dir=None) -> dict:
    bs = backups(data_dir)
    return {"folder": str(base(data_dir)), "count": len(bs), "latest": bs[0].name if bs else None,
            "policy": f"1 diario · últimos {KEEP_DAILY} días + {KEEP_WEEKLY} semanales"}
