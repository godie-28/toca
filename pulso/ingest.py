"""SemanticSource batch → raw-evidence signals (one per conversation and local day).

All ChatGPT-family sources share the signal family "chatgpt" and the dedup key
(conversation_id, day), so a future live source and the export converge on the same evidence
instead of duplicating it. Each signal records provenance (source, adapter, origin) and the
analyzer that produced its features; each ingest is logged in import_runs with its coverage.
"""
from collections import defaultdict

from . import analysis, signals, timeutil
from .sources import SourceBatch

SIGNAL_TYPE = "chatgpt_conversation_day"
SIGNAL_SOURCE = "chatgpt"
ANALYZER_ID = f"heuristic-v{analysis.FEATURES_VERSION}"


def ingest(conn, batch: SourceBatch, is_demo=False, discover=True) -> dict:
    groups = defaultdict(list)
    for r in batch.records:
        groups[(r.conversation_id, timeutil.local_day(r.timestamp))].append(r)
    new = updated = 0
    days = set()
    for (cid, day), recs in sorted(groups.items(), key=lambda kv: kv[0]):
        recs.sort(key=lambda r: r.timestamp)
        title = next((r.title for r in recs if r.title), "")
        feats = analysis.conversation_day_features(title, [r.text for r in recs])
        feats.update({
            "conversation_id": cid, "user_messages": len(recs),
            "first_ts": recs[0].timestamp, "last_ts": recs[-1].timestamp,
            "analyzer": ANALYZER_ID,
            "provenance": {"source_id": batch.source_id, "adapter_version": batch.adapter_version,
                           "imported_at": batch.imported_at, **batch.provenance},
        })
        url = next((r.url for r in recs if r.url), None)
        created = signals.record(conn, source=SIGNAL_SOURCE, type=SIGNAL_TYPE, ts=recs[0].timestamp,
                                 dedup_parts=(cid, day), duration_s=recs[-1].timestamp - recs[0].timestamp,
                                 reference=url, metadata=feats, is_demo=is_demo, update=True, commit=False)
        new += created
        updated += not created
        days.add(day)
    conversations = len({cid for cid, _ in groups})
    cur = conn.execute(
        "INSERT INTO import_runs(source_id, adapter_version, analyzer, imported_at, coverage_until, newest_item_ts, "
        "oldest_item_ts, records, conversations, origin, is_demo) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (batch.source_id, batch.adapter_version, ANALYZER_ID, batch.imported_at, batch.coverage_until,
         batch.newest_ts, batch.oldest_ts, len(batch.records), conversations,
         " ".join(f"{k}={v}" for k, v in batch.provenance.items()), int(is_demo)))
    conn.commit()
    result = {"conversations": conversations, "new_signals": new, "updated_signals": updated,
              "days": sorted(days), "import_run": cur.lastrowid, "source_id": batch.source_id}
    if discover:
        from . import discovery
        result["discovery"] = discovery.run(conn)
    return result
