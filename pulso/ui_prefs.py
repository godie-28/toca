"""Remembered interface preferences (data/ui.json), shared by the compact widget and the expanded view.

    view      projects (default: projects dominant, tasks below) | tasks (the day's tasks dominant)
    density   compact (default widget: emblem, name, pulse, bar) | normal (wider widget, with descriptions)
    wake      true (default) | false — the short "system wake" sequence on the first opening of the day
    motion    system (default: follow Windows «Mostrar animaciones») | reduced (always reduced motion)
    wake_day  the last day (YYYY-MM-DD) the wake sequence played, so it plays once per day across restarts
              (the backend port changes on every launch, so the pages cannot keep this in localStorage)

Decision: the last choices are remembered across restarts; a missing or broken file (or a bad value)
falls back to the defaults. Only these preferences are stored here: never content.
"""
import json
import os
import re
import threading

from . import config

VIEWS = ("projects", "tasks")
DEFAULT_VIEW = "projects"
_write_lock = threading.Lock()
CHOICES = {"view": VIEWS, "density": ("compact", "normal"), "wake": (True, False), "motion": ("system", "reduced")}
DEFAULTS = {"view": DEFAULT_VIEW, "density": "compact", "wake": True, "motion": "system", "wake_day": None}
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def path():
    return config.data_dir() / "ui.json"


def _valid(key, value):
    if key == "wake_day":
        return value is None or (isinstance(value, str) and bool(DAY.fullmatch(value)))
    return any(value is c if isinstance(c, bool) else value == c for c in CHOICES[key])


def load() -> dict:
    try:
        raw = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    return {k: raw[k] if k in raw and _valid(k, raw[k]) else d for k, d in DEFAULTS.items()}


def update(changes: dict) -> dict:
    """Validate and store some preferences; unknown keys or values are rejected (ValueError)."""
    if not isinstance(changes, dict) or not changes:
        raise ValueError("Sin cambios")
    for k, v in changes.items():
        if k not in DEFAULTS or not _valid(k, v):
            raise ValueError("Vista desconocida" if k == "view" else f"Preferencia no válida: {k}")
    with _write_lock:
        prefs = {**load(), **changes}
        p = path()
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(prefs), encoding="utf-8")
        os.replace(tmp, p)
        return prefs


def set_view(view) -> dict:
    return update({"view": view})
