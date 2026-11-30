"""Ground truth layer: what the owner already knows about a project, with explicit provenance.

Source: pulso/data/project_ground_truth_seed.json, a literal transcription of
PROJECT_GROUND_TRUTH_SEED.md (tests check every text appears verbatim in that file).

Rules (AGENTS.md):
  * it is not demo data and it is not inference: it lives in its own table (`ground_truth`), is
    never written by the analyzer, and is never touched by reanalysis or recompute;
  * canonical project names are never changed; items attach to existing projects only (by seed_key,
    then by canonical name) and never create projects;
  * "unknown" stays unknown: such items keep the source's own note, nothing is filled in;
  * a newer version of the same source adds items and retires (never deletes) the ones it dropped;
  * ChatGPT evidence complements it (shown as a separate, inferred layer), never overwrites it.
"""
import json
from pathlib import Path

from . import db, identity, timeutil

SEED_FILE = Path(__file__).resolve().parent / "data" / "project_ground_truth_seed.json"
KINDS = ("subtitle", "status", "objective", "principle", "progress", "scope_change", "milestone_reached",
         "milestone_current", "milestone_next", "evidence", "risk", "confidence")
CERTAINTIES = ("confirmed", "probable", "provisional", "unknown")
LABELS = {
    "objective": "Objetivo", "status": "Estado documentado", "principle": "Principios confirmados",
    "milestone_reached": "Hitos alcanzados", "milestone_current": "Hito actual", "milestone_next": "Siguiente hito",
    "progress": "Progreso conseguido", "scope_change": "Cambios de alcance decididos", "evidence": "Evidencia conocida",
    "risk": "Riesgos abiertos", "confidence": "Confianza del ground truth", "subtitle": "Subtítulo",
}
# Fields the expanded view reports as unknown when the source says nothing about them.
CORE = ("objective", "milestone_reached", "milestone_current", "milestone_next", "progress", "scope_change")
SECTION_ORDER = ("objective", "milestone_reached", "milestone_current", "milestone_next", "progress",
                 "scope_change", "evidence", "principle", "risk")


def load_file(path: Path = SEED_FILE) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    for p in data["projects"]:
        for it in p["items"]:
            if it["kind"] not in KINDS or it["certainty"] not in CERTAINTIES or not it["text"].strip():
                raise ValueError(f"invalid ground truth item for {p['name']}: {it}")
    return data


def _resolve(conn, entry):
    row = None
    if entry.get("seed_key"):
        row = conn.execute("SELECT id, merged_into FROM projects WHERE seed_key=?", (entry["seed_key"],)).fetchone()
    if row is None:
        key = identity.canonical_key(entry["name"])
        for r in conn.execute("SELECT id, name, merged_into FROM projects WHERE is_demo=0 ORDER BY id"):
            if identity.canonical_key(r["name"]) == key:
                row = r
                break
    if row is None:
        return None
    pid, merged = row["id"], row["merged_into"]
    seen = set()
    while merged and merged not in seen:  # a merged project's knowledge follows it to the survivor
        seen.add(pid)
        pid = merged
        merged = conn.execute("SELECT merged_into FROM projects WHERE id=?", (pid,)).fetchone()[0]
    return pid


def apply(conn, data: dict) -> dict:
    """Idempotent import of one ground truth document. Returns counts."""
    ref, version, known_on = data["source_ref"], str(data["version"]), data["known_on"]
    now = timeutil.now()
    inserted, retired, missing = 0, 0, []
    for entry in data["projects"]:
        pid = _resolve(conn, entry)
        if pid is None:
            missing.append(entry["name"])
            continue
        keep = set()
        seqs = {}
        for it in entry["items"]:
            seq = seqs[it["kind"]] = seqs.get(it["kind"], 0) + 1
            keep.add((it["kind"], it["text"]))
            cur = conn.execute(
                "INSERT OR IGNORE INTO ground_truth(project_id, kind, text, seq, certainty, event_date, known_on, source, "
                "source_ref, source_version, imported_at) VALUES (?,?,?,?,?,?,?, 'ground_truth', ?,?,?)",
                (pid, it["kind"], it["text"], seq, it["certainty"], it.get("date"), known_on, ref, version, now))
            inserted += cur.rowcount
            if not cur.rowcount:   # same text already known: un-retire it if a later version brings it back
                conn.execute("UPDATE ground_truth SET retired_in=NULL WHERE project_id=? AND kind=? AND text=? "
                             "AND source_ref=?", (pid, it["kind"], it["text"], ref))
        for r in conn.execute("SELECT id, kind, text FROM ground_truth WHERE project_id=? AND source_ref=? "
                              "AND retired_in IS NULL", (pid, ref)).fetchall():
            if (r["kind"], r["text"]) not in keep:
                conn.execute("UPDATE ground_truth SET retired_in=? WHERE id=?", (version, r["id"]))
                retired += 1
    db.set_meta(conn, "ground_truth:" + ref, version)
    conn.commit()
    return {"source_ref": ref, "version": version, "inserted": inserted, "retired": retired, "missing_projects": missing}


def ensure(conn, path: Path = SEED_FILE) -> dict | None:
    """Apply the bundled seed once per version (startup)."""
    if not Path(path).is_file():
        return None
    data = load_file(path)
    if db.get_meta(conn, "ground_truth:" + data["source_ref"]) == str(data["version"]):
        return None
    return apply(conn, data)


def for_project(conn, pid) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT kind, text, seq, certainty, event_date, known_on, source, source_ref, source_version FROM ground_truth "
        "WHERE project_id=? AND retired_in IS NULL ORDER BY kind, seq", (pid,))]


def summary(items: list[dict]) -> dict | None:
    """Ground truth grouped for display: confirmed/probable/provisional sections + explicit unknowns."""
    if not items:
        return None
    by = {}
    for it in items:
        by.setdefault(it["kind"], []).append(it)
    known = lambda k: [i for i in by.get(k, []) if i["certainty"] != "unknown"]
    sections = [{"kind": k, "label": LABELS[k], "items": [{"text": i["text"], "certainty": i["certainty"]} for i in known(k)]}
                for k in SECTION_ORDER if known(k)]
    unknown = [{"kind": i["kind"], "label": LABELS[i["kind"]], "note": i["text"]}
               for k in KINDS for i in by.get(k, []) if i["certainty"] == "unknown"]
    for k in CORE:
        if k not in by:
            unknown.append({"kind": k, "label": LABELS[k], "note": "El ground truth no lo menciona."})
    if not any(i["event_date"] for i in items):
        unknown.append({"kind": "dates", "label": "Fechas de cada evento",
                        "note": f"El ground truth no las da; solo se sabe que era cierto al {items[0]['known_on']}."})
    sub = (known("subtitle") or [None])[0]
    conf = (known("confidence") or [None])[0]
    refs = sorted({(i["source_ref"], i["source_version"], i["known_on"]) for i in items})
    return {"subtitle": sub and {"text": sub["text"], "certainty": sub["certainty"]},
            "confidence": conf and conf["text"], "sections": sections, "unknown": unknown,
            "sources": [{"ref": r, "version": v, "known_on": k} for r, v, k in refs],
            "known_on": max(i["known_on"] for i in items)}
