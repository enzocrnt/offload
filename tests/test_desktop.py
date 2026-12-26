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

from offload import desktop, server, shortcut, single, startup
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


class WayInTests(unittest.TestCase):
    """What offload.exe, offload-app and start.pyw do with the words after them."""

    def command(self, *words):
        with mock.patch.object(sys, "argv", ["offload.exe", *words]), mock.patch("offload.cli.main") as main:
            desktop.main()
        return main.call_args.args[0]

    def test_the_app_opens_unless_the_demo_is_asked_for(self):
        self.assertEqual(self.command(), ["app"])
        self.assertEqual(self.command("--hidden"), ["app", "--hidden"])
        self.assertEqual(self.command("demo", "--dir", "x"), ["demo", "--app", "--dir", "x"])


@unittest.skipUnless(os.name == "nt", "Windows only")
class ShortcutTests(Base):
    def test_a_shortcut_opens_the_app_with_its_own_icon(self):
        for _ in range(2):  # making it again replaces it
            made = shortcut.make(folders=[self.home])
        self.assertEqual(made, [self.home / "offload.lnk"])
        data = made[0].read_bytes()
        for text in ("start.pyw", "offload.ico", desktop.APP_ID):
            self.assertIn(text.encode("utf-16-le"), data)
        self.assertNotIn("--hidden".encode("utf-16-le"), data)

    def test_a_folder_that_is_not_there_is_an_error(self):
        with self.assertRaises(OSError):
            shortcut.make(folders=[self.home / "gone"])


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


class StartupTests(Base):
    """"Start with Windows". These use their own corner of the registry, never the real Run list."""

    def setUp(self):
        super().setUp()
        base = rf"Software\offload-tests-{os.getpid()}"
        for name, key in (("RUN", base + r"\Run"), ("APPROVED", base + r"\Approved")):
            patch = mock.patch.object(startup, name, key)
            patch.start()
            self.addCleanup(patch.stop)
            self.addCleanup(self.delete, key)
        self.base = base
        self._cleanups.insert(0, (self.delete, (base,), {}))  # cleanups run last to first

    def delete(self, key):
        if os.name == "nt":
            import winreg
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
            except OSError:
                pass

    def write(self, key, value, kind):
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
            winreg.SetValueEx(k, startup.NAME, 0, kind, value)

    def test_the_command_names_a_settings_file_only_when_it_is_not_the_usual_one(self):
        self.assertIn("start.pyw", startup.command())
        self.assertTrue(startup.command(self.home / "offload.toml").endswith("--hidden"))
        self.assertIn("--config", startup.command(self.home / "elsewhere" / "offload.toml"))
        with mock.patch.object(sys, "frozen", True, create=True), \
                mock.patch.object(sys, "executable", r"C:\My apps\offload.exe"):
            self.assertEqual(startup.command(), r'"C:\My apps\offload.exe" --hidden')

    def test_only_offered_in_the_app_with_real_cards(self):
        app = self.app()
        self.assertIsNone(app.snapshot()["startup"])
        with self.assertRaises(ValueError):
            app.set_startup(True)
        app.desktop, app.demo_dir = True, self.home
        self.assertFalse(app.startup_allowed())

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_off_until_turned_on_and_off_again(self):
        app = self.app()
        app.desktop = True
        self.assertIs(app.snapshot()["startup"], False)
        app.set_startup(True)
        self.assertIs(app.snapshot()["startup"], True)
        app.set_startup(False)
        self.assertIs(app.snapshot()["startup"], False)
        app.set_startup(False)  # already off: fine

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_task_manager_can_turn_it_off_and_settings_can_turn_it_back_on(self):
        import winreg
        startup.turn(True)
        self.write(startup.APPROVED, b"\x03" + bytes(11), winreg.REG_BINARY)
        self.assertFalse(startup.is_on())
        startup.turn(True)
        self.assertTrue(startup.is_on())

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_it_follows_offload_when_the_folder_moves_but_never_turns_itself_on(self):
        import winreg
        startup.repair()
        self.assertFalse(startup.is_on())
        self.write(startup.RUN, r'"C:\gone\offload.exe" --hidden', winreg.REG_SZ)
        startup.repair()
        self.assertEqual(startup._read(startup.RUN), startup.command())

    def test_a_hidden_start_opens_no_window_and_leaves_a_running_one_alone(self):
        fake = FakeWebview()
        tray = types.SimpleNamespace(MenuItem=mock.Mock(), Menu=mock.Mock(), Icon=mock.Mock())
        with mock.patch.dict(sys.modules, {"webview": fake, "pystray": tray}):
            self.assertEqual(desktop.run(self.app, 8836, hidden=True), 0)
            self.assertTrue(fake.options["hidden"])
            held = single.claim()
            self.addCleanup(held.release)
            with mock.patch.object(single, "_wake") as wake:
                self.assertEqual(desktop.run(self.fail, 8836, hidden=True), 0)
            wake.assert_not_called()

    def test_without_a_tray_a_hidden_start_still_shows_the_window(self):
        fake = FakeWebview()
        with mock.patch.dict(sys.modules, {"webview": fake, "pystray": None}):
            desktop.run(self.app, 8837, hidden=True)
        self.assertFalse(fake.options["hidden"])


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
