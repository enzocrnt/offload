import unittest

from offload.app import App
from offload.cards import card_for_path
from offload.config import Config, Destination
from offload.fakecard import make_fake_card
from offload.job import Job
from offload.ledger import Ledger, card_status
from offload.rename import RenameError, rename_shoot
from tests.test_copy_and_jobs import Temp


def files(root):
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and ".offload" not in p.parts)


class RenameTests(Temp):
    def setUp(self):
        super().setUp()
        self.card = card_for_path(make_fake_card(self.tmp / "EOS_DIGITAL", photos=2, raw_mb=0.1, videos=1))
        self.cfg = Config(destinations=[Destination("Photos", self.tmp / "A"), Destination("Backup", self.tmp / "B")],
                          separate_drives=False)

    def test_moves_the_shoot_folder_on_every_drive(self):
        job = Job(self.card, self.cfg).run()
        year, day = job.items[0].rel.parts[:2]
        before = files(self.tmp / "A")
        self.assertEqual(rename_shoot(job, "Graduation"), {"moved": 10, "drives": 2})
        for root in (self.tmp / "A", self.tmp / "B"):
            self.assertEqual(files(root), [p.replace(f"/{day}/", f"/{day}_Graduation/") for p in before])
            self.assertFalse((root / year / day).exists(), "the old, now empty folder should be gone")
        self.assertTrue(card_status(self.card.root, Ledger(self.card.id), 2, False)["safe"])
        self.assertTrue(job.open_path.endswith(f"{day}_Graduation"))
        again = Job(self.card, self.cfg).run()
        self.assertEqual((again.state, again.files_total), ("done", 0), "the ledger should know where files went")

    def test_files_that_are_not_ours_stay_put(self):
        job = Job(self.card, self.cfg).run()
        folder = (self.tmp / "A" / job.items[0].rel).parent
        (folder / "notes.txt").write_text("mine")
        rename_shoot(job, "Trip")
        self.assertEqual([p.name for p in folder.iterdir()], ["notes.txt"])

    def test_names_that_use_the_shoot_change_too(self):
        cfg = Config(destinations=[Destination("Photos", self.tmp / "A")], min_copies=1,
                     folder="{shoot}", file="{shoot}_{seq:03d}")
        job = Job(self.card, cfg, shoot="Old").run()
        rename_shoot(job, "New")
        self.assertEqual(files(self.tmp / "A"), ["New/New_001.CR3", "New/New_001.JPG", "New/New_002.CR3",
                                                 "New/New_002.JPG", "New/New_003.MP4"])

    def test_names_without_the_shoot_cannot_be_renamed(self):
        cfg = Config(destinations=[Destination("Photos", self.tmp / "A")], min_copies=1, folder="{kind}")
        job = Job(self.card, cfg).run()
        with self.assertRaises(RenameError):
            rename_shoot(job, "Trip")

    def test_app_waits_for_copies_and_updates_history(self):
        app = App(Config(destinations=self.cfg.destinations, separate_drives=False, path=self.tmp / "offload.toml"))
        job = Job(self.card, app.cfg).run()
        app.jobs.insert(0, job)
        app.history.add({"id": job.id, "shoot": ""})
        with app.files_lock:
            with self.assertRaises(ValueError):
                app.rename_shoot(job.id, "Wedding")
        result = app.rename_shoot(job.id, "Wedding")
        self.assertEqual((result["moved"], result["shoot"]), (10, "Wedding"))
        self.assertEqual(app.history.newest(1)[0]["shoot"], "Wedding")
        self.assertIn("moved 10 files on 2 drives", app.activity.newest(1)[0]["text"])


if __name__ == "__main__":
    unittest.main()
