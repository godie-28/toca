"""Whose Barrerapp this is: the owner's (personal) or a copy shared with someone else (familia).

* personal  the owner's app: pulso/perfil_dueno.py brings his projects, institutions, workplaces and routines.
* familia   a copy to share (tools/build_desktop.py --familia): starts empty, keeps its data in its own folder
            (%LOCALAPPDATA%/Barrerapp Familia), never records the computer's activity and shows nothing of the owner.

The edition comes from BARRERAPP_EDICION (familia | personal), else from the file pulso/EDICION that the family
build bundles, else «personal». Without perfil_dueno.py (the public copy) every list below is empty: a clean start.
"""
import os
from pathlib import Path


def _edicion() -> str:
    e = (os.environ.get("BARRERAPP_EDICION") or "").strip().lower()
    if not e:
        try:
            e = Path(__file__).with_name("EDICION").read_text(encoding="utf-8").strip().lower()
        except OSError:
            e = ""
    return "familia" if e == "familia" else "personal"


EDICION = _edicion()
FAMILIA = EDICION == "familia"

_d = None
if not FAMILIA:
    try:
        from . import perfil_dueno as _d
    except ImportError:          # public copy: no owner profile
        _d = None
DUENO = _d is not None
# Plain mode (family look: plain words, «Nuevo proyecto», no Trabajo): always in a shared copy; in the owner's copy
# when his profile asks for it (MODO_SENCILLO, his decision of 2026-11-30). His data and tools stay the same.
SENCILLO = not DUENO or bool(getattr(_d, "MODO_SENCILLO", False))

SEEDS = list(getattr(_d, "SEEDS", []))
SIX = list(getattr(_d, "SIX", []))
INSTITUTIONS = dict(getattr(_d, "INSTITUTIONS", {}))
INSTITUTIONS_SOURCE = getattr(_d, "INSTITUTIONS_SOURCE", "declarado por el dueño")
BY_SEED = dict(getattr(_d, "BY_SEED", {}))
WORK_LABELS = tuple(getattr(_d, "WORK_LABELS", ()))
WORK_LABEL_ENTITY = dict(getattr(_d, "WORK_LABEL_ENTITY", {}))
ROUTINES = tuple(getattr(_d, "ROUTINES", ()))
ANCHORS = list(getattr(_d, "ANCHORS", []))
REPOS = dict(getattr(_d, "REPOS", {}))
SUPERSEDES = dict(getattr(_d, "SUPERSEDES", {}))
ACCENTS = dict(getattr(_d, "ACCENTS", {}))
ROUTINE_ICONS = dict(getattr(_d, "ROUTINE_ICONS", {}))
DEPURADOR_INSTITUTIONS = dict(getattr(_d, "DEPURADOR_INSTITUTIONS", {}))

# The app's name (owner, 2026-11-30: Barrerapp → «Toca»; Hoy → «Hoy toca»).
APP_NAME = "Toca"
# Per-user data folder. The owner's keeps its old name «Barrerapp» (his history and pointers live there: never moved);
# a family copy, first shipped as Toca, uses «Toca». A family copy never touches the owner's.
APP_DIR = "Toca" if FAMILIA else "Barrerapp"
# «Start with Windows» entry (what Windows shows in its startup list).
AUTOSTART_NAME = "Toca (familia)" if FAMILIA else "Toca"
OLD_AUTOSTART_NAME = "Barrerapp"     # the owner's entry before the rename: the installer removes it
