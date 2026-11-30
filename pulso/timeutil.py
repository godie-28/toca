"""Local-time helpers. All stored timestamps are epoch seconds; days are local ISO dates."""
from datetime import date, datetime, time as dtime, timedelta
import time


def now() -> float:
    return time.time()


def local_day(ts: float) -> str:
    return datetime.fromtimestamp(ts).date().isoformat()


def today() -> str:
    return date.today().isoformat()


def day_bounds(day: str) -> tuple[float, float]:
    d = date.fromisoformat(day)
    start = datetime.combine(d, dtime.min).timestamp()
    end = datetime.combine(d + timedelta(days=1), dtime.min).timestamp()
    return start, end


def shift_day(day: str, days: int) -> str:
    return (date.fromisoformat(day) + timedelta(days=days)).isoformat()


def days_between(a: str, b: str) -> int:
    """b - a in whole days."""
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def week_start_ts(ts: float) -> float:
    """Monday 00:00 local of the week containing ts."""
    d = datetime.fromtimestamp(ts).date()
    monday = d - timedelta(days=d.weekday())
    return datetime.combine(monday, dtime.min).timestamp()
