"""Elección de descarga y de inicio de sesión en la edición pública para Mac."""
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from macos import login_item
from macos.compact import MacViews
from pulso import actualizar


class Descargas(unittest.TestCase):
    def test_cada_mac_abre_su_zip(self):
        for arch in ("arm64", "x86_64"):
            with self.subTest(arch=arch), patch("macos.compact.platform.machine", return_value=arch):
                base = "https://github.com/godie-28/toca/releases/download/v9.0.0/"
                names = ["Toca.exe", "Toca-macOS-arm64.zip", "Toca-macOS-x86_64.zip"]
                assets = [{"name": n, "browser_download_url": base + n} for n in names]
                release = {"tag_name": "v9.0.0", "assets": assets}
                def fetch(*args):
                    return io.BytesIO(json.dumps(release).encode())
                with patch.object(actualizar, "_get", fetch), patch("macos.compact.webbrowser.open", return_value=True) as browser:
                    self.assertTrue(MacViews().update_apply()["ok"])
                    browser.assert_called_once_with(base + f"Toca-macOS-{arch}.zip")
                    assets[1 if arch == "arm64" else 2]["browser_download_url"] = "https://example.com/Toca.zip"
                    self.assertFalse(MacViews().update_apply()["ok"])
                    browser.assert_called_once()


class InicioDeSesion(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.window = Mock()
        self.framework = Mock(SMAppServiceStatusEnabled=1, SMAppServiceStatusRequiresApproval=2)
        self.service = self.framework.SMAppService.mainAppService.return_value
        for binding in (patch.dict(sys.modules, {"ServiceManagement": self.framework}),
                        patch.object(sys, "executable", str(Path.home() / "Applications/Toca.app/Contents/MacOS/Toca"))):
            binding.start()
            self.addCleanup(binding.stop)

    def test_aceptar_y_respetar_si_luego_se_desactiva(self):
        self.window.create_confirmation_dialog.return_value = True
        self.service.status.side_effect = [0, 1, 0]
        self.service.registerAndReturnError_.return_value = (True, None)
        login_item.configure_login(self.window, self.root)
        login_item.configure_login(self.window, self.root)
        self.service.registerAndReturnError_.assert_called_once_with(None)
        self.window.create_confirmation_dialog.assert_called_once()

    def test_rechazar_y_revisar_solo_desde_el_menu(self):
        self.service.status.return_value = 0
        self.window.create_confirmation_dialog.return_value = False
        login_item.configure_login(self.window, self.root)
        login_item.configure_login(self.window, self.root)
        self.window.create_confirmation_dialog.assert_called_once()
        login_item.configure_login(self.window, self.root, manual=True)
        self.assertEqual(self.window.create_confirmation_dialog.call_count, 2)
        self.service.registerAndReturnError_.assert_not_called()

    def test_aprobacion_pendiente_abre_ajustes(self):
        self.service.status.return_value = 2
        self.window.create_confirmation_dialog.return_value = True
        login_item.configure_login(self.window, self.root)
        self.framework.SMAppService.openSystemSettingsLoginItems.assert_called_once()
        self.service.registerAndReturnError_.assert_not_called()

    def test_no_registra_desde_descargas(self):
        with patch.object(sys, "executable", str(self.root / "Toca.app/Contents/MacOS/Toca")):
            login_item.configure_login(self.window, self.root)
        self.service.registerAndReturnError_.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])
