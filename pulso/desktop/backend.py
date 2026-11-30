"""Hidden local backend for the desktop shell.

The existing HTTP backend runs inside the shell process on 127.0.0.1 with a random free port. The
owner never sees a URL or a browser: the shell's window is the only client. A per-data-folder
named mutex keeps a single instance; a second launch asks the first one to show its window.
"""
import ctypes
import hashlib
import json
import os
import sys
import threading
import urllib.request

from .. import bootstrap, config, db, tasks

ERROR_ALREADY_EXISTS = 183


class Backend:
    def __init__(self, collector: bool = True):
        self.collector = collector
        self.app = self.httpd = self.thread = None

    @property
    def port(self):
        return self.httpd.server_address[1] if self.httpd else None

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}/"

    def start(self):
        from ..server import make_server
        from .. import backup
        settings = config.load_settings()
        backup.recover_if_broken()          # a damaged database is set aside and replaced by the newest good backup
        conn, tconn = db.connect(), tasks.connect()
        try:
            bootstrap.startup(conn, tconn)
        finally:
            conn.close()
            tconn.close()
        self.app, self.httpd = make_server(settings, port=0)
        self.app.start_workers(collector=self.collector)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True, name="backend")
        self.thread.start()
        _state_file().write_text(json.dumps({"port": self.port, "pid": os.getpid()}), encoding="utf-8")
        return self

    def alive(self) -> bool:
        try:
            with urllib.request.urlopen(self.url + "api/status", timeout=3) as r:
                return r.status == 200
        except Exception:
            return False

    def stop(self):
        if self.app:
            self.app.shutdown()          # stops collector (flushing the current session) and workers
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
        if self.thread:
            self.thread.join(timeout=5)
        _state_file().unlink(missing_ok=True)


def _state_file():
    return config.local_dir() / "shell.json"


_mutex = None


def acquire_single_instance() -> bool:
    """True if this is the only shell for this data folder (Windows named mutex)."""
    global _mutex
    if sys.platform != "win32":
        return True
    name = "Local\\Barrerapp-" + hashlib.sha1(str(config.local_dir().resolve()).lower().encode()).hexdigest()[:16]
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    _mutex = kernel32.CreateMutexW(None, False, name)
    return ctypes.get_last_error() != ERROR_ALREADY_EXISTS


def ask_running_instance_to_show() -> bool:
    try:
        port = json.loads(_state_file().read_text(encoding="utf-8"))["port"]
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/shell/show", data=b"", method="POST",
                                     headers={"X-Pulso": "1"})
        urllib.request.urlopen(req, timeout=3).read()
        return True
    except Exception:
        return False
