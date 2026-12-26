import tempfile
import time
from pathlib import Path
import unittest

from offload.app import App
from offload.cards import card_for_path
from offload.config import Config, Destination
from offload.fakecard import make_fake_card
from offload.history import JsonLog
from offload.job import ACTIVE, Job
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
        with self.app.files_lock:  # held until the history is written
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
        # Its folder can still be opened after a restart, when the job itself is gone.
        self.assertEqual(App(self.cfg).open_path_for(job.id), job.open_path)
        self.assertIsNone(App(self.cfg).open_path_for("nope"))

    def test_next_shoot_name_is_used_when_a_card_starts_on_its_own(self):
        self.app.set_next_shoot("  Graduation ")
        self.assertTrue(self.app.folder_preview("Graduation").endswith("_Graduation"))
        job = self.plug_in_and_wait()
        self.assertEqual(job.shoot, "Graduation")
        self.assertIn("_Graduation", job.open_path)

    def test_card_that_is_already_safe_is_not_copied_again(self):
        self.plug_in_and_wait()
        self.app._on_remove(self.card)
        self.app._on_insert(self.card)
        self.assertTrue(wait(lambda: not self.app.cards[self.card.id]["checking"]))
        time.sleep(0.2)
        self.assertEqual(len(self.app.jobs), 1)
        self.assertTrue(self.app.cards[self.card.id]["status"]["safe"])
        self.assertIn("already backed up", self.app.activity.newest(1)[0]["text"])


class EjectTests(Temp):
    def test_demo_card_ejects_and_copying_card_does_not(self):
        app = App(Config(destinations=[Destination("Photos", self.tmp / "A")], path=self.tmp / "offload.toml",
                         auto_start=False), demo_dir=self.tmp / "demo")
        root = self.tmp / "demo" / "EOS_DIGITAL"
        make_fake_card(root, photos=1, raw_mb=0.1, videos=0)
        app.demo_insert()
        card = card_for_path(root)
        app._on_insert(card)
        self.assertTrue(wait(lambda: not app.cards[card.id]["checking"]))
        self.assertTrue(app.snapshot()["cards"][0]["ejectable"])

        busy = Job(card, app.cfg)
        busy.state = "copying"
        app.jobs.insert(0, busy)
        self.assertIn("Stop the copy first", app.eject(card.id))
        busy.state = "done"

        self.assertIsNone(app.eject(card.id))
        self.assertNotIn(root, app.cfg.extra_paths)
        self.assertIn("ejected", app.activity.newest(1)[0]["text"])

    def test_a_watched_folder_is_not_a_card(self):
        app = App(Config(path=self.tmp / "offload.toml"))
        folder = make_fake_card(self.tmp / "Folder", photos=1, raw_mb=0.1, videos=0)
        card = card_for_path(folder)
        app._on_insert(card)
        # Let the background check finish (it asks for a preview of the folder's photo),
        # so nothing has the folder's files open when the test cleans up.
        self.assertTrue(wait(lambda: not app.cards[card.id]["checking"]))
        self.assertFalse(app.snapshot()["cards"][0]["ejectable"])
        self.assertIn("not a card", app.eject(card.id))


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


class WatcherTests(unittest.TestCase):
    def test_a_card_missing_one_check_is_not_plugged_in_again(self):
        from unittest import mock
        from offload import cards
        with tempfile.TemporaryDirectory() as tmp:
            card = cards._simulated(Path(tmp))
            # Seen, missed once, seen again, then really gone.
            polls = iter([[card], [], [card], [card], [], [], [], [], [], []])
            events = []
            with mock.patch.object(cards, "list_cards", lambda *a: next(polls, [])):
                w = cards.CardWatcher(lambda c: events.append("in"), lambda c: events.append("out"), interval=0.01)
                w.start()
                time.sleep(0.4)
                w.stop()
                w.join(2)
            self.assertEqual(events, ["in", "out"])


class FirstSetupTests(Temp):
    def test_a_waiting_card_starts_once_a_folder_is_chosen(self):
        card = card_for_path(make_fake_card(self.tmp / "EOS_DIGITAL", photos=2, raw_mb=0.1, videos=0))
        app = App(Config(path=self.tmp / "offload.toml"))
        app.worker.start()
        app._on_insert(card)
        self.assertTrue(wait(lambda: app.cards[card.id]["status"] is not None))
        self.assertFalse(app.jobs, "nothing should copy before there's a folder")
        app.update_settings({"destinations": [{"name": "Photos", "path": str(self.tmp / "out")}]})
        self.assertTrue(app.jobs, "the waiting card should start copying")
        self.assertTrue(wait(lambda: app.jobs[0].state not in ACTIVE))
        self.assertEqual(app.jobs[0].state, "done", app.jobs[0].message)
