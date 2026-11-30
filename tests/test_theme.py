"""Light / dark version (owner's request 2026-11-23): a screen preference in the local cache, never in the data store;
the page is served already themed; anything unknown falls back to light."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path


class ThemeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="theme-"))
        self.saved = os.environ.get("BARRERAPP_V2_CACHE")
        os.environ["BARRERAPP_V2_CACHE"] = str(self.tmp)

    def tearDown(self):
        if self.saved is None:
            os.environ.pop("BARRERAPP_V2_CACHE", None)
        else:
            os.environ["BARRERAPP_V2_CACHE"] = self.saved
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_theme_roundtrip_and_fallback(self):
        from v2 import server
        self.assertEqual(server.theme(), "light")
        self.assertEqual(server.set_theme("dark"), "dark")
        self.assertEqual(server.theme(), "dark")
        with self.assertRaises(ValueError):
            server.set_theme("rosa")
        (self.tmp / "ui.json").write_text("{roto", encoding="utf-8")
        self.assertEqual(server.theme(), "light")

    def test_page_carries_the_theme_hook_and_dark_sheet(self):
        root = Path(__file__).resolve().parents[1] / "v2" / "hoy" / "web"
        html = (root / "index.html").read_text(encoding="utf-8")
        self.assertIn('<html lang="es">', html)                 # the server injects data-theme here
        self.assertIn("theme-dark.css", html)
        self.assertIn('id="brand"', html)
        css = (root / "theme-dark.css").read_text(encoding="utf-8")
        self.assertNotIn("@import", css)


if __name__ == "__main__":
    unittest.main()
