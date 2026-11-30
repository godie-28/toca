"""Build the Toca (formerly Barrerapp) desktop shell as a Windows app folder (PyInstaller, --onedir, no console).

Run with the desktop venv:
    .venv-desktop\\Scripts\\python tools\\build_desktop.py
Result: build\\dist\\Toca\\Toca.exe (no Python needed on the target machine; WebView2
runtime is part of Windows 10/11).
Folders the owner keeps next to the exe (KEEP, e.g. the approved emblem references in «emblemas») are moved
aside before PyInstaller replaces the app folder and put back afterwards.

Family edition (owner's request 2026-11-30): `tools\\build_desktop.py --familia` builds ONE file to share,
build\\familia\\Toca.exe (PyInstaller --onefile). It carries pulso/EDICION = «familia» and leaves out everything
of the owner: the module pulso.perfil_dueno, project_ground_truth_seed.json and pulso/web/emblems_dueno.js. It starts empty, keeps its data in
%LOCALAPPDATA%\\Toca and never records the computer's activity (pulso/perfil.py).
"""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
APP = ROOT / "build" / "dist" / "Toca"
KEEP = ("emblemas",)


def familia():
    """One file for the family: no owner profile, no owner data, marked as the family edition."""
    out = ROOT / "build" / "familia"
    work = ROOT / "build" / "work-familia"
    mark = work / "edicion"
    mark.mkdir(parents=True, exist_ok=True)
    (mark / "EDICION").write_text("familia", encoding="utf-8")
    # «Actualizar app»: the GitHub repository whose Releases this copy updates from (--repo usuario/repositorio)
    repo = next((a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--repo=")), None)
    if repo is None and "--repo" in sys.argv:
        i = sys.argv.index("--repo")
        repo = sys.argv[i + 1] if i + 1 < len(sys.argv) else None
    from pulso import actualizar
    from pulso.version import VERSION
    if repo and not actualizar.REPO_RE.match(repo):
        raise SystemExit(f"--repo debe ser usuario/repositorio (recibí «{repo}»)")
    (mark / "ACTUALIZACIONES").write_text(repo or "", encoding="utf-8")
    web = work / "web"                                   # the interface without the owner's private emblems
    shutil.rmtree(web, ignore_errors=True)
    shutil.copytree(ROOT / "pulso" / "web", web, ignore=shutil.ignore_patterns("emblems_dueno.js"))
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--onefile",
           "--name", "Toca", "--icon", str(_icon(work)),
           "--distpath", str(out), "--workpath", str(work), "--specpath", str(work),
           "--add-data", f"{mark / 'EDICION'};pulso",
           "--add-data", f"{mark / 'ACTUALIZACIONES'};pulso",
           "--add-data", f"{web};pulso/web",
           "--add-data", f"{ROOT / 'pulso' / 'data' / 'trajectory_fixtures_synthetic.json'};pulso/data",
           "--add-data", f"{ROOT / 'v2' / 'hoy' / 'web'};v2/hoy/web",
           "--add-data", f"{ROOT / 'v2' / 'ui'};v2/ui",
           "--add-data", f"{ROOT / 'v2' / 'depurador' / 'web'};v2/depurador/web",
           "--paths", str(ROOT),
           "--exclude-module", "pulso.perfil_dueno",          # never project_ground_truth_seed.json either
           "--hidden-import", "v2.server", "--hidden-import", "v2.app_api", "--hidden-import", "v2.control.sync",
           "--hidden-import", "v2.control.mdfile", "--hidden-import", "v2.hoy.store",
           "--hidden-import", "v2.depurador.engine", "--hidden-import", "v2.paths",
           "--hidden-import", "pystray._win32",
           str(ROOT / "Barrerapp.pyw")]
    subprocess.run(cmd, check=True, cwd=ROOT)
    exe = out / "Toca.exe"
    print(f"OK {exe} — {exe.stat().st_size / 1e6:.1f} MB (edición familia, un solo archivo, versión {VERSION})")
    print(f"Actualizaciones desde: github.com/{repo}/releases" if repo else
          "Sin --repo: esta copia NO buscará actualizaciones (añade --repo usuario/repositorio).")


def _icon(folder: Path) -> Path:
    """Toca's .ico, drawn from pulso/desktop/icono.py (nothing binary in the repository)."""
    from pulso.desktop import icono
    folder.mkdir(parents=True, exist_ok=True)
    return icono.ico(folder / "toca.ico")


def main():
    if "--familia" in sys.argv[1:]:
        return familia()
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--onedir",
           "--name", "Toca", "--icon", str(_icon(ROOT / "build" / "work")),
           "--distpath", str(ROOT / "build" / "dist"), "--workpath", str(ROOT / "build" / "work"),
           "--specpath", str(ROOT / "build"),
           "--add-data", f"{ROOT / 'pulso' / 'web'};pulso/web",
           "--add-data", f"{ROOT / 'pulso' / 'data'};pulso/data",
           "--add-data", f"{ROOT / 'v2' / 'hoy' / 'web'};v2/hoy/web",            # Barrerapp V2 inside the app
           "--add-data", f"{ROOT / 'v2' / 'ui'};v2/ui",
           "--add-data", f"{ROOT / 'v2' / 'depurador' / 'web'};v2/depurador/web",
           "--paths", str(ROOT),
           "--hidden-import", "v2.server", "--hidden-import", "v2.app_api", "--hidden-import", "v2.control.sync",
           "--hidden-import", "v2.control.mdfile", "--hidden-import", "v2.hoy.store",
           "--hidden-import", "v2.depurador.engine", "--hidden-import", "v2.paths",
           "--hidden-import", "pystray._win32",
           str(ROOT / "Barrerapp.pyw")]
    parked = ROOT / "build" / "_kept"
    shutil.rmtree(parked, ignore_errors=True)
    for name in KEEP:
        if (APP / name).exists():
            parked.mkdir(parents=True, exist_ok=True)
            shutil.move(str(APP / name), str(parked / name))
    try:
        subprocess.run(cmd, check=True, cwd=ROOT)
    finally:
        for name in KEEP:
            if (parked / name).exists():
                APP.mkdir(parents=True, exist_ok=True)
                shutil.move(str(parked / name), str(APP / name))
        shutil.rmtree(parked, ignore_errors=True)
    exe = APP / "Toca.exe"
    size = sum(f.stat().st_size for f in exe.parent.rglob("*") if f.is_file())
    print(f"OK {exe} — {size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
