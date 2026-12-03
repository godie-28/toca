"""The family widget uses the same local readings and preferences as on Windows."""
import json
import platform
import re
import webbrowser
import threading
from http.server import ThreadingHTTPServer

from pulso.server import Handler
from v2.server import theme


class WidgetHandler(Handler):
    app = None

    def _route(self, method, path, query, conn, tconn):
        if method == "GET" and path in ("/api/day", "/api/tasks", "/api/ui", "/api/widget_tasks"):
            return super()._route(method, path, query, conn, tconn)
        if method == "POST" and (path == "/api/ui" or re.fullmatch(r"/api/tasks/[1-9][0-9]*/complete", path)):
            return super()._route(method, path, query, conn, tconn)
        raise KeyError(path)


def start_widget_server(app=None):
    server = ThreadingHTTPServer(("127.0.0.1", 0), WidgetHandler)
    server.hoy_app = app
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


FAMILY_REPO = "godie-28/toca"


class MacViews:
    def __init__(self):
        self._compact = False

    def update_check(self):
        from pulso import actualizar
        arch = platform.machine()
        if arch not in ("arm64", "x86_64"):
            return {"enabled": False, "available": False}
        name = f"Toca-macOS-{arch}.zip"
        info = actualizar.check(repository=FAMILY_REPO, asset_name=name)
        info["installer"] = "mac"
        if info["available"]:
            tag = "v" + info["latest"]
            expected = f"https://github.com/{FAMILY_REPO}/releases/download/{tag}/{name}"
            if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag) or info.get("url") != expected:
                info.update(available=False, error="La dirección de la descarga no coincide con la publicación.")
        return info

    def update_apply(self):
        info = self.update_check()
        if not info["available"]:
            return {"ok": False, "error": info.get("error", "No hay una descarga nueva para este Mac.")}
        if not webbrowser.open(info["url"]):
            return {"ok": False, "error": "No se pudo abrir el navegador."}
        return {"ok": True, "download_opened": True}

    def show_compact(self):
        self._compact = True
        self._widget.show()
        self._main.hide()
        self._widget.evaluate_js("window.shellRefresh(); true")

    def expand(self, target=None):
        self._compact = False
        self._main.show()
        self._widget.hide()
        if target:
            self._main.evaluate_js(f"window.openFromWidget({json.dumps(target)}); true")
        else:
            self._main.evaluate_js("window.refreshWidgetChanges?.(); true")

    def fit(self, height, width):
        self._widget.resize(440 if width == 440 else 360, max(150, min(760, int(height))))

    def toggle_on_top(self):
        self._widget.on_top = not self._widget.on_top
        return self.state()

    def state(self):
        return {"visible": self._compact, "mode": "compact" if self._compact else "expanded",
                "on_top": self._widget.on_top}

    def theme(self):
        return theme()

    def hide(self):
        self._widget.minimize()
