import time
import unittest

from offload.app import App
from offload.cards import card_for_path
from offload.config import Config, Destination
from offload.fakecard import make_fake_card
from offload.history import JsonLog
from offload.job import ACTIVE
from tests.test_copy_and_jobs import Temp


def wait(condition, seconds: float = 30) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.05)
    return False


class AppTests(Temp):
    def setUp(self):
        super().setUp()
        self.card_dir = make_fake_card(self.tmp / "EOS_DIGITAL", photos=2, raw_mb=0.1, videos=0)
        self.cfg = Config(destinations=[Destination("Photos", self.tmp / "A"), Destination("Backup", self.tmp / "B")],
                          separate_drives=False, path=self.tmp / "offload.toml")
        self.app = App(self.cfg)
        self.app.worker.start()
        self.card = card_for_path(self.card_dir)

    def plug_in_and_wait(self):
        self.app._on_insert(self.card)
        self.assertTrue(wait(lambda: self.app.jobs and self.app.jobs[0].state not in ACTIVE
                             and not self.app.cards[self.card.id]["checking"]))
        return self.app.jobs[0]

    def test_plugging_in_a_card_copies_it_and_logs_it(self):
        job = self.plug_in_and_wait()
        self.assertEqual(job.state, "done", job.message)
        texts = [a["text"] for a in self.app.history_snapshot()["activity"]]
        self.assertEqual(texts[-1], "EOS_DIGITAL plugged in")  # newest first
        self.assertTrue(any(t.startswith("Copying 4 files") and "Photos and Backup" in t for t in texts), texts)
        self.assertTrue(texts[0].startswith("EOS_DIGITAL is safe to format. Copied 4 files"), texts)

        offloads = self.app.history_snapshot()["offloads"]
        self.assertEqual((offloads[0]["id"], offloads[0]["state"], offloads[0]["safe"]), (job.id, "done", True))
        self.assertEqual(App(self.cfg).history.newest(1)[0]["id"], job.id, "history should survive a restart")

    def test_card_that_is_already_safe_is_not_copied_again(self):
        self.plug_in_and_wait()
        self.app._on_remove(self.card)
        self.app._on_insert(self.card)
        self.assertTrue(wait(lambda: not self.app.cards[self.card.id]["checking"]))
        time.sleep(0.2)
        self.assertEqual(len(self.app.jobs), 1)
        self.assertTrue(self.app.cards[self.card.id]["status"]["safe"])
        self.assertIn("already backed up", self.app.activity.newest(1)[0]["text"])


class JsonLogTests(Temp):
    def test_reloads_newest_first_and_skips_broken_lines(self):
        path = self.tmp / "log.jsonl"
        log = JsonLog(path, keep=3)
        for n in range(5):
            log.add({"n": n})
        with open(path, "a", encoding="utf-8") as f:
            f.write('{"n": 99, "half-writ')
        again = JsonLog(path, keep=3)
        self.assertEqual([i["n"] for i in again.newest()], [4, 3, 2])
        self.assertEqual(again.add({"n": 5})["seq"], 6)


if __name__ == "__main__":
    unittest.main()
