"""The app window's own logic. The window itself is replaced by a stand-in, so these run anywhere."""
import json
import os
import sys
import tempfile
import types
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from offload import desktop
from offload.app import App
from offload.config import Config


class Event:
    def __init__(self):
        self.handlers = []

    def __iadd__(self, fn):
        self.handlers.append(fn)
        return self

    def fire(self):
        return [fn() for fn in self.handlers]


class FakeWebview(types.ModuleType):
    """Stands in for pywebview: start() runs `during` and then the window is closed."""

    def __init__(self, during=lambda window: None):
        super().__init__("webview")
        self.during = during
        self.options = {}

    def create_window(self, title, url, **options):
        self.options = {"title": title, "url": url, **options}
        self.window = types.SimpleNamespace(width=1000, height=700, events=types.SimpleNamespace(closing=Event()))
        return self.window

    def start(self, **options):
        self.during(self.window)
        self.window.events.closing.fire()


class DesktopTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        env = mock.patch.dict(os.environ, {"OFFLOAD_HOME": tmp.name})
        env.start()
        self.addCleanup(env.stop)

    def app(self):
        app = App(Config())
        app.watcher.real = False  # never look at this computer's real cards
        self.addCleanup(app.watcher.stop)
        return app

    def test_window_shows_the_dashboard_and_the_server_stops_with_it(self):
        seen = {}

        def during(window):
            with urllib.request.urlopen(fake.options["url"] + "api/state", timeout=5) as r:
                seen["state"] = json.load(r)

        fake = FakeWebview(during)
        with mock.patch.dict(sys.modules, {"webview": fake}):
            self.assertEqual(desktop.run(self.app(), 8830), 0)
        self.assertIn("cards", seen["state"])
        self.assertEqual((fake.options["width"], fake.options["height"]), desktop.SIZE)
        with self.assertRaises(OSError):
            urllib.request.urlopen(fake.options["url"], timeout=2)

    def test_window_size_is_remembered(self):
        fake = FakeWebview()
        with mock.patch.dict(sys.modules, {"webview": fake}):
            desktop.run(self.app(), 8830)
        self.assertEqual(desktop._saved_size(), (1000, 700))

    def test_a_silly_saved_size_is_ignored(self):
        file = self.home / "window.json"
        file.write_text('{"width": 5, "height": 5}', encoding="utf-8")
        self.assertEqual(desktop._saved_size(), desktop.MIN_SIZE)
        file.write_text("not json", encoding="utf-8")
        self.assertEqual(desktop._saved_size(), desktop.SIZE)

    def test_without_the_extra_packages_it_says_what_to_install(self):
        with mock.patch.dict(sys.modules, {"webview": None}), mock.patch("sys.stderr") as err:
            self.assertEqual(desktop.run(self.app(), 8830), 1)
        self.assertIn("offload[app]", "".join(c.args[0] for c in err.write.call_args_list))


if __name__ == "__main__":
    unittest.main()
