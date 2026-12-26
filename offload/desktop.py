"""offload in its own window: the same dashboard and server, without a browser or a console.

Closing the window hides it by the clock (the "system tray"), where offload keeps watching
for cards. Quit is in the tray icon's right-click menu.

Needs the "app" extra: pip install "offload[app]". Everything else works without it.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import webbrowser
from typing import Callable

from . import single, startup
from .app import App
from .paths import home
from .server import WEB, bind

TITLE = "offload"
APP_ID = "enzocrnt.offload"  # how Windows tells apps apart on the taskbar
ICON = WEB / "brand" / "offload.ico"
SIZE = (1280, 860)
MIN_SIZE = (420, 560)
MISSING = 'The app window needs a few extra packages: pip install "offload[app]"'


class Remembered:
    """Small things the window keeps between runs: its size, and tips already shown."""

    def __init__(self) -> None:
        self.path = home() / "window.json"
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        self.data = data if isinstance(data, dict) else {}

    @property
    def size(self) -> tuple[int, int]:
        """The size the window had last time, if it still makes sense."""
        try:
            w, h = int(self.data["width"]), int(self.data["height"])
        except (KeyError, TypeError, ValueError):
            return SIZE
        return max(MIN_SIZE[0], min(w, 7680)), max(MIN_SIZE[1], min(h, 4320))

    def save(self, **changes) -> None:
        self.data.update(changes)
        try:
            self.path.write_text(json.dumps(self.data), encoding="utf-8")
        except OSError:
            pass  # only preferences


def _tray_image():
    from PIL import Image

    with Image.open(ICON) as img:
        img.size = (32, 32)  # the picture in the file made for this size, not a shrunken big one
        return img.convert("RGBA")


def _own_taskbar_button() -> None:
    """Tell Windows this is offload, not "Python", so it gets its own button and icon."""
    if os.name == "nt":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)


def _windows_is_closing() -> bool:
    """True while Windows shuts down or signs out: then the window must close, not hide."""
    if os.name != "nt":
        return False
    import ctypes
    return bool(ctypes.windll.user32.GetSystemMetrics(0x2000))  # SM_SHUTTINGDOWN


def _in_front() -> bool:
    """Is the user looking at one of offload's windows right now?"""
    if os.name != "nt":
        return False
    import ctypes
    from ctypes import wintypes
    pid = wintypes.DWORD()
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId(wintypes.HWND(user32.GetForegroundWindow()), ctypes.byref(pid))
    return pid.value == os.getpid()


def _raise(window) -> None:
    """Put the window above the others, even when Windows won't also give it the keyboard.

    pywebview's own on_top changes the window from the wrong thread, which can freeze it.
    """
    if os.name != "nt" or not getattr(window, "native", None):
        return
    import ctypes
    from ctypes import wintypes
    place = ctypes.windll.user32.SetWindowPos
    place.argtypes = [wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT]
    hwnd = window.native.Handle.ToInt64()
    for where in (-1, -2):  # HWND_TOPMOST, then HWND_NOTOPMOST
        place(hwnd, where, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x4000)  # no size, move or focus; don't wait


def _say(message: str) -> None:
    """A message for someone who has no console to read."""
    if os.name == "nt":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, message, TITLE, 0x40)
    else:
        print(message, file=sys.stderr)


class Desktop:
    """The window, the tray icon, and what closing and quitting mean."""

    def __init__(self, app: App, webview, pystray=None) -> None:
        self.app, self.webview, self.pystray = app, webview, pystray
        self.remembered = Remembered()
        self.window = None
        self.tray = None
        self.quitting = False
        self.shape = "normal"  # or "minimized" or "maximized"
        self._asking = threading.Lock()

    # ----- the window -------------------------------------------------------------------
    def open(self, url: str, hidden: bool = False) -> None:
        """Show the window (or only the tray icon) and stay here until offload quits."""
        width, height = self.remembered.size
        self.window = self.webview.create_window(
            TITLE, url, width=width, height=height, min_size=MIN_SIZE,
            background_color="#090B10", text_select=True, maximized=bool(self.remembered.data.get("maximized")),
            hidden=hidden and bool(self.pystray))  # without a tray icon there'd be no way to open it
        if self.remembered.data.get("maximized"):
            self.shape = "maximized"
        self.window.events.closing += self.closing
        self.window.events.minimized += lambda: setattr(self, "shape", "minimized")
        self.window.events.restored += lambda: setattr(self, "shape", "normal")
        self.window.events.maximized += lambda: setattr(self, "shape", "maximized")
        if self.pystray:
            self._start_tray()
        self.app.on_finished.append(self.finished)
        self.app.show_window = self.show
        try:
            # Keep the page's own storage between runs, in offload's folder.
            self.webview.start(private_mode=False, storage_path=str(home() / "webview"),
                               icon=str(ICON))
        finally:
            if self.tray:
                self.tray.stop()

    def show(self) -> None:
        self.window.show()
        if self.shape == "minimized":  # only then: restoring would also shrink a maximized window
            self.window.restore()
        _raise(self.window)

    def closing(self) -> bool | None:
        """The window's X: hide it, unless offload is quitting. Returning False keeps it open."""
        if self.shape == "normal":  # a maximized window's size would open as a too-big normal one
            self.remembered.save(width=self.window.width, height=self.window.height, maximized=False)
        elif self.shape == "maximized":
            self.remembered.save(maximized=True)
        if self.quitting or not self.tray or _windows_is_closing():
            return None
        # The window waits for this function, so hiding it has to happen just after.
        threading.Thread(target=self._hide, daemon=True).start()
        return False

    def _hide(self) -> None:
        self.window.hide()
        if not self.remembered.data.get("tray_tip"):
            self.remembered.save(tray_tip=True)
            self.notify("offload is still running", "It keeps watching for cards. Right-click this icon to quit.")

    # ----- the tray icon ----------------------------------------------------------------
    def _start_tray(self) -> None:
        item = self.pystray.MenuItem
        self.tray = self.pystray.Icon("offload", _tray_image(), TITLE, self.pystray.Menu(
            item("Open offload", lambda: self.show(), default=True),
            item("Quit", lambda: threading.Thread(target=self.quit, daemon=True).start()),
        ))
        self.tray.run_detached()

    def notify(self, title: str, message: str) -> None:
        if self.tray:
            self.tray.notify(message[:250], title[:60])

    def finished(self, job) -> None:
        """A card is done: say so, unless the user is already looking at the window."""
        label = job.card.label
        title = {"done": f"{label} is safe to format", "partial": f"{label} isn't safe to format yet",
                 "failed": f"Couldn't finish copying {label}"}.get(job.state)
        if title and not self.quitting and not _in_front():
            self.notify(title, job.message)

    # ----- quitting ---------------------------------------------------------------------
    def quit(self) -> bool:
        """Quit offload, asking first if that would interrupt something. False if it stays open."""
        if not self._asking.acquire(blocking=False):
            return False  # already asking
        try:
            busy = self.app.busy()
            if busy:
                self.show()
                if not self.window.create_confirmation_dialog(
                        "Quit offload?", f"offload is still {' and '.join(busy)}.\n\n"
                        "Finished files are kept, and the rest carries on the next time offload is open."):
                    return False
            self.quitting = True
            self.app.stop_copying()
            self.window.destroy()
            return True
        finally:
            self._asking.release()


def run(make_app: Callable[[], App], port: int = 8765, hidden: bool = False) -> int:
    """Show the dashboard in a window. Returns when offload quits. The app is made once this
    is the only offload, so it never reads files that another one is still writing.
    `hidden` starts it by the clock, without the window."""
    try:
        import webview
    except ImportError:
        if sys.stderr:
            print(MISSING, file=sys.stderr)
        else:
            _say(MISSING)
        return 1
    try:
        import pystray
    except Exception:  # not installed, or a Linux desktop without a tray: closing quits instead
        pystray = None

    _own_taskbar_button()
    if hidden:  # nobody asked to see it, so don't wake one that's already running
        claim, other = single.claim(), None
        if claim is None:
            return 0
    else:
        claim, other = single.claim_or_wake()
    if claim is None:
        if other is None:
            _say(single.STUCK)
            return 1
        if not other["shown"]:  # it's running in the browser: open that
            webbrowser.open(f"http://127.0.0.1:{other['port']}/")
        return 0
    app = make_app()
    server, url = bind(app, port)
    claim.tell(app.port)
    app.desktop = True
    if app.startup_allowed():
        startup.repair(app.cfg.path)
    app.start()
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.3}, daemon=True).start()
    try:
        Desktop(app, webview, pystray).open(url, hidden)
    finally:
        server.shutdown()
        server.server_close()
        claim.release()
    return 0


def main() -> int:
    """The app's own way in: offload-app, start.pyw and offload.exe. "demo" as the first word
    opens the demo; anything else goes to the "app" command."""
    from .cli import main as cli_main

    args = sys.argv[1:]
    return cli_main(["demo", "--app", *args[1:]] if args[:1] == ["demo"] else ["app", *args])


if __name__ == "__main__":
    raise SystemExit(main())
