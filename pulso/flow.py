"""Barrerapp V1 batch: what the automatic sources may update, and nothing more.

    spools (Claude Code hooks, Web Capture) → ingest → evidence.db · raw_evidence (append-only)
      → NORMALIZE → PROJECT MATCH → EXTRACT → DERIVED CONTEXT (pulso.db: capture_context, proposals)

Runs at startup and every few minutes while Barrerapp is open (server), only when there is new evidence. It is
reproducible: process(full=True) rebuilds every derived row from raw evidence; the owner's answers live apart
(proposal_decisions, work units) and are never rewritten.

Allowed automatically (conservative V1): last activity, recent context, activity of the day, project candidates,
proposed work units, possible blockers and decisions, suggestions for Today, committed → in progress when there is
evidence of work, strong evidence (passing declared tests / builds) attached to a work unit.
Never automatically: activate / close / discard a project, add committed scope, mark verified, change an owner
decision, or flood a project with proposals (MAX_OPEN_PER_PROJECT are shown). No LLM, no network: rules, known
projects, explicit phrases. When in doubt: not attributed / corroboration, never a second advance.
"""
import hashlib
import json
import re
import time
import unicodedata

from . import config, perfil, timeutil, workunits

WEB = ("chatgpt_web", "claude_web")
CLAUDE = "claude_code_hook"
MAX_OPEN_PER_PROJECT = 3
SUGGEST_MAX = 3
LABEL_PREFIX = re.compile(r"(?i)^(claude (respondió|responded|said|dijo)|chatgpt (dijo|said)|you said|dijiste|tú dijiste)\s*:\s*")
UI_LABELS = {"chatgpt dijo:", "chatgpt said:", "chatgpt dijo", "chatgpt said", "dijiste:", "you said:"}

# Anchors that recognise the owner's projects in conversations (pulso/perfil_dueno.py; none in a shared copy)
ANCHORS = perfil.ANCHORS
REPOS = perfil.REPOS
SUPERSEDES = perfil.SUPERSEDES

SPECULATIVE = re.compile(r"(?i)\b(quiz[aá]s?|tal vez|podr[ií]a(mos|n)?|ser[ií]a (bueno|ideal|mejor|interesante)|"
                         r"opcional(mente)?|si quieres|a lo mejor|convendr[ií]a)\b")
ITEM = r"(?P<x>[^.;:!?\n]{4,120})"
PROJECT_EXPLICIT = [re.compile(r"(?i)\besto (es|será|va a ser) un proyecto\b"),
                    re.compile(r"(?i)\b(quiero )?convertir esto en (un )?proyecto\b")]
PROJECT_PHRASES = [re.compile(r"(?i)\btenemos que hacer " + ITEM),
                   re.compile(r"(?i)\bvoy a trabajar en (?P<x>[^.;:!?\n]{3,80}?) (esta semana|este mes|estos d[ií]as|los pr[oó]ximos d[ií]as)")]
UNIT_USER = re.compile(r"(?i)\b(tengo que|tenemos que|hay que|necesito|me falta|nos falta|falta|queda pendiente|pendiente:)\s+" + ITEM)
UNIT_ASSISTANT = re.compile(r"(?i)\b(qued[aó] pendiente|queda pendiente|pendiente:|falta por|faltar[ií]a)\s+" + ITEM)
WHEN = re.compile(r"(?i)\b(hoy|mañana|esta tarde|esta mañana|urgente)\b")
BLOCKER = re.compile(r"(?i)\b(estoy bloquead[oa]|estamos bloquead[oa]s|no puedo avanzar|bloquead[oa] por|esperando a|esperando que)\b")
DECISION = re.compile(r"(?i)\b(decid[ií](mos)?|vamos con|nos quedamos con|elegimos|elegí)\b")
GENERIC = {"hacer", "terminar", "acabar", "seguir", "avanzar", "trabajar", "continuar", "proyecto"}
STOP = set("de la el los las un una unos unas y o a en con por para que del al se lo le su sus mi mis tu es son "
           "esta este esto hay muy mas más ya no si sí como pero the and to of for in on with".split())


# ---------- small helpers -------------------------------------------------------------------------------------------
def fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]{3,}", fold(text)) if t not in STOP}


def key_of(*parts) -> str:
    return hashlib.sha1("|".join(fold(str(p)) for p in parts).encode()).hexdigest()[:20]


def clean_item(x: str) -> str:
    x = re.sub(r"\s+", " ", x).strip(" -–—,'\"«»“”")
    x = re.split(r"(?i)\b(porque|ya que|pero|aunque)\b", x)[0].strip()
    return (x[:1].upper() + x[1:])[:100] if len(x) >= 4 else ""


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text[:6000]) if s.strip()]


def get_state(conn, key, default=None):
    r = conn.execute("SELECT value FROM flow_state WHERE key=?", (key,)).fetchone()
    return json.loads(r[0]) if r else default


def set_state(conn, key, value):
    conn.execute("INSERT INTO flow_state(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (key, json.dumps(value)))


# ---------- 1. NORMALIZE ------------------------------------------------------------------------------------------
def normalize(row) -> dict | None:
    """One raw_evidence row → a small event. Drops what must never feed interpretation (UI labels, health)."""
    eid, source, session, ts, kind, repo, payload = row
    d = json.loads(payload)
    ev = {"id": eid, "source": source, "ts": ts, "day": timeutil.local_day(ts), "kind": kind, "repo": repo,
          "conversation": session, "role": None, "text": "", "label": None}
    if source in WEB:
        if kind != "message":
            return None
        text = LABEL_PREFIX.sub("", (d.get("text") or "").strip())   # «Claude respondió:» kept by extension ≤ 1.0.5
        if not text or fold(text) in UI_LABELS:              # e.g. «ChatGPT dijo:» captured by extension 1.0.2
            return None
        ev.update(role=d.get("role"), text=text, label=d.get("title") or "Conversación sin título",
                  kind="message_" + (d.get("role") or "?"))
    elif source == CLAUDE:
        if kind == "user_prompt":
            ev.update(role="user", text=d.get("text") or "", label="Prompt en Claude Code")
        elif kind in ("test_run", "build_run"):
            st = d.get("status")
            ev.update(label=f"{'Tests' if kind == 'test_run' else 'Build'} {'OK' if st == 'passed' else 'con fallos' if st == 'failed' else st}",
                      status=st, counts=d.get("counts"))
        elif kind in ("session_start", "session_end", "tool_edit"):
            ev.update(label={"session_start": "Sesión de Claude Code", "session_end": "Fin de sesión de Claude Code",
                             "tool_edit": "Edición en Claude Code"}[kind])
        else:
            return None
    elif source == "git" and kind == "git_snapshot":
        ev.update(label=f"Git · {d.get('branch') or ''} · {len(d.get('files') or [])} archivos cambiados")
    elif source == "build_artifact":
        ev.update(label="Artefacto de build")
    else:
        return None
    return ev


# ---------- 2. PROJECT MATCH --------------------------------------------------------------------------------------
def anchors(conn) -> list[tuple[int, list, list]]:
    by_seed = {r["seed_key"]: r["id"] for r in conn.execute(
        "SELECT id, seed_key FROM projects WHERE seed_key IS NOT NULL AND status NOT IN ('merged','deleted')")}
    out = [(by_seed[s], [re.compile(p) for p in need], [re.compile(p) for p in clue],
            {by_seed[x] for x in SUPERSEDES.get(s, ()) if x in by_seed}) for s, need, clue in ANCHORS if s in by_seed]
    keys = [a[0] for a in ANCHORS] or [""]               # no anchors (a shared copy): «NOT IN ('')» keeps the SQL valid
    for r in conn.execute("SELECT id, name FROM projects WHERE status IN ('active','waiting','someday','paused') "
                          "AND (seed_key IS NULL OR seed_key NOT IN (%s))" % ",".join("?" * len(keys)), keys):
        if len(r["name"]) >= 6:                              # other confirmed projects: their exact name only
            out.append((r["id"], [re.compile(r"(?i)\b" + re.escape(r["name"]) + r"\b")], [], set()))
    return out


def match_text(text: str, rules) -> int | None:
    """The single project a text clearly names, or None (nothing, or ambiguous)."""
    found = [(pid, drops) for pid, need, clue, drops in rules
             if any(p.search(text) for p in need) and (not clue or any(c.search(text) for c in clue))]
    dropped = set().union(*(d for _, d in found)) if found else set()
    hits = list(dict.fromkeys(pid for pid, _ in found if pid not in dropped))
    return hits[0] if len(hits) == 1 else None


def attribute(conn, ev, rules, conv_memory) -> tuple[int | None, str | None]:
    if ev["source"] in (CLAUDE, "git", "build_artifact"):
        seed = REPOS.get(ev["repo"] or "")
        r = conn.execute("SELECT id FROM projects WHERE seed_key=?", (seed,)).fetchone() if seed else None
        if r:
            # a project that supersedes the repository's own (Depuración inside the Barrerapp repo) wins when a prompt
            # names it; the rest of that turn (edits, tests) follows the prompt. Otherwise: the repository's project.
            turn = (CLAUDE, ev["conversation"])
            if ev["text"]:
                pid = match_text(ev["text"], rules)
                if pid is not None and any(a[0] == pid and r[0] in a[3] for a in rules):
                    conv_memory[turn] = pid
                    return pid, "text"
                conv_memory.pop(turn, None)
            elif ev["source"] == CLAUDE and turn in conv_memory:
                return conv_memory[turn], "conversation"
            return r[0], "repo"
        return (match_text(ev["text"], rules), "text") if ev["text"] else (None, None)
    conv = (ev["source"], ev["conversation"])
    if conv in conv_memory:
        return conv_memory[conv], "conversation"
    pid = match_text(ev["label"] or "", rules) if ev["label"] else None
    if pid is None and ev["role"] == "user":
        pid = match_text(ev["text"], rules)
    if pid is not None:
        conv_memory[conv] = pid
        return pid, "text"
    return None, None


# ---------- 3. EXTRACT --------------------------------------------------------------------------------------------
def extract(ev, pid) -> list[dict]:
    """Explicit phrases only. User sentences may propose; assistant sentences only «pending» items, never ideas."""
    out = []
    if not ev["text"] or ev["role"] not in ("user", "assistant"):
        return out
    for s in sentences(ev["text"]):
        if SPECULATIVE.search(s):
            continue                                          # «quizá sería bueno rehacer…» never becomes scope
        if ev["role"] == "user":
            if any(p.search(s) for p in PROJECT_EXPLICIT) and pid is None:
                out.append({"kind": "project", "title": clean_item(ev["label"] or s), "why": "Lo dijiste explícitamente"})
                continue
            m = next((p.search(s) for p in PROJECT_PHRASES if p.search(s)), None)
            if m and pid is None:
                t = clean_item(m.group("x"))
                if t:
                    out.append({"kind": "project", "title": t, "why": "«" + s[:120] + "»"})
                continue
            m = UNIT_USER.search(s)
            if m and pid is not None:
                t = clean_item(m.group("x"))
                if t:
                    w = WHEN.search(s)
                    out.append({"kind": "work_unit", "title": t, "why": "«" + s[:140] + "»"})
                    if w:
                        target = timeutil.shift_day(ev["day"], 1) if fold(w.group(1)) == "manana" else ev["day"]
                        out.append({"kind": "today", "title": t, "day": target, "why": "«" + s[:140] + "»"})
                continue
            if BLOCKER.search(s) and pid is not None:
                out.append({"kind": "blocker", "title": clean_item(s) or s[:100], "why": "Bloqueo mencionado"})
            elif DECISION.search(s) and pid is not None:
                out.append({"kind": "decision", "title": clean_item(s) or s[:100], "why": "Decisión mencionada"})
        else:
            m = UNIT_ASSISTANT.search(s)
            if m and pid is not None:
                t = clean_item(m.group("x"))
                if t:
                    out.append({"kind": "work_unit", "title": t, "why": "Pendiente señalado en la respuesta: «" + s[:120] + "»"})
    return out


def upsert_proposal(conn, kind, pid, title, ev, detail):
    """Same thing from several sources = one proposal with more corroboration, never two."""
    k = key_of(kind, pid or "-", title, detail.get("day", ""))
    row = conn.execute("SELECT evidence, sources FROM proposals WHERE key=?", (k,)).fetchone()
    if row:
        evidence, sources = json.loads(row[0]), json.loads(row[1])
        if ev["id"] not in evidence:
            evidence.append(ev["id"])
        if ev["source"] not in sources:
            sources.append(ev["source"])
        conn.execute("UPDATE proposals SET evidence=?, sources=?, last_seen=? WHERE key=?",
                     (json.dumps(evidence[-50:]), json.dumps(sources), ev["ts"], k))
        return False
    conn.execute("INSERT INTO proposals(key, kind, project_id, title, detail, sources, evidence, first_seen, last_seen) "
                 "VALUES (?,?,?,?,?,?,?,?,?)", (k, kind, pid, title, json.dumps(detail, ensure_ascii=False),
                                               json.dumps([ev["source"]]), json.dumps([ev["id"]]), ev["ts"], ev["ts"]))
    return True


def related_unit(conn, pid, text) -> dict | None:
    """The open/done work unit of this project a text is clearly about (≥ 2 shared significant words)."""
    if not pid or not text:
        return None
    words = tokens(text)
    best, score = None, 1
    for w in workunits.for_project(conn, pid, ("committed", "in_progress", "done")):
        s = len(tokens(w["title"]) & words)
        if s > score:
            best, score = w, s
    return best


# ---------- 4. DERIVED CONTEXT ------------------------------------------------------------------------------------
def process(conn, evidence_conn, full=False) -> dict:
    if full:
        conn.execute("DELETE FROM capture_context")
        conn.execute("DELETE FROM proposals")
        set_state(conn, "last_rowid", 0)
        set_state(conn, "conv_memory", [])
    last = get_state(conn, "last_rowid", 0)
    memory = {(a, b): c for a, b, c in get_state(conn, "conv_memory", [])}
    rules = anchors(conn)
    excluded = set(get_state(conn, "excluded_evidence", []))
    names = {r["id"]: tokens(r["name"]) for r in conn.execute("SELECT id, name FROM projects")}
    stats = {"events": 0, "messages": 0, "claude": 0, "proposals": 0, "attributed": 0}
    session_text = {}
    for rowid, *row in evidence_conn.execute(
            "SELECT rowid, evidence_id, source, session_id, ts, kind, repo, payload FROM raw_evidence WHERE rowid>? "
            "ORDER BY rowid", (last,)):
        last = rowid
        ev = normalize(tuple(row)) if row[0] not in excluded else None
        if not ev:
            continue
        stats["events"] += 1
        stats["messages" if ev["source"] in WEB else "claude"] += 1
        pid, method = attribute(conn, ev, rules, memory)
        stats["attributed"] += pid is not None
        conn.execute("INSERT OR REPLACE INTO capture_context(evidence_id, project_id, method, day, ts, source, kind, label, "
                     "conversation) VALUES (?,?,?,?,?,?,?,?,?)",
                     (ev["id"], pid, method, ev["day"], ev["ts"], ev["source"], ev["kind"], ev["label"], ev["conversation"]))
        if ev["source"] == CLAUDE and ev["text"]:
            session_text.setdefault(ev["conversation"], []).append(ev["text"])
        for item in extract(ev, pid):
            if item["kind"] in ("work_unit", "today") and not tokens(item["title"]) - names.get(pid, set()) - GENERIC:
                continue                                      # «hacer <nombre del proyecto>» is the project itself, not a unit
            detail = {"why": item["why"], **({"day": item["day"]} if item.get("day") else {})}
            stats["proposals"] += upsert_proposal(conn, item["kind"], pid, item["title"], ev, detail)
        if pid and ev["role"] == "user":
            w = related_unit(conn, pid, ev["text"])
            if w:
                workunits.note_activity(conn, w["id"], {"evidence": ev["id"], "source": ev["source"]})
        if pid and ev["kind"] in ("test_run", "build_run") and ev.get("status") == "passed":
            w = related_unit(conn, pid, " ".join(session_text.get(ev["conversation"], [])[-5:]))
            if w:                                              # strong evidence: attached, and «verify» only proposed
                workunits.attach_evidence(conn, w["id"], {"summary": ev["label"], "evidence": ev["id"], "counts": ev.get("counts")})
                workunits.note_activity(conn, w["id"], {"evidence": ev["id"], "source": ev["source"]})
                if w["state"] == "done":
                    stats["proposals"] += upsert_proposal(conn, "verify", pid, w["title"], ev,
                                                          {"why": f"{ev['label']} después de marcarla hecha", "work_unit_id": w["id"]})
    recurring(conn)
    set_state(conn, "last_rowid", last)
    set_state(conn, "conv_memory", [[a, b, c] for (a, b), c in memory.items()])
    conn.commit()
    return stats


def recurring(conn):
    """Several coherent sessions about the same unattributed conversation (≥ 3 different days) → «esto parece un
    proyecto». Proposed, never activated."""
    for conv, label, days, first, last in conn.execute(
            "SELECT conversation, MAX(label), COUNT(DISTINCT day), MIN(ts), MAX(ts) FROM capture_context "
            "WHERE project_id IS NULL AND source IN ('chatgpt_web','claude_web') AND conversation IS NOT NULL "
            "GROUP BY source, conversation HAVING COUNT(DISTINCT day) >= 3"):
        title = clean_item(label or "") or "Conversación recurrente"
        ev = {"id": f"recurring:{conv}", "source": "recurring", "ts": last}
        upsert_proposal(conn, "project", None, title, ev, {"why": f"Conversación activa en {days} días distintos"})


# ---------- sync (startup + periodic) ------------------------------------------------------------------------------
def sync(conn, data_dir=None, full=False) -> dict:
    """Ingest both spools (if configured), then the batch. Quick when there is nothing new."""
    from .capture import store, web
    t0 = time.time()
    ingested, error = 0, None
    try:
        if store.load(data_dir):
            ingested += store.ingest(data_dir).get("inserted", 0)
        if web.load(data_dir):
            ingested += web.ingest(data_dir).get("inserted", 0)
        stats = {"events": 0, "messages": 0, "claude": 0, "proposals": 0}
        ev_path = (config.data_dir() if data_dir is None else data_dir)
        from pathlib import Path
        if (Path(ev_path) / store.EVIDENCE_NAME).is_file():
            econn = store.connect(data_dir)
            try:
                stats = process(conn, econn, full=full)
            finally:
                econn.close()
    except Exception as e:                                    # shown in Ajustes → Fuentes, never a crash
        stats = {"events": 0, "messages": 0, "claude": 0, "proposals": 0}
        error = f"{type(e).__name__}: {e}"[:300]
    conn.execute("INSERT INTO sync_log(at, ingested, events, messages, claude, proposals, error) VALUES (?,?,?,?,?,?,?)",
                 (time.time(), ingested, stats["events"], stats["messages"], stats["claude"], stats["proposals"], error))
    conn.execute("DELETE FROM sync_log WHERE id < (SELECT MAX(id) - 500 FROM sync_log)")
    conn.commit()
    return {"ingested": ingested, **stats, "error": error, "seconds": round(time.time() - t0, 3)}


def exclude(conn, evidence_ids, reason) -> int:
    """Raw evidence known to be wrong (e.g. history an old extension version took for new messages) stays in
    evidence.db (append-only) but never feeds the derived context again. Recorded with its reason."""
    ids = sorted(set(get_state(conn, "excluded_evidence", [])) | set(evidence_ids))
    set_state(conn, "excluded_evidence", ids)
    log_ = get_state(conn, "excluded_log", [])
    log_.append({"at": time.time(), "count": len(set(evidence_ids)), "reason": reason})
    set_state(conn, "excluded_log", log_)
    n = conn.execute("DELETE FROM capture_context WHERE evidence_id IN (%s)" % ",".join("?" * len(evidence_ids)),
                     list(evidence_ids)).rowcount if evidence_ids else 0
    conn.commit()
    return n


def last_sync(conn) -> dict | None:
    r = conn.execute("SELECT at, error FROM sync_log ORDER BY id DESC LIMIT 1").fetchone()
    if not r:
        return None
    start, _ = timeutil.day_bounds(timeutil.today())
    tot = conn.execute("SELECT COALESCE(SUM(messages),0), COALESCE(SUM(claude),0), COALESCE(SUM(proposals),0) "
                       "FROM sync_log WHERE at>=?", (start,)).fetchone()
    return {"at": r[0], "error": r[1], "today": {"messages": tot[0], "claude": tot[1], "proposals": tot[2]}}


# ---------- reading: proposals, context, suggestions ---------------------------------------------------------------
def decisions(conn) -> dict:
    return {k: d for k, d in conn.execute("SELECT key, decision FROM proposal_decisions ORDER BY id")}


def decide(conn, key, decision, detail=None):
    conn.execute("INSERT INTO proposal_decisions(key, decision, detail, at) VALUES (?,?,?,?)",
                 (key, decision, detail, time.time()))
    conn.commit()


def open_proposals(conn, kinds=None, project_id=...) -> list[dict]:
    dec = decisions(conn)
    sql, args = "SELECT * FROM proposals", []
    where = []
    if kinds:
        where.append("kind IN (%s)" % ",".join("?" * len(kinds)))
        args += list(kinds)
    if project_id is not ...:
        where.append("project_id IS ?")
        args.append(project_id)
    if where:
        sql += " WHERE " + " AND ".join(where)
    out = []
    for r in conn.execute(sql + " ORDER BY last_seen DESC", args):
        if r["key"] in dec:
            continue
        p = dict(r)
        p["detail"], p["sources"], p["evidence"] = json.loads(p["detail"]), json.loads(p["sources"]), json.loads(p["evidence"])
        p["corroboration"] = len(p["evidence"])
        out.append(p)
    return out


def project_proposals(conn, pid) -> list[dict]:
    """What a project shows: at most MAX_OPEN_PER_PROJECT proposed work units (most corroborated, then newest),
    plus blockers and decisions. Titles already present as work units are not proposed again."""
    have = {fold(w["title"]) for w in workunits.for_project(conn, pid)}
    props = [p for p in open_proposals(conn, project_id=pid) if fold(p["title"]) not in have]
    units = sorted([p for p in props if p["kind"] == "work_unit"], key=lambda p: (-p["corroboration"], -p["last_seen"]))
    return units[:MAX_OPEN_PER_PROJECT] + [p for p in props if p["kind"] in ("blocker", "decision", "verify")][:4]


def project_context(conn, pid, limit=6) -> dict:
    rows = [dict(r) for r in conn.execute("SELECT * FROM capture_context WHERE project_id=? ORDER BY ts DESC LIMIT 60", (pid,))]
    today = timeutil.today()
    recent, seen = [], set()
    for r in rows:                                            # one line per conversation / session
        k = (r["source"], r["conversation"] or r["evidence_id"],
             r["kind"] if r["source"] == "git" or r["kind"] in ("test_run", "build_run") else "")
        if k in seen:
            continue
        seen.add(k)
        recent.append({"ts": r["ts"], "source": r["source"], "label": r["label"], "kind": r["kind"]})
        if len(recent) >= limit:
            break
    act = conn.execute("SELECT source, COUNT(*) FROM capture_context WHERE project_id=? AND day=? GROUP BY source",
                       (pid, today)).fetchall()
    return {"last_activity": rows[0]["ts"] if rows else None, "recent": recent, "today": {s: n for s, n in act}}


def suggest_today(conn, tconn, day=None, limit=SUGGEST_MAX) -> list[dict]:
    """Up to three things worth doing today. Never put into Today automatically."""
    day = day or timeutil.today()
    dec = decisions(conn)
    in_today = set(workunits.today_refs(tconn))
    active = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM projects WHERE status='active'")}
    out, used = [], set()

    def add(item):
        if len(out) < limit and item["key"] not in dec and item.get("work_unit_id") not in used:
            out.append(item)
            if item.get("work_unit_id"):
                used.add(item["work_unit_id"])

    for p in open_proposals(conn, kinds=("today",)):
        if p["detail"].get("day") != day or p["project_id"] not in active:
            continue
        w = related_unit(conn, p["project_id"], p["title"])
        if w and w["id"] in in_today:
            continue
        add({"key": p["key"], "kind": "proposal", "proposal_key": p["key"], "work_unit_id": w and w["id"],
             "project_id": p["project_id"], "project": active[p["project_id"]], "title": w["title"] if w else p["title"],
             "why": "Lo mencionaste para hoy" if p["detail"].get("day") == day else p["detail"].get("why")})
    recent = {r[0]: r[1] for r in conn.execute(
        "SELECT project_id, MAX(ts) FROM capture_context WHERE project_id IS NOT NULL AND ts>? GROUP BY project_id",
        (time.time() - 3 * 86400,))}
    units = [dict(r) for r in conn.execute(
        "SELECT * FROM work_units WHERE state IN ('in_progress','committed') AND is_demo=0 ORDER BY id")]
    units = [w for w in units if w["project_id"] in active and w["id"] not in in_today]
    units.sort(key=lambda w: (w["state"] != "in_progress", -(recent.get(w["project_id"]) or 0), w["position"], w["id"]))
    for w in units:
        why = ("En curso" if w["state"] == "in_progress" else
               "Trabajaste en este proyecto estos días" if recent.get(w["project_id"]) else "Comprometida y abierta")
        add({"key": f"today:wu:{w['id']}:{day}", "kind": "work_unit", "work_unit_id": w["id"], "project_id": w["project_id"],
             "project": active[w["project_id"]], "title": w["title"], "why": why})
    return out
