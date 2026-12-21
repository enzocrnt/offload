import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from offload import copier, hashing, thumbs
from offload.cards import card_for_path, looks_like_card
from offload.config import Config, Destination
from offload.fakecard import add_photos, make_fake_card
from offload.job import Job
from offload.ledger import Ledger, card_status


class Temp(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self._env = mock.patch.dict(os.environ, {"OFFLOAD_HOME": str(self.tmp / "home")})
        self._env.start()

    def tearDown(self):
        thumbs.wait_idle()  # previews are made in the background: let them land first
        self._env.stop()
        self._tmp.cleanup()


class CopyTests(Temp):
    def src(self, data: bytes = b"photo" * 50_000) -> Path:
        p = self.tmp / "card" / "IMG_0001.JPG"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        os.utime(p, (1_700_000_000, 1_700_000_000))
        return p

    def test_copies_to_every_drive_and_checks(self):
        src = self.src()
        finals = [self.tmp / "a" / "x" / "IMG.JPG", self.tmp / "b" / "IMG.JPG"]
        res = copier.copy_verified(src, finals)
        self.assertEqual([r.status for r in res.dests], ["copied", "copied"])
        for p in finals:
            self.assertEqual(p.read_bytes(), src.read_bytes())
            self.assertEqual(int(p.stat().st_mtime), 1_700_000_000)
        self.assertEqual(res.hash, hashing.file_hash(src))
        self.assertEqual(list(self.tmp.rglob("*" + copier.PART)), [])

    def test_progress_is_reported_per_destination(self):
        src = self.src()
        seen: dict = {}
        copier.copy_verified(src, [self.tmp / "a" / "IMG.JPG", self.tmp / "b" / "IMG.JPG"],
                             on_progress=lambda kind, n, i: seen.__setitem__((kind, i), seen.get((kind, i), 0) + n))
        size = src.stat().st_size
        self.assertEqual(seen, {("read", None): size, ("write", 0): size, ("write", 1): size,
                                ("verify", 0): size, ("verify", 1): size})

    def test_identical_file_already_there(self):
        src = self.src()
        final = self.tmp / "a" / "IMG.JPG"
        final.parent.mkdir()
        final.write_bytes(src.read_bytes())
        res = copier.copy_verified(src, [final])
        self.assertEqual(res.dests[0].status, "already-there")

    def test_different_file_with_same_name_is_kept(self):
        src = self.src(b"A" * 1000)
        final = self.tmp / "a" / "IMG.JPG"
        final.parent.mkdir()
        final.write_bytes(b"B" * 1000)
        res = copier.copy_verified(src, [final])
        self.assertEqual(res.dests[0].final.name, "IMG_2.JPG")
        self.assertEqual(final.read_bytes(), b"B" * 1000)

    def test_bad_copy_is_thrown_away(self):
        src = self.src()
        final = self.tmp / "a" / "IMG.JPG"
        real = hashing.file_hash
        with mock.patch.object(copier.hashing, "file_hash",
                               side_effect=lambda p, **k: "bad" if str(p).endswith(copier.PART) else real(p, **k)):
            res = copier.copy_verified(src, [final])
        self.assertFalse(res.dests[0].ok)
        self.assertIn("checksum", res.dests[0].error)
        self.assertFalse(final.exists())
        self.assertEqual(list(self.tmp.rglob("*" + copier.PART)), [])

    def test_cancel_leaves_nothing_behind(self):
        src = self.src()
        with self.assertRaises(copier.Cancelled):
            copier.copy_verified(src, [self.tmp / "a" / "IMG.JPG"], cancel=lambda: True)
        self.assertEqual(list((self.tmp / "a").iterdir()), [])


class JobTests(Temp):
    def setUp(self):
        super().setUp()
        self.card_dir = make_fake_card(self.tmp / "EOS_DIGITAL", photos=3, raw_mb=0.2, videos=1)
        self.cfg = Config(destinations=[Destination("Photos", self.tmp / "A"), Destination("Backup", self.tmp / "B")],
                          separate_drives=False, min_copies=2)
        self.card = card_for_path(self.card_dir)

    def status(self, cfg=None):
        cfg = cfg or self.cfg
        return card_status(self.card.root, Ledger(self.card.id), cfg.min_copies, cfg.separate_drives)

    def test_full_offload_then_rerun_then_new_photos(self):
        self.assertTrue(looks_like_card(self.card_dir))
        job = Job(self.card, self.cfg).run()
        self.assertEqual(job.state, "done", job.message)
        self.assertEqual(job.files_total, 7)  # 3 JPG + 3 CR3 + 1 MP4
        for root in (self.tmp / "A", self.tmp / "B"):
            names = sorted(p.name for p in root.rglob("*") if p.is_file() and ".offload" not in p.parts)
            self.assertEqual(len(names), 7)
            stems = {n.rsplit(".", 1)[0] for n in names if not n.endswith(".MP4")}
            self.assertEqual(len(stems), 3, "JPG and CR3 of one shot should share a name")
            self.assertTrue(list((root / ".offload" / "reports").glob("*.json")))
        self.assertTrue(self.status()["safe"])

        again = Job(self.card, self.cfg).run()
        self.assertEqual((again.state, again.files_total, again.files_already), ("done", 0, 7))

        add_photos(self.card_dir, 1, raw_mb=0.2)
        st = self.status()
        self.assertEqual((st["safe"], st["missing_count"]), (False, 2))
        more = Job(self.card, self.cfg).run()
        self.assertEqual((more.state, more.files_total), ("done", 2))

    def test_snapshot_counts_shots_and_tracks_each_drive(self):
        job = Job(self.card, self.cfg).run()
        s = job.snapshot()
        st = s["stats"]
        self.assertEqual((st["photos"], st["photo_files"], st["raw"], st["videos"]), (3, 6, 3, 1))
        self.assertEqual(st["files"], 7)
        for d in s["dests"]:
            self.assertEqual(d["total"], job.bytes_total)
            self.assertEqual((d["written"], d["verified"]), (d["total"], d["total"]))
        self.assertGreater(s["elapsed"], 0)

    def test_deleted_copy_means_not_safe(self):
        Job(self.card, self.cfg).run()
        victim = next(p for p in (self.tmp / "B").rglob("*.CR3"))
        victim.unlink()
        st = self.status()
        self.assertFalse(st["safe"])
        self.assertEqual(st["missing_count"], 1)
        fix = Job(self.card, self.cfg).run()
        self.assertEqual((fix.state, fix.files_total), ("done", 1))

    def test_missing_drive_gives_partial(self):
        blocker = self.tmp / "not-a-folder"
        blocker.write_text("x")
        cfg = Config(destinations=[Destination("Photos", self.tmp / "A"), Destination("Backup", blocker / "B")],
                     separate_drives=False, min_copies=2)
        job = Job(self.card, cfg).run()
        self.assertEqual(job.state, "partial", job.message)
        self.assertIn("Backup", job.message)
        self.assertFalse(self.status(cfg)["safe"])

    def test_two_folders_on_one_drive_count_once(self):
        cfg = Config(destinations=self.cfg.destinations, separate_drives=True, min_copies=2)
        job = Job(self.card, cfg).run()
        self.assertEqual(job.state, "partial")
        self.assertIn("different drives", job.message)

    def test_stopping_keeps_track_of_finished_files(self):
        job = Job(self.card, self.cfg)
        real = copier.copy_verified
        calls = []

        def copy_then_stop(*args, **kwargs):  # stop right after the 3rd file, inside the 3-second save window
            result = real(*args, **kwargs)
            calls.append(1)
            if len(calls) == 3:
                job.cancel()
            return result

        with mock.patch.object(copier, "copy_verified", side_effect=copy_then_stop):
            job.run()
        self.assertEqual((job.state, job.files_done), ("cancelled", 3))
        self.assertEqual(self.status()["backed_up"], 3)
        rest = Job(self.card, self.cfg).run()
        self.assertEqual((rest.state, rest.files_total, rest.files_already), ("done", 4, 3))

    def test_drives_that_are_off_get_nothing(self):
        cfg = Config(destinations=[Destination("Photos", self.tmp / "A"),
                                   Destination("Backup", self.tmp / "B", enabled=False)],
                     separate_drives=False, min_copies=1)
        job = Job(self.card, cfg).run()
        self.assertEqual(job.state, "done", job.message)
        self.assertEqual([d["name"] for d in job.dests], ["Photos"])
        self.assertFalse((self.tmp / "B").exists())
        cfg.destinations[0].enabled = False
        self.assertEqual(Job(self.card, cfg).run().state, "failed")

    def test_real_cards_can_be_left_out(self):
        from offload.cards import list_cards
        found = list_cards([self.card_dir], real=False)
        self.assertEqual([c.root for c in found], [self.card_dir])

    def test_no_destinations(self):
        job = Job(self.card, Config()).run()
        self.assertEqual(job.state, "failed")


if __name__ == "__main__":
    unittest.main()
