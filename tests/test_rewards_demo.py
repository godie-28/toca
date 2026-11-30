"""Reward levels and the demo «Laboratorio de animación»: important tasks are a display flag only, the demo mode
lives in page memory (it can never reach the backend), its panel is hidden in normal use, and the reward rules
keep big events rare (ten completions = ten micro confirmations)."""
import re
import unittest
from pathlib import Path

from pulso import bootstrap, pulse, tasks, timeutil
from tests.helpers import TempDataTest
from tests._dueno import requiere_dueno  # noqa: E402

WEB = Path(__file__).resolve().parents[1] / "pulso" / "web"


class ImportantTaskTest(TempDataTest):
    def test_important_is_stored_toggled_and_kept_in_history(self):
        t = tasks.create(self.tconn, "Entregar propuesta", important=True)
        self.assertEqual(t["important"], 1)
        self.assertEqual(tasks.update(self.tconn, t["id"], important=False)["important"], 0)
        self.assertEqual(tasks.update(self.tconn, t["id"], title="Entregar propuesta final")["important"], 0)  # untouched
        tasks.update(self.tconn, t["id"], important=True)
        tasks.complete(self.tconn, t["id"])
        self.assertEqual(tasks.history(self.tconn)[0]["important"], 1)

    def test_old_task_databases_get_the_column_with_a_default(self):
        self.assertEqual(tasks.create(self.tconn, "Sin marca")["important"], 0)

    @requiere_dueno
    def test_completing_important_or_linked_tasks_never_moves_projects(self):
        bootstrap.startup(self.conn, self.tconn)
        before = [(p["name"], p["progress"], p["status"]) for p in pulse.recompute_day(self.conn, timeutil.today())["pulse"]]
        pid = next(p["project_id"] for p in pulse.recompute_day(self.conn, timeutil.today())["pulse"] if p["name"] == "Barrerapp")
        for i in range(10):                                    # a burst of completions, important and linked
            t = tasks.create(self.tconn, f"Tarea {i}", project_id=pid if i % 2 else None, important=i % 3 == 0)
            tasks.complete(self.tconn, t["id"])
        after = [(p["name"], p["progress"], p["status"]) for p in pulse.recompute_day(self.conn, timeutil.today())["pulse"]]
        self.assertEqual(after, before)


class DemoModeSourceTest(TempDataTest):
    def src(self, name):
        return (WEB / name).read_text(encoding="utf-8")

    def test_demo_lives_in_memory_and_never_calls_the_backend(self):
        demo = self.src("demo.js")
        self.assertNotIn("fetch(", demo)
        self.assertNotIn("localStorage", demo)
        self.assertIn("const PID = (i) => -101 - i", demo)          # negative ids: never a real project
        for n in range(1, 7):
            self.assertIn(f'n: "0{n}"', demo)
        app = self.src("app.js")
        self.assertIn("if (state.demo) {", app)
        self.assertIn("Demo.route(path, opts)", app)
        route = demo[demo.index("function route("):demo.index("/* ---------- enter / exit")]
        self.assertIn('throw new Error("demo")', route)               # every other write is refused
        self.assertEqual(re.findall(r'return undefined;', route), ["return undefined;"])   # only prefs/status pass

    def test_lab_is_hidden_in_normal_use_and_only_in_the_expanded_view(self):
        html = self.src("index.html")
        self.assertRegex(html, r'id="labMod"[^>]*hidden')
        self.assertRegex(html, r'id="demoChip"[^>]*hidden')
        self.assertIn("/static/demo.js", html)
        self.assertNotIn("demo.js", self.src("widget.html"))
        self.assertNotIn("labMod", self.src("widget.html"))

    def test_lab_offers_every_trigger(self):
        demo = self.src("demo.js")
        for label in ("Completar tarea", "Agregar", "Mover", "Editar", "Vincular", "Borrar", "Tarea importante",
                      "Tarea vinculada", "Última tarea del día", "Sello de hito", "Apertura de fase", "Fin de fase",
                      "Detección de proyecto", "System wake", "Movimiento reducido", "Salir del modo demo"):
            self.assertIn(f'"{label}', demo, label)

    def test_reward_rules_keep_big_events_rare(self):
        app = self.src("app.js")
        self.assertIn("L2_COOLDOWN = 8000", app)
        self.assertIn("RUN_EVERY = 5", app)
        self.assertIn("if (data.pending.length === 0) {", app)          # the day-clear plays every time the queue empties
        self.assertNotIn("clearedDay", app)
        self.assertIn("if (now - Reward.lastL2 < L2_COOLDOWN) return;", app)
        fx = self.src("fx.js")
        for fn in ("taskReward", "dayClear"):
            self.assertRegex(fx, rf"function {fn}\(")
        self.assertNotRegex(fx.lower(), r"confetti|xp\b|streak|medal|coin|sound|audio")

    def test_end_of_phase_follows_a_real_milestone_that_closes_the_last_open_one(self):
        app = self.src("app.js")
        self.assertIn("before.milestones_open > 0 && inputs.milestones_open === 0", app)


class EventFidelityTest(unittest.TestCase):
    """Final pass: no technical placeholders, every event visible in reduced motion, the day-clear never dropped."""
    def src(self, name):
        return (WEB / name).read_text(encoding="utf-8")

    def test_no_simulation_placeholders_are_visible(self):
        for name in ("fx.js", "demo.js", "app.js", "widget.js"):
            js = self.src(name)
            self.assertNotIn('"SIM"', js, name)
            self.assertNotRegex(js, r"SIMULACI[ÓO]N", name)
            self.assertNotIn("(simulado)", js, name)

    def test_every_event_has_a_visible_reduced_motion_version(self):
        fx = self.src("fx.js")
        for fn in ("seal", "wake", "detect", "dayClear"):
            body = fx[fx.index(f"function {fn}("):]
            body = body[:body.index("\n  }\n")]
            self.assertRegex(body, r"if \(reduced\(\)[^\n]*\{\s*(stamp\(\);\s*)?await card\(", fn)
        self.assertIn(".fx-card", self.src("tokens.css"))

    def test_day_clear_is_queued_never_dropped(self):
        fx = self.src("fx.js")
        body = fx[fx.index("function dayClear("):fx.index("return { seal")]
        self.assertIn("}, true);", body)                                # exclusive(fn, queue = true)

    def test_lab_shows_full_motion_and_previews_reduced_on_demand(self):
        app, demo = self.src("app.js"), self.src("demo.js")
        self.assertIn("state.demo ? test :", app)
        self.assertIn("applyMotion();", demo)

    def test_compact_header_has_no_brand_and_full_priority_labels(self):
        html = self.src("widget.html")
        bar = html[html.index('id="barMod"'):html.index("</header>")]
        self.assertNotIn("Barrerapp", bar)
        self.assertIn(">Proyectos<", bar)
        self.assertIn(">Tareas<", bar)

    def test_settings_checkboxes_are_not_styled_as_text_inputs(self):
        css = self.src("style.css")
        self.assertIn(".panel input:not([type=file]):not([type=checkbox])", css)
        self.assertIn(".toggle { display: grid;", css)
