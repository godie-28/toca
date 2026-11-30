import ast
from pathlib import Path

from pulso import chatgpt, pulse, tasks, timeutil
from tests.helpers import TempDataTest, conversation


class TaskTest(TempDataTest):
    def titles(self):
        return [t["title"] for t in tasks.list_pending(self.tconn)]

    def test_create_and_edit(self):
        t = tasks.create(self.tconn, "  Llamar   al proveedor ")
        self.assertEqual(t["title"], "Llamar al proveedor")
        tasks.update(self.tconn, t["id"], title="Llamar al proveedor mañana")
        self.assertEqual(self.titles(), ["Llamar al proveedor mañana"])
        with self.assertRaises(ValueError):
            tasks.create(self.tconn, "   ")

    def test_persistence_between_sessions(self):
        tasks.create(self.tconn, "A")
        tasks.create(self.tconn, "B")
        self.tconn.close()
        self.tconn = tasks.connect()
        self.assertEqual(self.titles(), ["A", "B"])

    def test_reorder(self):
        ids = [tasks.create(self.tconn, n)["id"] for n in "ABC"]
        tasks.reorder(self.tconn, [ids[2], ids[0], ids[1]])
        self.assertEqual(self.titles(), ["C", "A", "B"])
        tasks.reorder(self.tconn, [ids[1]])  # partial list never loses tasks
        self.assertEqual(self.titles(), ["B", "C", "A"])

    def test_complete_and_delete_go_to_history_and_can_be_restored(self):
        a = tasks.create(self.tconn, "A")
        b = tasks.create(self.tconn, "B")
        tasks.complete(self.tconn, a["id"])
        tasks.delete(self.tconn, b["id"])
        self.assertEqual(self.titles(), [])
        self.assertEqual({t["status"] for t in tasks.history(self.tconn)}, {"done", "deleted"})
        tasks.restore(self.tconn, a["id"])
        self.assertEqual(self.titles(), ["A"])

    def test_weekly_history_purge_starts_on_monday_and_never_touches_pending(self):
        old_done = tasks.create(self.tconn, "hecha antigua")
        pending_old = tasks.create(self.tconn, "pendiente antigua")
        recent = tasks.create(self.tconn, "hecha esta semana")
        monday = timeutil.week_start_ts(timeutil.now())
        self.tconn.execute("UPDATE tasks SET created_at=? WHERE id=?", (monday - 30 * 86400, pending_old["id"]))
        tasks.complete(self.tconn, old_done["id"])
        tasks.complete(self.tconn, recent["id"])
        self.tconn.execute("UPDATE tasks SET closed_at=? WHERE id=?", (monday - 60, old_done["id"]))
        self.tconn.execute("UPDATE tasks SET closed_at=? WHERE id=?", (monday + 60, recent["id"]))
        self.tconn.commit()
        removed = tasks.purge_history(self.tconn, now=monday + 3600)
        self.assertEqual(removed, 1)
        self.assertEqual(self.titles(), ["pendiente antigua"])
        self.assertEqual([t["title"] for t in tasks.history(self.tconn)], ["hecha esta semana"])
        # Next Monday everything in history goes, pending stays.
        tasks.purge_history(self.tconn, now=monday + 7 * 86400 + 10)
        self.assertEqual(tasks.history(self.tconn), [])
        self.assertEqual(self.titles(), ["pendiente antigua"])
        # Archived, never deleted: the rows are still there (exports and backups keep them).
        kept = self.tconn.execute("SELECT title FROM tasks WHERE archived_at IS NOT NULL ORDER BY id").fetchall()
        self.assertEqual([r[0] for r in kept], ["hecha antigua", "hecha esta semana"])
        self.assertEqual(tasks.purge_history(self.tconn, now=monday + 7 * 86400 + 20), 0)

    def test_week_starts_on_monday(self):
        from datetime import datetime
        start = datetime.fromtimestamp(timeutil.week_start_ts(timeutil.now()))
        self.assertEqual((start.weekday(), start.hour, start.minute), (0, 0, 0))

    def test_linked_task_never_changes_project_state(self):
        pid = self.shop([conversation("c1", "Carrito tienda", ["Ideas para el carrito de la tienda"])])
        day = timeutil.today()

        def state():
            out = pulse.recompute_day(self.conn, day)
            q = lambda sql: [tuple(r) for r in self.conn.execute(sql)]
            return ([(p["status"], p["reason"], p["position"]["position"]) for p in out["pulse"]],
                    q("SELECT COUNT(*) FROM signals"), q("SELECT COUNT(*) FROM corrections"),
                    q("SELECT id, status FROM milestones"), q("SELECT type, text FROM project_events"),
                    q("SELECT status FROM projects"))
        before = state()
        t = tasks.create(self.tconn, "Terminar checkout con pagos funcionando", project_id=pid)
        tasks.update(self.tconn, t["id"], title="Ya funciona el checkout con pagos")
        tasks.complete(self.tconn, t["id"])
        t2 = tasks.create(self.tconn, "Hito alcanzado", project_id=pid)
        tasks.delete(self.tconn, t2["id"])
        self.assertEqual(before, state())
        self.assertEqual(before[0][0][0], "YELLOW")

    def test_task_module_is_isolated_from_engine(self):
        src = Path(tasks.__file__).read_text(encoding="utf-8")
        names = {a.name for n in ast.walk(ast.parse(src)) if isinstance(n, ast.ImportFrom) for a in n.names}
        self.assertFalse(names & {"signals", "pulse", "episodes", "classify", "corrections", "projects"})
        self.assertTrue((Path(self.tmp) / "tasks.db").exists())
        main_tables = {r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertNotIn("tasks", main_tables)
