import sys
import unittest
from unittest.mock import patch

from pulso.desktop import autostart, shell


class DesktopRestartTest(unittest.TestCase):
    def test_restart_unpacks_its_own_bundle_and_only_waits_for_the_current_process(self):
        with patch.object(sys, "frozen", True, create=True), \
             patch.object(sys, "argv", ["Toca.exe", "--autostart", "--after-restart=12"]), \
             patch("os.getpid", return_value=34), patch("subprocess.Popen") as launch:
            shell._relaunch()
        args, kwargs = launch.call_args
        self.assertEqual(args[0], [sys.executable, "--autostart", "--after-restart=34"])
        self.assertEqual(kwargs["env"]["PYINSTALLER_RESET_ENVIRONMENT"], "1")

    def test_startup_tracks_the_current_copy_after_a_move(self):
        old = '"C:/Descargas/Toca.exe" --autostart'
        new = '"C:/Mis aplicaciones/Toca.exe" --autostart'
        with patch.object(autostart, "default_command", return_value=new), \
             patch.object(autostart, "current", side_effect=[old, new, None]):
            self.assertFalse(autostart.is_enabled())
            self.assertTrue(autostart.is_enabled())
            self.assertFalse(autostart.is_enabled())
