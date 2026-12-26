"""A small local web server for the dashboard. Only listens on this computer."""
from __future__ import annotations

import json
import mimetypes
import os
import re
import subprocess
import sys
import threading
import webbrowser
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from html import escape
from typing import Callable
from urllib.parse import parse_qs, urlparse

from . import browse, notify, single, thumbs
from .app import App
from .gdrive import DriveError
from .paths import home

WEB = Path(__file__).parent / "web"
# Set here because Windows' registry can map .js to text/plain, which breaks JavaScript modules.
TYPES = {
    ".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png",
    ".jpg": "image/jpeg", ".ico": "image/x-icon", ".json": "application/json; charset=utf-8",
}


def open_folder(path: str) -> None:
    if os.name == "nt":
        os.startfile(path)  # noqa: S606 - opens Explorer on a folder we chose
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


class Handler(BaseHTTPRequestHandler):
    app: App

    def log_message(self, *args) -> None:  # keep the terminal quiet
        pass

    # ----- helpers -------------------------------------------------------------------
    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data, code: int = 200) -> None:
        self._send(code, json.dumps(data, default=str).encode("utf-8"), "application/json")

    def _file(self, name: str) -> None:
        root = WEB.resolve()
        path = (root / name).resolve()
        if not path.is_file() or not path.is_relative_to(root):
            self._send(404, b"Not found", "text/plain")
            return
        ctype = TYPES.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        self._send(200, path.read_bytes(), ctype)

    def _thumb(self, tid: str) -> None:
        try:
            body = thumbs.path_for(tid).read_bytes()
        except OSError:
            self._send(404, b"Not found", "text/plain")
            return
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "max-age=31536000, immutable")  # a preview never changes
        self.end_headers()
        self.wfile.write(body)

    def _addressed_to_us(self) -> bool:
        """Only answer requests for this computer, so a website that points its own name
        at 127.0.0.1 (DNS rebinding) can't read the dashboard."""
        port = self.server.server_port
        host = (self.headers.get("Host") or "").strip().lower()
        return host in (f"127.0.0.1:{port}", f"localhost:{port}")

    def _same_origin(self) -> bool:
        origin = self.headers.get("Origin")
        port = self.server.server_port
        return origin is None or origin.rstrip("/") in (f"http://127.0.0.1:{port}", f"http://localhost:{port}")

    # ----- routes --------------------------------------------------------------------
    def do_GET(self) -> None:
        if not self._addressed_to_us():
            self._send(403, b"Not allowed", "text/plain")
            return
        path = urlparse(self.path).path
        query = parse_qs(urlparse(self.path).query)
        if path == "/api/state":
            self._json(self.app.snapshot())
        elif path == "/api/history":
            self._json(self.app.history_snapshot())
        elif path == "/api/about":
            self._json(self.app.about())
        elif path == "/api/browse":
            where = (parse_qs(urlparse(self.path).query).get("path") or [""])[0]
            try:
                self._json(browse.listing(where) if where else browse.places())
            except ValueError as e:
                self._json({"error": str(e)}, 400)
        elif path == "/api/share/preview":
            try:
                self._json(self.app.shares.preview((query.get("job") or [""])[0]))
            except ValueError as e:
                self._json({"error": str(e)}, 400)
        elif path == "/api/qr":
            text = (query.get("text") or [""])[0]
            try:
                self._send(200, self.app.qr_svg(text).encode(), "image/svg+xml")
            except ValueError:
                self._send(400, b"Too long", "text/plain")
        elif path == "/oauth/google":
            self._signed_in(query)
        elif re.fullmatch(r"/api/thumb/[0-9a-f]{16}\.jpg", path):
            self._thumb(path.rsplit("/", 1)[-1][:-4])
        elif path in ("/", "/index.html"):
            self._file("index.html")
        elif path.startswith("/static/"):
            self._file(path[len("/static/"):])
        else:
            self._send(404, b"Not found", "text/plain")

    def do_POST(self) -> None:
        # Read the body first even when refusing: replying with unread data on the socket
        # makes Windows reset the connection, so the page would see an error instead of 403.
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if not 0 <= length <= 1_000_000:
            self.close_connection = True
            self._json({"error": "Bad request"}, 400)
            return
        raw = self.rfile.read(length) if length else b""
        # JSON-only + same-origin keeps other websites from poking this server.
        if not self._addressed_to_us() or not self._same_origin() \
                or self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            self._json({"error": "Not allowed"}, 403)
            return
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            self._json({"error": "Bad request"}, 400)
            return
        if not isinstance(body, dict):
            self._json({"error": "Bad request"}, 400)
            return

        app, route = self.app, urlparse(self.path).path
        try:
            if route == "/api/offload":
                job = app.start_job(str(body.get("card_id")), str(body.get("shoot") or ""))
                self._json({"ok": job is not None, "job": job.snapshot() if job else None})
            elif route == "/api/cancel":
                self._json({"ok": app.cancel_job(str(body.get("job_id")))})
            elif route == "/api/next-shoot":
                app.set_next_shoot(str(body.get("shoot") or ""))
                self._json({"ok": True, "next_shoot": app.next_shoot, "next_folder": app.folder_preview(app.next_shoot)})
            elif route == "/api/mkdir":
                self._json({"ok": True, "path": browse.make_folder(str(body.get("parent") or ""), str(body.get("name") or ""))})
            elif route == "/api/rename":
                self._json({"ok": True, **app.rename_shoot(str(body.get("job_id")), str(body.get("shoot") or ""))})
            elif route == "/api/eject":
                problem = app.eject(str(body.get("card_id")))
                self._json({"ok": problem is None, "error": problem})
            elif route == "/api/check":
                self._json({"ok": True, "status": app.check(str(body.get("card_id")))})
            elif route == "/api/settings":
                self._json({"ok": True, "settings": app.update_settings(body)})
            elif route == "/api/startup":
                app.set_startup(body.get("on") is True)
                self._json({"ok": True})
            elif route == "/api/preview-name":
                self._json({"ok": True, "path": app.preview_name(body)})
            elif route == "/api/notify-test":
                topic = str(body.get("topic") or app.cfg.ntfy_topic).strip()
                if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", topic):
                    raise ValueError("Enter a topic first: letters, numbers, - and _ only.")
                cfg = replace(app.cfg, ntfy_topic=topic)
                sent = notify.send(cfg, "offload is connected", "You'll get a message here when a card is safe to format.", ["camera"])
                self._json({"ok": sent, "error": None if sent else "Couldn't reach ntfy. Check your internet connection."})
            elif route == "/api/show":  # a second start of offload asks for this
                if app.show_window:
                    app.show_window()
                self._json({"ok": True, "shown": bool(app.show_window)})
            elif route == "/api/open":
                self._open(body)
            elif route == "/api/share":
                self._json({"ok": True, "share": app.shares.create(
                    str(body.get("job") or ""), str(body.get("name") or ""), body.get("photos"),
                    body.get("videos"), body.get("raw"))})
            elif route in ("/api/share/pause", "/api/share/resume", "/api/share/cancel"):
                act = getattr(app.shares, route.rsplit("/", 1)[-1])
                self._json({"ok": True, "share": act(str(body.get("id") or ""))})
            elif route == "/api/drive/connect":
                self._json({"ok": True, "url": app.drive_connect()})
            elif route == "/api/drive/disconnect":
                app.drive_disconnect()
                self._json({"ok": True})
            elif route.startswith("/api/demo/") and app.demo_dir:
                action = route.rsplit("/", 1)[-1]
                {"insert": app.demo_insert, "eject": app.demo_eject,
                 "shoot": app.demo_shoot_more, "reset": app.demo_reset}[action]()
                self._json({"ok": True})
            else:
                self._json({"error": "Not found"}, 404)
        except (ValueError, DriveError) as e:
            self._json({"ok": False, "error": str(e)}, 400)
        except KeyError:
            self._json({"error": "Not found"}, 404)

    def _signed_in(self, query: dict) -> None:
        """Google sends the browser here after you sign in (or say no)."""
        state, code = (query.get("state") or [""])[0], (query.get("code") or [""])[0]
        if query.get("error") or not code:
            ok, text = False, "Google Drive wasn't connected. You can close this tab and try again from Settings."
        else:
            try:
                email = self.app.drive_signed_in(state, code)
                ok, text = True, f"Google Drive is connected{f' as {email}' if email else ''}. You can close this tab."
                if self.app.show_window:  # the app: come back to it once this page has been seen
                    threading.Timer(1.5, self.app.show_window).start()
            except DriveError as e:
                ok, text = False, str(e)
        page = (f"<!doctype html><meta charset=utf-8><title>offload</title><body style=\"font:16px system-ui;"
                f"background:#0b0d12;color:#e8ecf3;display:grid;place-items:center;height:90vh;text-align:center\">"
                f"<div><div style=\"font-size:44px\">{'&#10003;' if ok else '!'}</div><p>{escape(text)}</p></div>"
                f"<script>setTimeout(()=>window.close(),{1500 if ok else 60000})</script>")
        self._send(200, page.encode(), "text/html; charset=utf-8")

    def _open(self, body: dict) -> None:
        """Open a folder in Explorer: only a job's shoot folder, a backup drive folder or offload's own."""
        path = None
        if body.get("job_id"):
            path = self.app.open_path_for(str(body["job_id"]))
        elif body.get("share") and self.app.drive.demo:  # the demo's pretend Drive is a folder
            s = self.app.shares.get(str(body["share"]))
            path = str(self.app.drive.root / s["folder_id"]) if s and s.get("folder_id") else None
        elif body.get("data") is True:
            path = str(home())
        elif body.get("dest") is not None:
            dests = self.app.cfg.destinations
            i = int(body["dest"])
            path = str(dests[i].path) if 0 <= i < len(dests) else None
        if not path or not Path(path).is_dir():
            self._json({"ok": False, "error": "That folder isn't there right now."})
            return
        open_folder(path)
        self._json({"ok": True})


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # The page asks for 20-odd files at once. With Python's usual 5 waiting places, a busy moment
    # turns some away, and one missing file leaves the page empty.
    request_queue_size = 128

    def handle_error(self, request, client_address) -> None:
        # A browser that leaves the page mid-reply isn't a problem worth a traceback.
        if isinstance(sys.exc_info()[1], (ConnectionAbortedError, ConnectionResetError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


def bind(app: App, port: int = 8765) -> tuple[Server, str]:
    """A server for this app on the first free port, and the address of its dashboard."""
    handler = type("BoundHandler", (Handler,), {"app": app})
    server = None
    for p in range(port, port + 10):
        try:
            server = Server(("127.0.0.1", p), handler)
            port = p
            break
        except OSError:
            continue
    if server is None:
        raise SystemExit(f"Ports {port}-{port + 9} are busy. Try --port with another number.")
    app.port = port
    return server, f"http://127.0.0.1:{port}/"


def serve(make_app: Callable[[], App], port: int = 8765, open_browser: bool = True) -> None:
    """Run offload for the browser. The app is made once this is the only offload, so it never
    reads files that another one is still writing."""
    claim, other = single.claim_or_wake()
    if claim is None:
        if other is None:
            raise SystemExit(single.STUCK)
        url = f"http://127.0.0.1:{other['port']}/"
        print("offload is already running" + (" in its own window." if other["shown"] else f" at {url}"), flush=True)
        if open_browser and not other["shown"]:
            webbrowser.open(url)
        return
    app = make_app()
    server, url = bind(app, port)
    claim.tell(app.port)
    app.start()
    print(f"offload is running at {url}  (Ctrl+C to stop)", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever(poll_interval=0.3)
    except KeyboardInterrupt:
        print("\nStopping offload.")
    finally:
        server.server_close()
        claim.release()
