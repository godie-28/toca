"""Barrerapp V2 exploration: depurador (grouping, decisions, undo, persistence) and the Hoy prototype (references,
completion, rewards, scenarios), always over temporary copies. The last class runs everything against a copy of the
owner's real data when it exists and proves the source files are byte-for-byte untouched."""
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from tests._dueno import requiere_dueno  # noqa: E402

def _real_store():
    from pulso import storage
    r = storage.resolve()
    return Path(r["data"]) if r["available"] else Path(os.environ.get("LOCALAPPDATA", "")) / "Barrerapp" / "data"


LOCAL_REAL = _real_store()


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


class _Env(unittest.TestCase):
    """Fresh real-data folder (fixture or copy) + fresh V2 home for every test."""
    real_source = None

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="v2test-"))
        self.real = self.tmp / "real"
        self.home = self.tmp / "home"
        self.real.mkdir()
        os.environ["BARRERAPP_REAL_DATA"] = str(self.real)
        os.environ["BARRERAPP_V2_HOME"] = str(self.home)
        self.make_real()
        self.before = {f.name: _sha(f) for f in self.real.iterdir() if f.is_file()}

    def tearDown(self):
        for k in ("BARRERAPP_REAL_DATA", "BARRERAPP_V2_HOME"):
            os.environ.pop(k, None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make_real(self):
        """A small real-shaped dataset built with V1's own schema and domain code."""
        os.environ["PULSO_DATA_DIR"] = str(self.real)
        from pulso import db, tasks, workunits
        conn = db.connect(self.real / "pulso.db")
        now = time.time()
        ins = lambda name, status, origin, disc=None: conn.execute(
            "INSERT INTO projects(name, status, origin, discovery, is_demo, created_at, updated_at) VALUES (?,?,?,?,0,?,?)",
            (name, status, origin, json.dumps(disc or {}), now, now)).lastrowid
        huerta = ins("Huerta", "waiting", "seed")
        web = ins("Mi propio sitio web", "active", "seed")
        radar = ins("Radar de explosiones", "candidate", "discovered", {"reasons": ["Conversaciones en 10 días distintos"]})
        saludo = ins("Saludo casual", "candidate", "discovered", {"reasons": ["Una conversación"]})
        twin = ins("Cerebro Lumen", "candidate", "discovered", {"reasons": ["Intención de producir algo"]})
        noise = ins("Tabla", "not_project", "discovered")

        def conv(cid, title, day_offsets, project=None, extra=None):
            for d in day_offsets:
                ts = now - d * 86400
                meta = {"conversation_id": cid, "title": title, "keywords": {}, "user_messages": 3,
                        "first_ts": ts, "last_ts": ts}
                meta.update(extra or {})
                conn.execute("INSERT INTO signals(dedup_key, ts, source, type, reference, metadata, confidence, is_demo, created_at)"
                             " VALUES (?,?,?,?,?,?,1,0,?)", (f"{cid}{d}", ts, "chatgpt", "chatgpt_conversation_day",
                                                             "https://chatgpt.com/c/" + cid, json.dumps(meta), now))
            if project:
                conn.execute("INSERT INTO conversation_links(conversation_id, project_id, source, created_at, is_demo, method, confidence)"
                             " VALUES (?,?,'auto',?,0,'cluster',0.6)", (cid, project, now))
        conv("r1", "Radar de explosiones", [3, 9, 20], radar, {"intent": [{"text": "el objetivo es medir el radar"}]})
        conv("s1", "Saludo casual", [2], saludo)
        conv("a1", "Cerebro Lumen", [5, 6], twin)
        conv("t1", "Tabla", [40], noise)
        conv("p1", "Plan Huerta digital", [1, 2], huerta)
        # the same conversation also arrives as a live-capture proposal: must be grouped with «Cerebro Lumen»
        conn.execute("INSERT INTO proposals(key, kind, project_id, work_unit_id, title, detail, sources, evidence, first_seen, last_seen)"
                     " VALUES ('k1','project',NULL,NULL,'Cerebro Lumen','{\"why\": \"Conversación activa en 3 días distintos\"}',"
                     "'[\"recurring\"]','[\"recurring:a1\"]',?,?)", (now, now))
        conn.execute("INSERT INTO proposal_decisions(key, decision, at) VALUES ('dep:candidate:%d','not_project',?)" % noise, (now,))
        conn.commit()
        for t in ("casos de estudio", "hero", "home"):
            workunits.create(conn, web, t)
        conn.close()
        tconn = tasks.connect(self.real / "tasks.db")
        tconn.close()
        (self.real / "depuracion_120d.json").write_text(json.dumps({
            "export": "x.zip", "scanned_at": now, "window_days": 120, "files": 1,
            "conversations": [{"id": "p1", "title": "Plan Huerta digital", "created": now - 3 * 86400, "updated": now - 86400,
                               "folder": "g-p-huerta", "user_messages": 9}],
            "sites": [{"title": "Metodología Huerta.digital", "description": "", "status": "active"}]}), encoding="utf-8")

    def untouched(self):
        after = {f.name: _sha(f) for f in self.real.iterdir() if f.is_file() and f.name in self.before}
        self.assertEqual(self.before, after, "V2 changed the real data folder")
        # SQLite may create empty -wal/-shm sidecars when it opens a WAL database read-only; nothing else may appear
        self.assertEqual(sorted(self.before), sorted(f.name for f in self.real.iterdir()
                                                     if f.is_file() and not f.name.endswith(("-wal", "-shm"))))


class DepuradorTest(_Env):
    def build(self, journal=None):
        from v2 import paths
        from v2.depurador import engine
        paths.take_snapshot()
        return engine.build(paths.snapshot_dir(), journal)

    def journal(self):
        from v2 import paths
        from v2.depurador import engine
        return engine.Journal(paths.journal_path())

    def by_name(self, b, name):
        return next(g for g in b["groups"] if g["name"] == name)

    def test_reads_every_source_and_groups_the_same_conversation(self):
        b = self.build()
        self.assertEqual(b["raw"]["by_kind"], {"discovered": 4, "folder": 1, "site": 1, "proposal": 1})
        twin = self.by_name(b, "Cerebro Lumen")
        self.assertEqual(sorted(m["kind"] for m in twin["members"]), ["discovered", "proposal"])
        self.assertEqual(len(b["groups"]), b["raw"]["total"] - 1)

    def test_existing_project_is_a_suggestion_not_a_merge(self):
        b = self.build()
        site = self.by_name(b, "Metodología Huerta.digital")
        self.assertEqual([e["name"] for e in site["existing"]], ["Huerta"])
        self.assertIn("duplicates", site["categories"])
        self.assertEqual(len(site["members"]), 1)

    def test_facts_come_from_evidence_or_stay_unknown(self):
        b = self.build()
        radar = self.by_name(b, "Radar de explosiones")
        self.assertEqual(len(radar["days"]), 3)
        self.assertEqual(radar["objective"]["text"], "el objetivo es medir el radar")
        saludo = self.by_name(b, "Saludo casual")
        self.assertIsNone(saludo["objective"])
        self.assertEqual(saludo["kind"], "no_project")
        site = self.by_name(b, "Metodología Huerta.digital")
        self.assertEqual(site["conversations"], [])
        self.assertIsNone(site["last"])

    def test_v1_decisions_are_respected_and_institutions_only_by_mention(self):
        from unittest import mock
        from v2.depurador import engine
        with mock.patch.dict(engine.INSTITUTIONS, {"huerta": "Huerta.Digital"}, clear=True):   # sample institution
            b = self.build()
        self.assertEqual(self.by_name(b, "Tabla")["v1"], "not_project")
        self.assertIn("Huerta.Digital", self.by_name(b, "Metodología Huerta.digital")["institutions"])
        self.assertEqual(self.by_name(b, "Radar de explosiones")["institutions"], [])

    def test_decide_undo_persist_and_summary(self):
        j = self.journal()
        b = self.build(j)
        radar = self.by_name(b, "Radar de explosiones")
        pending0 = j.summary(b["groups"])["pending"]
        j.decide(radar["key"], "activate")
        j.decide(self.by_name(b, "Saludo casual")["key"], "not_project")
        site = self.by_name(b, "Metodología Huerta.digital")
        j.decide(site["key"], "merge", "project:%d" % site["existing"][0]["id"])
        s = j.summary(b["groups"])
        self.assertEqual(s["reviewed"], 3)
        self.assertEqual(s["by_action"], {"activate": 1, "not_project": 1, "merge": 1})
        self.assertEqual(s["pending"], pending0 - 3)
        self.assertEqual(j.undo()["action"], "merge")           # last decision first
        self.assertEqual(j.summary(b["groups"])["pending"], pending0 - 2)
        j.conn.close()
        j2 = self.journal()                                       # persisted across restarts
        self.assertEqual(j2.current()[radar["key"]]["action"], "activate")
        self.assertEqual(len(j2.history()), 3)                    # undo marks, never deletes
        with self.assertRaises(ValueError):
            j2.decide(radar["key"], "merge")
        with self.assertRaises(ValueError):
            j2.decide(radar["key"], "explode")
        j2.conn.close()
        self.untouched()

    def test_split_is_reversible(self):
        j = self.journal()
        twin = self.by_name(self.build(j), "Cerebro Lumen")
        other = next(m["key"] for m in twin["members"] if m["key"] != twin["key"])
        j.decide(twin["key"], "split", other)
        self.assertEqual(len(self.by_name(self.build(j), "Cerebro Lumen")["members"]), 1)
        j.undo()
        self.assertEqual(len(self.by_name(self.build(j), "Cerebro Lumen")["members"]), 2)
        j.conn.close()


    def test_types_folder_is_a_container_never_a_project(self):
        b = self.build()
        roles = {g["name"]: g["role"] for g in b["groups"]}
        folder = next(g for g in b["groups"] if "folder" in g["kind_mix"])
        self.assertEqual(folder["role"], "container")
        self.assertNotEqual(folder["kind_label"], "Proyecto probable")
        self.assertEqual(roles["Cerebro Lumen"], "duplicate")            # two signals, same conversation
        self.assertEqual(roles["Metodología Huerta.digital"], "duplicate")  # matches an existing project
        self.assertEqual(roles["Radar de explosiones"], "idea")             # intent, but no progress yet
        self.assertEqual(roles["Saludo casual"], "independent")
        for g in b["groups"]:
            self.assertIn(g["role"], ("project", "duplicate", "idea", "related", "independent", "container"))

    def test_related_conversation_inside_a_folder_is_not_merged(self):
        from v2.depurador import engine
        groups = [
            {"key": "folder:x", "name": "Carpeta", "kind_mix": {"folder"}, "kind": "mixed", "conversations":
             [{"id": i} for i in "abcdef"], "existing": [], "members": [1], "confidence": "baja", "kind_label": "x"},
            {"key": "prop:y", "name": "Taller Norte", "kind_mix": {"proposal"}, "kind": "project", "conversations": [{"id": "c"}],
             "existing": [], "members": [1], "confidence": "alta", "kind_label": "Proyecto probable"}]
        engine._roles(groups)
        self.assertEqual(groups[1]["role"], "related")
        self.assertEqual(groups[1]["parent"]["key"], "folder:x")

    def test_corrections_persist_in_the_journal_and_keep_the_original(self):
        j = self.journal()
        radar = self.by_name(self.build(j), "Radar de explosiones")
        j.edit(radar["key"], "name", "Radar cripto")
        j.edit(radar["key"], "objective", "Seguir tokens")
        j.edit(radar["key"], "institution", "unconfirmed")
        j.conn.close()
        j = self.journal()                                             # survives a restart
        g = next(x for x in self.build(j)["groups"] if x["key"] == radar["key"])
        self.assertEqual((g["name"], g["original"]["name"]), ("Radar cripto", "Radar de explosiones"))
        self.assertEqual(g["objective"], {"text": "Seguir tokens", "conversation": None, "by_owner": True})
        self.assertEqual(g["original"]["objective"]["text"], "el objetivo es medir el radar")
        self.assertEqual(g["institution_declared"], "unconfirmed")
        j.edit(radar["key"], "institution", "miempresa")
        j.edit(radar["key"], "name", "")                               # restore the original name
        g = next(x for x in self.build(j)["groups"] if x["key"] == radar["key"])
        self.assertEqual((g["name"], g["institution_declared"]), ("Radar de explosiones", "miempresa"))
        self.assertEqual(j.conn.execute("SELECT COUNT(*) FROM edits").fetchone()[0], 5)   # append-only
        with self.assertRaises(ValueError):
            j.edit(radar["key"], "status", "x")
        j.conn.close()
        self.untouched()                                               # V1 data never changes

    def test_claude_notes_are_attached_as_suggestions_only(self):
        from v2 import paths
        j = self.journal()
        b = self.build(j)
        site = self.by_name(b, "Metodología Huerta.digital")
        twin = self.by_name(b, "Cerebro Lumen")
        member = next(m["key"] for m in twin["members"] if m["key"] != twin["key"])
        (paths.home() / "notas_claude.json").write_text(json.dumps({"notes": {
            site["key"]: {"summary": "Sitio de Huerta", "verdict": "merge", "target": "project:%d" % site["existing"][0]["id"]},
            member: {"summary": "Lumen", "verdict": "activate"}}}), encoding="utf-8")
        b = self.build(j)
        note = self.by_name(b, "Metodología Huerta.digital")["note"]
        self.assertEqual((note["summary"], note["target_name"]), ("Sitio de Huerta", "Huerta"))
        self.assertEqual(self.by_name(b, "Cerebro Lumen")["note"]["verdict"], "activate")   # found through a member
        self.assertNotIn("note", self.by_name(b, "Saludo casual"))
        self.assertEqual(j.current(), {})                                # a note never decides anything
        j.conn.close()
        self.untouched()

    def test_claude_proposals_become_traceable_candidates(self):
        from v2 import paths
        (paths.home() / "propuestas_claude.json").write_text(json.dumps({"proposals": [
            {"key": "claude:radar", "name": "Radar como proyecto", "type": "idea", "conversations": ["r1", "nope"],
             "note": {"summary": "s", "verdict": "someday", "confidence": "baja", "reason": "r"}}]}), encoding="utf-8")
        b = self.build()
        g = self.by_name(b, "Radar como proyecto")
        self.assertEqual([c["id"] for c in g["conversations"]], ["r1"])          # unknown ids are dropped, never invented
        self.assertEqual((g["role"], g["note"]["verdict"]), ("idea", "someday"))
        self.assertEqual(len(g["members"]), 1)                                   # never auto-merged
        self.assertEqual(len(self.by_name(b, "Radar de explosiones")["members"]), 1)
        self.assertIn("claude", g["categories"])
        self.untouched()

    def test_container_conversations_can_be_distributed(self):
        j = self.journal()
        folder = next(g for g in self.build(j)["groups"] if g["role"] == "container")
        cid = folder["distribution"][0]["id"]
        radar = self.by_name(self.build(j), "Radar de explosiones")
        j.assign(cid, "item:" + radar["key"], "claude")
        b = self.build(j)
        self.assertIn(cid, [c["id"] for c in self.by_name(b, "Radar de explosiones")["conversations"]])
        row = next(c for c in next(g for g in b["groups"] if g["key"] == folder["key"])["distribution"] if c["id"] == cid)
        self.assertEqual(row["assigned"], {"target": "item:" + radar["key"], "origin": "claude"})
        j.assign(cid, None)                                            # «sin proyecto»: last row wins, history kept
        self.assertEqual(j.assignments()[cid]["target"], None)
        self.assertEqual(j.conn.execute("SELECT COUNT(*) FROM assigns").fetchone()[0], 2)
        with self.assertRaises(ValueError):
            j.assign(cid, "whatever")
        j.conn.close()
        self.untouched()

    def test_global_counters_add_up(self):
        j = self.journal()
        b = self.build(j)
        j.decide(self.by_name(b, "Radar de explosiones")["key"], "activate")
        j.decide(self.by_name(b, "Saludo casual")["key"], "postpone")
        s = j.summary(b["groups"])
        self.assertEqual(s["total"], len(b["groups"]))
        self.assertEqual(s["pending"] + s["decided_total"] + s["v1_decided"], s["total"])
        self.assertEqual((s["reviewed"], s["decided_total"], s["postponed"], s["v1_decided"]), (1, 1, 1, 1))
        j.conn.close()


class HoyPrototypeTest(_Env):
    def store(self):
        import importlib
        from v2 import paths
        paths.take_snapshot()
        import v2.hoy.store as st
        importlib.reload(st)
        return st.Store()

    def test_empty_today_offers_up_to_three_and_do_today_is_a_reference(self):
        s = self.store()
        st = s.reset("vacio")
        self.assertEqual(st["today"], [])
        self.assertTrue(0 < len(st["proposals"]) <= 3)
        wid = st["proposals"][0]["id"]
        st = s.do_today(wid)
        self.assertEqual(st["today"][0]["work_unit_id"], wid)
        st = s.do_today(wid)                                      # twice = still one reference
        self.assertEqual(sum(1 for t in st["today"] if t["work_unit_id"] == wid), 1)
        self.assertEqual(s.conn.execute("SELECT COUNT(*) FROM work_units").fetchone()[0], 3)   # no copies
        s.close()

    def test_complete_updates_the_same_unit_and_rewards_by_level(self):
        s = self.store()
        st = s.reset("vacio")
        wid = st["proposals"][0]["id"]
        st = s.do_today(wid)
        st = s.add("Llamar al proveedor")
        indep = next(t for t in st["today"] if not t["work_unit_id"])
        r = s.complete(indep["id"])
        self.assertEqual(r["reward"]["level"], "micro")
        ref = next(t for t in r["state"]["today"] if t["work_unit_id"] == wid)
        r = s.complete(ref["id"])
        self.assertEqual(s.conn.execute("SELECT state FROM work_units WHERE id=?", (wid,)).fetchone()[0], "done")
        self.assertEqual(r["reward"]["level"], "cinematic")       # last item of a day with ≥2 done
        self.assertEqual(r["reward"]["reason"], "clear_day")
        self.assertEqual(r["state"]["stats"], {"done": 2, "pending": 0, "units_done": 1, "projects_advanced": 1})
        s.undo_complete(ref["id"])
        self.assertEqual(s.conn.execute("SELECT state FROM work_units WHERE id=?", (wid,)).fetchone()[0], "committed")
        s.close()

    def test_media_reward_and_scope_completion(self):
        s = self.store()
        st = s.reset("vacio")
        units = [p["id"] for p in st["proposals"]] + [u["id"] for p in st["projects"] for u in p["units"]]
        units = list(dict.fromkeys(units))
        for w in units:
            s.do_today(w)
        st = s.add("otra cosa")
        first = st["today"][0]
        r = s.complete(first["id"])
        self.assertEqual(r["reward"]["level"], "media")
        self.assertEqual((r["reward"]["resolved_before"], r["reward"]["resolved"], r["reward"]["scope"]), (0, 1, 3))
        self.assertIsNotNone(r["reward"]["next_unit"])
        for t in r["state"]["today"]:
            if t["work_unit_id"]:
                last = s.complete(t["id"])
        self.assertEqual(last["reward"]["level"], "cinematic")
        self.assertEqual(last["reward"]["reason"], "scope")
        self.assertEqual(s.conn.execute("SELECT COUNT(*) FROM work_units WHERE state='verified'").fetchone()[0], 0)
        s.close()

    def test_streak_is_derived_from_completed_days_and_today_never_breaks_it(self):
        from pulso import timeutil
        s = self.store()
        s.reset("vacio")
        s.tconn.execute("UPDATE tasks SET status='deleted' WHERE status='done'")      # known start (sandbox copy)
        noon = lambda back: timeutil.day_bounds(timeutil.shift_day(timeutil.today(), -back))[0] + 12 * 3600
        def done_on(back, demo=0):
            s.tconn.execute("INSERT INTO tasks (title, status, created_at, updated_at, closed_at, is_demo) "
                            "VALUES ('x', 'done', ?, ?, ?, ?)", (noon(back), noon(back), noon(back), demo))
        for back in (1, 2, 3, 6, 7, 8, 9):                                            # 3 in a row to yesterday, best 4
            done_on(back)
        done_on(4, demo=1)                                                            # demo tasks never count
        s.tconn.commit()
        k = s.state()["streak"]
        self.assertEqual((k["days"], k["today"], k["best"]), (3, False, 4))           # today still in play: not broken
        self.assertEqual(k["week"], [True, False, False, True, True, True, False])
        st = s.add("hoy")
        s.complete(st["today"][0]["id"])
        k = s.state()["streak"]
        self.assertEqual((k["days"], k["today"], k["week"][-1]), (4, True, True))
        s.tconn.execute("DELETE FROM tasks WHERE closed_at < ?", (noon(1) + 3600,))   # yesterday gone → broken
        s.tconn.commit()
        self.assertEqual(s.state()["streak"]["days"], 1)
        s.close()

    @requiere_dueno
    def test_routines_and_backlog(self):
        s = self.store()
        st = s.reset("vacio")
        from pulso import perfil
        self.assertEqual([r["key"] for r in st["routines"]], [k for k, _ in perfil.ROUTINES] + ["comer"])   # + «Comer» 12–14 (2026-11-30)
        before = {u["id"] for u in st["backlog"]}
        wid = st["proposals"][0]["id"]
        self.assertIn(wid, before)
        st = s.do_today(wid)
        self.assertNotIn(wid, {u["id"] for u in st["backlog"]})          # in Hoy → no longer waiting
        st = s.routine("ducha")
        t = next(t for t in st["today"] if t["label"] == "rutina:ducha")
        self.assertIsNone(t["project_id"])
        r = s.routine("cafe", done=True)                                  # «ya lo hice»: logged as done right now
        self.assertTrue(any(d["label"] == "rutina:cafe" for d in r["state"]["done"]))
        self.assertTrue(r["state"]["streak"]["today"])
        with self.assertRaises(KeyError):
            s.routine("siesta")
        st = s.new_unit(st["projects"][0]["id"], "Idea para luego", today=False)
        self.assertIn("Idea para luego", {u["title"] for u in st["backlog"]})
        self.assertEqual(s.conn.execute("SELECT state FROM work_units WHERE title='Idea para luego'").fetchone()[0], "committed")
        s.close()

    def test_reorder_today_by_dragging(self):
        s = self.store()
        st = s.reset("en_marcha")
        ids = [t["id"] for t in st["today"]]
        new = [ids[0], ids[3], ids[1], ids[2]]                            # last card dragged up under «Ahora»
        self.assertEqual([t["id"] for t in s.reorder(new)["today"]], new)
        st = s.reorder([ids[2], ids[0]])                                  # a partial list never loses a task
        self.assertEqual([t["id"] for t in st["today"]], [ids[2], ids[0], ids[3], ids[1]])
        s.close()

    def test_two_at_once_and_subtasks(self):
        s = self.store()
        st = s.reset("en_marcha")
        ids = [t["id"] for t in st["today"]]
        self.assertIsNone(st["parallel"])
        st = s.parallel(ids[2])                                           # a second «Ahora»
        self.assertEqual(st["parallel"], ids[2])
        self.assertEqual([t["id"] for t in st["today"]], ids)             # the order itself does not change
        with self.assertRaises(ValueError):
            s.parallel(ids[0])
        st = s.complete(ids[0])["state"]                                  # the first done: the parallel one stays
        self.assertEqual(st["parallel"], ids[2])
        st = s.complete(ids[2])["state"]                                  # the parallel one done: back to one
        self.assertIsNone(st["parallel"])
        st = s.parallel(ids[3])
        st = s.focus(ids[3])                                              # started alone → single focus
        self.assertIsNone(st["parallel"])
        self.assertEqual(s.parallel(None)["parallel"], None)

        unit = next(t for t in st["today"] if t["work_unit_id"])
        loose = next(t for t in st["today"] if not t["work_unit_id"])
        st = s.add_subtask(unit["id"], "QA con GPT")
        st = s.add_subtask(unit["id"], "Implementar ajustes en Claude")
        st = s.add_subtask(loose["id"], "Llamar")
        subs = next(t for t in st["today"] if t["id"] == unit["id"])["subtasks"]
        self.assertEqual([x["title"] for x in subs], ["QA con GPT", "Implementar ajustes en Claude"])
        st = s.set_subtask(subs[0]["id"], "done")
        self.assertEqual(next(t for t in st["today"] if t["id"] == unit["id"])["subtasks"][0]["status"], "done")
        st = s.set_subtask(subs[1]["id"], "deleted")                      # out of sight, row kept
        self.assertEqual(len(next(t for t in st["today"] if t["id"] == unit["id"])["subtasks"]), 1)
        self.assertEqual(s.tconn.execute("SELECT COUNT(*) FROM subtasks").fetchone()[0], 3)
        # a unit's subtasks follow the unit: «Quitar de hoy» and «Hacer hoy» again brings them back
        s.remove(unit["id"])
        st = s.do_today(unit["work_unit_id"])
        again = next(t for t in st["today"] if t["work_unit_id"] == unit["work_unit_id"])
        self.assertEqual([x["title"] for x in again["subtasks"]], ["QA con GPT"])
        self.assertEqual(next(t for t in st["today"] if t["id"] == loose["id"])["subtasks"][0]["title"], "Llamar")
        with self.assertRaises(ValueError):
            s.set_subtask(subs[0]["id"], "rara")
        s.close()

    def test_remove_from_today_keeps_the_unit_and_scenarios_rebuild(self):
        s = self.store()
        st = s.reset("en_marcha")
        self.assertEqual(len(st["today"]), 4)
        ref = next(t for t in st["today"] if t["work_unit_id"])
        st = s.remove(ref["id"])
        self.assertEqual(s.conn.execute("SELECT state FROM work_units WHERE id=?", (ref["work_unit_id"],)).fetchone()[0], "committed")
        st = s.reset("textos")
        self.assertTrue(any(len(t["title"]) > 150 for t in st["today"]))
        self.assertEqual(st["scenario"], "textos")
        s.close()
        self.untouched()


@unittest.skipUnless((LOCAL_REAL / "pulso.db").is_file(), "no real Barrerapp data on this machine")
class RealDataCopyTest(_Env):
    """Everything over a fresh copy of the owner's real data; the copy's files must stay identical."""

    def make_real(self):
        from v2 import paths
        for name in ("pulso.db", "tasks.db"):
            paths.copy_db(LOCAL_REAL / name, self.real / name)
        if (LOCAL_REAL / "depuracion_120d.json").is_file():
            shutil.copy2(LOCAL_REAL / "depuracion_120d.json", self.real / "depuracion_120d.json")

    def test_real_candidates_load_and_nothing_is_written(self):
        from v2 import paths
        from v2.depurador import engine
        paths.take_snapshot()
        j = engine.Journal(paths.journal_path())
        b = engine.build(paths.snapshot_dir(), j)
        self.assertGreaterEqual(b["raw"]["total"], 20)
        self.assertLess(len(b["groups"]), b["raw"]["total"] + 1)
        for g in b["groups"]:
            self.assertTrue(g["name"])
            self.assertIn(g["confidence"], ("alta", "media", "baja"))
            self.assertTrue(g["categories"])
        j.decide(b["groups"][0]["key"], "someday")
        j.undo()
        j.conn.close()
        import importlib
        import v2.hoy.store as st
        importlib.reload(st)
        s = st.Store()
        state = s.reset("en_marcha")
        r = s.complete(state["today"][0]["id"])
        self.assertIn(r["reward"]["level"], ("micro", "media", "cinematic"))
        s.close()
        self.untouched()
        self.assertFalse((self.real / "depurador.db").exists())


if __name__ == "__main__":
    unittest.main()
