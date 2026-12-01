"""The family widget uses the same local readings and preferences as on Windows."""
import json
import threading
from http.server import ThreadingHTTPServer

from pulso.server import Handler
from v2.server import theme


class WidgetHandler(Handler):
    app = None

    def _route(self, method, path, query, conn, tconn):
        if method == "GET" and path in ("/api/day", "/api/tasks", "/api/ui"):
            return super()._route(method, path, query, conn, tconn)
        if method == "POST" and path == "/api/ui":
            return super()._route(method, path, query, conn, tconn)
        raise KeyError(path)


def start_widget_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), WidgetHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class MacViews:
    def __init__(self):
        self._compact = False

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
