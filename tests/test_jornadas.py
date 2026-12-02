import sqlite3
import unittest
from contextlib import closing
from datetime import datetime, timedelta
from unittest.mock import patch

from pulso import db, jornadas, tasks, timeutil


class JornadasTest(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.addCleanup(self.conn.close)
        self.now = datetime(2026, 12, 2, 17, 59)
        clock = patch.object(timeutil, "now", lambda: self.now.timestamp())
        clock.start()
        self.addCleanup(clock.stop)
        db.migrate(self.conn, tasks.MIGRATIONS)
        self.day = self.now.date().isoformat()

    def state(self):
        return jornadas.streak(self.conn)

    def task(self, title, **kwargs):
        return tasks.create(self.conn, title, **kwargs)["id"]

    def evening(self):
        self.now = self.now.replace(hour=18, minute=0)

    def test_clear_before_six_and_close_only_at_six(self):
        tasks.complete(self.conn, self.task("Una"))
        self.assertTrue(self.state()["ready"])
        self.assertFalse(self.state()["today"])
        self.evening()
        self.assertEqual(self.state()["history"], [self.day])
        self.assertEqual(self.state()["advance"]["category"], "Salamandra de Fuego")
        self.task("Una tarea más")
        self.assertEqual(self.state()["days"], 1)

    def test_pending_at_six_partial_then_full_deferral_and_rollover(self):
        a, b, c = (self.task(name) for name in "ABC")
        tasks.complete(self.conn, a)
        self.evening()
        tasks.reschedule(self.conn, [b], True, self.day)
        self.assertFalse(self.state()["today"])
        tasks.reschedule(self.conn, [c], True, self.day)
        tasks.reschedule(self.conn, [c], True, self.day)
        self.assertEqual(self.state()["days"], 1)
        self.assertEqual([t["id"] for t in tasks.list_pending(self.conn, tomorrow=True)], [b, c])
        self.now += timedelta(days=1)
        self.assertEqual([t["id"] for t in tasks.list_pending(self.conn)], [b, c])
        self.assertEqual(tasks.list_pending(self.conn, tomorrow=True), [])
        self.assertFalse(self.state()["today"])
        tasks.complete(self.conn, b)
        tasks.complete(self.conn, c)
        self.assertEqual(self.state()["days"], 2)

    def test_closed_app_earns_only_the_ready_day(self):
        a = self.task("Para mañana")
        tasks.reschedule(self.conn, [a], True, self.day)
        self.now += timedelta(days=3)
        st = self.state()
        self.assertEqual(st["history"], [self.day])
        self.assertEqual((st["days"], st["best"]), (0, 1))
        self.assertEqual(tasks.list_pending(self.conn)[0]["id"], a)

    def test_evening_deferral_of_everything_counts_without_completions(self):
        self.evening()
        a = self.task("Lo dejo para mañana")
        tasks.reschedule(self.conn, [a], True, self.day)
        self.assertTrue(self.state()["today"])
        self.assertEqual(tasks.history(self.conn), [])

    def test_an_empty_day_or_planning_only_for_tomorrow_does_not_earn_credit(self):
        self.task("Ya prevista", tomorrow=True)
        self.evening()
        self.assertFalse(self.state()["today"])
        a = self.task("De prueba", is_demo=True)
        tasks.complete(self.conn, a)
        self.assertFalse(self.state()["today"])

    def test_undo_or_bringing_back_before_six_cancels_readiness(self):
        a = self.task("Una")
        tasks.complete(self.conn, a)
        tasks.restore(self.conn, a)
        tasks.reschedule(self.conn, [a], True, self.day)
        self.assertTrue(self.state()["ready"])
        tasks.reschedule(self.conn, [a], False, self.day)
        self.evening()
        self.assertFalse(self.state()["today"])
        tasks.delete(self.conn, a)
        self.assertFalse(self.state()["today"])

    def test_stale_dates_and_invalid_batch_are_atomic(self):
        a = self.task("Una")
        for ids, date in (([a], "2000-01-01"), ([a, 9999], self.day)):
            with self.assertRaises(ValueError):
                tasks.reschedule(self.conn, ids, True, date)
        self.assertEqual(tasks.list_pending(self.conn)[0]["id"], a)
        self.assertFalse(self.state()["ready"])

    def test_category_and_best_streak_follow_consecutive_local_dates(self):
        self.evening()
        expected = ["Salamandra de Fuego", "Jackalope"] + ["Kitsune"] * 4 + ["Grifo"] * 7 + ["Hipocampo"] * 16 + ["Fénix"] * 30 + ["Dragón"] * 2
        self.assertIsNone(self.state()["category"])
        for n, name in enumerate(expected, start=1):
            tasks.complete(self.conn, self.task("Leer"))
            self.assertEqual((self.state()["category"], self.state()["days"]), (name, n))
            self.now += timedelta(days=1)
        self.now += timedelta(days=1)
        tasks.complete(self.conn, self.task("Volver"))
        self.assertEqual((self.state()["days"], self.state()["best"]), (1, len(expected)))

    def test_migration_preserves_historical_dates_including_archived_tasks(self):
        with closing(sqlite3.connect(":memory:")) as old:
            old.row_factory = sqlite3.Row
            db.migrate(old, tasks.MIGRATIONS[:-1])
            for back, demo in ((1, 0), (2, 0), (2, 0), (4, 1)):
                ts = (datetime.now() - timedelta(days=back)).timestamp()
                old.execute("INSERT INTO tasks(title,status,created_at,updated_at,closed_at,archived_at,is_demo) "
                            "VALUES('Anterior','done',?,?,?,?,?)", (ts, ts, ts, ts, demo))
            db.migrate(old, tasks.MIGRATIONS)
            self.now = datetime.now()
            result = jornadas.streak(old)
            self.assertEqual((result["days"], result["best"], len(result["history"])), (2, 2, 2))
            self.assertIsNone(result["advance"])
