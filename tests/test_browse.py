import unittest
from pathlib import Path

from offload import browse
from tests.test_copy_and_jobs import Temp


class BrowseTests(Temp):
    def test_lists_folders_but_not_hidden_ones(self):
        root = self.tmp / "pick"
        for name in ("B", "a", ".git", "$RECYCLE.BIN", "System Volume Information"):
            (root / name).mkdir(parents=True)
        (root / "file.txt").write_text("x")
        out = browse.listing(str(root))
        self.assertEqual([f["name"] for f in out["folders"]], ["a", "B"])
        self.assertEqual(out["crumbs"][-1]["path"], str(root))
        self.assertEqual(out["parent"], str(self.tmp))
        self.assertFalse(out["on_card"])

    def test_bad_paths(self):
        with self.assertRaises(ValueError):
            browse.listing("relative/folder")
        with self.assertRaises(ValueError):
            browse.listing(str(self.tmp / "missing"))

    def test_new_folder(self):
        made = browse.make_folder(str(self.tmp), " Backups ")
        self.assertTrue(Path(made).is_dir())
        self.assertEqual(Path(made).name, "Backups")
        for bad in ("", "a/b", "a\\b", "what?", "con", "trailing.", "Backups"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                browse.make_folder(str(self.tmp), bad)

    def test_places(self):
        p = browse.places()
        self.assertEqual(p["folders"][-1]["name"], "Home")
        self.assertTrue(all({"path", "free", "total", "system", "card"} <= d.keys() for d in p["drives"]))


if __name__ == "__main__":
    unittest.main()
