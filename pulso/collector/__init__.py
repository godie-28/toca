"""Local OS activity collector: allowlisted app name, approximate start/duration, idle periods. Nothing else."""
import logging
import sys
import threading
import time

from .. import db, signals
from .tracker import Event, SessionTracker

log = logging.getLogger("pulso.collector")


def store_event(conn, ev: Event, commit=True) -> bool:
    meta = {"app": ev.app}
    if ev.kind:
        meta["kind"] = ev.kind
    if ev.type == "idle":
        meta = {}
    return signals.record(conn, source="os", type=ev.type, ts=ev.start, duration_s=ev.duration,
                          dedup_parts=(ev.app or "", int(ev.start)), metadata=meta, commit=commit)


class CollectorThread(threading.Thread):
    def __init__(self, settings: dict, stop_event: threading.Event):
        super().__init__(daemon=True, name="collector")
        self.settings = settings
        self.stop_event = stop_event
        self.last_sample = None
        self.error = None

    def run(self):
        if sys.platform != "win32":
            self.error = "El recolector solo está implementado para Windows."
            return
        from . import windows
        tracker = SessionTracker(self.settings["apps"], self.settings["idle_after_seconds"],
                                 self.settings["chunk_seconds"], self.settings["min_session_seconds"])
        conn = db.connect()
        try:
            while not self.stop_event.is_set():
                try:
                    now = time.time()
                    for ev in tracker.observe(now, windows.foreground_exe(), windows.idle_seconds()):
                        store_event(conn, ev)
                    self.last_sample = now
                except Exception as e:  # never die silently; keep sampling
                    self.error = str(e)
                    log.exception("collector sample failed")
                self.stop_event.wait(self.settings["sample_seconds"])
        finally:
            for ev in tracker.flush(time.time()):
                store_event(conn, ev)
            conn.close()
