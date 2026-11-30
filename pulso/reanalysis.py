"""Re-analysis: rebuild every derived interpretation without losing owner decisions.

Layers (see archivo/fases-anteriores/SEMANTIC_SPIKE_REPORT.md):
  raw evidence      data/archive/* (export files as downloaded), OS signals
  derived evidence  chatgpt_conversation_day signals (features from analyzer version N, re-derivable
                    from the archive), automatic conversation links, untouched discovered candidates,
                    and all projections (episodes, daily_pulse, project_events, project_position)
  owner decisions   user/merge/confirmed links, project statuses changed by the owner, facts,
                    milestones, corrections, renames, deletions — never touched here
  ground truth      the `ground_truth` table (owner-provided knowledge) — never touched here

Steps: backup → (optionally) re-extract features from archived exports with the current analyzer →
drop automatic links and projections → run discovery again → remove discovered projects that the
owner never touched and that no longer have evidence. Confirmed/rejected/merged/deleted projects
keep their IDs; untouched candidates keep theirs when the same identity is found again.
"""
from pathlib import Path

from . import chatgpt, config, db, discovery, ingest
from .sources.chatgpt_export import ChatGPTExportSource

PROJECTIONS = ("episodes", "daily_pulse", "project_events", "project_position")


def _untouched_discovered(conn) -> list[int]:
    """Discovered projects with no owner decision of any kind."""
    out = []
    for (pid,) in conn.execute("SELECT id FROM projects WHERE origin='discovered' AND status IN "
                               "('candidate', 'not_project') AND merged_into IS NULL"):
        owner = conn.execute(
            "SELECT (SELECT COUNT(*) FROM project_log WHERE project_id=? AND action NOT IN ('discovered', 'auto_activity'))"
            " + (SELECT COUNT(*) FROM project_facts WHERE project_id=?)"
            " + (SELECT COUNT(*) FROM milestones WHERE project_id=?)"
            " + (SELECT COUNT(*) FROM conversation_links WHERE project_id=? AND source != 'auto')",
            (pid, pid, pid, pid)).fetchone()[0]
        if not owner:
            out.append(pid)
    return out


def reanalyze(conn, from_archives: bool = True, archives: list[Path] | None = None) -> dict:
    backup = db.backup(conn, config.main_db_path(), "before-reanalysis")
    reextracted = 0
    if from_archives:
        for f in archives if archives is not None else chatgpt.archived_exports():
            batch = ChatGPTExportSource(raw=f.read_bytes(), origin=f"archive:{f.name}").read()
            reextracted += ingest.ingest(conn, batch, discover=False)["conversations"]
    removed_links = conn.execute("DELETE FROM conversation_links WHERE source='auto'").rowcount
    for t in PROJECTIONS:
        conn.execute(f"DELETE FROM {t}")
    conn.commit()
    untouched_before = set(_untouched_discovered(conn))
    result = discovery.run(conn)
    linked = {r[0] for r in conn.execute("SELECT DISTINCT project_id FROM conversation_links WHERE project_id IS NOT NULL")}
    orphans = [pid for pid in untouched_before if pid not in linked]
    for pid in orphans:  # pure interpretation that the new analysis no longer supports
        conn.execute("DELETE FROM project_log WHERE project_id=?", (pid,))
        conn.execute("DELETE FROM projects WHERE id=?", (pid,))
    conn.commit()
    return {"backup": str(backup), "reextracted_conversations": reextracted, "removed_auto_links": removed_links,
            "removed_orphan_candidates": len(orphans), "discovery": result}
