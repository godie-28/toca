"""Stable project identity.

* canonical_key(name): order-insensitive key of a project name's distinctive words, ignoring
  generic words ("proyecto", "project", "app"...), accents, case and plural/stem variants, so
  "Huerta", "Proyecto Huerta" and "Huerta project" share one identity.
* aliases(conn, pid): every name the project has been known by — current name, previous names
  (renames) and names of candidates merged into it. Owner decisions therefore become durable
  identity evidence: a merged-away name keeps resolving to the surviving project.
"""
import re

from .textutil import normalize, stem

GENERIC = {"proyecto", "proyectos", "project", "projects", "proj", "app", "apps", "aplicacion", "the", "el",
           "la", "los", "las", "de", "del", "mi", "my", "un", "una", "nuevo", "nueva", "new"}


def words(name: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", normalize(name or ""))


def canonical_key(name: str) -> str:
    return " ".join(sorted({stem(w) for w in words(name) if w not in GENERIC and len(w) >= 2}))


def aliases(conn, pid: int) -> set[str]:
    names = set()
    r = conn.execute("SELECT name FROM projects WHERE id=?", (pid,)).fetchone()
    if r:
        names.add(r[0])
    for (detail,) in conn.execute("SELECT detail FROM project_log WHERE project_id=? AND action='renamed'", (pid,)):
        names.update(p.strip() for p in (detail or "").split("→") if p.strip())
    for (name,) in conn.execute("SELECT name FROM projects WHERE merged_into=?", (pid,)):
        names.add(name)
    for (value,) in conn.execute("SELECT value FROM project_facts WHERE project_id=? AND field='alias'", (pid,)):
        if value:
            names.add(value)
    return names


def identity_index(conn) -> dict[str, int]:
    """canonical key → project id, for every project that must not be duplicated (including rejected
    and deleted ones, so they are not re-proposed). Merged projects resolve to their target."""
    index = {}
    rows = conn.execute("SELECT id, status, merged_into FROM projects ORDER BY id").fetchall()
    merged = {r[0]: r[2] for r in rows if r[2]}
    for r in rows:
        pid = r[0]
        seen = set()
        while pid in merged and pid not in seen:
            seen.add(pid)
            pid = merged[pid]
        for n in aliases(conn, r[0]):
            key = canonical_key(n)
            if key:
                index.setdefault(key, pid)
    return index
