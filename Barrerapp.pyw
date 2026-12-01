"""Double-clickable launcher for the Barrerapp desktop shell (no terminal)."""
import sys
import os
import subprocess
from pathlib import Path

# Versions 1.1.0 and 1.1.1 restart the new executable as a worker of the old
# PyInstaller bundle. Start an independent instance before the old DLLs disappear.
if getattr(sys, "frozen", False) and any(a.startswith("--wait-pid=") for a in sys.argv[1:]):
    args = [a.replace("--wait-pid=", "--after-restart=", 1) if a.startswith("--wait-pid=") else a
            for a in sys.argv[1:]]
    subprocess.Popen([sys.executable, *args], env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"},
                     close_fds=True)
    sys.exit(0)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pulso.desktop.shell import main  # noqa: E402

sys.exit(main())
