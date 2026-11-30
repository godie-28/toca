"""Install / uninstall the Claude Capture hooks in the USER's Claude Code settings (~/.claude/settings.json).

Never inside a repository (nothing that could be committed). The shim is copied to
<LOCALAPPDATA>/Barrerapp/claude_capture/shim.py so it does not depend on where this repository lives, and it is
run directly (exec form, no shell) by pythonw, with no console window and no output. Every hook entry Barrerapp
adds carries the marker argument MARKER, so uninstall removes exactly those and nothing else. Existing settings
are merged, never replaced; a copy of the previous file is kept next to it.
"""
import json
import os
import shutil
import sys
import time
from pathlib import Path

from .. import config
from . import store

MARKER = "--barrerapp-capture"
EVENTS = ("SessionStart", "UserPromptSubmit", "PostToolUse", "PostToolUseFailure", "Stop", "SubagentStop",
          "CwdChanged", "DirectoryAdded", "SessionEnd", "PreCompact", "PostCompact")
TOOL_EVENTS = ("PostToolUse", "PostToolUseFailure")


def settings_path() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "settings.json"


def shim_home() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Barrerapp" / "claude_capture"


def pythonw() -> str:
    exe = Path(sys.executable)
    if getattr(sys, "frozen", False):
        raise RuntimeError("Instala la captura con Python (py -3 -m pulso capture install), no desde Toca.exe")
    w = exe.with_name("pythonw.exe")
    return str(w if w.is_file() else exe)


def _ours(entry) -> bool:
    return any(MARKER in (h.get("args") or []) for h in entry.get("hooks") or [])


def installed(data_dir=None) -> bool:
    try:
        s = json.loads(settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    hooks = s.get("hooks") or {}
    want = str(store.config_path(data_dir))
    for ev in ("SessionStart", "PostToolUse"):
        for entry in hooks.get(ev) or []:
            for h in entry.get("hooks") or []:
                args = h.get("args") or []
                if MARKER in args and want in args and Path(args[2]).is_file():
                    return True
    return False


def install(data_dir, repos=(), mode="shadow") -> dict:
    data_dir = Path(data_dir)
    home = shim_home()
    home.mkdir(parents=True, exist_ok=True)
    shim = home / "shim.py"
    shutil.copy2(Path(__file__).with_name("claude_shim.py"), shim)
    cfg = store.load(data_dir) or store.default_config(data_dir)
    known = {r["root"].lower() for r in cfg["repos"]}
    for r in repos:
        if r["root"].lower() not in known:
            cfg["repos"].append(r)
    cfg["mode"], cfg["enabled"] = mode, True
    store.save(cfg, data_dir)
    hook = {"type": "command", "command": pythonw(),
            "args": ["-I", "-S", str(shim), "--config", str(store.config_path(data_dir)), MARKER], "timeout": 10}
    p = settings_path()
    s = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    if p.is_file():
        shutil.copy2(p, p.with_name(f"settings.backup-{time.strftime('%Y%m%d-%H%M%S')}.json"))
    hooks = s.setdefault("hooks", {})
    for ev in EVENTS:
        entries = [e for e in hooks.get(ev) or [] if not _ours(e)]
        entries.append({"matcher": "*", "hooks": [hook]} if ev in TOOL_EVENTS else {"hooks": [hook]})
        hooks[ev] = entries
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
    json.loads(tmp.read_text(encoding="utf-8"))           # never leave a broken settings file behind
    os.replace(tmp, p)
    return {"settings": str(p), "shim": str(shim), "config": str(store.config_path(data_dir)), "repos": cfg["repos"]}


def uninstall() -> bool:
    p = settings_path()
    if not p.is_file():
        return False
    s = json.loads(p.read_text(encoding="utf-8"))
    hooks = s.get("hooks") or {}
    changed = False
    for ev in list(hooks):
        keep = [e for e in hooks[ev] if not _ours(e)]
        changed |= len(keep) != len(hooks[ev])
        if keep:
            hooks[ev] = keep
        else:
            del hooks[ev]
    if not hooks:
        s.pop("hooks", None)
    if changed:
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, p)
    return changed


def barrerapp_repo() -> dict:
    """The current Barrerapp repository with the test/build commands this project really uses (AGENTS.md)."""
    root = Path(__file__).resolve().parents[2]
    return store.repo_entry(str(root), "Barrerapp",
                            tests=["py -3 -m unittest", "python -m unittest", ".venv-desktop/Scripts/python.exe -m unittest",
                                   ".venv-desktop/Scripts/python -m unittest"],
                            builds=["python tools/build_desktop.py", ".venv-desktop/Scripts/python tools/build_desktop.py",
                                    ".venv-desktop/Scripts/python.exe tools/build_desktop.py",
                                    ".venv-desktop\\Scripts\\python tools\\build_desktop.py",
                                    ".venv-desktop\\Scripts\\python.exe tools\\build_desktop.py"],
                            artifacts=["build/dist/Toca/Toca.exe"])


def default_data_dir() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Barrerapp" / "data"


# ---------- Web Conversation Capture: Chrome native messaging host ------------------------------------------------
HOST_NAME = "com.barrerapp.web_capture"
EXTENSION_ID = "hndhgdnlleakojibjnmdiblbgpnbldlb"           # fixed by the "key" in extension/web-capture/manifest.json
CHROME_KEY = r"Software\Google\Chrome\NativeMessagingHosts"


def extension_source() -> Path:
    return Path(__file__).resolve().parents[2] / "extension" / "web-capture"


def web_home() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Barrerapp" / "web_capture"


def _python() -> str:
    if getattr(sys, "frozen", False):
        raise RuntimeError("Instala la captura web con Python (py -3 -m pulso web-capture install)")
    exe = Path(sys.executable)
    return str(exe.with_name("python.exe") if exe.name.lower() == "pythonw.exe" else exe)


def _registered(reg_key) -> str | None:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, f"{reg_key}\\{HOST_NAME}") as k:
            return winreg.QueryValueEx(k, "")[0]
    except OSError:
        return None


def web_installed(data_dir=None, reg_key=CHROME_KEY) -> bool:
    from . import web
    manifest = _registered(reg_key)
    return bool(manifest and Path(manifest).is_file() and web.load(data_dir))


def install_web(data_dir, home=None, reg_key=CHROME_KEY) -> dict:
    """Host files in <LOCALAPPDATA>/Barrerapp/web_capture, the extension copied next to them (a stable folder to load
    in each Chrome profile), the host registered for the current Windows user, capture enabled in shadow mode."""
    import winreg
    from . import web
    data_dir, home = Path(data_dir), Path(home or web_home())
    home.mkdir(parents=True, exist_ok=True)
    for name in ("web_host.py", "claude_shim.py"):
        shutil.copy2(Path(__file__).with_name(name), home / name)
    ext = home / "extension"
    if ext.exists():
        shutil.rmtree(ext)
    shutil.copytree(extension_source(), ext)
    bat = home / "host.bat"
    bat.write_text(f'@echo off\r\n"{_python()}" -I -S "{home / "web_host.py"}" --data-dir "{data_dir}" %*\r\n', encoding="utf-8")
    origin = f"chrome-extension://{EXTENSION_ID}/"
    manifest = home / f"{HOST_NAME}.json"
    manifest.write_text(json.dumps({"name": HOST_NAME, "description": "Barrerapp Web Capture (local, sin red)",
                                    "path": str(bat), "type": "stdio", "allowed_origins": [origin]}, indent=1),
                        encoding="utf-8")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, f"{reg_key}\\{HOST_NAME}") as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, str(manifest))
    cfg = web.load(data_dir) or web.default_config(data_dir)
    cfg["allowed_origins"] = [origin]
    data_dir.mkdir(parents=True, exist_ok=True)
    web.save(cfg, data_dir)
    return {"extension": str(ext), "extension_id": EXTENSION_ID, "host": str(manifest), "config": str(web.config_path(data_dir)),
            "enabled": cfg["enabled"]}


def uninstall_web(reg_key=CHROME_KEY) -> bool:
    import winreg
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, f"{reg_key}\\{HOST_NAME}")
        return True
    except OSError:
        return False


def extension_version() -> str | None:
    """Version of the extension files Chrome should be running (the installed copy, else the repository)."""
    for folder in (web_home() / "extension", extension_source()):
        try:
            return json.loads((folder / "manifest.json").read_text(encoding="utf-8"))["version"]
        except (OSError, ValueError, KeyError):
            continue
    return None
