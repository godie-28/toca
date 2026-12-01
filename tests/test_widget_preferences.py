import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from pulso import ui_prefs


class WidgetPreferencesTest(unittest.TestCase):
    def test_opening_widget_and_switching_to_tasks_preserve_both_changes(self):
        changes = [{"wake_day": "2026-12-01"}, {"view": "tasks"}]
        ready = threading.Barrier(len(changes))

        def save(change):
            ready.wait(timeout=5)
            ui_prefs.update(change)

        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, PULSO_DATA_DIR=root):
            with ThreadPoolExecutor(max_workers=2) as pool:
                list(pool.map(save, changes))
            saved = ui_prefs.load()
            self.assertEqual(saved["view"], "tasks")
            self.assertEqual(saved["wake_day"], "2026-12-01")
