"""Install the built Toca (formerly Barrerapp) for everyday use (owner's request 2026-11-23).

    py -3 tools/install_desktop.py            (after tools/build_desktop.py)

Copies build/dist/Barrerapp to %LOCALAPPDATA%/Programs/Barrerapp (so later development builds never touch the copy in
use), points «Iniciar con Windows» (HKCU Run, value «Barrerapp», --autostart → opens Hoy) at the installed exe and adds
a Start menu shortcut. Data is not touched: it stays where the storage pointer says, and the
control file path comes from that pointer too. The previous installed copy is kept as Barrerapp.prev until the next
install. Close Barrerapp before running it.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SRC = ROOT / "build" / "dist" / "Toca"
DEST = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Toca"
START_MENU = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Toca.lnk"
# Before the rename to Toca (2026-11-30): its shortcut and start entry are replaced; the old program folder is left
# where it was (Programs/Barrerapp, no data in it) so nothing is deleted.
OLD_START_MENU = START_MENU.with_name("Barrerapp.lnk")


def running() -> bool:
    for name in ("Toca.exe", "Barrerapp.exe"):
        out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {name}", "/NH"], capture_output=True, text=True).stdout
        if name in out:
            return True
    return False


def main():
    exe_src = SRC / "Toca.exe"
    if not exe_src.is_file():
        sys.exit("No hay compilación: ejecuta antes tools/build_desktop.py")
    if running():
        sys.exit("Toca (o la antigua Barrerapp) está abierta: ciérrala (bandeja → Salir) y vuelve a ejecutar")
    prev = DEST.with_name("Toca.prev")
    if DEST.exists():
        if prev.exists():
            shutil.rmtree(prev)
        DEST.rename(prev)
    DEST.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(SRC, DEST)
    exe = DEST / "Toca.exe"

    from pulso.desktop import autostart
    from pulso import perfil
    cmd = autostart.enable(f'"{exe}" --autostart')
    autostart.disable(perfil.OLD_AUTOSTART_NAME)       # the entry from before the rename
    if OLD_START_MENU.exists():
        OLD_START_MENU.unlink()                          # a shortcut, not data

    START_MENU.parent.mkdir(parents=True, exist_ok=True)
    ps = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{START_MENU}');"
          f"$s.TargetPath='{exe}';$s.WorkingDirectory='{DEST}';$s.Description='Toca · Hoy toca';$s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)
    print(f"Instalada en {DEST}\nInicio con Windows: {cmd}\nAcceso en el menú Inicio: {START_MENU}")


if __name__ == "__main__":
    main()
