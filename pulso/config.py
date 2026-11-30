"""Paths and user settings (data/settings.json, created with defaults on first run)."""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Allowlist of work applications. Key: executable name (lowercase). Only the
# friendly "name" is ever stored. Apps not listed here are never recorded.
# kind "meeting" lets the system group them as "Reuniones" (a type of activity,
# never a topic).
DEFAULT_APPS = {
    "chatgpt.exe": {"name": "ChatGPT"},
    "code.exe": {"name": "VS Code"},
    "cursor.exe": {"name": "Cursor"},
    "figma.exe": {"name": "Figma"},
    "photoshop.exe": {"name": "Photoshop"},
    "illustrator.exe": {"name": "Illustrator"},
    "afterfx.exe": {"name": "After Effects"},
    "adobe premiere pro.exe": {"name": "Premiere Pro"},
    "indesign.exe": {"name": "InDesign"},
    "blender.exe": {"name": "Blender"},
    "cinema 4d.exe": {"name": "Cinema 4D"},
    "notion.exe": {"name": "Notion"},
    "winword.exe": {"name": "Word"},
    "excel.exe": {"name": "Excel"},
    "powerpnt.exe": {"name": "PowerPoint"},
    "outlook.exe": {"name": "Outlook"},
    "notepad++.exe": {"name": "Notepad++"},
    "windowsterminal.exe": {"name": "Terminal"},
    "chrome.exe": {"name": "Chrome"},
    "msedge.exe": {"name": "Edge"},
    "brave.exe": {"name": "Brave"},
    "firefox.exe": {"name": "Firefox"},
    "ms-teams.exe": {"name": "Teams", "kind": "meeting"},
    "teams.exe": {"name": "Teams", "kind": "meeting"},
    "zoom.exe": {"name": "Zoom", "kind": "meeting"},
}

DEFAULT_SETTINGS = {
    "port": 8765,
    "collector_enabled": True,
    "sample_seconds": 5,
    "idle_after_seconds": 300,
    "chunk_seconds": 600,
    "min_session_seconds": 20,
    "watch_downloads": True,
    "apps": DEFAULT_APPS,
}


def data_dir() -> Path:
    d = Path(os.environ.get("PULSO_DATA_DIR") or (ROOT / "data"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def local_dir() -> Path:
    """Machine-local folder (capture intake, spools, window state, logs). Defaults to the data folder, so a single
    PULSO_DATA_DIR (tests, development) keeps everything together; the desktop shell sets PULSO_LOCAL_DIR when the
    persistent store lives elsewhere (see storage.py)."""
    if not os.environ.get("PULSO_LOCAL_DIR"):
        return data_dir()
    d = Path(os.environ["PULSO_LOCAL_DIR"])
    d.mkdir(parents=True, exist_ok=True)
    return d


def inbox_dir() -> Path:
    d = data_dir() / "inbox"
    d.mkdir(parents=True, exist_ok=True)
    return d


def main_db_path() -> Path:
    return data_dir() / "pulso.db"


def tasks_db_path() -> Path:
    return data_dir() / "tasks.db"


def settings_path() -> Path:
    return data_dir() / "settings.json"


def load_settings() -> dict:
    path = settings_path()
    if not path.exists():
        path.write_text(json.dumps(DEFAULT_SETTINGS, indent=2, ensure_ascii=False), encoding="utf-8")
        return json.loads(json.dumps(DEFAULT_SETTINGS))
    user = json.loads(path.read_text(encoding="utf-8"))
    merged = json.loads(json.dumps(DEFAULT_SETTINGS))
    merged.update(user)
    merged["apps"] = {k.lower(): v for k, v in merged.get("apps", {}).items()}
    return merged
