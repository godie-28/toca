"""Remembered desktop state of the widget (data/widget.json) and on-screen recovery.

Pure logic, no GUI imports, so it is unit-tested with the core test suite. Rectangles are
(left, top, right, bottom) in the same screen coordinates Windows gives this process
(GetWindowRect / monitor work areas), so what is saved is exactly what is restored.
"""
import json
import os
from pathlib import Path

MODES = ("compact", "expanded")
COMPACT_SIZE = (360, 240)          # logical px; height then fits the content (COMPACT_HEIGHT_LIMITS)
COMPACT_WIDTH_LIMITS = (300, 520)  # the widget page asks for its width per density (compact 360 / normal 440)
COMPACT_HEIGHT_LIMITS = (150, 760)
EXPANDED_SIZE = (1180, 800)
EXPANDED_MIN = (760, 560)
EDGE_MARGIN = 4                   # gap to the screen edge when anchoring (the page keeps a 12 px transparent margin)
SNAP_DISTANCE = 24                # a window released this close to a work-area edge snaps flush to it
MIN_VISIBLE = 48                  # a saved rect showing less than this (px, each axis) is considered lost

DEFAULTS = {
    "version": 1,
    "mode": "compact",
    "on_top": False,
    "compact": None,     # {"x", "y", "monitor"}
    "expanded": None,    # {"x", "y", "w", "h", "monitor"}
    "face": "hoy",       # which Barrerapp opens at start: "hoy" (V2) or "widget" (the reduced one) — the last used
}
FACES = ("hoy", "widget")


def path() -> Path:
    from .. import config
    return config.local_dir() / "widget.json"


def _int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _valid_place(d, sized):
    if not isinstance(d, dict) or not (_int(d.get("x")) and _int(d.get("y"))):
        return None
    out = {"x": d["x"], "y": d["y"], "monitor": d.get("monitor") if isinstance(d.get("monitor"), str) else None}
    if sized:
        if not (_int(d.get("w")) and _int(d.get("h")) and d["w"] > 0 and d["h"] > 0):
            return None
        out["w"], out["h"] = d["w"], d["h"]
    return out


def normalize(raw) -> dict:
    """Any garbage in → a valid state (unknown keys dropped, bad values back to defaults)."""
    s = dict(DEFAULTS)
    if not isinstance(raw, dict):
        return s
    if raw.get("mode") in MODES:
        s["mode"] = raw["mode"]
    if isinstance(raw.get("on_top"), bool):
        s["on_top"] = raw["on_top"]
    if raw.get("face") in FACES:
        s["face"] = raw["face"]
    s["compact"] = _valid_place(raw.get("compact"), sized=False)
    s["expanded"] = _valid_place(raw.get("expanded"), sized=True)
    return s


def load(p: Path | None = None) -> dict:
    p = p or path()
    try:
        return normalize(json.loads(p.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return dict(DEFAULTS)


def save(state: dict, p: Path | None = None) -> None:
    p = p or path()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(normalize(state), indent=2), encoding="utf-8")
    os.replace(tmp, p)    # atomic: a crash never leaves a half-written file


# --- geometry -----------------------------------------------------------------------------------
def _overlap(a, b):
    return max(0, min(a[2], b[2]) - max(a[0], b[0])), max(0, min(a[3], b[3]) - max(a[1], b[1]))


def monitor_for(rect, monitors):
    """The monitor showing the largest part of rect, or None if it is not visible anywhere useful."""
    best, best_area = None, 0
    for m in monitors:
        w, h = _overlap(rect, m["work"])
        if w >= MIN_VISIBLE and h >= MIN_VISIBLE and w * h > best_area:
            best, best_area = m, w * h
    return best


def _primary(monitors):
    return next((m for m in monitors if m.get("primary")), monitors[0])


def default_rect(mode, size, monitor):
    """Compact: anchored to the bottom-right corner of the work area. Expanded: centred."""
    l, t, r, b = monitor["work"]
    w, h = min(size[0], r - l), min(size[1], b - t)
    if mode == "compact":
        x, y = r - w - EDGE_MARGIN, b - h - EDGE_MARGIN
    else:
        x, y = l + (r - l - w) // 2, t + (b - t - h) // 2
    return (max(l, x), max(t, y), max(l, x) + w, max(t, y) + h)


def fit_inside(rect, work):
    """Shrink to the work area if needed, then shift so the whole rect is visible."""
    l, t, r, b = work
    w, h = min(rect[2] - rect[0], r - l), min(rect[3] - rect[1], b - t)
    x = min(max(rect[0], l), r - w)
    y = min(max(rect[1], t), b - h)
    return (x, y, x + w, y + h)


def snap(rect, work, distance=SNAP_DISTANCE):
    """Snap a released window to the work-area edges it is close to (never resizes it)."""
    l, t, r, b = work
    w, h = rect[2] - rect[0], rect[3] - rect[1]
    x, y = rect[0], rect[1]
    if abs(x - l) <= distance:
        x = l
    elif abs((x + w) - r) <= distance:
        x = r - w
    if abs(y - t) <= distance:
        y = t
    elif abs((y + h) - b) <= distance:
        y = b - h
    return (x, y, x + w, y + h)


def restore_rect(mode, saved, size, monitors, prefer=None):
    """Where to put a window on launch. Never off-screen.

    saved: the remembered place ({"x","y"[,"w","h"],"monitor"}) or None; size: (w, h) to use when the
    place has no size (compact) or nothing is saved; prefer: device to use when nothing valid is saved
    (e.g. the monitor the widget is on when expanding for the first time). Returns (rect, device).
    """
    if not monitors:
        raise ValueError("no monitors")
    if saved:
        w, h = (saved["w"], saved["h"]) if "w" in saved else size
        rect = (saved["x"], saved["y"], saved["x"] + w, saved["y"] + h)
        m = monitor_for(rect, monitors)
        if m:                                           # still (mostly) visible: keep it, fully inside
            return fit_inside(rect, m["work"]), m["device"]
        same = next((m for m in monitors if m["device"] == saved.get("monitor")), None)
        if same:                                        # its monitor exists but the layout changed
            return default_rect(mode, (w, h), same), same["device"]
        size = (w, h)
    m = next((m for m in monitors if m["device"] == prefer), None) or _primary(monitors)
    return default_rect(mode, size, m), m["device"]


# --- Windows ------------------------------------------------------------------------------------
def monitors() -> list[dict]:
    """Connected monitors: [{"device", "work": (l,t,r,b), "bounds": (l,t,r,b), "primary"}]."""
    import ctypes
    from ctypes import wintypes

    class MONITORINFOEXW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]

    user32 = ctypes.windll.user32
    out = []
    proc_t = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                                wintypes.LPARAM)

    def cb(hmon, _hdc, _rc, _lp):
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            r, w = info.rcMonitor, info.rcWork
            out.append({"device": info.szDevice, "bounds": (r.left, r.top, r.right, r.bottom),
                        "work": (w.left, w.top, w.right, w.bottom), "primary": bool(info.dwFlags & 1)})
        return True

    user32.EnumDisplayMonitors(None, None, proc_t(cb), 0)
    return out
