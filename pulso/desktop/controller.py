"""Widget behaviour: one compact widget window + one expanded window, one process, one state.

GUI-agnostic: windows are duck-typed like pywebview windows (show, hide) and native placement and
z-order go through a `geometry` adapter (rect, place, size, resize, set_topmost), so the whole behaviour is
unit-tested with fakes. The pywebview/Win32 wiring lives in shell.py.
"""
import threading

from . import widget_state as ws


class WidgetController:
    def __init__(self, compact, expanded, geometry, monitors=ws.monitors, store=None, autostart=None,
                 refresh=None, navigate=None):
        self.windows = {"compact": compact, "expanded": expanded}
        self.geometry = geometry
        self.monitors = monitors
        self.store = store                      # path of widget.json (None = data dir)
        self.autostart = autostart
        self.refresh = refresh or (lambda win: None)
        self.navigate = navigate or (lambda target: None)
        self.state = ws.load(store)
        self.visible = False
        self.placed = set()                     # windows already put in their remembered place
        self.lock = threading.RLock()
        self.on_change = lambda: None           # e.g. refresh the tray menu

    # --- queries ------------------------------------------------------------------------------
    @property
    def mode(self):
        return self.state["mode"]

    def active(self):
        return self.windows[self.mode]

    def snapshot(self) -> dict:
        auto = None
        if self.autostart:
            try:
                auto = self.autostart.is_enabled()
            except OSError:
                auto = None
        return {"mode": self.mode, "visible": self.visible, "on_top": self.state["on_top"], "autostart": auto,
                "compact": self.state["compact"], "expanded": self.state["expanded"]}

    # --- lifecycle ----------------------------------------------------------------------------
    def start(self, show=True):
        """Called once the native windows exist: restore placement and preferences."""
        with self.lock:
            for win in self.windows.values():
                self.geometry.set_topmost(win, self.state["on_top"])
            self._place(self.mode)
            if show:
                self.show()

    def _place(self, mode, prefer=None):
        win = self.windows[mode]
        mons = self.monitors()
        size = self.geometry.size(win)
        rect, device = ws.restore_rect(mode, self.state[mode], size, mons, prefer=prefer)
        self.geometry.place(win, rect, resize=(mode == "expanded"))
        self.placed.add(mode)
        return device

    def show(self):
        with self.lock:
            win = self.active()
            if self.mode not in self.placed:
                self._place(self.mode)
            win.show()
            self.visible = True
            self.refresh(win)
        self.on_change()

    def hide(self):
        with self.lock:
            if self.visible:
                self.remember(self.mode)
            for win in self.windows.values():
                win.hide()
            self.visible = False
        self.on_change()

    def toggle_visible(self):
        self.hide() if self.visible else self.show()

    def set_mode(self, mode, target=None):
        if mode not in ws.MODES:
            raise ValueError(mode)
        with self.lock:
            old = self.mode
            if mode != old:
                prefer = None
                if self.visible:
                    self.remember(old)
                    m = ws.monitor_for(self.geometry.rect(self.windows[old]), self.monitors())
                    prefer = m and m["device"]
                self.windows[old].hide()
                self.state["mode"] = mode
                self._place(mode, prefer=prefer)
                self._save()
            win = self.windows[mode]
            win.show()
            self.visible = True
            self.refresh(win)
            if target is not None and mode == "expanded":
                self.navigate(target)
        self.on_change()

    def set_on_top(self, value: bool):
        with self.lock:
            self.state["on_top"] = bool(value)
            for win in self.windows.values():
                self.geometry.set_topmost(win, self.state["on_top"])
            self._save()
        self.on_change()

    def toggle_on_top(self):
        self.set_on_top(not self.state["on_top"])

    def toggle_autostart(self):
        if self.autostart:
            self.autostart.disable() if self.autostart.is_enabled() else self.autostart.enable()
        self.on_change()

    def fit_compact(self, height, width=None):
        """The widget page asks for the height (and, per density, the width) its content needs, within limits."""
        lo, hi = ws.COMPACT_HEIGHT_LIMITS
        h = max(lo, min(hi, int(height)))
        w = None if width is None else max(ws.COMPACT_WIDTH_LIMITS[0], min(ws.COMPACT_WIDTH_LIMITS[1], int(width)))
        with self.lock:
            win = self.windows["compact"]
            rect = self.geometry.rect(win)
            mons = self.monitors()
            m = ws.monitor_for(rect, mons)
            # In the lower half of a screen the widget grows upwards (and in the right half, leftwards), so a
            # corner anchor stays put.
            grow_up = bool(m) and (rect[1] + rect[3]) / 2 > (m["work"][1] + m["work"][3]) / 2
            if w is not None and w != rect[2] - rect[0]:
                grow_left = bool(m) and (rect[0] + rect[2]) / 2 > (m["work"][0] + m["work"][2]) / 2
                self.geometry.resize(win, w, rect[3] - rect[1], False, grow_left)
                rect = self.geometry.rect(win)
            self.geometry.resize(win, None, h, grow_up)
            rect = self.geometry.rect(win)
            m = ws.monitor_for(rect, mons) or ws._primary(mons)
            fitted = ws.fit_inside(rect, m["work"])
            if fitted != rect:
                self.geometry.place(win, fitted, resize=False)
            if self.visible and self.mode == "compact":
                self.remember("compact")

    def resize_expanded(self, width, height):
        """Borderless expanded window: the page's resize grip asks for a size (logical px), kept on screen."""
        mw, mh = ws.EXPANDED_MIN
        with self.lock:
            win = self.windows["expanded"]
            self.geometry.resize(win, max(mw, int(width)), max(mh, int(height)))
            rect = self.geometry.rect(win)
            m = ws.monitor_for(rect, self.monitors())
            if m:
                fitted = ws.fit_inside(rect, m["work"])
                if fitted != rect:
                    self.geometry.place(win, fitted)

    def settle(self, mode):
        """After a drag ends: snap to nearby screen edges, then remember the place."""
        with self.lock:
            win = self.windows[mode]
            rect = self.geometry.rect(win)
            m = rect and ws.monitor_for(rect, self.monitors())
            if m:
                snapped = ws.snap(rect, m["work"])
                if snapped != rect:
                    self.geometry.place(win, snapped, resize=False)
            self.remember(mode)

    # --- persistence --------------------------------------------------------------------------
    def remember(self, mode):
        """Store where the window of `mode` is now (called after moves/resizes and before hiding)."""
        with self.lock:
            rect = self.geometry.rect(self.windows[mode])
            if not rect or rect[2] - rect[0] <= 0:
                return
            m = ws.monitor_for(rect, self.monitors())
            if not m:      # minimised (-32000) or dragged off every screen: keep the last good place
                return
            place = {"x": rect[0], "y": rect[1], "monitor": m["device"]}
            if mode == "expanded":
                place.update(w=rect[2] - rect[0], h=rect[3] - rect[1])
            if place != self.state[mode]:
                self.state[mode] = place
                self._save()

    def _save(self):
        ws.save(self.state, self.store)

    def quit(self):
        with self.lock:
            if self.visible:
                self.remember(self.mode)
            self._save()
