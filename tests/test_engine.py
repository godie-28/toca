import json
import unittest

from pulso import chatgpt, corrections, projects, pulse, signals, timeutil
from pulso.analysis import categorize, find_markers
from tests.helpers import TempDataTest, conversation, ts


def status_of(out, pid):
    return next(p for p in out["pulse"] if p["project_id"] == pid)


def today():
    return timeutil.today()


class SignalDedupTest(TempDataTest):
    def test_same_app_session_is_stored_once(self):
        kw = dict(source="os", type="app_session", ts=1000.0, duration_s=60, dedup_parts=("VS Code", 1000),
                  metadata={"app": "VS Code"})
        self.assertTrue(signals.record(self.conn, **kw))
        self.assertFalse(signals.record(self.conn, **kw))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM signals").fetchone()[0], 1)

    def test_reimporting_chatgpt_export_does_not_duplicate(self):
        data = [conversation("c1", "Checkout tienda", ["Revisemos el checkout de la tienda"])]
        first = chatgpt.import_data(self.conn, data)
        second = chatgpt.import_data(self.conn, data)
        self.assertEqual(first["new_signals"], 1)
        self.assertEqual(second["new_signals"], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM signals").fetchone()[0], 1)

    def test_newer_export_updates_same_conversation_day(self):
        chatgpt.import_data(self.conn, [conversation("c1", "Checkout tienda", ["uno"])])
        chatgpt.import_data(self.conn, [conversation("c1", "Checkout tienda", ["uno", "dos"])])
        row = self.conn.execute("SELECT metadata FROM signals").fetchone()
        self.assertEqual(json.loads(row[0])["user_messages"], 2)


class MarkerTest(unittest.TestCase):
    def test_progress_and_negation_and_questions(self):
        self.assertEqual(len(find_markers("Ya funciona el checkout.")[0]), 1)
        self.assertEqual(find_markers("Todavía no está terminado el checkout.")[0], [])
        self.assertEqual(find_markers("¿Ya funciona el checkout?")[0], [])
        p, b = find_markers("Estoy bloqueado con los pagos.")
        self.assertEqual((p, len(b)), ([], 1))

    def test_scope_requires_commitment_not_ideas(self):
        self.assertEqual(len(categorize("Decidimos incorporar la integración con Stripe.")["scope_add"]), 1)
        self.assertEqual(categorize("Podríamos añadir un chat entre vecinos.")["scope_add"], [])
        self.assertEqual(categorize("Quizás hay que añadir un panel.")["scope_add"], [])
        self.assertEqual(len(categorize("Lo dejamos fuera del alcance: el modo oscuro.")["scope_cut"]), 1)
        # a scope decision is not progress by itself
        self.assertEqual(categorize("Decidimos incorporar pagos con Stripe al checkout.")["progress"], [])


class ClassificationTest(TempDataTest):
    def test_lots_of_activity_without_milestone_evidence_is_yellow(self):
        msgs = [f"Pensemos más ideas para el carrito de la tienda, variante {i}" for i in range(40)]
        pid = self.shop([conversation("c1", "Ideas carrito tienda", msgs)])
        self.assertEqual(status_of(pulse.recompute_day(self.conn, today()), pid)["status"], "YELLOW")

    def test_assistant_claims_never_count_as_progress(self):
        pid = self.shop([conversation("c1", "Checkout tienda", ["Ayúdame con el checkout de pagos"],
                                      assistant_text="El checkout con pagos ya funciona, terminado.")])
        self.assertEqual(status_of(pulse.recompute_day(self.conn, today()), pid)["status"], "YELLOW")

    def test_user_progress_on_milestone_is_green_with_evidence(self):
        pid = self.shop([conversation("c1", "Checkout tienda", ["Ya funciona el checkout con un pago de prueba completo."])])
        p = status_of(pulse.recompute_day(self.conn, today()), pid)
        self.assertEqual(p["status"], "GREEN")
        self.assertEqual(p["evidence"][0]["reference"], "https://chatgpt.com/c/c1")

    def test_progress_claim_unrelated_to_milestone_is_only_activity(self):
        pid = self.shop([conversation("c1", "Logo tienda", ["Terminé el logo nuevo de la tienda."])])
        self.assertEqual(status_of(pulse.recompute_day(self.conn, today()), pid)["status"], "YELLOW")

    def test_not_working_today_is_not_red(self):
        pid = self.shop([conversation("c1", "Checkout tienda", ["Revisemos el checkout."], days_ago=2),
                         conversation("c2", "Checkout tienda 2", ["Más checkout."], days_ago=4)])
        chatgpt.import_data(self.conn, [conversation("other", "Otra cosa", ["hola mundo"])], discover=False)
        self.assertNotEqual(status_of(pulse.recompute_day(self.conn, today()), pid)["status"], "RED")

    def test_blocker_orange_then_absence_red_only_with_newer_data(self):
        pid = self.shop([conversation("c1", "Pagos tienda", ["Estoy bloqueado con los pagos del checkout."], days_ago=10)])
        later = conversation("x", "Otro tema", ["Algo distinto"], days_ago=0)
        # without newer ChatGPT data we cannot claim absence
        self.assertEqual(status_of(pulse.recompute_day(self.conn, timeutil.shift_day(today(), -10)), pid)["status"],
                         "ORANGE")
        chatgpt.import_data(self.conn, [later], discover=False)
        self.assertEqual(status_of(pulse.recompute_day(self.conn, today()), pid)["status"], "RED")

    def test_unrelated_conversation_becomes_other_activity_with_chatgpt_title(self):
        self.shop([])
        chatgpt.import_data(self.conn, [conversation("c9", "Investigación impresoras 3D",
                                                     ["Compara impresoras 3D de resina y filamento"])])
        out = pulse.recompute_day(self.conn, today())
        self.assertEqual([o["title"] for o in out["other"]], ["Investigación impresoras 3D"])


class MovementVsPositionTest(TempDataTest):
    def _base(self):
        return [conversation("a", "Checkout tienda", ["Ya funciona el checkout con tarjeta."], days_ago=4),
                conversation("b", "Checkout tienda", ["Terminé los pagos del checkout."], days_ago=3),
                conversation("d", "Checkout tienda", ["Quedó listo el resumen de pagos del checkout."], days_ago=2)]

    def test_scope_change_is_recorded_and_moves_position(self):
        pid = self.shop(self._base() + [conversation(
            "c", "Checkout tienda", ["Decidimos incorporar también pagos con transferencia al checkout."])])
        out = status_of(pulse.recompute_day(self.conn, today()), pid)
        types = [e["type"] for e in out["today_events"]]
        self.assertIn("scope_increase", types)
        self.assertNotIn("progress", types)
        self.assertLess(out["position"]["position"], out["position"]["previous"])
        self.assertEqual(out["position"]["trend"], "farther")

    def test_progress_and_scope_increase_same_day(self):
        pid = self.shop(self._base() + [conversation("c", "Checkout tienda", [
            "Ya funciona el checkout con pagos recurrentes.",
            "Decidimos incorporar también la integración con facturación, es necesaria para el checkout."])])
        out = status_of(pulse.recompute_day(self.conn, today()), pid)
        types = {e["type"] for e in out["today_events"]}
        self.assertTrue({"progress", "scope_increase"} <= types)  # both facts are kept
        self.assertEqual(out["status"], "GREEN")                   # movement: progress happened
        self.assertEqual(out["position"]["trend"], "farther")       # position: scope grew more
        rows = self.conn.execute("SELECT type FROM project_events WHERE day=? AND project_id=?",
                                 (today(), pid)).fetchall()
        self.assertTrue({"progress", "scope_increase"} <= {r[0] for r in rows})

    def test_idea_does_not_change_scope(self):
        pid = self.shop(self._base() + [conversation("c", "Checkout tienda", ["Podríamos añadir pagos con cripto."])])
        out = status_of(pulse.recompute_day(self.conn, today()), pid)
        self.assertEqual(out["position"]["scope_increases"], 0)
        self.assertEqual(out["position"]["trend"], "same")

    def test_milestone_reached_is_recorded_and_project_continues(self):
        pid = self.shop(self._base())
        projects.reach_milestone(self.conn, pid)
        ms = projects.milestones(self.conn, pid)
        self.assertEqual(ms[-1]["status"], "reached")
        out = status_of(pulse.recompute_day(self.conn, today()), pid)
        self.assertEqual(out["position"]["band"], "hito alcanzado")
        self.assertEqual(out["context"]["milestones_reached"][0]["title"], "Checkout con pagos funcionando")
        projects.set_milestone(self.conn, pid, "Primeras 10 ventas")
        out = status_of(pulse.recompute_day(self.conn, timeutil.shift_day(today(), 1)), pid)
        self.assertEqual(out["context"]["milestone"]["value"], "Primeras 10 ventas")
        self.assertEqual(out["position"]["progress_events"], 0)  # new milestone starts fresh
        self.assertEqual(len(projects.milestones(self.conn, pid)), 2)


class CorrectionsTest(TempDataTest):
    def _setup(self):
        pid = self.shop([conversation("c1", "Checkout tienda", ["Ya funciona el checkout con un pago de prueba completo."])])
        key = self.conn.execute("SELECT dedup_key FROM signals").fetchone()[0]
        return pid, key

    def test_not_progress_correction_keeps_history_and_can_be_undone(self):
        pid, key = self._setup()
        cid = corrections.add(self.conn, [key], "not_progress")[0]
        self.assertEqual(status_of(pulse.recompute_day(self.conn, today()), pid)["status"], "YELLOW")
        corrections.add(self.conn, [key], "undo", cid)
        self.assertEqual(status_of(pulse.recompute_day(self.conn, today()), pid)["status"], "GREEN")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM corrections").fetchone()[0], 2)

    def test_reassign_conversation_to_other_project_and_to_none(self):
        pid, key = self._setup()
        other = projects.create_manual(self.conn, "Portafolio", created_at=ts(30))
        projects.link(self.conn, "c1", other, "user")
        out = pulse.recompute_day(self.conn, today())
        self.assertEqual(status_of(out, other)["status"], "YELLOW")
        self.assertNotEqual(status_of(out, pid)["status"], "GREEN")
        projects.link(self.conn, "c1", None, "user")
        out = pulse.recompute_day(self.conn, today())
        self.assertEqual([o["title"] for o in out["other"]], ["Checkout tienda"])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM conversation_links").fetchone()[0], 3)

    def test_not_blocked(self):
        pid = self.shop([conversation("c1", "Pagos tienda", ["Estoy bloqueado con los pagos del checkout."])])
        key = self.conn.execute("SELECT dedup_key FROM signals").fetchone()[0]
        corrections.add(self.conn, [key], "not_blocked")
        self.assertEqual(status_of(pulse.recompute_day(self.conn, today()), pid)["status"], "YELLOW")


class RecomputeTest(TempDataTest):
    def test_projections_are_fully_rebuildable(self):
        pid = self.shop([conversation("c1", "Checkout tienda", ["Ya funciona el checkout con un pago de prueba completo.",
                                                                 "Decidimos incorporar pagos a plazos."])])
        chatgpt.import_data(self.conn, [conversation("c2", "Investigación impresoras 3D", ["Compara impresoras 3D"],
                                                     hour=15)], discover=False)
        signals.record(self.conn, source="os", type="app_session", ts=ts(0, 15, 5), duration_s=1800,
                       dedup_parts=("Chrome", 1), metadata={"app": "Chrome"})
        day = today()
        first = pulse.recompute_day(self.conn, day)

        def snapshot():
            q = lambda sql: [tuple(r) for r in self.conn.execute(sql)]
            return (q("SELECT day, project_id, status, reason, evidence FROM daily_pulse"),
                    q("SELECT episode_key, kind, title, attention_s FROM episodes ORDER BY episode_key"),
                    q("SELECT day, project_id, type, text FROM project_events ORDER BY id"),
                    q("SELECT day, project_id, resolved, required, position FROM project_position"))
        before = snapshot()
        for t in ("daily_pulse", "episodes", "project_events", "project_position"):
            self.conn.execute(f"DELETE FROM {t}")
        self.conn.commit()
        second = pulse.recompute_day(self.conn, day)
        self.assertEqual(before, snapshot())
        self.assertEqual([(p["status"], p["reason"]) for p in first["pulse"]],
                         [(p["status"], p["reason"]) for p in second["pulse"]])
        self.assertEqual(status_of(second, pid)["status"], "GREEN")

    def test_app_names_never_become_topics(self):
        signals.record(self.conn, source="os", type="app_session", ts=ts(0, 9), duration_s=3600,
                       dedup_parts=("Photoshop", 1), metadata={"app": "Photoshop"})
        signals.record(self.conn, source="os", type="app_session", ts=ts(0, 11), duration_s=1800,
                       dedup_parts=("Zoom", 1), metadata={"app": "Zoom", "kind": "meeting"})
        out = pulse.recompute_day(self.conn, today())
        self.assertEqual(sorted(o["title"] for o in out["other"]), ["Reuniones", "Sin tema identificado"])
        self.assertNotIn("Photoshop", json.dumps(out))
        self.assertEqual(out["candidates"], [])


if __name__ == "__main__":
    unittest.main()
