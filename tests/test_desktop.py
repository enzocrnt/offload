"""The app window's own logic. The window itself is replaced by a stand-in, so these run anywhere."""
import json
import os
import sys
import tempfile
import threading
import types
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from offload import desktop, server, single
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


class FakeWindow:
    def __init__(self):
        self.width, self.height = 1000, 700
        self.events = types.SimpleNamespace(**{n: Event() for n in ("closing", "minimized", "restored", "maximized")})
        self.did = []  # what was asked of the window, in order
        self.native = None
        self.answer = True  # the button pressed in "Quit offload?"

    def create_confirmation_dialog(self, title, message):
        self.did.append(message)
        return self.answer

    def __getattr__(self, name):
        if name in ("show", "hide", "restore", "destroy"):
            return lambda: self.did.append(name)
        raise AttributeError(name)


class FakeWebview(types.ModuleType):
    """Stands in for pywebview: start() runs `during` and then the window is closed."""

    def __init__(self, during=lambda window: None):
        super().__init__("webview")
        self.during = during
        self.options = {}

    def create_window(self, title, url, **options):
        self.options = {"title": title, "url": url, **options}
        self.window = FakeWindow()
        return self.window

    def start(self, **options):
        self.during(self.window)
        self.window.events.closing.fire()


class Base(unittest.TestCase):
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


class DesktopTests(Base):
    def test_window_shows_the_dashboard_and_the_server_stops_with_it(self):
        seen = {}

        def during(window):
            with urllib.request.urlopen(fake.options["url"] + "api/state", timeout=5) as r:
                seen["state"] = json.load(r)

        fake = FakeWebview(during)
        with mock.patch.dict(sys.modules, {"webview": fake, "pystray": None}):
            self.assertEqual(desktop.run(self.app, 8830), 0)
        self.assertIn("cards", seen["state"])
        self.assertEqual((fake.options["width"], fake.options["height"]), desktop.SIZE)
        with self.assertRaises(OSError):
            urllib.request.urlopen(fake.options["url"], timeout=2)

    def test_window_size_is_remembered(self):
        fake = FakeWebview()
        with mock.patch.dict(sys.modules, {"webview": fake, "pystray": None}):
            desktop.run(self.app, 8830)
        self.assertEqual(desktop.Remembered().size, (1000, 700))

    def test_the_icon_has_every_size_windows_asks_for(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("needs Pillow")
        with Image.open(desktop.ICON) as img:
            self.assertLessEqual({(n, n) for n in (16, 24, 32, 48, 256)}, img.ico.sizes())
        self.assertEqual(desktop._tray_image().size, (32, 32))

    def test_a_silly_saved_size_is_ignored(self):
        file = self.home / "window.json"
        file.write_text('{"width": 5, "height": 5}', encoding="utf-8")
        self.assertEqual(desktop.Remembered().size, desktop.MIN_SIZE)
        file.write_text("not json", encoding="utf-8")
        self.assertEqual(desktop.Remembered().size, desktop.SIZE)

    def test_without_the_extra_packages_it_says_what_to_install(self):
        with mock.patch.dict(sys.modules, {"webview": None}), mock.patch("sys.stderr") as err:
            self.assertEqual(desktop.run(self.app, 8830), 1)
        self.assertIn("offload[app]", "".join(c.args[0] for c in err.write.call_args_list))


class OneAtATimeTests(Base):
    def test_only_one_can_hold_the_lock(self):
        first = single.claim()
        self.assertIsNone(single.claim())
        first.release()
        second = single.claim()
        self.assertIsNotNone(second)
        second.release()

    def test_a_second_start_shows_the_first_window(self):
        first_app, shown = self.app(), []

        def during(window):
            first_app.show_window = lambda: shown.append(True)
            second = FakeWebview()
            with mock.patch.dict(sys.modules, {"webview": second}):
                self.assertEqual(desktop.run(self.app, 8840), 0)
            self.assertEqual(second.options, {})  # no second window
            with mock.patch("webbrowser.open") as browser, mock.patch("builtins.print"):
                server.serve(self.app, 8840)  # python -m offload does the same
            browser.assert_not_called()

        with mock.patch.dict(sys.modules, {"webview": FakeWebview(during), "pystray": None}):
            desktop.run(lambda: first_app, 8840)
        self.assertEqual(len(shown), 2)

    def test_the_app_opens_the_browser_version_that_is_already_running(self):
        lock = single.claim()
        self.addCleanup(lock.release)
        running, _ = server.bind(self.app(), 8850)
        self.addCleanup(running.server_close)
        self.addCleanup(running.shutdown)
        threading.Thread(target=running.serve_forever, daemon=True).start()
        lock.tell(running.server_port)
        with mock.patch.dict(sys.modules, {"webview": FakeWebview()}), mock.patch("webbrowser.open") as browser:
            self.assertEqual(desktop.run(self.app, 8850), 0)
        browser.assert_called_once_with(f"http://127.0.0.1:{running.server_port}/")

    def test_one_that_does_not_answer_gives_up_after_a_while(self):
        lock = single.claim()
        self.addCleanup(lock.release)
        self.assertEqual(single.claim_or_wake(patience=0), (None, None))


class SignInTests(Base):
    def visit(self, app, query):
        running, url = server.bind(app, 8860)
        self.addCleanup(running.server_close)
        self.addCleanup(running.shutdown)
        threading.Thread(target=running.serve_forever, daemon=True).start()
        with urllib.request.urlopen(f"{url}oauth/google?{query}", timeout=5) as r:
            return r.read().decode()

    def demo_app(self):
        app = App(Config(), demo_dir=self.home / "demo")
        self.back = threading.Event()
        app.show_window = self.back.set
        return app

    def test_the_window_comes_back_after_signing_in(self):
        app = self.demo_app()
        self.assertIn("Google Drive is connected", self.visit(app, "state=demo&code=demo"))
        self.assertTrue(app.drive.connected)
        self.assertTrue(self.back.wait(5))

    def test_saying_no_to_google_leaves_the_browser_in_front(self):
        app = self.demo_app()
        self.assertIn("try again from Settings", self.visit(app, "error=access_denied"))
        self.assertFalse(app.drive.connected)
        self.assertFalse(self.back.wait(2))


class TrayTests(Base):
    def setUp(self):
        super().setUp()
        for name in ("_in_front", "_windows_is_closing"):
            p = mock.patch.object(desktop, name, return_value=False)
            setattr(self, name, p.start())
            self.addCleanup(p.stop)
        self.d = desktop.Desktop(self.app(), None)
        self.d.window = self.window = FakeWindow()
        self.d.tray = self.tray = mock.Mock()

    def job(self, state):
        return types.SimpleNamespace(state=state, message="24 files", card=types.SimpleNamespace(label="EOS"))

    def close(self):
        threads = []
        real = threading.Thread
        with mock.patch.object(desktop.threading, "Thread", lambda **k: threads.append(real(**k)) or threads[-1]):
            kept = self.d.closing()
        [t.join(5) for t in threads]
        return kept

    def test_closing_hides_and_explains_once(self):
        self.assertIs(self.close(), False)
        self.assertIs(self.close(), False)
        self.assertEqual(self.window.did, ["hide", "hide"])
        self.assertEqual(self.tray.notify.call_count, 1)

    def test_closing_really_closes_without_a_tray_or_when_windows_shuts_down(self):
        self._windows_is_closing.return_value = True
        self.assertIsNone(self.close())
        self._windows_is_closing.return_value = False
        self.d.tray = None
        self.assertIsNone(self.close())
        self.assertEqual(self.window.did, [])

    def test_quit_when_nothing_is_running_does_not_ask(self):
        self.assertTrue(self.d.quit())
        self.assertEqual(self.window.did, ["destroy"])
        self.assertIsNone(self.close())  # and the window may close now

    def test_quit_asks_while_copying(self):
        job = mock.Mock(state="copying")
        job.card.label = "EOS"
        self.d.app.jobs.append(job)
        self.window.answer = False
        self.assertFalse(self.d.quit())
        self.assertIn("copying EOS", self.window.did[1])
        job.cancel.assert_not_called()
        self.window.answer = True
        self.assertTrue(self.d.quit())
        job.cancel.assert_called_once()
        self.assertEqual(self.window.did[-1], "destroy")

    def test_quit_asks_while_uploading_but_not_while_waiting_for_a_drive(self):
        shares = self.d.app.shares
        with mock.patch.object(shares, "snapshot", return_value=[{"name": "Beach", "state": "waiting"}]):
            self.assertEqual(self.d.app.busy(), [])
        with mock.patch.object(shares, "snapshot", return_value=[{"name": "Beach", "state": "uploading"}]):
            self.assertEqual(self.d.app.busy(), ["uploading Beach to Google Drive"])

    def test_alerts_only_when_the_window_is_not_in_front(self):
        self.d.finished(self.job("done"))
        self.assertIn("safe to format", self.tray.notify.call_args[0][1])
        self._in_front.return_value = True
        self.d.finished(self.job("done"))
        self.assertEqual(self.tray.notify.call_count, 1)

    def test_a_maximized_window_keeps_its_normal_size_for_later(self):
        self.close()
        self.window.width, self.window.height, self.d.shape = 1936, 1216, "maximized"
        self.close()
        self.assertEqual(desktop.Remembered().size, (1000, 700))
        self.assertTrue(desktop.Remembered().data["maximized"])

    def test_showing_only_restores_a_minimized_window(self):
        self.d.show()
        self.d.shape = "minimized"
        self.d.show()
        self.assertEqual(self.window.did, ["show", "show", "restore"])


if __name__ == "__main__":
    unittest.main()
