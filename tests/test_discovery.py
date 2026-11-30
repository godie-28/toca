"""Project discovery, candidate decisions, context reconstruction and deletion."""
from pulso import chatgpt, discovery, projects, pulse, tasks, timeutil
from tests.helpers import TempDataTest, conversation


def barrerapp():
    return [
        conversation("b1", "Barrerapp idea inicial", [
            "Quiero crear Barrerapp, una app para abrir la barrera del condominio desde el móvil."], days_ago=8),
        conversation("b2", "Barrerapp login vecinos", [
            "El siguiente paso es tener la primera versión con login de vecinos y apertura de la barrera.",
            "Decidimos usar Firebase para el login."], days_ago=5),
        conversation("b3", "Barrerapp apertura barrera", ["Ya funciona el login de vecinos en Barrerapp."], days_ago=2),
    ]


def riego():
    return [conversation("r1", "Sistema de riego huerto", ["Quiero diseñar el riego por goteo del huerto."], days_ago=4),
            conversation("r2", "Riego por goteo huerto", ["Comparemos goteo y aspersores para el huerto."], days_ago=1)]


def research():
    return [conversation("i1", "Investigación impresoras 3D", ["Compara impresoras 3D de resina y filamento."], days_ago=3),
            conversation("i2", "Impresoras 3D resina vs filamento", ["Comparemos la Bambu Lab con la Prusa."], days_ago=0)]


def idea():
    return [conversation("x1", "Idea app de recetas", [
        "Me gustaría algún día crear una app de recetas. La idea es sugerir platos con lo que hay en la nevera."],
        days_ago=6)]


def one_off():
    return [conversation("o1", "Banner para cliente", ["Medidas estándar para un banner web."], days_ago=0)]


class DiscoveryTest(TempDataTest):
    def load_all(self):
        res = chatgpt.import_data(self.conn, barrerapp() + riego() + research() + idea() + one_off())
        found = {p["name"]: p for p in projects.list_projects(self.conn, ["candidate", "not_project"])}
        return res, found

    def test_discovers_candidates_with_reasonable_verdicts(self):
        res, c = self.load_all()
        self.assertEqual(res["discovery"]["new_candidates"], len(c) - 1)
        self.assertEqual(c["Barrerapp"]["suggestion"], "active")
        self.assertEqual(c["Idea app de recetas"]["suggestion"], "waiting")
        # recurring research is an independent activity, not a candidate to decide on
        self.assertEqual((c["Investigación impresoras 3D"]["suggestion"], c["Investigación impresoras 3D"]["status"]),
                         ("activity", "not_project"))
        self.assertIn("Riego huerto", c)
        self.assertNotIn("Banner para cliente", c)  # one-off activity is not a candidate
        self.assertGreaterEqual(c["Barrerapp"]["discovery"]["days"], 3)
        self.assertTrue(c["Barrerapp"]["discovery"]["reasons"])

    def test_candidate_is_not_a_confirmed_project(self):
        _, c = self.load_all()
        out = pulse.recompute_day(self.conn, timeutil.today())
        self.assertEqual(out["pulse"], [])  # nothing gets a pulse before the user confirms
        self.assertEqual(len(out["candidates"]), len(c) - 1)
        # pending candidates are shown only behind the indicator, never also as other activity
        self.assertNotIn("Barrerapp", [o["title"] for o in pulse.recompute_day(
            self.conn, timeutil.shift_day(timeutil.today(), -2))["other"]])

    def test_confirm_reject_merge_and_waiting(self):
        _, c = self.load_all()
        projects.decide(self.conn, c["Barrerapp"]["id"], "confirm")
        projects.decide(self.conn, c["Idea app de recetas"]["id"], "waiting")
        projects.decide(self.conn, c["Riego huerto"]["id"], "merge", c["Barrerapp"]["id"])
        out = pulse.recompute_day(self.conn, timeutil.today())
        self.assertEqual([p["name"] for p in out["pulse"]], ["Barrerapp"])
        self.assertEqual([(p["name"], p["project_status"]) for p in out["others"]], [("Idea app de recetas", "waiting")])
        self.assertEqual(out["candidates"], [])
        self.assertEqual([r["name"] for r in out["rejected"]], ["Investigación impresoras 3D"])
        # merged conversations now belong to the target; history is kept
        self.assertEqual(set(projects.conversations_of(self.conn, c["Barrerapp"]["id"])), {"b1", "b2", "b3", "r1", "r2"})
        merged = projects.get(self.conn, c["Riego huerto"]["id"])
        self.assertEqual((merged["status"], merged["merged_into"]), ("merged", c["Barrerapp"]["id"]))
        self.assertTrue(any(h["action"] == "merged_into" for h in projects.history(self.conn, merged["id"])))
        # a rejected topic still explains where time went
        self.assertIn("Investigación impresoras 3D", [o["title"] for o in out["other"]])

    def test_rediscovery_is_stable_and_new_conversations_join_known_projects(self):
        _, c = self.load_all()
        again = discovery.run(self.conn)
        self.assertEqual(again["new_candidates"], 0)
        res = chatgpt.import_data(self.conn, [
            conversation("b4", "Barrerapp notificaciones", ["Ya funciona el login de vecinos con notificaciones."]),
            conversation("i3", "Impresora 3D filamento PLA", ["Compara filamento PLA y PETG para impresoras 3D."])])
        self.assertEqual(res["discovery"]["new_candidates"], 0)
        links = projects.links(self.conn)
        self.assertEqual(links["b4"][0], c["Barrerapp"]["id"])
        self.assertEqual(links["i3"][0], c["Investigación impresoras 3D"]["id"])

    def test_context_reconstruction_and_milestone_proposal(self):
        _, c = self.load_all()
        pid = c["Barrerapp"]["id"]
        projects.decide(self.conn, pid, "confirm")
        p = pulse.recompute_day(self.conn, timeutil.today())["pulse"][0]
        ctx = p["context"]
        self.assertEqual(ctx["milestone"]["status"], "proposed")
        self.assertTrue(ctx["milestone"]["value"].startswith("Tener la primera versión con login"))
        self.assertEqual(ctx["milestone"]["source"]["reference"], "https://chatgpt.com/c/b2")
        self.assertEqual(ctx["objective"]["status"], "proposed")
        self.assertIn("Barrerapp", ctx["objective"]["value"])
        self.assertEqual(ctx["criterion"]["status"], "unknown")  # never invented
        self.assertEqual(ctx["decisions"][0]["text"], "Decidimos usar Firebase para el login.")
        self.assertEqual(p["status"], "GREEN")  # progress against the proposed milestone
        # accepting turns the proposal into a confirmed milestone
        projects.set_milestone(self.conn, pid, ctx["milestone"]["value"], source="accepted")
        ctx = pulse.recompute_day(self.conn, timeutil.today())["pulse"][0]["context"]
        self.assertEqual(ctx["milestone"]["status"], "confirmed")
        # dismissing a proposal means it is not offered again
        projects.set_fact(self.conn, pid, "objective", ctx["objective"]["source"]["text"], "dismissed")
        ctx = pulse.recompute_day(self.conn, timeutil.today())["pulse"][0]["context"]
        self.assertEqual(ctx["objective"]["status"], "unknown")

    def test_milestone_reached_proposal_from_chatgpt(self):
        convs = barrerapp() + [conversation("b5", "Barrerapp lanzamiento", [
            "Hito alcanzado: la primera versión con login de vecinos ya está en producción."])]
        chatgpt.import_data(self.conn, convs)
        pid = self.candidates()[0]["id"]
        projects.decide(self.conn, pid, "confirm")
        ctx = pulse.recompute_day(self.conn, timeutil.today())["pulse"][0]["context"]
        self.assertEqual(len(ctx["reached_proposals"]), 1)
        projects.reach_milestone(self.conn, pid, ctx["milestone"]["value"])
        ctx = pulse.recompute_day(self.conn, timeutil.today())["pulse"][0]["context"]
        self.assertEqual(len(ctx["milestones_reached"]), 1)
        self.assertEqual(ctx["reached_proposals"], [])

    def test_delete_from_product_keeps_evidence_and_is_not_rediscovered(self):
        _, c = self.load_all()
        pid = c["Barrerapp"]["id"]
        projects.decide(self.conn, pid, "confirm")
        t = tasks.create(self.tconn, "Probar con vecinos", project_id=pid)
        n_signals = self.conn.execute("SELECT COUNT(*) FROM signals").fetchone()[0]
        projects.delete(self.conn, pid)
        out = pulse.recompute_day(self.conn, timeutil.today())
        self.assertEqual(out["pulse"], [])
        self.assertNotIn(pid, [x["id"] for x in projects.list_projects(self.conn, projects.VISIBLE)])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM signals").fetchone()[0], n_signals)
        self.assertEqual(projects.history(self.conn, pid)[-1]["action"], "deleted")
        self.assertEqual(discovery.run(self.conn)["new_candidates"], 0)
        self.assertEqual(tasks.get(self.tconn, t["id"])["status"], "pending")  # tasks untouched

    def test_manual_creation_is_possible_but_secondary(self):
        pid = projects.create_manual(self.conn, "Proyecto offline", objective="Algo que no está en ChatGPT")
        p = pulse.recompute_day(self.conn, timeutil.today())["pulse"][0]
        self.assertEqual((p["project_id"], p["status"]), (pid, "NONE"))  # neutral until evidence
        self.assertEqual(p["context"]["objective"]["status"], "confirmed")

    def test_decisions_persist_across_restart(self):
        _, c = self.load_all()
        projects.decide(self.conn, c["Barrerapp"]["id"], "confirm")
        projects.decide(self.conn, c["Idea app de recetas"]["id"], "waiting")
        self.conn.close()
        from pulso import db
        self.conn = db.connect()
        status = {p["name"]: p["status"] for p in projects.list_projects(self.conn)}
        self.assertEqual(status["Barrerapp"], "active")
        self.assertEqual(status["Idea app de recetas"], "waiting")
