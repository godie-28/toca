"""Readable export of everything important (JSON + CSV) into data/export/<timestamp>/."""
import csv
import json
from datetime import datetime

from . import config


def _rows(conn, sql):
    out = []
    for r in conn.execute(sql):
        d = dict(r)
        for k in ("metadata", "evidence", "signal_keys", "details"):
            if isinstance(d.get(k), str):
                d[k] = json.loads(d[k])
        out.append(d)
    return out


def export_all(conn, tconn):
    folder = config.data_dir() / "export" / datetime.now().strftime("%Y%m%d-%H%M%S")
    folder.mkdir(parents=True, exist_ok=True)
    tables = {
        "projects": _rows(conn, "SELECT * FROM projects ORDER BY id"),
        "signals": _rows(conn, "SELECT * FROM signals ORDER BY ts"),
        "corrections": _rows(conn, "SELECT * FROM corrections ORDER BY id"),
        "episodes": _rows(conn, "SELECT * FROM episodes ORDER BY day, start_ts"),
        "daily_pulse": _rows(conn, "SELECT * FROM daily_pulse ORDER BY day, project_id"),
        "ground_truth": _rows(conn, "SELECT * FROM ground_truth ORDER BY project_id, kind, seq"),
        "tasks": _rows(tconn, "SELECT * FROM tasks ORDER BY status, position"),
    }
    for name, rows in tables.items():
        (folder / f"{name}.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    for name in ("daily_pulse", "tasks", "projects"):
        rows = tables[name]
        if rows:
            with open(folder / f"{name}.csv", "w", newline="", encoding="utf-8-sig") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0]))
                w.writeheader()
                for r in rows:
                    w.writerow({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v
                                for k, v in r.items()})
    return folder
