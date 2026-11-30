"""Pure session-tracking logic (no OS access, fully testable).

Input per sample: the foreground executable name and seconds since last input.
Output: app_session / idle events carrying ONLY the allowlisted friendly app name,
an approximate start and an approximate duration. The executable name of a
non-allowlisted app never leaves this object.
"""
from dataclasses import dataclass


@dataclass
class Event:
    type: str            # "app_session" | "idle"
    start: float
    duration: float
    app: str | None = None
    kind: str | None = None


class SessionTracker:
    def __init__(self, apps: dict, idle_after=300, chunk_seconds=600, min_session_seconds=20):
        self.apps = {k.lower(): v for k, v in apps.items()}
        self.idle_after = idle_after
        self.chunk = chunk_seconds
        self.min_session = min_session_seconds
        self.current = None      # (name, kind, start)
        self.idle_since = None

    def _resolve(self, exe):
        entry = self.apps.get((exe or "").lower())
        if not entry:
            return None
        return entry["name"], entry.get("kind")

    def _close(self, at, out):
        if self.current:
            name, kind, start = self.current
            dur = round(at - start)
            if dur >= self.min_session:
                out.append(Event("app_session", round(start), dur, name, kind))
            self.current = None

    def observe(self, now: float, exe: str | None, idle_seconds: float) -> list[Event]:
        out: list[Event] = []
        if idle_seconds >= self.idle_after:
            last_input = now - idle_seconds
            if self.idle_since is None:
                self._close(max(last_input, self.current[2]) if self.current else last_input, out)
                self.idle_since = last_input
            return out
        if self.idle_since is not None:
            out.append(Event("idle", round(self.idle_since), round(now - self.idle_since)))
            self.idle_since = None
        app = self._resolve(exe)
        if self.current and (app is None or app[0] != self.current[0]):
            self._close(now, out)
        elif self.current and now - self.current[2] >= self.chunk:
            self._close(now, out)  # flush long sessions in chunks so a crash loses little
        if app and not self.current:
            self.current = (app[0], app[1], now)
        return out

    def flush(self, now: float) -> list[Event]:
        out: list[Event] = []
        if self.idle_since is not None:
            out.append(Event("idle", round(self.idle_since), round(now - self.idle_since)))
            self.idle_since = None
        self._close(now, out)
        return out
