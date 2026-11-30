"""Privacy guarantees of the OS collector."""
import json
import re
import unittest
from pathlib import Path

from pulso import collector, signals
from pulso.collector.tracker import SessionTracker
from tests.helpers import TempDataTest

APPS = {"code.exe": {"name": "VS Code"}, "zoom.exe": {"name": "Zoom", "kind": "meeting"}}
COLLECTOR_DIR = Path(collector.__file__).parent


class TrackerTest(unittest.TestCase):
    def run_samples(self, samples, **kw):
        t = SessionTracker(APPS, idle_after=300, chunk_seconds=600, min_session_seconds=20, **kw)
        events = []
        for now, exe, idle in samples:
            events += t.observe(now, exe, idle)
        events += t.flush(samples[-1][0])
        return events

    def test_only_allowlisted_apps_are_emitted(self):
        events = self.run_samples([(0, "code.exe", 0), (100, "steam.exe", 0), (200, "spotify.exe", 0),
                                   (300, "code.exe", 0), (400, "code.exe", 0)])
        self.assertEqual([(e.app, e.duration) for e in events], [("VS Code", 100), ("VS Code", 100)])
        dumped = json.dumps([e.__dict__ for e in events])
        self.assertNotIn("steam", dumped)
        self.assertNotIn("spotify", dumped)

    def test_event_fields_are_minimal(self):
        events = self.run_samples([(0, "zoom.exe", 0), (120, None, 0)])
        self.assertEqual(set(events[0].__dict__), {"type", "start", "duration", "app", "kind"})

    def test_idle_closes_session_at_last_input(self):
        events = self.run_samples([(0, "code.exe", 0), (100, "code.exe", 0), (500, "code.exe", 400),
                                   (900, "code.exe", 0)])
        self.assertEqual(events[0].type, "app_session")
        self.assertEqual((events[0].start, events[0].duration), (0, 100))
        self.assertEqual(events[1].type, "idle")

    def test_long_sessions_are_chunked(self):
        samples = [(i, "code.exe", 0) for i in range(0, 1300, 100)]
        events = self.run_samples(samples)
        self.assertTrue(len(events) >= 2)
        self.assertTrue(all(e.duration <= 600 for e in events))


class StorageGuardTest(TempDataTest):
    def test_os_signals_reject_any_extra_metadata(self):
        for meta in ({"app": "Chrome", "title": "x"}, {"app": "Chrome", "url": "x"}, {"window": "x"}):
            with self.assertRaises(signals.PrivacyError):
                signals.record(self.conn, source="os", type="app_session", ts=1, dedup_parts=(1,), metadata=meta)
        with self.assertRaises(signals.PrivacyError):
            signals.record(self.conn, source="os", type="app_session", ts=1, dedup_parts=(1,),
                           metadata={"app": "Chrome"}, reference="https://example.com")
        with self.assertRaises(signals.PrivacyError):
            signals.record(self.conn, source="os", type="keystrokes", ts=1, dedup_parts=(1,), metadata={})

    def test_store_event_persists_only_app_and_times(self):
        from pulso.collector.tracker import Event
        collector.store_event(self.conn, Event("app_session", 100, 60, "VS Code", None))
        row = dict(self.conn.execute("SELECT * FROM signals").fetchone())
        self.assertEqual(json.loads(row["metadata"]), {"app": "VS Code"})
        self.assertIsNone(row["reference"])
        self.assertEqual((row["ts"], row["duration_s"]), (100, 60))


class SourceCodeAuditTest(unittest.TestCase):
    FORBIDDEN = [
        r"GetWindowText", r"GetClipboard", r"OpenClipboard", r"SetWindowsHookEx", r"GetAsyncKeyState",
        r"GetKeyState", r"BitBlt", r"PrintWindow", r"GetDC\b", r"ImageGrab", r"mss\b", r"pytesseract",
        r"pyautogui", r"pynput", r"keyboard\b", r"win32clipboard", r"GetWindowModuleFileName", r"UIAutomation",
        r"sqlite.*History", r"places\.sqlite",
    ]

    def test_collector_never_uses_forbidden_apis(self):
        for f in COLLECTOR_DIR.glob("*.py"):
            code = "\n".join(l for l in f.read_text(encoding="utf-8").splitlines() if not l.strip().startswith("#"))
            code = re.sub(r'"""[\s\S]*?"""', "", code)
            for pat in self.FORBIDDEN:
                self.assertIsNone(re.search(pat, code), f"{f.name} uses forbidden API {pat}")

    def test_no_other_module_touches_screen_keyboard_or_browsers(self):
        pkg = COLLECTOR_DIR.parent
        for f in pkg.rglob("*.py"):
            code = re.sub(r'"""[\s\S]*?"""', "", f.read_text(encoding="utf-8"))
            for pat in self.FORBIDDEN:
                self.assertIsNone(re.search(pat, code), f"{f.name} uses forbidden API {pat}")


if __name__ == "__main__":
    unittest.main()
