"""Signal recording with deduplication and a privacy guard for OS-collector signals."""
import hashlib
import json

from . import timeutil

# The only metadata the OS collector may ever persist.
OS_ALLOWED_METADATA = {"app", "kind"}
OS_ALLOWED_TYPES = {"app_session", "idle"}


class PrivacyError(ValueError):
    pass


def make_key(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()


def _check_privacy(source, type_, reference, metadata):
    if source != "os":
        return
    if type_ not in OS_ALLOWED_TYPES:
        raise PrivacyError(f"OS signal type not allowed: {type_}")
    if reference is not None:
        raise PrivacyError("OS signals cannot carry a reference")
    extra = set(metadata) - OS_ALLOWED_METADATA
    if extra:
        raise PrivacyError(f"OS signal metadata not allowed: {sorted(extra)}")


def record(conn, *, source, type, ts, dedup_parts, duration_s=None, reference=None, metadata=None,
           confidence=1.0, candidate_project_id=None, is_demo=False, update=False, commit=True) -> bool:
    """Insert a signal. Returns True if a new row was created.

    With update=True an existing signal with the same key gets its content refreshed
    (used when a newer ChatGPT export contains more messages for the same conversation-day).
    """
    metadata = metadata or {}
    _check_privacy(source, type, reference, metadata)
    key = make_key(source, type, *dedup_parts)
    conflict = ("DO UPDATE SET ts=excluded.ts, duration_s=excluded.duration_s, reference=excluded.reference, "
                "metadata=excluded.metadata, confidence=excluded.confidence, "
                "candidate_project_id=excluded.candidate_project_id") if update else "DO NOTHING"
    before = conn.total_changes
    exists = conn.execute("SELECT 1 FROM signals WHERE dedup_key=?", (key,)).fetchone()
    conn.execute(
        f"""INSERT INTO signals(dedup_key, ts, duration_s, source, type, reference, metadata, confidence,
                                candidate_project_id, is_demo, created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(dedup_key) {conflict}""",
        (key, ts, duration_s, source, type, reference, json.dumps(metadata, ensure_ascii=False), confidence,
         candidate_project_id, int(is_demo), timeutil.now()))
    if commit:
        conn.commit()
    return not exists and conn.total_changes > before


def for_range(conn, start_ts, end_ts, types=None):
    sql = "SELECT * FROM signals WHERE ts >= ? AND ts < ?"
    args = [start_ts, end_ts]
    if types:
        sql += " AND type IN (%s)" % ",".join("?" * len(types))
        args += list(types)
    rows = conn.execute(sql + " ORDER BY ts", args).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["metadata"] = json.loads(d["metadata"])
        out.append(d)
    return out
