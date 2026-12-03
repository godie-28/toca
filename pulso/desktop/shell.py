"""Barrerapp desktop widget: a compact always-available widget + an expanded window, one process.

Runtime: pywebview (Microsoft Edge WebView2, present on Windows 10/11) + pystray.
  * both windows are borderless and transparent (per-pixel alpha from WebView2): what the user sees are
    floating modules on the desktop, never a parent surface. Transparent pixels still belong to the window
    (they receive clicks), so each window is kept tight around its modules (12 px margin for shadow/glow);
  * compact mode (default): the widget (widget.html), draggable by its module headers, no taskbar
    button, optional always-on-top, anchored to a screen corner the first time; its page asks for the
    height (content) and width (density) it needs; released near a screen edge it snaps to it;
  * expanded mode: the full interface (index.html), same modules, resizable from its own grip;
  * both windows talk to the same in-process backend; switching modes hides one and shows the other;
  * closing either window hides to the tray; "Salir" really quits (backend + collector + shell);
  * position, mode, expanded size, monitor and always-on-top persist in data/widget.json and are
    restored on a visible screen (see widget_state.restore_rect);
  * a second launch brings the running widget back instead of starting another process.

Storage (storage.py): the installed app keeps its history in the store named by %LOCALAPPDATA%/Barrerapp/storage.json
(an external folder since 2026-11-23) and capture intake + window state in %LOCALAPPDATA%/Barrerapp/data. If
the store is not reachable the app never opens a new empty one: it shows «Almacenamiento no disponible», retries, and
restarts itself normally when the drive is back (captures keep landing in the local spools meanwhile). A watchdog does
the same if the drive disappears while the app is running.

Usage: pythonw Barrerapp.pyw [--data-dir DIR] [--hidden | --autostart] [--no-collector] [--smoke SECONDS]
"""
import argparse
import ctypes
import json
import os
import sys
import threading
import time
from pathlib import Path

START = time.time()
SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE = 0x0001, 0x0002, 0x0004, 0x0010
HWND_TOPMOST, HWND_NOTOPMOST = -1, -2
GWL_EXSTYLE, WS_EX_TOOLWINDOW, WS_EX_APPWINDOW, WS_EX_TOPMOST = -20, 0x80, 0x40000, 0x8


def _default_data_dir() -> Path:
    if getattr(sys, "frozen", False):  # installed app: per-user data, outside the program folder
        from .. import perfil
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / perfil.APP_DIR / "data"
    return Path(__file__).resolve().parents[2] / "data"


def _storage(args) -> dict:
    """Which folders this run uses. --data-dir (tests, copies) and development runs keep one folder for everything;
    the installed app follows the storage pointer."""
    if args.data_dir or not getattr(sys, "frozen", False):
        d = Path(args.data_dir) if args.data_dir else _default_data_dir()
        return {"mode": "single", "data": d, "local": d, "available": True, "reason": "ok", "pointer": None}
    from .. import storage
    return storage.resolve()


def _relaunch(extra=()):
    """Start a fresh copy of this app (same arguments) that waits for this process to exit first."""
    import subprocess
    argv = [a for a in sys.argv[1:] if not a.startswith(("--wait-pid=", "--after-restart="))]
    cmd = [sys.executable] + ([] if getattr(sys, "frozen", False) else [sys.argv[0]]) + argv + list(extra)
    subprocess.Popen(cmd + [f"--after-restart={os.getpid()}"], close_fds=True,
                     env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"},
                     creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))


def _wait_pid(pid, seconds=30):
    if not pid or sys.platform != "win32":
        return
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = ctypes.c_void_p
    h = k.OpenProcess(0x00100000, False, int(pid))         # SYNCHRONIZE
    if h:
        k.WaitForSingleObject(ctypes.c_void_p(h), int(seconds * 1000))
        k.CloseHandle(ctypes.c_void_p(h))


UNAVAILABLE_HTML = """<!doctype html><html lang="es"><meta charset="utf-8"><title>Toca</title>
<style>body{margin:0;font:15px/1.45 'Segoe UI',sans-serif;background:#050A07;color:#E8F2EC;display:flex;align-items:center;
justify-content:center;height:100vh}main{max-width:430px;padding:26px;border:1.5px solid #36604A;border-radius:10px;
background:#0B1510}h1{font-size:17px;letter-spacing:.06em;text-transform:uppercase;color:#FF8B2B;margin:0 0 10px}
p{margin:8px 0;color:#B9CCC1}code{color:#6CF08F}button{margin-top:12px;font:inherit;padding:7px 14px;border-radius:6px;
border:1.5px solid #6CF08F;background:transparent;color:#6CF08F;cursor:pointer}</style>
<main><h1>Almacenamiento no disponible</h1><p id="r">__REASON__</p>
<p>Tu historial vive en <code>__STORE__</code>. Toca no crea otra base mientras tanto.</p>
<p>La captura de ChatGPT, Claude web y Claude Code sigue guardándose en este equipo y se incorporará sin duplicados
cuando vuelva la unidad.</p><button onclick="go()">Reintentar ahora</button> <span id="s"></span></main>
<script>async function go(){const r=await window.pywebview.api.retry();document.getElementById('r').textContent=r.reason;
document.getElementById('s').textContent=r.available?'Volviendo a abrir…':'Sigue sin estar disponible';}
setInterval(()=>window.pywebview&&go(),15000);</script></html>"""


def _unavailable(info, args) -> int:
    """No store: a small window explains it and retries; when the store is back, a normal Barrerapp starts."""
    import logging
    import webview
    from .. import storage
    local = Path(info["local"])
    local.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=local / "barrerapp.log", level=logging.INFO,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")
    log = logging.getLogger("barrerapp.shell")
    log.warning("storage unavailable: %s (%s)", info["reason"], info["data"])
    if args.smoke:                                     # self-test of this state: report and leave
        (local / "shell_smoke.json").write_text(json.dumps({"storage": "unavailable", "reason": info["reason"]}),
                                                encoding="utf-8")
        return 3
    state = {"relaunch": False}

    class Api:
        def retry(self):
            r = storage.resolve()
            if r["available"]:
                state["relaunch"] = True
                threading.Timer(0.8, lambda: [w.destroy() for w in list(webview.windows)]).start()
            return {"available": r["available"], "reason": "Disponible" if r["available"] else r["reason"]}

    html = UNAVAILABLE_HTML.replace("__REASON__", info["reason"]).replace("__STORE__", str(info["data"]))
    webview.create_window("Toca — almacenamiento no disponible", html=html, js_api=Api(), width=520, height=380)
    webview.start(gui="edgechromium", storage_path=str(local / "webview"), private_mode=False)
    if state["relaunch"]:
        log.info("storage is back: restarting normally")
        _relaunch()
    return 0


def _start_v2(info, log):
    """Barrerapp V2 inside the app: same server as Abrir-V2.bat, on a free local port, over the same store."""
    try:
        from .. import storage
        ptr = storage.read_pointer() or {}
        if ptr.get("control_file") and not os.environ.get("BARRERAPP_CONTROL_FILE"):
            os.environ["BARRERAPP_CONTROL_FILE"] = ptr["control_file"]
        from v2 import server as v2server
        url, app, srv = v2server.start_background()
        log.info("barrerapp v2 at %s (data %s)", url, app.data)
        bg = "#050A07" if v2server.theme() == "dark" else "#ECEEE9"      # no light flash when the owner chose dark
        return {"url": url, "app": app, "srv": srv, "bg": bg}
    except Exception:
        log.exception("barrerapp v2 could not start; the classic view keeps working")
        return None


def _icon_image():
    from . import icono                  # Toca's «T» (the same drawing as the .exe and the pages)
    return icono.image(64)


def _transparent_windows_patch():
    """pywebview shows a transparent window on every navigation (a workaround for non-hidden ones); ours
    start hidden and the controller decides when they are visible, so that auto-show is disabled."""
    try:
        from webview.platforms import edgechromium
        edgechromium.EdgeChrome.on_navigation_start = lambda self, sender, args: None
        return True
    except Exception:
        return False


def _display_info():
    try:
        user32 = ctypes.windll.user32
        return {"system_dpi": user32.GetDpiForSystem(), "monitors": user32.GetSystemMetrics(80)}  # SM_CMONITORS
    except Exception:
        return {}


class Win32Geometry:
    """Native placement and z-order of our own windows, in the coordinates GetWindowRect reports.

    Plain Win32 through ctypes on purpose: ctypes releases the GIL during the call, whereas setting
    WinForms properties (e.g. pywebview's `window.on_top`) from a non-UI thread keeps the GIL while
    the UI thread waits for it, which deadlocks the shell.
    """

    def __init__(self):
        from ctypes import wintypes
        self.wintypes = wintypes
        self.user32 = ctypes.WinDLL("user32")   # private instance: never alter pywebview's ctypes prototypes
        self.user32.GetWindowLongW.restype = ctypes.c_long
        self.user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                             ctypes.c_int, ctypes.c_int, ctypes.c_uint]
        self._hwnds = {}

    def hwnd(self, win) -> int:
        if win.uid not in self._hwnds:
            self._hwnds[win.uid] = int(win.native.Handle.ToInt64())
        return self._hwnds[win.uid]

    def set_topmost(self, win, on_top):
        after = HWND_TOPMOST if on_top else HWND_NOTOPMOST
        self.user32.SetWindowPos(self.hwnd(win), after, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)

    def rect(self, win):
        r = self.wintypes.RECT()
        if not self.user32.GetWindowRect(self.hwnd(win), ctypes.byref(r)):
            return None
        return (r.left, r.top, r.right, r.bottom)

    def size(self, win):
        r = self.rect(win)
        return (r[2] - r[0], r[3] - r[1])

    def place(self, win, rect, resize=True):
        flags = SWP_NOZORDER | SWP_NOACTIVATE | (0 if resize else SWP_NOSIZE)
        self.user32.SetWindowPos(self.hwnd(win), None, rect[0], rect[1], rect[2] - rect[0], rect[3] - rect[1], flags)

    def resize(self, win, width, height, grow_up=False, grow_left=False):
        """Logical px → this window's DPI (width None = keep); never shows a hidden window (unlike
        pywebview's resize)."""
        hwnd = self.hwnd(win)
        scale = (self.user32.GetDpiForWindow(hwnd) or 96) / 96
        l, t, r, b = self.rect(win)
        w, h = (r - l) if width is None else int(width * scale), int(height * scale)
        y = b - h if grow_up else t
        x = r - w if grow_left else l
        self.user32.SetWindowPos(hwnd, None, x, y, w, h, SWP_NOZORDER | SWP_NOACTIVATE)

    def make_tool_window(self, win):
        """No taskbar button / Alt-Tab entry for the widget (it lives on the desktop and in the tray)."""
        hwnd = self.hwnd(win)
        ex = self.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        self.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, (ex | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW)

    def info(self, win):
        hwnd = self.hwnd(win)
        ex = self.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        return {"hwnd": hwnd, "rect": self.rect(win), "visible": bool(self.user32.IsWindowVisible(hwnd)),
                "topmost": bool(ex & WS_EX_TOPMOST), "tool_window": bool(ex & WS_EX_TOOLWINDOW),
                "dpi": self.user32.GetDpiForWindow(hwnd)}


V2_MIN = (760, 560)


class ShellApi:
    """Exposed to the pages as window.pywebview.api (both windows)."""

    def __init__(self, ctl):
        self._ctl = ctl
        self._open_v2 = None          # set when Barrerapp V2 runs inside the app
        self._v2_window = None        # V2's own window controls (borderless, like the widget)
        self._theme = None            # V2's light / dark choice (the widget follows it)
        self._update = None           # «Actualizar app» (one-file shared edition)

    def state(self):
        return self._ctl.snapshot()

    def expand(self, target=None):
        """The widget's «expand» opens Barrerapp V2 (Hoy · Trabajo · Mis proyectos); the classic view stays in the tray."""
        from .. import perfil
        if self._open_v2 and (not target or perfil.FAMILIA or target == {"review": True}):
            self._open_v2(target)
            return self._ctl.snapshot()
        self._ctl.set_mode("expanded", target)
        return self._ctl.snapshot()

    def compact(self):
        self._ctl.set_mode("compact")
        return self._ctl.snapshot()

    def hide(self):
        self._ctl.hide()
        return True

    def toggle_on_top(self):
        self._ctl.toggle_on_top()
        return self._ctl.snapshot()

    def set_autostart(self, on):
        """Ajustes → «Iniciar Barrerapp con Windows» (starts as the compact widget, never the big window)."""
        if self._ctl.autostart:
            self._ctl.autostart.enable() if on else self._ctl.autostart.disable()
            if self._ctl.on_change:
                self._ctl.on_change()
        return self._ctl.snapshot()

    def fit(self, height, width=None):
        self._ctl.fit_compact(height, width)
        return True

    def resize_to(self, width, height):
        self._ctl.resize_expanded(width, height)
        return True

    def theme(self):
        """Light or dark: the widget follows the choice made in Barrerapp V2 (click on the logo). Dark without V2."""
        try:
            return self._theme() if self._theme else "dark"
        except Exception:
            return "dark"

    def update_check(self):
        """Is there a newer version on GitHub? {"available", "current", "latest", "size", …}"""
        try:
            return self._update("check") if self._update else {"available": False, "enabled": False}
        except Exception as e:
            return {"available": False, "error": str(e)[:200]}

    def update_apply(self):
        """Download it, swap the file and restart. {"ok": True} (the app then closes and opens again) or an error."""
        try:
            return self._update("apply") if self._update else {"ok": False, "error": "Esta copia no se actualiza sola"}
        except Exception as e:
            return {"ok": False, "error": str(e)[:200]}

    def v2_window(self, action, width=None, height=None):
        """Barrerapp V2 is borderless like the widget: its bar asks for minimize / maximize / compact / close / resize."""
        if self._v2_window:
            return self._v2_window(action, width, height)
        return False


def main(argv=None):
    ap = argparse.ArgumentParser(prog="Toca")
    ap.add_argument("--data-dir")
    ap.add_argument("--hidden", action="store_true", help="start in the tray only")
    ap.add_argument("--autostart", action="store_true", help="Windows login: open the compact widget")
    ap.add_argument("--no-collector", action="store_true")
    ap.add_argument("--smoke", type=float, help="self-test: open, exercise modes, quit after N seconds")
    ap.add_argument("--after-restart", "--wait-pid", dest="wait_pid", type=int, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    _wait_pid(args.wait_pid)
    if getattr(sys, "frozen", False):                  # after an update: remove the previous version's file
        from .. import actualizar
        threading.Thread(target=actualizar.cleanup, kwargs={"tries": 20}, daemon=True, name="update-cleanup").start()

    info = _storage(args)
    os.environ["PULSO_LOCAL_DIR"] = str(info["local"])
    if not info["available"]:
        os.environ.pop("PULSO_DATA_DIR", None)
        from . import backend as backend_mod
        if not backend_mod.acquire_single_instance():
            return 0
        return _unavailable(info, args)
    os.environ["PULSO_DATA_DIR"] = str(info["data"])
    from .. import config
    from . import autostart, backend as backend_mod, widget_state
    from .controller import WidgetController

    if not backend_mod.acquire_single_instance():
        backend_mod.ask_running_instance_to_show()
        return 0

    import logging
    logging.basicConfig(filename=config.local_dir() / "barrerapp.log", level=logging.INFO,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")
    log = logging.getLogger("barrerapp.shell")
    import pystray
    import webview

    from .. import perfil
    # a family copy never records which programs are in use (only the owner chose that)
    backend = backend_mod.Backend(collector=not args.no_collector and not perfil.FAMILIA).start()
    v2 = _start_v2(info, log)            # None if V2 cannot start: the classic view keeps working
    if v2:
        backend.httpd.hoy_app = v2["app"]
    holder = {}
    api = ShellApi(None)
    cw, ch = widget_state.COMPACT_SIZE
    ew, eh = widget_state.EXPANDED_SIZE
    transparent = _transparent_windows_patch()
    compact = webview.create_window("Toca", backend.url + "widget.html?shell=1", js_api=api, width=cw, height=ch,
                                    frameless=True, easy_drag=False, resizable=False, hidden=True,
                                    transparent=transparent, shadow=False, background_color=(v2 or {}).get("bg", "#050A07"))
    expanded = webview.create_window("Toca", backend.url + "?shell=1", js_api=api, width=ew, height=eh,
                                     frameless=True, easy_drag=False, min_size=widget_state.EXPANDED_MIN, hidden=True,
                                     transparent=transparent, shadow=False, background_color="#050A07")
    v2win = None
    if v2:
        # borderless like the widget (owner's request 2026-11-24): the page's bar moves it, its keys minimize,
        # maximize, go compact or close to the tray, and a corner grip resizes it
        v2win = webview.create_window("Toca", v2["url"] + "hoy", js_api=api, width=1280, height=860,
                                      min_size=V2_MIN, frameless=True, easy_drag=False, hidden=True,
                                      background_color=v2.get("bg", "#ECEEE9"))
    geometry = Win32Geometry()
    quitting = threading.Event()

    def run_js(win, script):
        def go():
            try:
                if win.events.loaded.wait(15):
                    win.evaluate_js(script)
            except Exception:
                log.exception("evaluate_js failed")
        threading.Thread(target=go, daemon=True).start()

    ctl = WidgetController(
        compact, expanded, geometry, autostart=autostart,
        refresh=lambda win: run_js(win, "window.shellRefresh && window.shellRefresh(); true"),
        navigate=lambda target: run_js(expanded, f"window.shellFocus && window.shellFocus({json.dumps(target)}); true"))
    api._ctl = ctl
    holder["ctl"] = ctl

    def on_closing():
        if quitting.is_set():
            return True
        ctl.hide()              # closing = back to the tray; backend and collector keep running
        return False

    def set_face(face):
        """One Barrerapp at a time (owner, 2026-11-25): Hoy or the reduced widget, and the last one used opens next time."""
        ctl.state["face"] = face
        ctl._save()

    def open_v2(target=None):
        if not v2win:
            return ctl.set_mode("expanded")
        ctl.hide()              # the reduced widget steps aside: never both at once
        set_face("hoy")
        v2win.show()
        v2win.restore()
        run_js(v2win, "window.focus(); window.refreshWidgetChanges?.(); true")
        if target:
            run_js(v2win, f"window.openFromWidget({json.dumps(target)}); true")

    def on_v2_closing():
        if quitting.is_set():
            return True
        v2win.hide()            # back to the tray, like the other windows
        return False

    v2_max = {"on": False}

    def v2_window(action, width=None, height=None):
        if action == "minimize":
            v2win.minimize()
        elif action == "maximize":
            v2win.restore() if v2_max["on"] else v2win.maximize()
            v2_max["on"] = not v2_max["on"]
        elif action == "close":
            v2win.hide()
        elif action == "compact":
            v2win.hide()
            ctl.set_mode("compact")
            set_face("widget")
        elif action == "resize" and width and height:
            if v2_max["on"]:
                return False
            geometry.resize(v2win, max(V2_MIN[0], int(width)), max(V2_MIN[1], int(height)))
        else:
            return False
        return {"maximized": v2_max["on"]}

    if v2win:
        v2win.events.closing += on_v2_closing
        api._open_v2 = open_v2
        api._v2_window = v2_window

        def v2_theme():
            from v2 import server as v2server
            return v2server.theme()
        api._theme = v2_theme

    def update(action):
        from .. import actualizar
        if not actualizar.can_update():
            return {"available": False, "enabled": False, "ok": False, "error": "Esta copia no se actualiza sola"}
        if action == "check":
            return actualizar.check()
        info = actualizar.check()
        if not info.get("available"):
            return {"ok": False, "error": "Ya tienes la última versión" if not info.get("error") else "No se pudo consultar GitHub"}
        actualizar.apply(info)
        log.info("updated to %s; restarting", info.get("latest"))
        _relaunch()                                    # the new version waits for this one to close
        threading.Timer(0.6, quit_app).start()
        return {"ok": True, "version": info.get("latest")}
    api._update = update

    save_timer = {}

    def on_moved(mode):
        def handler(*_):
            if not ctl.visible or ctl.mode != mode:
                return
            t = save_timer.get(mode)
            if t:
                t.cancel()
            save_timer[mode] = threading.Timer(0.4, ctl.settle, args=(mode,))   # debounce while dragging, then snap
            save_timer[mode].daemon = True
            save_timer[mode].start()
        return handler

    def quit_app(*_):
        if quitting.is_set():
            return
        quitting.set()
        try:
            ctl.quit()
        except Exception:
            log.exception("could not save widget state")
        tray.stop()
        for win in (expanded, compact) + ((v2win,) if v2win else ()):
            try:
                win.destroy()
            except Exception:
                log.exception("destroy failed")

    for mode, win in (("compact", compact), ("expanded", expanded)):
        win.events.closing += on_closing
        win.events.moved += on_moved(mode)
        win.events.resized += on_moved(mode)

    def shell_action(action, data):
        if action == "state":
            out = ctl.snapshot()
            out["windows"] = {m: geometry.info(w) for m, w in ctl.windows.items()}
            out["monitors"] = widget_state.monitors()
            return out
        if action == "show":
            ctl.show()
            if v2win:
                open_v2()
        elif action == "hide":
            ctl.hide()
        elif action in widget_state.MODES:
            ctl.set_mode(action, data.get("target"))
        elif action == "on_top":
            ctl.set_on_top(bool(data.get("value", not ctl.state["on_top"])))
        elif action == "fx":       # development: play a cinematic event (simulation, records nothing)
            kind = data.get("kind")
            if kind not in ("seal", "phase", "detect", "wake"):
                raise KeyError(kind)
            run_js(ctl.active(), f"window.devEvent && devEvent({json.dumps(kind)}); true")
        elif action == "lab":      # development: demo mode trigger in the expanded view (fictitious data only)
            name = str(data.get("name", ""))
            if not name.isidentifier():
                raise KeyError(name)
            ctl.set_mode("expanded")
            run_js(expanded, f"typeof Demo !== 'undefined' && Demo.trigger({json.dumps(name)}); true")
        else:
            raise KeyError(action)
        return ctl.snapshot()

    backend.app.on_shell = shell_action
    backend.app.on_quit = quit_app   # `pulso stop` / Detener.bat also closes the shell

    def watchdog():
        """External store: if it disappears, stop writing at once and come back in «no disponible» mode."""
        from .. import storage
        while not quitting.wait(20):
            ok, reason = storage.check(info["data"], info["pointer"]["store_id"])
            if not ok:
                log.error("storage lost while running: %s", reason)
                try:
                    backend.app.shutdown()
                except Exception:
                    log.exception("could not stop the backend cleanly")
                _relaunch()
                quit_app()
                return

    if info["mode"] == "external":
        threading.Thread(target=watchdog, daemon=True, name="storage-watchdog").start()

    def item(text, action, **kw):
        return pystray.MenuItem(text, lambda *_: action(), **kw)

    # a copy shared with someone else: only what they use (the widget and the classic view are the owner's tools)
    simple_menu = pystray.Menu(
        item("Abrir Toca", open_v2, default=True),
        item("Iniciar con Windows", ctl.toggle_autostart, checked=lambda _: autostart.is_enabled()),
        pystray.Menu.SEPARATOR,
        item("Salir", quit_app))
    tray = pystray.Icon("barrerapp", _icon_image(), "Toca", menu=simple_menu if perfil.FAMILIA and v2win else pystray.Menu(
        item("Abrir Toca (Hoy toca · Trabajo · Mis proyectos)", open_v2, default=True),
        item("Mostrar u ocultar el widget", ctl.toggle_visible),
        item("Vista clásica (V1)", lambda: ctl.set_mode("expanded")),
        pystray.Menu.SEPARATOR,
        item("Modo compacto", lambda: ctl.set_mode("compact"), radio=True,
             checked=lambda _: ctl.mode == "compact"),
        item("Modo expandido", lambda: ctl.set_mode("expanded"), radio=True,
             checked=lambda _: ctl.mode == "expanded"),
        item("Siempre encima", ctl.toggle_on_top, checked=lambda _: ctl.state["on_top"]),
        item("Iniciar con Windows", ctl.toggle_autostart, checked=lambda _: autostart.is_enabled()),
        pystray.Menu.SEPARATOR,
        item("Salir", quit_app)))
    ctl.on_change = lambda: tray.update_menu()

    def started():
        for win in (compact, expanded):
            win.events.before_show.wait(30)
        geometry.make_tool_window(compact)
        # Owner's decisions 2026-11-23/25: one Barrerapp at a time — the new design (Hoy · Trabajo · Mis proyectos,
        # borderless) or the reduced widget, whichever was used last; each one's key switches to the other.
        if args.autostart or v2win:
            ctl.state["mode"] = "compact"
        hoy_first = bool(v2win) and ctl.state.get("face", "hoy") == "hoy"
        ctl.start(show=not args.hidden and not hoy_first)
        if hoy_first and not args.hidden:
            open_v2()
        tray.run_detached()
        if args.smoke:
            smoke(args.smoke)

    def smoke(seconds):
        report = {"frozen": bool(getattr(sys, "frozen", False)), "data_dir": str(config.data_dir()),
                  "backend_port": backend.port, **_display_info()}
        try:
            report["compact_loaded"] = bool(compact.events.loaded.wait(30))
            report["seconds_to_widget"] = round(time.time() - START, 2)
            time.sleep(1.5)
            report["start_mode"] = ctl.mode
            report["startup_visible"] = geometry.info(compact)["visible"] or bool(v2win and geometry.info(v2win)["visible"])
            report["widget_rows"] = compact.evaluate_js("document.querySelectorAll('#projects .row').length")
            report["compact"] = geometry.info(compact)
            # both view priorities of the widget: projects (default) and tasks, then back
            views = {}
            for _ in range(2):
                compact.evaluate_js("document.getElementById('viewBtn').click()")
                time.sleep(1.0)
                v = compact.evaluate_js("document.getElementById('widget').classList.contains('view-tasks') ? 'tasks' : 'projects'")
                views[v] = {"project_rows": compact.evaluate_js("document.querySelectorAll('#projects .row').length"),
                            "task_list_visible": compact.evaluate_js("!document.getElementById('taskBox').hidden"),
                            "bars": compact.evaluate_js("document.querySelectorAll('#projects .pbar').length"),
                            "height": geometry.info(compact).get("rect")}
            report["widget_views"] = views
            ctl.set_mode("expanded")
            report["expanded_loaded"] = bool(expanded.events.loaded.wait(30))
            time.sleep(1)
            report["expanded_cards"] = expanded.evaluate_js("document.querySelectorAll('#projects .project').length")
            report["expanded"] = geometry.info(expanded)
            probe = ("(() => { const e = document.elementFromPoint(4, 4); const cs = (n) => getComputedStyle(n).backgroundColor;"
                     " return {corner: e ? e.tagName + '.' + e.className : null, html: cs(document.documentElement),"
                     " body: cs(document.body), fonts: document.fonts.check('16px \"Space Grotesk\"'),"
                     " emblems: document.querySelectorAll('.emblem svg').length}; })()")
            report["expanded_surface"] = expanded.evaluate_js(probe)
            report["widget_surface"] = compact.evaluate_js(probe)
            ctl.set_mode("compact")
            ctl.hide()
            report["hidden_ok"] = not geometry.info(compact)["visible"] and backend.alive()
            ctl.show()
            report["shown_again_ok"] = geometry.info(compact)["visible"]
            ctl.toggle_on_top()
            report["on_top_ok"] = geometry.info(compact)["topmost"] == ctl.state["on_top"]
            ctl.toggle_on_top()
            report["v2"] = {"url": v2["url"] if v2 else None, "error": None if v2 else "no arrancó"}
            if v2win:
                open_v2()
                report["v2"]["loaded"] = bool(v2win.events.loaded.wait(30))
                time.sleep(2.5)
                report["v2"]["hoy"] = v2win.evaluate_js("document.querySelector('#focus') ? document.querySelector('#focus').innerText.slice(0, 80) : null")
                report["v2"]["backlog_routines"] = v2win.evaluate_js("document.querySelectorAll('#backlog .rt').length")
                # Write fixtures only when the caller explicitly supplied a disposable test folder.
                smoke_task = False
                if args.data_dir:
                    import tempfile
                    temp_root = Path(os.environ.get("RUNNER_TEMP") or tempfile.gettempdir()).resolve()
                    smoke_task = (Path(args.data_dir).resolve() == temp_root / "widget-task-qa"
                                  and config.data_dir().resolve() == Path(args.data_dir).resolve())
                def wait_js(win, expression):
                    deadline = time.monotonic() + 15
                    while time.monotonic() < deadline:
                        if win.evaluate_js(expression):
                            return
                        time.sleep(0.2)
                    raise RuntimeError("Sin respuesta en el widget: " + expression)
                if smoke_task:
                    v2win.evaluate_js("document.querySelector('#add-title').value='Prueba del widget'; "
                                      "document.querySelector('#add').requestSubmit(); true")
                    wait_js(v2win, "S.st.today.some(t => t.title === 'Prueba del widget')")
                    v2win.evaluate_js("if (document.querySelector('#plan-review').open) document.querySelector('#review-later').click(); true")
                button = "document.querySelector('[data-win=compact]')"
                offer_matches = ("(() => { const b = document.querySelector('#upd-btn'); return !!b?.dataset.updateState "
                                 "&& (b.offsetWidth > 0) === (b.dataset.updateState === 'available'); })()")
                wait_js(v2win, offer_matches)
                if smoke_task:
                    original_update = api._update
                    check_offer = "window.dispatchEvent(new Event('pywebviewready')); true"
                    visible = "document.querySelector('#upd-btn').offsetWidth > 0"
                    try:
                        for available in (True, False):
                            info = {"enabled": True, "available": available, "current": "test", "latest": "test-nueva"}
                            api._update = lambda action: info if action == "check" else {"ok": False}
                            v2win.evaluate_js(check_offer)
                            wait_js(v2win, visible if available else "!(" + visible + ")")
                            if available:
                                report["update_button_visible"] = v2win.evaluate_js(visible)
                    finally:
                        api._update = original_update
                        v2win.evaluate_js(check_offer)
                report["compact_button_visible"] = v2win.evaluate_js(button + ".getBoundingClientRect().width > 0")
                v2win.evaluate_js(button + ".click(); true")
                deadline = time.monotonic() + 8
                while not geometry.info(compact)["visible"] and time.monotonic() < deadline:
                    time.sleep(0.1)
                report["entered_widget"] = geometry.info(compact)["visible"] and not geometry.info(v2win)["visible"]
                if smoke_task:
                    compact.evaluate_js("document.querySelector('#viewBtn [data-v=tasks]').click(); true")
                    control = "document.querySelector('button[aria-label=\"Completar Prueba del widget\"]')"
                    wait_js(compact, "!!" + control)
                    compact.evaluate_js(control + ".click(); true")
                    wait_js(compact, "document.querySelector('#taskFeedback').textContent.includes('Hecha')")
                    report["completed_in_widget"] = geometry.info(compact)["visible"] and not geometry.info(v2win)["visible"]
                compact.evaluate_js("document.querySelector('#expandBtn').click(); true")
                deadline = time.monotonic() + 8
                while not geometry.info(v2win)["visible"] and time.monotonic() < deadline:
                    time.sleep(0.1)
                report["returned_to_hoy"] = geometry.info(v2win)["visible"] and not geometry.info(compact)["visible"]
                if smoke_task:
                    wait_js(v2win, "S.st.done.some(t => t.title === 'Prueba del widget') && !S.st.today.some(t => t.title === 'Prueba del widget')")
                v2win.evaluate_js("setMode('mis')")
                time.sleep(2)
                report["v2"]["mis_projects"] = v2win.evaluate_js(
                    "[...document.querySelectorAll('#view-mis .gx-card .gx-title')].map(h => h.textContent)")
                v2win.evaluate_js("setMode('trabajo')")
                time.sleep(1.5)
                report["v2"]["trabajo_form"] = v2win.evaluate_js("!!document.querySelector('#view-trabajo #wk-add')")
                v2win.hide()
        except Exception as e:  # record, never hide failures
            report["error"] = repr(e)
        (config.local_dir() / "shell_smoke.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        time.sleep(max(0.0, seconds))
        quit_app()

    try:
        webview.start(started, gui="edgechromium", storage_path=str(config.local_dir() / "webview"),
                      private_mode=False)
    finally:
        quitting.set()
        try:
            tray.stop()
        except Exception:
            pass
        backend.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
