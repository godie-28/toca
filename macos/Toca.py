"""Ventana nativa para la edición familiar de Toca."""
import logging
import os
import sys
import threading
import webbrowser
from pathlib import Path

RELEASES = "https://github.com/godie-28/toca/releases/latest"


def configure(root):
    data = root / "data"
    data.mkdir(parents=True, exist_ok=True)
    os.environ.update(BARRERAPP_EDICION="familia", BARRERAPP_LOCAL_ROOT=str(root),
                      BARRERAPP_REAL_DATA=str(data), PULSO_DATA_DIR=str(data), PULSO_LOCAL_DIR=str(data),
                      BARRERAPP_V2_HOME=str(root / "v2"), BARRERAPP_V2_CACHE=str(root / "v2"),
                      BARRERAPP_CONTROL_FILE=str(root / "BARRERAPP_CONTROL.md"))
    logging.basicConfig(filename=root / "Toca.log", level=logging.WARNING)


def main():
    import webview
    from webview.menu import Menu, MenuAction

    root = Path.home() / "Library" / "Application Support" / "Toca"
    testing = "--smoke-test" in sys.argv
    if testing:
        import tempfile
        test_home = Path(os.environ["TOCA_TEST_HOME"]).resolve()
        if not test_home.is_relative_to(Path(tempfile.gettempdir()).resolve()):
            raise ValueError("La prueba necesita una carpeta temporal.")
        root = test_home / "Toca"
    configure(root)
    from pulso import backup
    from v2 import server
    from compact import MacViews, start_widget_server

    backup.recover_if_broken()
    url, app, srv = server.start_background()
    stop = threading.Event()

    def backups():
        while not stop.is_set():
            try:
                backup.run()
            except Exception:
                logging.exception("Copia de seguridad")
            stop.wait(3600)

    worker = threading.Thread(target=backups, daemon=True)
    worker.start()
    widget_srv = start_widget_server(app)
    try:
        views = MacViews()
        window = webview.create_window("Toca", url, width=1000, height=720, min_size=(760, 560), js_api=views)
        widget = webview.create_window("Toca", f"http://127.0.0.1:{widget_srv.server_port}/widget.html?shell=1",
                                       js_api=views, width=360, height=240, min_size=(320, 150), hidden=True,
                                       frameless=True, easy_drag=False, transparent=True, resizable=False)
        views._main, views._widget = window, widget
        def close_other(other):
            if other in webview.windows:
                other.destroy()
        window.events.closed += lambda: close_other(widget)
        widget.events.closed += lambda: close_other(window)
        from login_item import configure_login
        menu = [Menu("Ayuda", [MenuAction("Descargar actualizaciones…", lambda: webbrowser.open(RELEASES)),
                               MenuAction("Abrir al iniciar sesión…", lambda: configure_login(window, root, manual=True))])]
        if testing:
            # CI runs this in two fresh processes against the same temporary store.
            from smoke_ui import exercise
            passed = []

            def check():
                try:
                    if "--verify-login-item" in sys.argv:
                        from smoke_ui import verify_login_item
                        verify_login_item()
                    exercise(window, widget, creating="--create-task" in sys.argv)
                    (root / "smoke-ok").touch()
                    passed.append(True)
                except Exception:
                    logging.exception("Prueba de la ventana")
                finally:
                    window.destroy()

            webview.start(check, gui="cocoa", menu=menu)
            return 0 if passed else 1
        webview.start(lambda: configure_login(window, root), gui="cocoa", menu=menu)
        return 0
    finally:
        widget_srv.shutdown()
        widget_srv.server_close()
        stop.set()
        worker.join()
        srv.shutdown()
        srv.server_close()
        app.ctl.close()
        app.store.close()
        app.journal.conn.close()


if __name__ == "__main__":
    sys.exit(main())
