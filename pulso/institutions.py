"""Institutions behind each project, as declared by the owner. Never inferred.

An institution is the organisation a project belongs to (it drives the emblem in the UI). Only the owner's
declaration counts: a project without one shows «Institución no confirmada» and the neutral mark, never a
guessed institution. An approved institution may have no project: none is invented for it.

Two declaration layers, both the owner's:
- BY_SEED: the declaration of 2026-10-24 for the seed projects (code, reviewed);
- `institution_links` (migration v6, append-only): later declarations made in the expanded view. The latest row
  for a project wins; a row with institution_key NULL means «no confirmada» again. Uploading a badge never
  creates or assigns an institution.
"""
import re
import unicodedata

from . import perfil, timeutil

INSTITUTIONS = perfil.INSTITUTIONS        # the owner's declaration: pulso/perfil_dueno.py
SOURCE = perfil.INSTITUTIONS_SOURCE

BY_SEED = perfil.BY_SEED                  # seed_key → institution key (pulso/perfil_dueno.py)

UNCONFIRMED = {"key": None, "name": None, "label": "Institución no confirmada", "confirmed": False, "source": None}


def slug(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:48]


def _declared(conn) -> dict:
    """project_id → latest owner declaration row (key, name, created_at)."""
    if conn is None:
        return {}
    rows = conn.execute("SELECT project_id, institution_key, institution_name, created_at FROM institution_links "
                        "ORDER BY id").fetchall()
    return {r[0]: (r[1], r[2], r[3]) for r in rows}


def names(conn=None) -> dict:
    """Every institution the owner has named: the approved ones plus any declared later."""
    out = dict(INSTITUTIONS)
    if conn is not None:
        for key, name in conn.execute("SELECT institution_key, institution_name FROM institution_links "
                                      "WHERE institution_key IS NOT NULL ORDER BY id"):
            out.setdefault(key, name or key)
    return out


def for_project(project: dict, conn=None, declared=None) -> dict:
    declared = _declared(conn) if declared is None else declared
    if project.get("id") in declared:
        key, name, at = declared[project["id"]]
        if not key:
            return dict(UNCONFIRMED)
        return {"key": key, "name": name or names(conn).get(key, key), "label": name or names(conn).get(key, key),
                "confirmed": True, "source": "declarado por el dueño el " + timeutil.local_day(at)}
    key = BY_SEED.get(project.get("seed_key") or "")
    if not key:
        return dict(UNCONFIRMED)
    return {"key": key, "name": INSTITUTIONS[key], "label": INSTITUTIONS[key], "confirmed": True, "source": SOURCE}


def declare(conn, project_id: int, name: str | None) -> dict:
    """The owner says which institution a project belongs to (None/'' = not confirmed). Append-only."""
    name = (name or "").strip()[:80]
    if not name:
        key, label = None, None
    else:
        known = {v.lower(): k for k, v in names(conn).items()}
        key = known.get(name.lower()) or (name if name in names(conn) else slug(name))
        if not key:
            raise ValueError("Nombre de institución no válido")
        label = names(conn).get(key, name)
    conn.execute("INSERT INTO institution_links(project_id, institution_key, institution_name, created_at) "
                 "VALUES (?,?,?,?)", (project_id, key, label, timeutil.now()))
    conn.commit()
    return {"key": key, "name": label}


def members(conn, key: str, projects: list[dict]) -> list[int]:
    """Projects whose confirmed institution is `key` (for shared badges)."""
    declared = _declared(conn)
    return [p["id"] for p in projects if for_project(p, conn, declared).get("key") == key]
