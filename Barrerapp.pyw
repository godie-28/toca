"""Double-clickable launcher for the Barrerapp desktop shell (no terminal)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pulso.desktop.shell import main  # noqa: E402

sys.exit(main())
