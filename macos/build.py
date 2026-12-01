"""Compilar en macOS desde la raíz del repositorio: python macos/build.py."""
import os
import platform
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pulso.desktop.icono import image
from pulso.version import VERSION


def main():
    if sys.platform != "darwin":
        raise SystemExit("Compila este paquete en macOS.")
    os.chdir(ROOT)
    work = ROOT / "build" / "macos"
    work.mkdir(parents=True, exist_ok=True)
    icon = work / "Toca.icns"
    image(1024).save(icon)
    from PyInstaller.__main__ import run
    resources = ["v2/hoy/web", "v2/ui", "v2/depurador/web", "pulso/web/fonts", "pulso/web/iconos.js",
                 "pulso/web/emblems.js", "pulso/web/LICENCIA-iconos-lucide.txt"]
    resources.extend(f"pulso/web/{name}" for name in (
        "widget.html", "widget.css", "widget-light.css", "widget.js", "tokens.css", "bar.js",
        "fx.js", "toca-marca.svg", "toca.svg",
    ))
    flags = []
    for name in resources:
        path = ROOT / name
        dest = Path(name) if path.is_dir() else Path(name).parent
        flags.extend(["--add-data", f"{path}:{dest}"])
    run(["--noconfirm", "--clean", "--windowed", "--onedir", "--name", "Toca", "--icon", str(icon),
         "--osx-bundle-identifier", "com.github.godie-28.toca", "--paths", str(ROOT), "--specpath", str(work),
         "--hidden-import", "webview.platforms.cocoa", "--exclude-module", "pulso.perfil_dueno",
         *flags, str(ROOT / "macos" / "Toca.py")])
    bundle = ROOT / "dist" / "Toca.app"
    plist = bundle / "Contents" / "Info.plist"
    for key in ("CFBundleShortVersionString", "CFBundleVersion"):
        subprocess.run(["plutil", "-replace", key, "-string", VERSION, str(plist)], check=True)
    subprocess.run(["codesign", "--force", "--sign", "-", str(bundle)], check=True)
    subprocess.run(["codesign", "--verify", "--deep", "--strict", str(bundle)], check=True)
    archive = bundle.parent / f"Toca-macOS-{platform.machine()}.zip"
    subprocess.run(["ditto", "-c", "-k", "--keepParent", str(bundle), str(archive)], check=True)


if __name__ == "__main__":
    main()
