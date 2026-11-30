import os
import shutil
import tempfile
import unittest
from datetime import datetime, time as dtime, timedelta

from pulso import chatgpt, db, projects, tasks

# The pre-V1 layers (seeds, ground truth, trajectories, rewards) are tested on their own; the V1 start (six active
# projects, the others «en espera») is switched on explicitly by tests/test_v1.py.
os.environ.setdefault("PULSO_V1_BOOTSTRAP", "0")


def ts(days_ago=0, hour=10, minute=0):
    d = datetime.now().date() - timedelta(days=days_ago)
    return datetime.combine(d, dtime(hour, minute)).timestamp()


def conversation(cid, title, user_msgs, days_ago=0, hour=10, assistant_text="Hecho, ya funciona y está terminado."):
    mapping = {}
    for n, text in enumerate(user_msgs):
        t = ts(days_ago, hour) + n * 60
        mapping[f"{cid}u{n}"] = {"message": {"author": {"role": "user"}, "create_time": t,
                                             "content": {"content_type": "text", "parts": [text]}}}
        mapping[f"{cid}a{n}"] = {"message": {"author": {"role": "assistant"}, "create_time": t + 10,
                                             "content": {"content_type": "text", "parts": [assistant_text]}}}
    mapping["root"] = {"message": None}
    return {"id": cid, "title": title, "mapping": mapping}


MILESTONE = "Checkout con pagos funcionando"


class TempDataTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pulso-test-")
        os.environ["PULSO_DATA_DIR"] = self.tmp
        self.conn = db.connect()
        self.tconn = tasks.connect()

    def tearDown(self):
        self.conn.close()
        self.tconn.close()
        os.environ.pop("PULSO_DATA_DIR", None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def shop(self, convs, milestone=MILESTONE, days_ago=30):
        """An active project 'Tienda' owning the given conversations, with an accepted milestone."""
        chatgpt.import_data(self.conn, convs, discover=False)
        pid = projects.create_manual(self.conn, "Tienda", created_at=ts(days_ago, 8))
        for c in convs:
            projects.link(self.conn, c["id"], pid, "user")
        if milestone:
            projects.set_milestone(self.conn, pid, milestone, source="accepted")
        self.conn.commit()
        return pid

    def candidates(self):
        return projects.list_projects(self.conn, ["candidate"])
