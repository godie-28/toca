"""«Actualizar app» (owner's request 2026-11-30): the one-file family edition updates itself from GitHub Releases.

How it works
  * check(): asks GitHub for the latest Release of the configured repository (pulso/ACTUALIZACIONES, written by
    tools/build_desktop.py --familia --repo USUARIO/REPO). A Release tagged vX.Y.Z newer than pulso/version.py, with an
    asset named Toca.exe, is an update.
  * apply(): downloads that asset next to the running exe, checks it (size, SHA-256 when GitHub gives it, a Windows
    program header), then swaps the files: the running exe is renamed to Toca.anterior.exe (Windows allows renaming
    a running program) and the new one takes its name. The shell then starts it and closes this one. If anything fails,
    the old file is put back. The data (in %LOCALAPPDATA%) is never touched; the next start deletes the old copy.
Only HTTPS to GitHub; nothing else is sent (a generic User-Agent, no personal data). The repository must be public.
"""
import hashlib
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

from .version import VERSION

API = "https://api.github.com/repos/{repo}/releases/latest"
ASSET = "Toca.exe"
UA = "Toca-actualizador"
REPO_RE = re.compile(r"^[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}$")
ALLOWED_HOSTS = ("https://github.com/", "https://api.github.com/", "https://objects.githubusercontent.com/",
                 "https://release-assets.githubusercontent.com/")
OLD_NAME = "Toca.anterior.exe"
NEW_NAME = "Toca.nuevo.exe"


def repo() -> str | None:
    """«usuario/repositorio» this copy updates from, or None (updates off)."""
    r = (os.environ.get("BARRERAPP_REPO") or "").strip()
    if not r:
        try:
            r = Path(__file__).with_name("ACTUALIZACIONES").read_text(encoding="utf-8").strip()
        except OSError:
            r = ""
    return r if REPO_RE.match(r) else None


def parse(v: str) -> tuple:
    m = re.match(r"^v?(\d+)\.(\d+)(?:\.(\d+))?", str(v or "").strip())
    return tuple(int(x or 0) for x in m.groups()) if m else (0, 0, 0)


def newer(latest: str, current: str = VERSION) -> bool:
    return parse(latest) > parse(current)


def can_update() -> bool:
    """Only the one-file app knows how to replace itself (the owner's installed folder app updates by reinstalling)."""
    return bool(getattr(sys, "frozen", False) and repo() and Path(sys.executable).suffix.lower() == ".exe"
                and not (Path(sys.executable).parent / "_internal").exists())


def _get(url: str, timeout: float):
    if not url.startswith(ALLOWED_HOSTS):
        raise ValueError("Dirección de descarga no permitida")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/vnd.github+json"})
    return urllib.request.urlopen(req, timeout=timeout)


def check(timeout: float = 8, *, repository: str | None = None, asset_name: str = ASSET) -> dict:
    """{"available": bool, "current", "latest", "notes", "size", ...}; never raises for network trouble."""
    r = repository if repository is not None else repo()
    out = {"available": False, "current": VERSION, "enabled": bool(r)}
    if not r:
        return out
    try:
        with _get(API.format(repo=r), timeout) as resp:
            rel = json.loads(resp.read().decode("utf-8"))
    except Exception as e:                                  # offline, private repo (404), rate limit…
        out["error"] = str(e)[:200]
        return out
    tag = rel.get("tag_name") or ""
    asset = next((a for a in rel.get("assets") or [] if a.get("name") == asset_name), None)
    out.update(latest=tag.lstrip("v"), notes=(rel.get("body") or "")[:600], page=rel.get("html_url"))
    if asset and newer(tag) and not rel.get("draft") and not rel.get("prerelease"):
        digest = str(asset.get("digest") or "")
        out.update(available=True, url=asset.get("browser_download_url"), size=int(asset.get("size") or 0),
                   sha256=digest[7:].lower() if digest.startswith("sha256:") else None)
    return out


def apply(info: dict, exe: Path | None = None, timeout: float = 60, progress=None) -> Path:
    """Download and swap. Returns the path to start (the same name, now the new version)."""
    exe = Path(exe or sys.executable)
    url = info.get("url") or ""
    if not info.get("available") or not url:
        raise ValueError("No hay ninguna actualización disponible")
    new, old = exe.with_name(NEW_NAME), exe.with_name(OLD_NAME)
    h, got = hashlib.sha256(), 0
    try:
        with _get(url, timeout) as resp, open(new, "wb") as f:
            while True:
                chunk = resp.read(1 << 16)
                if not chunk:
                    break
                f.write(chunk)
                h.update(chunk)
                got += len(chunk)
                if progress:
                    progress(got, info.get("size") or 0)
        if info.get("size") and got != info["size"]:
            raise ValueError("La descarga llegó incompleta")
        if info.get("sha256") and h.hexdigest() != info["sha256"]:
            raise ValueError("La descarga no coincide con la publicada (huella distinta)")
        with open(new, "rb") as f:
            if f.read(2) != b"MZ":
                raise ValueError("Lo descargado no es un programa de Windows")
    except Exception:
        new.unlink(missing_ok=True)
        raise
    if old.exists():
        old.unlink()
    os.replace(exe, old)                    # the running program can be renamed, not overwritten
    try:
        os.replace(new, exe)
    except Exception:
        os.replace(old, exe)                # put the working version back
        raise
    return exe


def cleanup(exe: Path | None = None, tries: int = 1, wait: float = 1.0):
    """At start: remove the previous version left by an update (and a half download). Right after an update the old
    program may still be closing (its file stays locked a moment): retry a few times; the next start finishes it."""
    import time
    exe = Path(exe or sys.executable)
    for n in range(max(1, tries)):
        left = []
        for name in (OLD_NAME, NEW_NAME):
            try:
                (exe.with_name(name)).unlink(missing_ok=True)
            except OSError:
                left.append(name)
        if not left:
            return True
        if n + 1 < tries:
            time.sleep(wait)
    return False
