"""Depurador temporal (Barrerapp V2): every project candidate Barrerapp ever detected, grouped conservatively, with
its real evidence, so the owner can classify them quickly. Read-only over a snapshot of the real data; the owner's
decisions go to a separate append-only journal (v2/depurador.db) and are undoable. Nothing here changes V1.

Sources of candidates (all real):
  p:<id>        projects V1 discovered from the ChatGPT export (origin «discovered», any status)
  folder:<id>   ChatGPT project folders active in the 120-day depuración scan (depuracion_120d.json)
  site:<key>    ChatGPT Sites projects found in the export
  prop:<key>    «possible project» proposals from the live capture (V1 flow, kind «project»)

Grouping is conservative: two candidates become one group only when they share most of their conversations (or the
same conversation title for a single-conversation proposal). Weaker links are shown as «relacionado», never merged.
Matching an existing project is a suggestion (FUSIONAR), never automatic. Missing facts are «Desconocido».
"""
import collections
import datetime
import json
import re
import sqlite3
import time
from pathlib import Path

from pulso import perfil
from pulso.flow import fold, key_of, tokens

ACTIONS = {"activate": "Activar", "waiting": "En espera", "someday": "Algún día", "paused": "Pausado",
           "closed": "Cerrado", "discard": "Descartar", "not_project": "No es proyecto", "merge": "Fusionado",
           "postpone": "Pospuesto"}
FINAL = set(ACTIONS) - {"postpone"}
LIVE = ("active", "waiting", "someday", "paused", "closed")
V1_STATUS = {"candidate": None, "not_project": "not_project", "deleted": "discard", "discarded": "discard",
             "active": "activate", "waiting": "waiting", "someday": "someday", "paused": "paused", "closed": "closed"}
SOURCE_LABEL = {"export": "Exportación de ChatGPT", "chatgpt_web": "ChatGPT web (en vivo)",
                "claude_web": "Claude web (en vivo)", "claude_code": "Claude Code", "site": "ChatGPT Sites"}
KIND_LABEL = {"discovered": "Detectado en tus conversaciones", "folder": "Carpeta de proyecto en ChatGPT",
              "site": "Proyecto de ChatGPT Sites", "proposal": "Propuesta de la captura en vivo",
              "claude": "Propuesto por Claude al revisar tus chats"}
PROPOSALS_FILE = "propuestas_claude.json"
GENERIC = {"web", "sitio", "pagina", "proyecto", "proyectos", "propuesta", "sistema", "entrega", "diseno", "marca",
           "chats", "sobre", "plan", "nuevo", "nueva", "app", "mi", "propio", "pro", "hacer", "crear", "datos"}
PRO = {"cliente", "clientes", "empresa", "empresas", "propuesta", "propuestas", "brief", "agencia", "marca", "branding",
       "campana", "web", "sitio", "landing", "app", "sistema", "estrategia", "negocio", "negocios", "consultor", "ux",
       "metodologia", "proceso", "comercial", "ventas", "html", "liderazgo", "presupuesto", "cotizacion", "arranque",
       "migracion", "perfil", "direccion", "contenido", "publicacion", "encuesta", "automatizado", "asientos",
       "portafolio", "tecnico"}
CREATIVE = {"cortometraje", "tiktok", "canal", "personaje", "personajes", "cyberpunk", "cyberpumk", "creativa",
            "creativo", "arte", "dibujo", "ilustracion", "foto", "fotos", "video", "musica", "guion", "historia",
            "comic", "juego", "render", "blender", "comfyui", "prompts", "imagen", "estilo", "visual", "fondo",
            "retrato", "charla", "radar", "explosiones", "flow"}
PERSONAL = {"receta", "recetas", "casa", "salud", "veterinarios", "comprar", "viaje", "finanzas", "inversion", "vwra",
            "mascota", "mascotas", "fermentacion", "temperatura", "adaptador", "bluetooth", "tablets", "traduccion"}
INSTITUTIONS = perfil.DEPURADOR_INSTITUTIONS        # the owner's institutions (pulso/perfil_dueno.py)
NOT_PROJECT_TITLE = re.compile(r"(?i)^(saludo|hola|traducci|resumen|comprar|tabla|proyecto$|receta|analizar result)")


# ---------------------------------------------------------------- reading the snapshot ------------------------------
def _ro(path: Path):
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    return c


def _day(ts) -> str | None:
    return datetime.date.fromtimestamp(ts).isoformat() if ts else None


def _conversations(conn) -> dict:
    """Per conversation (export signals + live capture): title, days, dates, messages and the owner's own phrases."""
    convs = {}

    def get(cid):
        return convs.setdefault(cid, {"id": cid, "title": None, "days": set(), "first": None, "last": None,
                                      "messages": 0, "sources": set(), "phrases": collections.defaultdict(list),
                                      "keywords": collections.Counter()})

    for (meta, ts) in conn.execute("SELECT metadata, ts FROM signals WHERE type='chatgpt_conversation_day'"):
        m = json.loads(meta or "{}")
        cid = m.get("conversation_id")
        if not cid:
            continue
        c = get(cid)
        c["title"] = m.get("title") or c["title"]
        c["days"].add(_day(ts))
        c["sources"].add("export")
        c["messages"] += m.get("user_messages") or 0
        f, l = m.get("first_ts") or ts, m.get("last_ts") or ts
        c["first"] = min(c["first"] or f, f)
        c["last"] = max(c["last"] or l, l)
        c["keywords"].update(m.get("keywords") or {})
        for kind in ("intent", "milestone_next", "progress", "decisions", "blockers", "closing"):
            for p in m.get(kind) or []:
                text = (p.get("text") if isinstance(p, dict) else str(p)) or ""
                if text and len(c["phrases"][kind]) < 3 and text not in c["phrases"][kind]:
                    c["phrases"][kind].append(text[:260])
    try:
        rows = conn.execute("SELECT conversation, source, label, day, ts FROM capture_context "
                            "WHERE conversation IS NOT NULL").fetchall()
    except sqlite3.OperationalError:
        rows = []
    for conv, source, label, day, ts in rows:
        c = get(conv)
        c["title"] = c["title"] or label
        c["days"].add(day)
        c["sources"].add(source)
        c["first"] = min(c["first"] or ts, ts)
        c["last"] = max(c["last"] or ts, ts)
    return convs


def _load(snapshot: Path, notes_dir: Path | None = None) -> dict:
    conn = _ro(snapshot / "pulso.db")
    try:
        projects = [dict(r) for r in conn.execute("SELECT * FROM projects WHERE is_demo=0")]
        links = collections.defaultdict(set)
        for cid, pid in conn.execute("SELECT conversation_id, project_id FROM conversation_links WHERE is_demo=0"):
            links[pid].add(cid)
        proposals = [dict(r) for r in conn.execute("SELECT * FROM proposals WHERE kind='project'")]
        decisions = {}
        for k, d, at in conn.execute("SELECT key, decision, at FROM proposal_decisions ORDER BY at"):
            decisions[k] = (d, at)
        inst = {}
        for pid, name in conn.execute("SELECT project_id, institution_name FROM institution_links"):
            inst[pid] = name
        convs = _conversations(conn)
    finally:
        conn.close()
    dep = snapshot / "depuracion_120d.json"
    scan = json.loads(dep.read_text(encoding="utf-8")) if dep.is_file() else {"conversations": [], "sites": []}
    prop = (notes_dir or snapshot.parent) / PROPOSALS_FILE
    derived = json.loads(prop.read_text(encoding="utf-8")).get("proposals", []) if prop.is_file() else []
    return {"derived": derived, "projects": projects, "links": links, "proposals": proposals, "decisions": decisions, "inst": inst,
            "convs": convs, "scan": scan}


# ---------------------------------------------------------------- candidates ----------------------------------------
def _candidates(d: dict) -> list[dict]:
    out = []
    for p in d["projects"]:
        if p["origin"] != "discovered":
            continue
        disc = json.loads(p["discovery"] or "{}")
        out.append({"key": f"p:{p['id']}", "kind": "discovered", "name": p["name"], "convs": set(d["links"][p["id"]]),
                    "reasons": disc.get("reasons") or [], "v1": V1_STATUS.get(p["status"]),
                    "v1_at": p["updated_at"], "project_id": p["id"]})
    folders = collections.defaultdict(list)
    for c in d["scan"].get("conversations", []):
        if c.get("folder"):
            folders[c["folder"]].append(c)
    for fid, cs in folders.items():
        for c in cs:                                    # the scan knows conversations the signals may not
            conv = d["convs"].setdefault(c["id"], {"id": c["id"], "title": c["title"], "days": set(), "first": None,
                                                   "last": None, "messages": 0, "sources": set(),
                                                   "phrases": collections.defaultdict(list),
                                                   "keywords": collections.Counter()})
            conv["title"] = conv["title"] or c["title"]
            conv["sources"].add("export")
            conv["last"] = max(conv["last"] or c["updated"], c["updated"])
            conv["first"] = min(conv["first"] or c["created"], c["created"] or c["updated"])
            conv["messages"] = max(conv["messages"], c.get("user_messages") or 0)
            if not conv["days"]:
                conv["days"].add(_day(c["updated"]))
        lead = max(cs, key=lambda c: c.get("user_messages") or 0)
        dec = d["decisions"].get("dep:folder:" + fid)
        name = f"Carpeta de ChatGPT · {lead['title']}" + (f" (+{len(cs) - 1})" if len(cs) > 1 else "")
        out.append({"key": "folder:" + fid, "kind": "folder", "name": name, "convs": {c["id"] for c in cs},
                    "reasons": [f"Carpeta de proyecto de ChatGPT con {len(cs)} conversaciones en 120 días"],
                    "v1": dec[0] if dec else None, "v1_at": dec[1] if dec else None})
    for s in d["scan"].get("sites", []):
        if s.get("title"):
            out.append({"key": "site:" + key_of(s["title"]), "kind": "site", "name": s["title"], "convs": set(),
                        "reasons": ["Proyecto creado en ChatGPT Sites" + (" (activo)" if s.get("status") == "active" else "")],
                        "description": s.get("description") or None, "v1": None, "v1_at": None})
    for p in d["proposals"]:
        ev = json.loads(p["evidence"] or "[]")
        convs = {e.split(":", 1)[1] for e in ev if str(e).startswith("recurring:")}
        why = json.loads(p["detail"] or "{}").get("why")
        dec = d["decisions"].get(p["key"])
        out.append({"key": "prop:" + p["key"], "kind": "proposal", "name": p["title"], "convs": convs,
                    "reasons": [why] if why else [], "v1": dec[0] if dec else None, "v1_at": dec[1] if dec else None,
                    "first_seen": p["first_seen"], "last_seen": p["last_seen"]})
    for p in d.get("derived", []):         # projects Claude carved out of containers: only real conversation ids
        convs = {c for c in p["conversations"] if c in d["convs"]}
        out.append({"key": p["key"], "kind": "claude", "name": p["name"], "convs": convs,
                    "reasons": [f"Reúne {len(convs)} conversación(es) tuyas que estaban dentro de carpetas o grupos mixtos"],
                    "v1": None, "v1_at": None, "derived_type": p.get("type", "project"), "derived_note": p.get("note")})
    return out


def _existing(d: dict) -> list[dict]:
    return [{"id": p["id"], "name": p["name"], "status": p["status"], "convs": d["links"][p["id"]],
             "tokens": tokens(p["name"]) - GENERIC, "institution": d["inst"].get(p["id"])}
            for p in d["projects"] if p["status"] in LIVE and p["origin"] != "discovered"]


class _UF:
    def __init__(self, keys):
        self.p = {k: k for k in keys}

    def find(self, k):
        while self.p[k] != k:
            self.p[k] = self.p[self.p[k]]
            k = self.p[k]
        return k

    def union(self, a, b):
        self.p[self.find(a)] = self.find(b)


def _relations(cands, convs):
    """duplicate: share ≥ half of the smaller conversation set (or a single-conversation proposal whose conversation
    title is a conversation of the other). related: any shared conversation or title. Never transitive by title."""
    title_of = lambda cid: fold(convs.get(cid, {}).get("title") or "")
    dup, rel = [], []
    for i, a in enumerate(cands):
        for b in cands[i + 1:]:
            shared = a["convs"] & b["convs"]
            ta = {title_of(c) for c in a["convs"]} - {""}
            tb = {title_of(c) for c in b["convs"]} - {""}
            if "claude" in (a["kind"], b["kind"]):
                shared = a["convs"] & b["convs"]
                if shared:
                    rel.append((a["key"], b["key"], f"comparten {len(shared)} conversación(es)"))
                continue
            same_name = fold(a["name"]) == fold(b["name"]) and "folder" not in (a["kind"], b["kind"])
            jac = len(shared) / max(1, len(a["convs"] | b["convs"]))
            small_in = None
            if shared and min(len(a["convs"]), len(b["convs"])) <= 2:
                sm, bg = (a, b) if len(a["convs"]) <= len(b["convs"]) else (b, a)
                same_topic = (tokens(sm["name"]) - GENERIC) & (tokens(bg["name"]) - GENERIC)
                if sm["convs"] <= bg["convs"] and same_topic and _coherence(bg["convs"], convs) >= 0.3:
                    small_in = sm                       # the same conversation, tracked twice (coherent container only)
            if (shared and jac >= 0.5) or same_name or small_in:   # symmetric: never melts into a mixed container
                dup.append((a["key"], b["key"], "es la misma conversación, registrada dos veces" if small_in else
                            f"comparten {len(shared)} de {len(a['convs'] | b['convs'])} conversaciones"
                            if shared else "mismo nombre"))
            elif shared:
                small = a if len(a["convs"]) <= len(b["convs"]) else b
                big = b if small is a else a
                rel.append((a["key"], b["key"], f"su conversación también está en «{big['name']}»" if len(small["convs"]) == 1
                            else f"{len(shared)} de sus {len(small['convs'])} conversaciones también están en «{big['name']}»"))
            elif (fold(a["name"]) in tb or fold(b["name"]) in ta):
                rel.append((a["key"], b["key"], "una conversación con el mismo título"))
    return dup, rel


def _match_existing(item, existing) -> list[dict]:
    """Existing projects this candidate may duplicate: by name first (what the owner reads), then by conversations
    V1 already linked to that project. Up to two, each with its reason."""
    out = []
    for p in existing:
        common = (tokens(item["name"]) - GENERIC) & p["tokens"]
        if common:
            out.append({"id": p["id"], "name": p["name"], "status": p["status"],
                        "why": f"el nombre comparte «{', '.join(sorted(common))}»", "strength": "alta"})
    for p in existing:
        shared = item["convs"] & p["convs"]
        if item["convs"] and len(shared) / len(item["convs"]) >= 0.5 and all(o["id"] != p["id"] for o in out):
            out.append({"id": p["id"], "name": p["name"], "status": p["status"],
                        "why": f"{len(shared)} de {len(item['convs'])} conversaciones ya están asociadas a ese proyecto",
                        "strength": "media"})
    return out[:2]


# ---------------------------------------------------------------- scoring & groups ----------------------------------
def _coherence(cids, convs) -> float:
    titles = [tokens(convs[c]["title"] or "") - GENERIC for c in cids if c in convs]
    titles = [t for t in titles if t]
    if len(titles) < 2:
        return 1.0
    counts = collections.Counter(w for t in titles for w in t)
    top = {w for w, n in counts.most_common(3)}
    return sum(1 for t in titles if t & top) / len(titles)


def _assess(g, now) -> dict:
    days, n, msgs = len(g["days"]), len(g["conversations"]), g["messages"]
    ph = g["phrases"]
    has_prog = bool(ph.get("progress") or ph.get("decisions"))
    has_intent = bool(ph.get("intent") or ph.get("milestone_next"))
    idle = (now - g["last"]) / 86400 if g["last"] else None
    score = (min(days / 8, 1) * .35 + min(n / 5, 1) * .2 + (.2 if has_prog else 0) + (.15 if has_intent else 0)
             + g["coherence"] * .1)
    unknown = []
    if not g["last"]:
        unknown.append("fecha de actividad")
    if not has_intent:
        unknown.append("objetivo declarado")
    if not has_prog:
        unknown.append("avances o decisiones")
    if g["kind_mix"] == {"site"}:
        kind, score = "project", max(score, .4)      # the owner created it in ChatGPT Sites: deliberate, but no chats
    elif NOT_PROJECT_TITLE.search(g["name"].strip()):
        kind, score = "no_project", score * .5
    elif g["coherence"] < .3 and (n >= 4 and "folder" in g["kind_mix"] or n >= 8):
        kind = "mixed"                                # many conversations on unrelated topics: not one project
    elif n <= 1 and days <= 2 and not has_prog:
        kind = "isolated"
    elif not has_prog and days <= 3 and (g["phrases"].get("blockers") or has_intent):
        kind = "idea"
    else:
        kind = "project"
    labels = {"project": "Proyecto probable", "idea": "Idea sin desarrollar", "isolated": "Consulta o tarea aislada",
              "mixed": "Mezcla varios temas", "no_project": "No parece un proyecto"}
    conf = "alta" if score >= .6 else "media" if score >= .35 else "baja"
    if kind == "mixed":
        conf = "baja"                                 # lots of activity, but it is not one identifiable project
    return {"kind": kind, "kind_label": labels[kind], "score": round(score, 2), "confidence": conf,
            "unknown": unknown, "idle_days": round(idle) if idle is not None else None}


def _categories(g, now) -> list[str]:
    words = set()
    for t in [g["name"]] + [c["title"] or "" for c in g["conversations"]]:
        words |= tokens(t)
    text = fold(" ".join([g["name"]] + [c["title"] or "" for c in g["conversations"]]))
    cats = []
    inst = sorted({v for k, v in INSTITUTIONS.items() if re.search(r"\b" + re.escape(k) + r"\b", text)})
    if inst:
        cats.append("institution")
        g["institutions"] = inst
    if words & PRO or inst:
        cats.append("professional")
    if words & (CREATIVE | PERSONAL):
        cats.append("creative")
    if not cats:
        cats.append("unclassified")
    if g["last"] and (now - g["last"]) / 86400 <= 30:
        cats.append("recent")
    if g["last"] and (now - g["last"]) / 86400 > 30 and (len(g["days"]) >= 3 or g["messages"] >= 20):
        cats.append("forgotten")
    if len(g["members"]) > 1 or g.get("existing"):
        cats.append("duplicates")
    if "claude" in g["kind_mix"]:
        cats.append("claude")
    return cats


def build(snapshot: Path, journal=None, now=None, notes_dir: Path | None = None) -> dict:
    """notes_dir holds the private notes/proposals files (default: next to the snapshot)."""
    d = _load(snapshot, notes_dir)
    now = now or (float((snapshot / "TAKEN_AT").read_text()) if (snapshot / "TAKEN_AT").is_file() else time.time())
    cands = _candidates(d)
    convs = d["convs"]
    assigned = journal.assignments() if journal else {}
    by_key = {c["key"]: c for c in cands}
    for cid, a in assigned.items():
        t = a["target"] or ""
        if t.startswith("item:") and t[5:] in by_key and cid in convs:
            by_key[t[5:]].setdefault("extra", set()).add(cid)   # joins the evidence, never the grouping
    existing = _existing(d)
    dup, rel = _relations(cands, convs)
    splits = journal.splits() if journal else set()
    uf = _UF([c["key"] for c in cands])
    dup_why = {}
    for a, b, why in dup:
        if a not in splits and b not in splits:
            uf.union(a, b)
            dup_why[a] = dup_why[b] = why
    by_root = collections.defaultdict(list)
    for c in cands:
        by_root[uf.find(c["key"])].append(c)
    groups = []
    for members in by_root.values():
        cids = set().union(*(m["convs"] | m.get("extra", set()) for m in members))
        lead = max(members, key=lambda m: (len(m["convs"]), m["kind"] == "discovered"))
        cl = sorted((convs[c] for c in cids if c in convs), key=lambda c: -(c["last"] or 0))
        days = set().union(*(c["days"] for c in cl)) - {None} if cl else set()
        phrases = collections.defaultdict(list)
        for c in cl:
            for k, items in c["phrases"].items():
                for t in items:
                    if len(phrases[k]) < 4:
                        phrases[k].append({"text": t, "conversation": c["title"]})
        last = max([c["last"] for c in cl if c["last"]] + [m.get("last_seen") or 0 for m in members]) or None
        first = min([c["first"] for c in cl if c["first"]] + [m.get("first_seen") or 9e12 for m in members])
        kw = collections.Counter()
        for c in cl:
            kw.update(w for w in tokens(c["title"] or "") - GENERIC if len(w) >= 4 and not w.isdigit())
        g = {"key": lead["key"], "name": lead["name"], "members": [
                {"key": m["key"], "kind": m["kind"], "kind_label": KIND_LABEL[m["kind"]], "name": m["name"],
                 "conversations": len(m["convs"]), "v1": m["v1"], "v1_at": m["v1_at"],
                 "why": dup_why.get(m["key"]) if len(members) > 1 else None} for m in members],
             "kind_mix": {m["kind"] for m in members},
             "derived": next(({"type": m["derived_type"], "note": m["derived_note"]} for m in members
                              if m["kind"] == "claude"), None),
             "reasons": list(dict.fromkeys(r for m in members for r in m["reasons"] if r)),
             "description": next((m.get("description") for m in members if m.get("description")), None),
             "conversations": [{"id": c["id"], "title": c["title"] or "Sin título", "first": c["first"], "last": c["last"],
                                "days": sorted(x for x in c["days"] if x), "messages": c["messages"],
                                "sources": sorted(SOURCE_LABEL.get(s, s) for s in c["sources"])} for c in cl],
             "days": sorted(days), "messages": sum(c["messages"] for c in cl), "last": last,
             "first": first if first < 9e12 else None, "phrases": dict(phrases),
             "keywords": [w for w, n in kw.most_common(8) if n >= 2 or len(cl) <= 2][:6],
             "sources": sorted({SOURCE_LABEL.get(s, s) for c in cl for s in c["sources"]} |
                               ({"ChatGPT Sites"} if any(m["kind"] == "site" for m in members) else set())),
             "coherence": round(_coherence(cids, convs), 2)}
        ex = []
        for m in members:
            ex += [e for e in _match_existing(m, existing) if all(e["id"] != o["id"] for o in ex)]
        g["existing"] = ex[:2]
        g.update(_assess(g, now))
        objective = (phrases.get("intent") or phrases.get("milestone_next") or [None])[0]
        g["objective"] = objective                                       # a quote of the owner, or None (Desconocido)
        v1 = [m["v1"] for m in members]
        g["v1"] = v1[0] if v1 and all(x == v1[0] for x in v1) and v1[0] else None
        g["institutions"] = []
        g["categories"] = _categories(g, now)
        g["summary"] = _summary(g)
        g["kind_mix"] = sorted(g["kind_mix"])
        groups.append(g)
    keyset = {g["key"]: g for g in groups}
    member_to_group = {m["key"]: g["key"] for g in groups for m in g["members"]}
    for a, b, why in rel:
        ga, gb = member_to_group[a], member_to_group[b]
        if ga != gb:
            keyset[ga].setdefault("related", []).append({"key": gb, "name": keyset[gb]["name"], "why": why})
            keyset[gb].setdefault("related", []).append({"key": ga, "name": keyset[ga]["name"], "why": why})
    for g in groups:
        g["related"] = list({r["key"]: r for r in g.get("related", [])}.values())[:4]
    _roles(groups)
    owners = {}
    for g in groups:
        if g["role"] != "container":
            for c in g["conversations"]:
                owners.setdefault(c["id"], []).append(g["key"])
    for g in groups:
        if g["role"] == "container":
            g["distribution"] = [{"id": c["id"], "title": c["title"], "last": c["last"],
                                  "assigned": assigned.get(c["id"]), "also_in": owners.get(c["id"], [])}
                                 for c in g["conversations"]]
    _apply_edits(groups, journal.edits() if journal else {})
    _attach_notes(groups, (notes_dir or snapshot.parent) / NOTES_FILE, existing)
    conf = {"alta": 0, "media": 1, "baja": 2}
    groups.sort(key=lambda g: (ROLE_ORDER.index(g["role"]), conf[g["confidence"]], -(g["last"] or 0)))
    return {"now": now, "groups": groups, "existing": [{k: v for k, v in p.items() if k not in ("convs", "tokens")}
                                                      for p in existing],
            "raw": {"total": len(cands), "by_kind": dict(collections.Counter(c["kind"] for c in cands)),
                    "decided_in_v1": sum(1 for c in cands if c["v1"]), "duplicate_links": len(dup),
                    "related_links": len(rel)}}


ROLES = {"project": "Proyecto probable", "duplicate": "Posible duplicado", "idea": "Idea, todavía no es proyecto",
         "related": "Conversación relacionada", "independent": "Candidato independiente",
         "container": "Carpeta o contenedor"}
ROLE_ORDER = ["project", "duplicate", "idea", "related", "independent", "container"]


def _roles(groups):
    """One explicit type per candidate. A ChatGPT folder (or a cluster mixing unrelated topics) is a container, never
    a project by itself; a 1-2 conversation candidate living inside a container is «related» to it (still decidable
    on its own); matching an existing project or grouping several signals makes it a possible duplicate."""
    containers = [g for g in groups if "folder" in g["kind_mix"] or g["kind"] == "mixed"]
    containers.sort(key=lambda c: ("folder" not in c["kind_mix"], len(c["conversations"])))  # the owner's folder first
    ids = {g["key"]: {c["id"] for c in g["conversations"]} for g in groups}
    for g in groups:
        g["parent"] = None
        if g in containers:
            g["role"] = "container"
            if g["kind"] == "project":                 # a folder is never «a project» by itself
                g["kind_label"] = "Actividad con un tema dominante"
            what = "Carpeta de ChatGPT" if "folder" in g["kind_mix"] else "Grupo de conversaciones detectado por V1"
            g["role_note"] = what + (" que mezcla varios temas: no es un proyecto por sí sola." if g["kind"] == "mixed"
                                     else " con un tema dominante: decide si representa un proyecto.")
        else:
            mine = ids[g["key"]]
            parent = next((c for c in containers if mine and len(mine) <= 2 and mine <= ids[c["key"]]), None)
            if parent:
                g["role"], g["parent"] = "related", {"key": parent["key"], "name": parent["name"]}
                g["role_note"] = (f"Su conversación está dentro de «{parent['name']}». Puede ser un proyecto propio "
                                  "o parte de esa carpeta.")
            elif g["existing"] or len(g["members"]) > 1:
                g["role"] = "duplicate"
                g["role_note"] = ("Coincide con un proyecto existente." if g["existing"]
                                  else "Varias señales describen la misma conversación.")
            elif g["kind"] == "idea":
                g["role"], g["role_note"] = "idea", "Se habla de hacerlo, pero no hay avances ni decisiones."
            elif g["kind"] == "project" and g["confidence"] in ("alta", "media"):
                g["role"], g["role_note"] = "project", "Actividad sostenida, con intención o avances."
            else:
                g["role"], g["role_note"] = "independent", g["kind_label"] + "."
        if g.get("derived"):
            g["role"], g["parent"] = g["derived"]["type"], None
            g["role_note"] = (f"Propuesto por Claude: reúne {len(g['conversations'])} conversación(es) que estaban "
                              "repartidas en carpetas o grupos mixtos. Las conversaciones siguen también en su carpeta.")
        g["role_label"] = ROLES[g["role"]]


NOTES_FILE = "notas_claude.json"


def _attach_notes(groups, path: Path, existing):
    """Optional summaries/recommendations written by Claude from this same evidence (private file next to the journal,
    never in the repo). Shown as suggestions; nothing is applied without the owner's click."""
    notes = json.loads(path.read_text(encoding="utf-8")).get("notes", {}) if path.is_file() else {}
    names = {f"project:{p['id']}": p["name"] for p in existing}
    names.update({f"item:{g['key']}": g["name"] for g in groups})
    for g in groups:
        n = notes.get(g["key"]) or next((notes[m["key"]] for m in g["members"] if m["key"] in notes), None) \
            or (g.get("derived") or {}).get("note")
        if n:
            g["note"] = dict(n, target_name=names.get(n.get("target")))


def _apply_edits(groups, edits):
    """The owner's corrections (journal) on top of the evidence; the originals stay next to them."""
    for g in groups:
        g["original"] = {"name": g["name"], "objective": g["objective"]}
        g["edited"] = []
        g["institution_declared"] = None
        e = edits.get(g["key"], {})
        if e.get("name"):
            g["name"] = e["name"]
            g["edited"].append("name")
        if e.get("objective"):
            g["objective"] = {"text": e["objective"], "conversation": None, "by_owner": True}
            g["edited"].append("objective")
        if e.get("institution"):
            g["institution_declared"] = e["institution"]          # a known key or «unconfirmed»
            g["edited"].append("institution")


def _summary(g) -> str:
    """Factual, built only from the evidence: counts, dates, topics; no invented context."""
    parts = []
    n = len(g["conversations"])
    if n:
        fd, ld = _day(g["first"]) if g["first"] else None, _day(g["last"]) if g["last"] else None
        span = f"entre {fd} y {ld}" if fd and ld and fd != ld else f"el {ld}" if ld else ""
        nd = len(g["days"])
        parts.append(f"{n} {'conversación' if n == 1 else 'conversaciones'} con actividad en {nd} "
                     f"{'día' if nd == 1 else 'días distintos'} {span}".strip() + ".")
    elif g.get("description"):
        parts.append(g["description"])
    else:
        parts.append("Sin conversaciones asociadas en la evidencia disponible.")
    if g["keywords"]:
        parts.append("Palabras frecuentes en los títulos: " + ", ".join(g["keywords"][:5]) + ".")
    if g["kind"] == "mixed":
        parts.append("Los títulos de la carpeta hablan de temas distintos: su identidad es ambigua.")
    return " ".join(parts)


# ---------------------------------------------------------------- decisions journal ---------------------------------
class Journal:
    SCHEMA = """CREATE TABLE IF NOT EXISTS decisions(
        id INTEGER PRIMARY KEY, item_key TEXT NOT NULL, action TEXT NOT NULL, target TEXT, members TEXT, note TEXT,
        session TEXT, at REAL NOT NULL, undone_at REAL);
        CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, started_at REAL, ended_at REAL);
        CREATE TABLE IF NOT EXISTS assigns(
        id INTEGER PRIMARY KEY, conv_id TEXT NOT NULL, target TEXT, origin TEXT, session TEXT, at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS edits(
        id INTEGER PRIMARY KEY, item_key TEXT NOT NULL, field TEXT NOT NULL, value TEXT, session TEXT, at REAL NOT NULL);"""
    FIELDS = ("name", "objective", "institution")

    def __init__(self, path: Path):
        self.conn = sqlite3.connect(str(path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(self.SCHEMA)
        self.conn.commit()

    def session(self) -> str:
        r = self.conn.execute("SELECT id FROM sessions WHERE ended_at IS NULL ORDER BY started_at DESC").fetchone()
        return r["id"] if r else self.new_session()

    def new_session(self) -> str:
        sid = time.strftime("%Y%m%d-%H%M%S")
        self.conn.execute("UPDATE sessions SET ended_at=? WHERE ended_at IS NULL", (time.time(),))
        self.conn.execute("INSERT OR IGNORE INTO sessions VALUES (?,?,NULL)", (sid, time.time()))
        self.conn.commit()
        return sid

    def decide(self, key, action, target=None, members=None, note=None) -> dict:
        if action not in ACTIONS and action != "split":
            raise ValueError("Decisión no válida")
        if action == "merge" and not target:
            raise ValueError("Fusionar necesita un destino")
        cur = self.conn.execute("INSERT INTO decisions(item_key, action, target, members, note, session, at) "
                                "VALUES (?,?,?,?,?,?,?)", (key, action, target, json.dumps(members or []), note,
                                                           self.session(), time.time()))
        self.conn.commit()
        return dict(self.conn.execute("SELECT * FROM decisions WHERE id=?", (cur.lastrowid,)).fetchone())

    def edit(self, key, field, value) -> dict:
        """Append a correction; an empty value restores the original. Earlier rows are never changed."""
        if field not in self.FIELDS:
            raise ValueError("Campo no editable")
        value = " ".join(str(value).split())[:500] if value else None
        self.conn.execute("INSERT INTO edits(item_key, field, value, session, at) VALUES (?,?,?,?,?)",
                          (key, field, value, self.session(), time.time()))
        self.conn.commit()
        return self.edits().get(key, {})

    def assign(self, conv_id, target, origin="owner") -> None:
        """Which project a conversation belongs to: «project:<id>», «item:<candidate key>» or None (no project)."""
        if target and not str(target).startswith(("project:", "item:")):
            raise ValueError("Destino no válido")
        self.conn.execute("INSERT INTO assigns(conv_id, target, origin, session, at) VALUES (?,?,?,?,?)",
                          (conv_id, target or None, origin, self.session(), time.time()))
        self.conn.commit()

    def assignments(self) -> dict:
        out = {}
        for c, t, o in self.conn.execute("SELECT conv_id, target, origin FROM assigns ORDER BY id"):
            out[c] = {"target": t, "origin": o}
        return out

    def edits(self) -> dict:
        out = {}
        for k, f, v in self.conn.execute("SELECT item_key, field, value FROM edits ORDER BY id"):
            out.setdefault(k, {})[f] = v
        return out

    def undo(self, key=None) -> dict | None:
        sql = "SELECT * FROM decisions WHERE undone_at IS NULL" + (" AND item_key=?" if key else "") + " ORDER BY id DESC"
        r = self.conn.execute(sql, (key,) if key else ()).fetchone()
        if not r:
            return None
        self.conn.execute("UPDATE decisions SET undone_at=? WHERE id=?", (time.time(), r["id"]))
        self.conn.commit()
        return dict(r)

    def current(self) -> dict:
        out = {}
        for r in self.conn.execute("SELECT * FROM decisions WHERE undone_at IS NULL AND action!='split' ORDER BY id"):
            out[r["item_key"]] = dict(r)
        return out

    def splits(self) -> set:
        return {r[0] for r in self.conn.execute("SELECT target FROM decisions WHERE undone_at IS NULL AND action='split'")}

    def history(self, limit=200) -> list[dict]:
        return [dict(r) for r in self.conn.execute("SELECT * FROM decisions ORDER BY id DESC LIMIT ?", (limit,))]

    def summary(self, groups) -> dict:
        sid = self.session()
        cur = self.current()
        keys = {g["key"] for g in groups}
        in_session = {k: v for k, v in cur.items() if v["session"] == sid and k in keys}
        counts = collections.Counter(v["action"] for v in in_session.values())
        decided = {k for k, v in cur.items() if v["action"] in FINAL and k in keys}
        pending = [g["key"] for g in groups if g["key"] not in decided and not (g["v1"] and g["key"] not in cur)]
        return {"session": sid, "reviewed": sum(1 for v in in_session.values() if v["action"] in FINAL),
                "by_action": dict(counts), "pending": len(pending), "decided_total": len(decided),
                "postponed": sum(1 for k in pending if cur.get(k, {}).get("action") == "postpone"),
                "v1_decided": sum(1 for g in groups if g["v1"] and g["key"] not in cur), "total": len(groups)}
