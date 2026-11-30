"""QA launcher for Barrerapp V2: the same server and screens over a throwaway copy of the real store
(%LOCALAPPDATA%/Barrerapp/v2-sandbox/qa): its own pulso.db / tasks.db copies, its own depurador journal and its own
copy of the control file, so testing never writes to the owner's data or files.

Usage: py -3 tools/v2/serve_qa.py [port] [--fresh] [--sandbox]
    --fresh     copy the real store again (discarding the previous QA copy)
    --sandbox   the earlier prototype mode (Hoy over the sandbox, with scenarios)
"""
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = Path(os.environ["LOCALAPPDATA"]) / "Barrerapp" / "v2-sandbox" / "qa"
os.environ.setdefault("BARRERAPP_V2_HOME", str(QA))
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))

from pulso import storage  # noqa: E402
from v2 import paths  # noqa: E402

args = [a for a in sys.argv[1:] if not a.startswith("--")]
data = QA / "data"
if "--fresh" in sys.argv and data.exists():
    shutil.rmtree(data)
if not (data / "pulso.db").is_file():
    real = storage.resolve()
    if not real["available"]:
        raise SystemExit("Almacenamiento no disponible: " + real["reason"])
    for name in ("pulso.db", "tasks.db", "evidence.db", "control.db"):
        if (Path(real["data"]) / name).is_file():
            paths.copy_db(Path(real["data"]) / name, data / name)
    src = ROOT / "config" / "BARRERAPP_CONTROL.md"
    if src.is_file():
        shutil.copy2(src, QA / "BARRERAPP_CONTROL.md")
    journal = Path(real["data"]).parent / "v2" / "depurador.db"
    if journal.is_file() and not (QA / "depurador.db").exists():
        paths.copy_db(journal, QA / "depurador.db")
    for n in ("notas_claude.json", "propuestas_claude.json"):
        if (Path(real["data"]).parent / "v2" / n).is_file() and not (QA / n).exists():
            shutil.copy2(Path(real["data"]).parent / "v2" / n, QA / n)
os.environ["BARRERAPP_REAL_DATA"] = str(data)
os.environ["BARRERAPP_CONTROL_FILE"] = str(QA / "BARRERAPP_CONTROL.md")

from v2.server import serve  # noqa: E402

serve(int(args[0]) if args else 8791, open_browser=False, sandbox="--sandbox" in sys.argv)
