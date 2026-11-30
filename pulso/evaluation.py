"""Semantic evaluation harness.

Runs the current analyzer over one or more SourceBatches in an isolated temporary database (a
copy of the canonical one if requested, otherwise only the seed projects) and returns *candidate
interpretations* — never mutating canonical projects. Optionally compares them with an owner
ground-truth file (ground_truth/schema.json).

Interpretation kinds:
  known_project_match, new_project_candidate, non_project_activity, possible_progress,
  possible_blocker, possible_milestone, possible_scope_change, ambiguous
Each one carries: confidence, reason, evidence reference (conversation id, url, day, sentence),
source id, analyzer id and evaluator version.

Confidence model (heuristic, documented in archivo/fases-anteriores/SEMANTIC_SPIKE_REPORT.md):
  association: owner link 1.0 · name mention 0.85 · same identity 0.7 · cluster 0.6 · similarity ≤0.8
  progress: 0.45 base, +0.2 confirmed milestone, +0.1 strong verification marker, cap 0.9
  blocker 0.6 · scope change 0.55 (+0.1 when stated as a decision) · milestone proposal 0.5 ·
  milestone-reached statement 0.5 · progress claim not tied to the milestone → ambiguous 0.3
"""
import json
import shutil
import sqlite3
import tempfile
from collections import Counter
from datetime import date
from pathlib import Path

from . import classify, context, db, discovery, identity, ingest, projects, seeds, timeutil

EVALUATOR_VERSION = "eval-1"
STRONG_MARKERS = ("verific", "funciona", "termin", "complet", "entreg", "aprob", "publica", "lanz", "implement")
LIVE_KINDS = {"active", "waiting", "paused", "closed"}


def _clip_conf(x):
    return round(max(0.0, min(0.95, x)), 2)


def _base(kind, conf, reason, **kw):
    return {"kind": kind, "confidence": _clip_conf(conf), "reason": reason,
            "analyzer": ingest.ANALYZER_ID, "evaluator": EVALUATOR_VERSION, **kw}


def _ref(item, sentence=None):
    return {"conversation_id": item["conversation_id"], "url": item["reference"], "day": item["day"],
            "title": item["features"]["title"], "sentence": sentence,
            "source_id": (item["features"].get("provenance") or {}).get("source_id")}


def interpretations(conn) -> list[dict]:
    out = []
    convs = discovery.conversation_index(conn)
    link_rows = {}
    for r in conn.execute("SELECT conversation_id, project_id, source, method, confidence FROM conversation_links ORDER BY id"):
        link_rows[r[0]] = dict(r)
    resolved = projects.links(conn)
    by_id = {p["id"]: p for p in projects.list_projects(conn)}

    for cid, c in sorted(convs.items(), key=lambda kv: kv[1]["first_ts"]):
        pid = resolved.get(cid, (None, None))[0]
        p = by_id.get(pid)
        lr = link_rows.get(cid, {})
        ref = {"conversation_id": cid, "title": c["title"], "days": sorted(c["days"])}
        method = lr.get("method") or lr.get("source")
        if p and p["status"] in LIVE_KINDS:
            out.append(_base("known_project_match", lr.get("confidence") or 0.6,
                             f"asociada por {method}", project=p["name"], project_id=pid, evidence=ref))
        elif p and p["status"] == "candidate":
            out.append(_base("new_project_candidate", lr.get("confidence") or 0.6,
                             f"agrupada en candidato ({p['suggestion']})", project=p["name"], project_id=pid,
                             evidence=ref))
        elif p and p["status"] in ("not_project", "discarded"):
            out.append(_base("non_project_activity", lr.get("confidence") or 0.6,
                             "tema recurrente sin intención de proyecto", project=p["name"], project_id=pid,
                             evidence=ref))
        elif sum(c["keywords"].values()) >= 3:
            out.append(_base("non_project_activity", 0.4, "conversación puntual sin continuidad ni intención",
                             project=None, project_id=None, evidence=ref))
        else:
            out.append(_base("ambiguous", 0.2, "muy poco contenido para interpretar", project=None,
                             project_id=None, evidence=ref))

    start, _ = timeutil.day_bounds("1970-01-02")
    items = classify.load_items(conn, start, 1e12)
    for p in by_id.values():
        if p["status"] not in LIVE_KINDS | {"candidate"}:
            continue
        p_items = [i for i in items if i["project_id"] == p["id"]]
        if not p_items:
            continue
        ctx = context.infer(conn, p, p_items)
        ms = ctx["milestone"]
        if ms["value"]:
            out.append(_base("possible_milestone", 0.9 if ms["status"] == "confirmed" else 0.5,
                             f"hito {'confirmado' if ms['status'] == 'confirmed' else 'propuesto'} (siguiente estado)",
                             project=p["name"], project_id=p["id"], milestone=ms["value"], stage="next",
                             evidence={**(ms.get("source") or {}), "sentence": (ms.get("source") or {}).get("text")}))
        mterms = classify.milestone_terms(ms["value"], ctx["criterion"]["value"])
        for it in p_items:
            ev = classify.item_events(it, mterms)
            for s in ev["progress"]:
                conf = 0.45 + (0.2 if ms["status"] == "confirmed" else 0) + \
                    (0.1 if any(m in s.get("marker", "") for m in STRONG_MARKERS) else 0)
                out.append(_base("possible_progress", conf, f"afirmación del usuario ({s.get('marker')}) ligada al hito",
                                 project=p["name"], project_id=p["id"], evidence=_ref(it, s["text"])))
            for s in ev["claims"]:
                out.append(_base("ambiguous", 0.3, "afirma avance pero no se relaciona con el hito",
                                 project=p["name"], project_id=p["id"], subtype="progress_claim",
                                 evidence=_ref(it, s["text"])))
            for s in ev["blockers"]:
                out.append(_base("possible_blocker", 0.6, f"el usuario expresa bloqueo ({s.get('marker')})",
                                 project=p["name"], project_id=p["id"], evidence=_ref(it, s["text"])))
            decided = {d["text"] for d in ev["decision"]}
            for kind, direction in (("scope_increase", "increase"), ("scope_reduction", "reduction")):
                for s in ev[kind]:
                    out.append(_base("possible_scope_change", 0.55 + (0.1 if s["text"] in decided else 0),
                                     "compromiso explícito de cambiar el alcance", project=p["name"],
                                     project_id=p["id"], direction=direction, evidence=_ref(it, s["text"])))
            for s in ev["milestone_signal"]:
                out.append(_base("possible_milestone", 0.5, "el usuario afirma haber alcanzado un hito",
                                 project=p["name"], project_id=p["id"], stage="reached",
                                 evidence=_ref(it, s["text"])))
    return out


# ---- ground truth comparison ------------------------------------------------------------------

def _gt_keys(gp):
    return {identity.canonical_key(n) for n in [gp["name"]] + list(gp.get("aliases", []))}


def _near(day_a, day_b, tol):
    try:
        return abs((date.fromisoformat(day_a) - date.fromisoformat(day_b[:10])).days) <= tol
    except (TypeError, ValueError):
        return False


def compare(interps: list[dict], gt: dict, tolerance_days: int = 3) -> dict:
    proj_names = {}
    for i in interps:
        if i.get("project"):
            proj_names.setdefault(identity.canonical_key(i["project"]), i["project"])
    linked = {identity.canonical_key(i["project"]) for i in interps
              if i["kind"] in ("known_project_match", "new_project_candidate") and i.get("project")}
    candidates = {identity.canonical_key(i["project"]) for i in interps if i["kind"] == "new_project_candidate"}
    gt_projects = gt.get("projects", [])
    gt_all_keys = set().union(*[_gt_keys(g) for g in gt_projects]) if gt_projects else set()
    non_projects = {identity.canonical_key(n) for n in gt.get("non_projects", [])}
    detected = [g["name"] for g in gt_projects if _gt_keys(g) & linked]
    missed = [g["name"] for g in gt_projects if not (_gt_keys(g) & linked)]
    false_candidates = sorted(proj_names[k] for k in candidates if k not in gt_all_keys)
    candidates_that_are_non_projects = sorted(proj_names[k] for k in candidates if k in non_projects)

    def recall(kind, gt_field, filt=lambda e: True):
        rows = []
        for g in gt_projects:
            keys = _gt_keys(g)
            mine = [i for i in interps if i["kind"] == kind and i.get("project")
                    and identity.canonical_key(i["project"]) in keys and filt(i)]
            for e in g.get(gt_field, []):
                in_chat = str(e.get("in_chatgpt", "yes")).lower() in ("yes", "both", "true", "si", "sí")
                hit = any(_near((m.get("evidence") or {}).get("day"), e.get("date", ""), tolerance_days) for m in mine)
                rows.append({"project": g["name"], "date": e.get("date"), "what": e.get("what") or e.get("title"),
                             "in_chatgpt": in_chat, "detected": hit})
        traced = [r for r in rows if r["in_chatgpt"]]
        return {"events": len(rows), "with_chatgpt_trace": len(traced),
                "trace_share": round(len(traced) / len(rows), 2) if rows else None,
                "detected": sum(r["detected"] for r in traced),
                "recall_on_traced": round(sum(r["detected"] for r in traced) / len(traced), 2) if traced else None,
                "rows": rows}

    def precision(kind, gt_field):
        mine = [i for i in interps if i["kind"] == kind and i.get("project")]
        good = 0
        for i in mine:
            k = identity.canonical_key(i["project"])
            g = next((g for g in gt_projects if k in _gt_keys(g)), None)
            if g and any(_near((i.get("evidence") or {}).get("day"), e.get("date", ""), tolerance_days)
                         for e in g.get(gt_field, [])):
                good += 1
        return {"predicted": len(mine), "matching_ground_truth": good,
                "precision": round(good / len(mine), 2) if mine else None}

    return {
        "projects": {"ground_truth": len(gt_projects), "detected": detected, "missed": missed,
                     "unexpected_candidates": false_candidates,
                     "candidates_marked_non_project_by_owner": candidates_that_are_non_projects},
        "progress": {**recall("possible_progress", "progress"), **precision("possible_progress", "progress")},
        "milestones": recall("possible_milestone", "milestones", lambda i: i.get("stage") == "reached"),
        "scope_changes": {**recall("possible_scope_change", "scope_changes"),
                          **precision("possible_scope_change", "scope_changes")},
        "blockers": recall("possible_blocker", "blockers"),
        "tolerance_days": tolerance_days,
    }


# ---- runner ----------------------------------------------------------------------------------------

def run(batches, base_db: Path | None = None, with_seeds=True, ground_truth: dict | None = None) -> dict:
    tmp = Path(tempfile.mkdtemp(prefix="barrerapp-eval-"))
    try:
        path = tmp / "eval.db"
        if base_db and Path(base_db).exists():
            src = sqlite3.connect(f"file:{Path(base_db).as_posix()}?mode=ro", uri=True)
            dst = sqlite3.connect(str(path))
            with dst:
                src.backup(dst)
            src.close()
            dst.close()
        conn = db.connect(path)
        if with_seeds and not base_db:
            seeds.ensure(conn)
        runs = [ingest.ingest(conn, b, discover=False) for b in batches]
        disc = discovery.run(conn)
        interps = interpretations(conn)
        counts = Counter(i["kind"] for i in interps)
        result = {"analyzer": ingest.ANALYZER_ID, "evaluator": EVALUATOR_VERSION, "ingested": runs,
                  "discovery": disc, "counts": dict(sorted(counts.items())), "interpretations": interps}
        if ground_truth:
            result["comparison"] = compare(interps, ground_truth)
        conn.close()
        return result
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def write_report(result: dict, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / "interpretations.jsonl", "w", encoding="utf-8") as f:
        for i in result["interpretations"]:
            f.write(json.dumps(i, ensure_ascii=False) + "\n")
    summary = {k: v for k, v in result.items() if k != "interpretations"}
    (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return out_dir
