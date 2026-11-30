"""Semantic freshness: how up to date is what Barrerapp knows from ChatGPT?

Freshness is about *coverage* (until when the source is believed complete), not about the last
message: if the owner did not use ChatGPT for three days but imported a snapshot today, the data
is fresh and the silence is real. If the newest snapshot is from three days ago, everything after
it is unknown, not "no activity".

  unknown  no semantic import yet
  fresh    coverage within FRESH_HOURS of the reference time
  delayed  coverage within DELAYED_HOURS
  stale    older than that
"""
from datetime import datetime

from . import timeutil

FRESH_HOURS = 24
DELAYED_HOURS = 72
LABELS = {"fresh": "al día", "delayed": "con retraso", "stale": "desactualizado", "unknown": "sin datos"}


def coverage(conn, include_demo=True):
    """(coverage_until, last_import_at) across all semantic sources."""
    where = "" if include_demo else " WHERE is_demo=0"
    row = conn.execute(f"SELECT MAX(COALESCE(coverage_until, newest_item_ts)), MAX(imported_at) FROM import_runs{where}"
                       ).fetchone()
    cov, last = row[0], row[1]
    if cov is None:  # data imported before import_runs existed: newest evidence is the best bound
        r = conn.execute("SELECT MAX(json_extract(metadata, '$.last_ts')) FROM signals WHERE type=?"
                         + ("" if include_demo else " AND is_demo=0"), ("chatgpt_conversation_day",)).fetchone()
        cov = r[0]
    return cov, last


def state(conn, day: str | None = None, now: float | None = None) -> dict:
    """Freshness of semantic evidence as seen from `day` (default today)."""
    now = now or timeutil.now()
    cov, last = coverage(conn)
    ref = now
    if day and day < timeutil.local_day(now):
        ref = timeutil.day_bounds(day)[1]  # end of that day
    if cov is None:
        st, lag = "unknown", None
    else:
        lag = max(0.0, (ref - cov) / 3600)
        st = "fresh" if lag <= FRESH_HOURS else "delayed" if lag <= DELAYED_HOURS else "stale"
    return {"state": st, "label": LABELS[st],
            "coverage_until": cov, "coverage_day": timeutil.local_day(cov) if cov else None,
            "coverage_text": datetime.fromtimestamp(cov).strftime("%Y-%m-%d %H:%M") if cov else None,
            "last_import_at": last, "lag_hours": round(lag, 1) if lag is not None else None}


def horizon_day(conn, day: str) -> str | None:
    """Last local day the semantic evidence can speak about (never beyond `day`)."""
    cov, _ = coverage(conn)
    if cov is None:
        return None
    return min(day, timeutil.local_day(cov))
