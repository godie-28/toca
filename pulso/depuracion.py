"""Depuración de proyectos (V1): recover important forgotten projects from the ChatGPT export without filling
Barrerapp with history. Generates candidates only; nothing is activated.

First pass = the last WINDOW_DAYS days. Reads only metadata and conversation JSON from the export zip (never the
.dat attachments, images, audio or video, never the whole 7 GB): conversations-*.json are streamed one file at a time
and only conversations updated inside the window are kept, as metadata (id, title, dates, ChatGPT project folder,
number of user messages). Message text is not stored. The ChatGPT Sites projects (sites/projects/*/project.json) and
the candidates the discovery already found are added as evidence.

Candidates are shown a few at a time (BATCH). The owner decides: activate, waiting, someday, closed, discard,
not a project. Existing confirmed projects are never proposed again.
"""
import glob
import json
import re
import time
import zipfile
from pathlib import Path

from . import config, flow, projects, timeutil

WINDOW_DAYS = 120
BATCH = 5
RESULT = "depuracion_120d.json"
DECISIONS = {"activate": "active", "waiting": "waiting", "someday": "someday", "closed": "closed",
             "discard": "discarded", "not_project": "not_project"}


def find_export() -> Path | None:
    """The newest ChatGPT export zip: the repository import folder, then Barrerapp's archive."""
    # the historical 7.8 GB export stayed in the local folder when the store moved to D: (owner: do not move the ZIP)
    roots = [config.ROOT / "data" / "imports", config.data_dir() / "imports", config.data_dir() / "archive",
             config.local_dir() / "archive"]
    found = [Path(p) for r in roots for p in glob.glob(str(r / "*.zip"))]
    return max(found, key=lambda p: p.stat().st_mtime) if found else None


def _user_messages(conv) -> int:
    return sum(1 for n in (conv.get("mapping") or {}).values()
               if ((n or {}).get("message") or {}).get("author", {}).get("role") == "user")


def scan(path: Path, now=None, days=WINDOW_DAYS) -> dict:
    """Metadata of the conversations updated in the last `days` days (relative to `now`)."""
    now = now or time.time()
    cutoff = now - days * 86400
    z = zipfile.ZipFile(path)
    names = z.namelist()
    convs, files = [], sorted(n for n in names if re.fullmatch(r"conversations(-\d+)?\.json", n))
    for name in files:                                         # one file at a time; no .dat, no media
        with z.open(name) as fh:
            data = json.load(fh)
        for c in data if isinstance(data, list) else []:
            ut = c.get("update_time") or c.get("create_time") or 0
            if ut < cutoff:
                continue
            tpl = c.get("conversation_template_id") or ""
            convs.append({"id": c.get("conversation_id") or c.get("id"), "title": (c.get("title") or "Sin título")[:120],
                          "created": c.get("create_time"), "updated": ut, "folder": tpl if tpl.startswith("g-p-") else None,
                          "user_messages": _user_messages(c)})
        del data
    sites = []
    for name in names:
        if re.fullmatch(r"sites/projects/[^/]+/project\.json", name):
            meta = (json.loads(z.read(name)).get("metadata") or {})
            sites.append({"title": (meta.get("title") or "")[:120], "description": (meta.get("description") or "")[:240],
                          "status": meta.get("status")})
    return {"export": path.name, "scanned_at": now, "window_days": days, "files": len(files),
            "conversations": convs, "sites": sites}


def _probable(last, now):
    days = (now - last) / 86400
    return ("active", "Activo probable") if days <= 14 else ("waiting", "En espera probable") if days <= 45 else \
           ("someday", "Algún día o cerrado probable")


def candidates(conn, result: dict, now=None) -> list[dict]:
    """Folders, sites and discovery candidates active in the window, minus what is already a confirmed project."""
    now = now or result.get("scanned_at") or time.time()
    live = [p for p in projects.list_projects(conn, projects.LIVE)]
    live_tokens = [(p, flow.tokens(p["name"])) for p in live]

    def known(name):
        t = flow.tokens(name)
        for p, pt in live_tokens:
            if t and pt and (len(t & pt) >= max(1, min(len(t), len(pt)) - 0) and len(t & pt) / len(t | pt) >= 0.5):
                return p
        return None

    out = []
    folders = {}
    for c in result["conversations"]:
        if c["folder"]:
            folders.setdefault(c["folder"], []).append(c)
    for fid, cs in folders.items():
        cs.sort(key=lambda c: -c["updated"])
        common = set.intersection(*(flow.tokens(c["title"]) for c in cs)) if len(cs) > 1 else set()
        name = " ".join(w.capitalize() for w in sorted(common))[:60] if common else cs[0]["title"]
        last = cs[0]["updated"]
        st, label = _probable(last, now)
        out.append({"id": "folder:" + fid, "name": name, "last": last, "probable": st, "probable_label": label,
                    "why": f"Carpeta de proyecto en ChatGPT con {len(cs)} conversaciones en los últimos {result['window_days']} días",
                    "evidence": [c["title"] for c in cs[:4]], "messages": sum(c["user_messages"] for c in cs)})
    for s in result["sites"]:
        if not s["title"]:
            continue
        out.append({"id": "site:" + flow.key_of(s["title"]), "name": s["title"], "last": None,
                    "probable": "active" if s["status"] == "active" else "someday",
                    "probable_label": "Sitio publicado en ChatGPT" + (" (activo)" if s["status"] == "active" else ""),
                    "why": "Proyecto de ChatGPT Sites", "evidence": [s["description"]] if s["description"] else [], "messages": 0})
    cutoff = now - result["window_days"] * 86400
    for p in projects.list_projects(conn, ["candidate"]):
        d = p["discovery"] or {}
        last = d.get("last_ts") or d.get("last_activity_ts")
        if not last:
            day = d.get("last_day") or d.get("last_active_day")
            last = timeutil.day_bounds(day)[0] if day else None
        if last is None:
            last = p["updated_at"]
        if last < cutoff:
            continue                                           # older than the window: not in this pass
        st, label = _probable(last, now)
        out.append({"id": f"candidate:{p['id']}", "project_id": p["id"], "name": p["name"], "last": last, "probable": st,
                    "probable_label": label, "why": " · ".join(d.get("reasons") or []) or "Detectado en tus conversaciones",
                    "evidence": (d.get("titles") or [])[:4], "messages": d.get("conversations") or 0})
    final = []
    for c in out:
        k = known(c["name"])
        if k:
            c["existing"] = {"id": k["id"], "name": k["name"]}  # already a confirmed project: never proposed again
            continue
        final.append(c)
    final.sort(key=lambda c: -(c["last"] or 0))
    return final


def load(data_dir=None) -> dict | None:
    p = Path(data_dir or config.data_dir()) / RESULT
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def run(conn, path=None, data_dir=None, now=None) -> dict:
    path = Path(path) if path else find_export()
    if not path or not path.is_file():
        raise FileNotFoundError("No encuentro la exportación de ChatGPT")
    result = scan(path, now=now)
    target = Path(data_dir or config.data_dir()) / RESULT
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    tmp.replace(target)
    return summary(conn, result)


def decided(conn) -> dict:
    return {k[4:]: d for k, d in flow.decisions(conn).items() if k.startswith("dep:")}


def summary(conn, result=None, offset=0) -> dict:
    result = result or load()
    if not result:
        return {"available": find_export() is not None, "scanned": False}
    done = decided(conn)
    pending = [c for c in candidates(conn, result) if c["id"] not in done]
    return {"available": True, "scanned": True, "export": result["export"], "scanned_at": result["scanned_at"],
            "window_days": result["window_days"], "conversations": len(result["conversations"]),
            "total": len(pending), "decided": len(done), "batch": pending[offset:offset + BATCH]}


def decide(conn, cid, decision) -> dict:
    """The owner's answer about one candidate. Creates (or updates) a project only for statuses that keep it."""
    if decision not in DECISIONS:
        raise ValueError("Decisión no válida")
    status = DECISIONS[decision]
    result = load() or {}
    cand = next((c for c in candidates(conn, result) if c["id"] == cid), None) if result else None
    if cid.startswith("candidate:"):
        pid = int(cid.split(":")[1])
        projects.decide(conn, pid, {"active": "confirm", "discarded": "discard"}.get(status, status))
    elif cand and status not in ("discarded", "not_project"):
        pid = conn.execute("INSERT INTO projects(name, status, origin, hint, is_demo, created_at, updated_at) "
                           "VALUES (?,?, 'depuracion', ?, 0, ?, ?)", (cand["name"], status, cand["why"], time.time(),
                                                                        time.time())).lastrowid
        projects.log(conn, pid, "depuracion", f"{cand['why']} → {projects.STATUS_LABELS[status]}")
    flow.decide(conn, "dep:" + cid, decision)
    return summary(conn)
