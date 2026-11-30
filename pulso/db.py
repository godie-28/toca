"""Main SQLite store: facts (projects, signals, corrections) + rebuildable projections
(episodes, daily_pulse). Manual tasks live in a separate database (see tasks.py)."""
import sqlite3
from datetime import datetime
from pathlib import Path

from . import config

MIGRATIONS = [
    """
    CREATE TABLE projects (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        objective TEXT NOT NULL DEFAULT '',
        current_milestone TEXT NOT NULL DEFAULT '',
        progress_criterion TEXT NOT NULL DEFAULT '',
        basic_expected_movement TEXT NOT NULL DEFAULT '',
        expected_every_days INTEGER NOT NULL DEFAULT 2,
        keywords TEXT NOT NULL DEFAULT '',
        active INTEGER NOT NULL DEFAULT 1,
        is_demo INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    );
    -- Observed facts. Append-only, deduplicated by dedup_key.
    CREATE TABLE signals (
        id INTEGER PRIMARY KEY,
        dedup_key TEXT NOT NULL UNIQUE,
        ts REAL NOT NULL,
        duration_s REAL,
        source TEXT NOT NULL,
        type TEXT NOT NULL,
        reference TEXT,
        metadata TEXT NOT NULL DEFAULT '{}',
        confidence REAL NOT NULL DEFAULT 1.0,
        candidate_project_id INTEGER,
        is_demo INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL
    );
    CREATE INDEX signals_ts ON signals(ts);
    -- Human corrections. Append-only: never edited, never deleted (except demo data).
    CREATE TABLE corrections (
        id INTEGER PRIMARY KEY,
        created_at REAL NOT NULL,
        signal_key TEXT NOT NULL,
        kind TEXT NOT NULL,
        value TEXT,
        note TEXT,
        is_demo INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX corrections_key ON corrections(signal_key);
    -- Projections: always rebuildable from the tables above.
    CREATE TABLE episodes (
        id INTEGER PRIMARY KEY,
        day TEXT NOT NULL,
        episode_key TEXT NOT NULL,
        kind TEXT NOT NULL,
        title TEXT NOT NULL,
        project_id INTEGER,
        start_ts REAL,
        end_ts REAL,
        attention_s REAL NOT NULL DEFAULT 0,
        signal_keys TEXT NOT NULL DEFAULT '[]',
        details TEXT NOT NULL DEFAULT '{}',
        computed_at REAL NOT NULL
    );
    CREATE INDEX episodes_day ON episodes(day);
    CREATE TABLE daily_pulse (
        day TEXT NOT NULL,
        project_id INTEGER NOT NULL,
        status TEXT NOT NULL,
        reason TEXT NOT NULL,
        evidence TEXT NOT NULL DEFAULT '[]',
        computed_at REAL NOT NULL,
        PRIMARY KEY (day, project_id)
    );
    CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
    """,
    # v2: projects are discovered from ChatGPT and confirmed by the user.
    """
    CREATE TABLE projects_v2 (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        -- candidate | active | waiting | paused | closed | discarded | not_project | merged | deleted
        status TEXT NOT NULL DEFAULT 'candidate',
        suggestion TEXT,                 -- discovery verdict while candidate
        origin TEXT NOT NULL DEFAULT 'discovered',  -- discovered | manual
        merged_into INTEGER,
        cadence_days INTEGER,            -- optional override; normally inferred
        discovery TEXT NOT NULL DEFAULT '{}',
        is_demo INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        deleted_at REAL
    );
    INSERT INTO projects_v2(id, name, status, origin, cadence_days, is_demo, created_at, updated_at)
        SELECT id, name, CASE active WHEN 1 THEN 'active' ELSE 'paused' END, 'manual', expected_every_days,
               is_demo, created_at, updated_at FROM projects;
    -- Which project a ChatGPT conversation belongs to. Append-only: the latest row wins.
    CREATE TABLE conversation_links (
        id INTEGER PRIMARY KEY,
        conversation_id TEXT NOT NULL,
        project_id INTEGER,              -- NULL = explicitly "no project"
        source TEXT NOT NULL,            -- auto | user | merge
        created_at REAL NOT NULL,
        is_demo INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX conversation_links_conv ON conversation_links(conversation_id);
    INSERT INTO conversation_links(conversation_id, project_id, source, created_at, is_demo)
        SELECT DISTINCT json_extract(metadata, '$.conversation_id'), candidate_project_id, 'auto', created_at, is_demo
        FROM signals WHERE type = 'chatgpt_conversation_day' AND candidate_project_id IS NOT NULL;
    -- Values the user accepted or corrected (name, objective...). Append-only.
    CREATE TABLE project_facts (
        id INTEGER PRIMARY KEY,
        project_id INTEGER NOT NULL,
        field TEXT NOT NULL,
        value TEXT,
        source TEXT NOT NULL,            -- accepted | edited | manual | dismissed
        created_at REAL NOT NULL,
        is_demo INTEGER NOT NULL DEFAULT 0
    );
    INSERT INTO project_facts(project_id, field, value, source, created_at, is_demo)
        SELECT id, 'objective', objective, 'manual', created_at, is_demo FROM projects WHERE objective != '';
    -- Human-visible history of project lifecycle changes. Append-only.
    CREATE TABLE project_log (
        id INTEGER PRIMARY KEY,
        project_id INTEGER NOT NULL,
        action TEXT NOT NULL,
        detail TEXT,
        created_at REAL NOT NULL,
        is_demo INTEGER NOT NULL DEFAULT 0
    );
    -- Accepted milestones (verifiable states, never tasks). Reached ones stay as history.
    CREATE TABLE milestones (
        id INTEGER PRIMARY KEY,
        project_id INTEGER NOT NULL,
        title TEXT NOT NULL,
        criterion TEXT,
        status TEXT NOT NULL DEFAULT 'current',  -- current | reached | replaced
        source TEXT NOT NULL,                    -- accepted | edited | manual
        started_at REAL NOT NULL,
        reached_at REAL,
        evidence TEXT NOT NULL DEFAULT '{}',
        is_demo INTEGER NOT NULL DEFAULT 0
    );
    INSERT INTO milestones(project_id, title, criterion, source, started_at, is_demo)
        SELECT id, current_milestone, NULLIF(progress_criterion, ''), 'manual', created_at, is_demo
        FROM projects WHERE current_milestone != '';
    DROP TABLE projects;
    ALTER TABLE projects_v2 RENAME TO projects;
    -- Projections (rebuildable): per-day project events and relative position.
    CREATE TABLE project_events (
        id INTEGER PRIMARY KEY,
        day TEXT NOT NULL,
        project_id INTEGER NOT NULL,
        type TEXT NOT NULL,              -- progress | scope_increase | scope_reduction | decision | blocker | milestone_signal
        text TEXT,
        reference TEXT,
        signal_key TEXT,
        computed_at REAL NOT NULL
    );
    CREATE INDEX project_events_day ON project_events(day);
    CREATE TABLE project_position (
        day TEXT NOT NULL,
        project_id INTEGER NOT NULL,
        milestone TEXT,
        resolved INTEGER NOT NULL,
        required INTEGER NOT NULL,
        position REAL NOT NULL,
        computed_at REAL NOT NULL,
        PRIMARY KEY (day, project_id)
    );
    """,
    # v3: versioned seed projects + minimal user-given description used only for matching.
    """
    ALTER TABLE projects ADD COLUMN seed_key TEXT;
    ALTER TABLE projects ADD COLUMN hint TEXT;
    """,
    # v4: capture abstraction. Every ingest is recorded with its source, coverage (how up to date the
    # source snapshot is) and provenance; links carry how and how confidently they were made.
    """
    CREATE TABLE import_runs (
        id INTEGER PRIMARY KEY,
        source_id TEXT NOT NULL,
        adapter_version TEXT NOT NULL,
        analyzer TEXT NOT NULL,
        imported_at REAL NOT NULL,
        coverage_until REAL,              -- the source is believed complete up to this instant
        newest_item_ts REAL,
        oldest_item_ts REAL,
        records INTEGER NOT NULL,
        conversations INTEGER NOT NULL,
        origin TEXT,                      -- e.g. export file name + sha1
        is_demo INTEGER NOT NULL DEFAULT 0
    );
    ALTER TABLE conversation_links ADD COLUMN method TEXT;
    ALTER TABLE conversation_links ADD COLUMN confidence REAL;
    """,
    # v5: ground truth layer. Facts the owner (or a document the owner provided) states about a project,
    # with explicit provenance. Never written by inference, never touched by reanalysis or recompute;
    # a newer version of the same source retires items (retired_in) instead of deleting them.
    """
    CREATE TABLE ground_truth (
        id INTEGER PRIMARY KEY,
        project_id INTEGER NOT NULL,
        kind TEXT NOT NULL,          -- subtitle|status|objective|principle|progress|scope_change|milestone_reached|
                                     -- milestone_current|milestone_next|evidence|risk|confidence
        text TEXT NOT NULL,
        seq INTEGER NOT NULL,        -- order within its kind, as written in the source
        certainty TEXT NOT NULL,     -- confirmed | probable | provisional | unknown
        event_date TEXT,             -- NULL = the source gives no date
        known_on TEXT NOT NULL,      -- date of the source document
        source TEXT NOT NULL,        -- 'ground_truth'
        source_ref TEXT NOT NULL,    -- e.g. PROJECT_GROUND_TRUTH_SEED.md
        source_version TEXT NOT NULL,
        imported_at REAL NOT NULL,
        retired_in TEXT,
        UNIQUE (project_id, kind, text, source_ref)
    );
    CREATE INDEX ground_truth_project ON ground_truth(project_id);
    """,
    # v6: owner decisions about marks. Badge files live in <data>/badges/<sha256>/ (content-addressed, never
    # deleted); links are append-only (the latest row per target wins; badge_id NULL = removed). Institution
    # declarations made in the UI are append-only too (institution_key NULL = «no confirmada»).
    """
    CREATE TABLE badge_assets (
        id TEXT PRIMARY KEY,               -- sha256 of the original file
        kind TEXT NOT NULL,                -- svg | png
        original_name TEXT,                -- file name only, never the source path
        bytes INTEGER NOT NULL,
        width INTEGER, height INTEGER,
        sizes TEXT NOT NULL DEFAULT '[]',  -- derived PNG sizes
        created_at REAL NOT NULL
    );
    CREATE TABLE badge_links (
        id INTEGER PRIMARY KEY,
        target_type TEXT NOT NULL CHECK (target_type IN ('project', 'institution')),
        target_key TEXT NOT NULL,          -- project id or institution key
        badge_id TEXT,
        created_at REAL NOT NULL
    );
    CREATE TABLE institution_links (
        id INTEGER PRIMARY KEY,
        project_id INTEGER NOT NULL,
        institution_key TEXT,
        institution_name TEXT,
        created_at REAL NOT NULL
    );
    """,
    # v7 (Barrerapp V1): PROJECT → WORK UNITS → TODAY, proposals from capture and the derived recent context.
    """
    CREATE TABLE work_units (
        id INTEGER PRIMARY KEY,
        project_id INTEGER NOT NULL,
        title TEXT NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('proposed','committed','in_progress','done','verified','discarded')),
        origin TEXT NOT NULL DEFAULT 'user',      -- user | v1_seed | proposal | capture
        proposal_key TEXT,                        -- accepted from this proposal
        position INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        done_at REAL,
        is_demo INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX work_units_project ON work_units(project_id, state);
    -- Every change of a work unit, who made it and why. Append-only.
    CREATE TABLE work_unit_log (
        id INTEGER PRIMARY KEY,
        work_unit_id INTEGER NOT NULL,
        action TEXT NOT NULL,                     -- created | state | renamed | evidence
        from_state TEXT, to_state TEXT,
        origin TEXT NOT NULL,                     -- user | capture | v1_seed
        detail TEXT, evidence TEXT,
        at REAL NOT NULL
    );
    CREATE TRIGGER work_unit_log_no_update BEFORE UPDATE ON work_unit_log BEGIN SELECT RAISE(ABORT, 'append-only'); END;
    CREATE TRIGGER work_unit_log_no_delete BEFORE DELETE ON work_unit_log BEGIN SELECT RAISE(ABORT, 'append-only'); END;
    -- Proposals derived in batch from captured evidence (recomputable). The owner's answers live in proposal_decisions.
    CREATE TABLE proposals (
        key TEXT PRIMARY KEY,                     -- stable: kind + project + normalized title
        kind TEXT NOT NULL,                       -- project | work_unit | today | blocker | decision | verify | recurring
        project_id INTEGER,
        work_unit_id INTEGER,
        title TEXT NOT NULL,
        detail TEXT NOT NULL DEFAULT '{}',
        sources TEXT NOT NULL DEFAULT '[]',       -- chatgpt_web | claude_web | claude_code_hook | git …
        evidence TEXT NOT NULL DEFAULT '[]',      -- raw_evidence ids (corroboration, never counted twice)
        first_seen REAL NOT NULL,
        last_seen REAL NOT NULL
    );
    CREATE TABLE proposal_decisions (
        id INTEGER PRIMARY KEY,
        key TEXT NOT NULL,
        decision TEXT NOT NULL,                   -- accepted | ignored | dismissed | waiting | someday | not_project …
        detail TEXT,
        at REAL NOT NULL
    );
    CREATE INDEX proposal_decisions_key ON proposal_decisions(key);
    CREATE TRIGGER proposal_decisions_no_update BEFORE UPDATE ON proposal_decisions BEGIN SELECT RAISE(ABORT, 'append-only'); END;
    CREATE TRIGGER proposal_decisions_no_delete BEFORE DELETE ON proposal_decisions BEGIN SELECT RAISE(ABORT, 'append-only'); END;
    -- Recent context: one row per captured evidence attributed (or not) to a project. Recomputable from evidence.db.
    CREATE TABLE capture_context (
        evidence_id TEXT PRIMARY KEY,
        project_id INTEGER,                       -- NULL = not attributed (ambiguous or unknown)
        method TEXT,                              -- how it was attributed: conversation | text | repo
        day TEXT NOT NULL,
        ts REAL NOT NULL,
        source TEXT NOT NULL,
        kind TEXT NOT NULL,
        label TEXT,                               -- conversation title / repository / test result: never message text
        conversation TEXT
    );
    CREATE INDEX capture_context_project ON capture_context(project_id, ts);
    CREATE TABLE flow_state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE sync_log (
        id INTEGER PRIMARY KEY, at REAL NOT NULL, ingested INTEGER NOT NULL DEFAULT 0, events INTEGER NOT NULL DEFAULT 0,
        messages INTEGER NOT NULL DEFAULT 0, claude INTEGER NOT NULL DEFAULT 0, proposals INTEGER NOT NULL DEFAULT 0,
        error TEXT
    );
    """,
    """
    -- Emblem chosen for a project (2026-11-30): an icon from the library («ico:NAME») or an institution emblem.
    -- Append-only; the latest row wins; emblem NULL = back to the default (its institution's emblem or none).
    CREATE TABLE project_emblems (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, emblem TEXT, created_at REAL NOT NULL);
    CREATE INDEX project_emblems_project ON project_emblems(project_id, id);
    CREATE TRIGGER project_emblems_no_update BEFORE UPDATE ON project_emblems BEGIN SELECT RAISE(ABORT, 'append-only'); END;
    CREATE TRIGGER project_emblems_no_delete BEFORE DELETE ON project_emblems BEGIN SELECT RAISE(ABORT, 'append-only'); END;
    """,
]


def migrate(conn: sqlite3.Connection, migrations=MIGRATIONS) -> None:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    for i in range(version, len(migrations)):
        conn.executescript(migrations[i])
        conn.execute(f"PRAGMA user_version = {i + 1}")
    conn.commit()


def backup(conn: sqlite3.Connection, path: Path, label: str) -> Path:
    """Consistent copy of a live database into <data>/backups/ (never overwrites)."""
    folder = config.data_dir() / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{Path(path).stem}-{label}-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}.db"
    dst = sqlite3.connect(str(target))
    with dst:
        conn.backup(dst)
    dst.close()
    return target


def open_db(path: Path, migrations) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if 0 < version < len(migrations):
        backup(conn, path, f"before-v{len(migrations)}")  # existing data: keep a copy before migrating
    migrate(conn, migrations)
    return conn


def connect(path: Path | None = None) -> sqlite3.Connection:
    return open_db(path or config.main_db_path(), MIGRATIONS)


def get_meta(conn, key, default=None):
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def set_meta(conn, key, value):
    conn.execute("INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (key, value))
    conn.commit()
