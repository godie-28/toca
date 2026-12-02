"""Local daily closing for Hoy. A ready day can mature while the app is closed."""
from contextlib import contextmanager
from datetime import datetime

from . import timeutil


def clock():
    now = datetime.fromtimestamp(timeutil.now())
    return now.date().isoformat(), now.hour >= 18


def settle(conn, day, evening):
    # A ready snapshot lasts until the next change to that day's plan.
    conn.execute("UPDATE daily_reviews SET earned=1 WHERE ready=1 AND earned=0 "
                 "AND (day < ? OR (day=? AND ?))", (day, day, evening))


def refresh(conn, day, evening):
    start, end = timeutil.day_bounds(day)
    done = conn.execute("SELECT 1 FROM tasks WHERE status='done' AND is_demo=0 "
                        "AND closed_at>=? AND closed_at<? LIMIT 1", (start, end)).fetchone()
    deferred = conn.execute("SELECT 1 FROM task_deferrals WHERE day=? LIMIT 1", (day,)).fetchone()
    pending = conn.execute("SELECT 1 FROM tasks WHERE status='pending' AND is_demo=0 "
                           "AND (scheduled_for IS NULL OR scheduled_for<=?) LIMIT 1", (day,)).fetchone()
    ready = bool((done or deferred) and not pending)
    conn.execute("INSERT INTO daily_reviews(day,ready,earned) VALUES(?,?,?) ON CONFLICT(day) "
                 "DO UPDATE SET ready=excluded.ready, earned=MAX(earned,excluded.earned) "
                 "WHERE ready!=excluded.ready OR earned<excluded.earned", (day, ready, ready and evening))


@contextmanager
def changing_plan(conn):
    """Keep task changes and eligibility in the same SQLite transaction (shell and widget share it)."""
    day, evening = clock()
    with conn:
        settle(conn, day, evening)
        yield day
        refresh(conn, day, evening)


BADGES = (
    {"start": 1, "name": "Salamandra de Fuego", "icon": "salamandra"},
    {"start": 2, "name": "Jackalope", "icon": "jackalope"},
    {"start": 3, "name": "Kitsune", "icon": "kitsune"},
    {"start": 7, "name": "Grifo", "icon": "grifo"},
    {"start": 14, "name": "Hipocampo", "icon": "hipocampo"},
    {"start": 30, "name": "Fénix", "icon": "fenix"},
    {"start": 60, "name": "Dragón", "icon": "dragon"},
)


def category(days):
    return next((badge["name"] for badge in reversed(BADGES) if badge["start"] <= days), None)


def streak(conn):
    day, evening = clock()
    with conn:
        settle(conn, day, evening)
        refresh(conn, day, evening)
    rows = conn.execute("SELECT day,seen FROM daily_reviews WHERE earned=1 AND day<=? ORDER BY day", (day,)).fetchall()
    earned = {row["day"] for row in rows}
    run = best = 0
    last = None
    for row in rows:
        current = row["day"]
        run = run + 1 if last == timeutil.shift_day(current, -1) else 1
        best, last = max(best, run), current
    days = run if last in (day, timeutil.shift_day(day, -1)) else 0
    ready = conn.execute("SELECT ready FROM daily_reviews WHERE day=?", (day,)).fetchone()[0]
    advance = None
    if days and not rows[-1]["seen"]:
        advance = {"date": last, "days": days, "category": category(days)}
    return {"date": day, "days": days, "today": day in earned, "best": best, "category": category(days),
            "ready": bool(ready), "evening": evening, "advance": advance, "badges": BADGES,
            "week": [timeutil.shift_day(day, -i) in earned for i in range(6, -1, -1)],
            "history": [r["day"] for r in reversed(rows)]}
