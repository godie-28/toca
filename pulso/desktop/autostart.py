"""Per-user auto-start through HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run.

No admin rights; visible and removable in Windows Settings → Apps → Startup. The shell starts
with --autostart: the compact widget plus Hoy (V2, borderless like the widget). Never a browser.
"""
import sys
from pathlib import Path

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
from .. import perfil

VALUE_NAME = perfil.AUTOSTART_NAME   # «Toca», or «Toca (familia)» for a shared copy


def default_command() -> str:
    if getattr(sys, "frozen", False):  # packaged executable
        return f'"{sys.executable}" --autostart'
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    launcher = Path(__file__).resolve().parents[2] / "Barrerapp.pyw"
    return f'"{pythonw}" "{launcher}" --autostart'


def _winreg():
    import winreg  # Windows only
    return winreg


def enable(command: str | None = None, name: str = VALUE_NAME) -> str:
    winreg = _winreg()
    command = command or default_command()
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        winreg.SetValueEx(k, name, 0, winreg.REG_SZ, command)
    return command


def disable(name: str = VALUE_NAME) -> None:
    winreg = _winreg()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, name)
    except FileNotFoundError:
        pass


def current(name: str = VALUE_NAME) -> str | None:
    winreg = _winreg()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return winreg.QueryValueEx(k, name)[0]
    except FileNotFoundError:
        return None


def is_enabled(name: str = VALUE_NAME) -> bool:
    # A portable copy may have been moved since the startup entry was created.
    return (current(name) or "").casefold() == default_command().casefold()
