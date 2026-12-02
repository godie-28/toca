"""Configura el inicio por cuenta con el servicio nativo de macOS 13 o posterior."""
import logging
import sys
from pathlib import Path

TITLE = "Abrir Toca al iniciar sesión"
MANUAL = "En Ajustes del Sistema → General → Ítems de inicio, añade Toca a «Abrir al iniciar sesión»."


def configure_login(window, root, *, manual=False):
    marker = root / "inicio-de-sesion-elegido"
    if marker.exists() and not manual:
        return
    bundle = next((p for p in Path(sys.executable).resolve().parents if p.suffix == ".app"), None)
    if not bundle or bundle.parent not in (Path("/Applications"), Path.home() / "Applications"):
        if manual:
            window.create_confirmation_dialog(TITLE, "Mueve Toca.app a Aplicaciones y ábrela desde allí.")
        return
    try:
        from ServiceManagement import (SMAppService, SMAppServiceStatusEnabled,
                                       SMAppServiceStatusRequiresApproval)
        service = SMAppService.mainAppService()
        status = service.status()
        if status == SMAppServiceStatusEnabled:
            marker.touch()
            if manual:
                SMAppService.openSystemSettingsLoginItems()
            return
        if status != SMAppServiceStatusRequiresApproval:
            if not window.create_confirmation_dialog(TITLE, "¿Quieres que Toca se abra cada vez que entres en tu cuenta de Mac?"):
                marker.touch()
                return
            ok, error = service.registerAndReturnError_(None)
            status = service.status()
            if not ok and status not in (SMAppServiceStatusEnabled, SMAppServiceStatusRequiresApproval):
                raise RuntimeError(str(error))
        marker.touch()
        if status != SMAppServiceStatusEnabled:
            if window.create_confirmation_dialog(TITLE, "macOS necesita tu autorización. ¿Abrir los ajustes de inicio de sesión?"):
                SMAppService.openSystemSettingsLoginItems()
    except Exception:
        logging.exception("Inicio de sesión de macOS")
        marker.touch()
        window.create_confirmation_dialog(TITLE, MANUAL + " Puedes volver a intentarlo desde el menú Ayuda.")
