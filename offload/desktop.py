"""offload in its own window: the same dashboard and server, without a browser or a console.

Needs the "app" extra: pip install "offload[app]". Everything else works without it.
"""
from __future__ import annotations

import json
import sys
import threading

from .app import App
from .paths import home
from .server import bind

TITLE = "offload"
SIZE = (1280, 860)
MIN_SIZE = (420, 560)
MISSING = 'The app window needs a few extra packages: pip install "offload[app]"'


def _saved_size() -> tuple[int, int]:
    """The size the window had last time, if it still makes sense."""
    try:
        data = json.loads((home() / "window.json").read_text(encoding="utf-8"))
        w, h = int(data["width"]), int(data["height"])
    except (OSError, ValueError, KeyError, TypeError):
        return SIZE
    return max(MIN_SIZE[0], min(w, 7680)), max(MIN_SIZE[1], min(h, 4320))


def _save_size(width: int, height: int) -> None:
    try:
        (home() / "window.json").write_text(json.dumps({"width": width, "height": height}), encoding="utf-8")
    except OSError:
        pass  # only a preference


def run(app: App, port: int = 8765) -> int:
    """Show the dashboard in a window. Returns when the window is closed."""
    try:
        import webview
    except ImportError:
        print(MISSING, file=sys.stderr)
        return 1

    server, url = bind(app, port)
    app.start()
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.3}, daemon=True).start()

    width, height = _saved_size()
    window = webview.create_window(TITLE, url, width=width, height=height, min_size=MIN_SIZE,
                                   background_color="#090B10", text_select=True)

    def closing() -> None:
        _save_size(window.width, window.height)

    window.events.closing += closing
    try:
        # Keep the page's own storage between runs, in offload's folder.
        webview.start(private_mode=False, storage_path=str(home() / "webview"))
    finally:
        server.shutdown()
        server.server_close()
    return 0


def main() -> int:
    """The app's own way in (offload-app): no console, so no arguments to read."""
    from .cli import main as cli_main

    return cli_main(["app", *sys.argv[1:]])


if __name__ == "__main__":
    raise SystemExit(main())
