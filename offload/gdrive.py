"""Google Drive: sign in once, then make folders, upload files and share them by link.

Only the Python standard library. offload asks for the `drive.file` permission, so it can
see and change only the files and folders it made itself, never the rest of your Drive.

Uploads use Google's resumable protocol: a file goes up in pieces, and if the internet
drops (or offload restarts) the upload carries on from the last piece Google has.
"""
from __future__ import annotations

import base64
import hashlib
import http.client
import json
import os
import secrets
import shutil
import threading
import time
import urllib.parse
from pathlib import Path
from typing import BinaryIO, Callable

SCOPE = "https://www.googleapis.com/auth/drive.file"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
FOLDER_MIME = "application/vnd.google-apps.folder"
CHUNK = 8 * 1024 * 1024  # Google wants pieces in multiples of 256 KiB

# The sign-in key offload uses when none is set in Settings, offload.toml, or the
# OFFLOAD_GOOGLE_CLIENT_ID / OFFLOAD_GOOGLE_CLIENT_SECRET environment variables.
# For a desktop app Google doesn't treat the "secret" as a secret.
BUILTIN_CLIENT_ID = ""
BUILTIN_CLIENT_SECRET = ""


class DriveError(Exception):
    """Something went wrong talking to Google Drive.

    kind: "net" (no internet, Google busy: try again), "auth" (sign in again),
    "full" (no space left in Drive), "gone" (a folder or upload Google no longer has),
    or "other".
    """

    def __init__(self, message: str, kind: str = "other"):
        super().__init__(message)
        self.kind = kind

    @property
    def retry(self) -> bool:
        return self.kind == "net"


class Stop(Exception):
    """Raised from a progress callback to stop an upload between pieces (pause or cancel)."""


class SourceError(Exception):
    """The file being uploaded couldn't be read: its drive was unplugged, say."""


def md5_file(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def folder_link(folder_id: str) -> str:
    return f"https://drive.google.com/drive/folders/{folder_id}"


class _Piece:
    """Part of a file, read in blocks so progress can be reported while it sends."""

    def __init__(self, f: BinaryIO, start: int, size: int, on_progress: Callable[[int], None]):
        self.f, self.at, self.left, self.on_progress = f, start, size, on_progress

    def read(self, n: int = -1) -> bytes:
        if self.left <= 0:
            return b""
        n = self.left if n is None or n < 0 else min(n, self.left)
        try:
            data = self.f.read(n)
        except OSError as e:
            raise SourceError(str(e.strerror or e)) from e
        if not data:
            raise SourceError("The file got shorter while it was uploading")
        self.left -= len(data)
        self.at += len(data)
        self.on_progress(self.at)
        return data


class Drive:
    """A signed-in Google Drive account, kept in a small JSON file next to the settings."""

    demo = False

    def __init__(self, store: Path, client_id: str = "", client_secret: str = "",
                 api: str = "https://www.googleapis.com", oauth: str = "https://oauth2.googleapis.com",
                 timeout: float = 60):
        self.store = Path(store)
        self.client_id = client_id
        self.client_secret = client_secret
        self.api = api.rstrip("/")
        self.oauth = oauth.rstrip("/")
        self.timeout = timeout
        self.lock = threading.Lock()
        self.data: dict = {}
        try:
            self.data = json.loads(self.store.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        self.pending: dict[str, dict] = {}  # sign-ins started: state -> verifier and redirect

    # ----- who is signed in ---------------------------------------------------------
    @property
    def configured(self) -> bool:
        return bool(self.client_id)

    @property
    def connected(self) -> bool:
        return bool(self.data.get("refresh_token"))

    @property
    def email(self) -> str:
        return self.data.get("email", "")

    def _save(self) -> None:
        self.store.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.store.with_name(self.store.name + ".tmp")
        tmp.write_text(json.dumps(self.data, indent=1), encoding="utf-8")
        if os.name != "nt":
            os.chmod(tmp, 0o600)  # the sign-in token is only for you
        tmp.replace(self.store)

    # ----- signing in (OAuth for desktop apps, with PKCE) ---------------------------------
    def sign_in_url(self, redirect: str) -> str:
        if not self.configured:
            raise DriveError("offload needs a Google sign-in key first. See Settings.", "auth")
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        state = secrets.token_urlsafe(16)
        self.pending = {state: {"verifier": verifier, "redirect": redirect, "t": time.time()}}
        return AUTH_URL + "?" + urllib.parse.urlencode({
            "client_id": self.client_id, "redirect_uri": redirect, "response_type": "code",
            "scope": SCOPE, "state": state, "code_challenge": challenge,
            "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent",
        })

    def finish_sign_in(self, state: str, code: str) -> str:
        """Called when Google sends the browser back to offload. Returns the account's email."""
        started = self.pending.pop(state, None)
        if not started or time.time() - started["t"] > 600:
            raise DriveError("That sign-in link is old. Click Connect in Settings again.", "auth")
        tokens = self._token_request({
            "code": code, "code_verifier": started["verifier"], "redirect_uri": started["redirect"],
            "grant_type": "authorization_code",
        })
        if not tokens.get("refresh_token"):
            raise DriveError("Google didn't give offload a lasting sign-in. Try Connect again.", "auth")
        with self.lock:
            self.data = {"refresh_token": tokens["refresh_token"]}
            self._took(tokens)
            self._save()
        about = self._json("GET", "/drive/v3/about?fields=user(emailAddress)")
        with self.lock:
            self.data["email"] = about.get("user", {}).get("emailAddress", "")
            self._save()
        return self.email

    def disconnect(self) -> None:
        token = self.data.get("refresh_token")
        with self.lock:
            self.data = {}
            try:
                self.store.unlink()
            except OSError:
                pass
        if token:  # also tell Google, so the permission is gone from your account page
            try:
                self._http("POST", self.oauth + "/revoke", urllib.parse.urlencode({"token": token}).encode(),
                           {"Content-Type": "application/x-www-form-urlencoded"})
            except DriveError:
                pass

    def _took(self, tokens: dict) -> None:
        self.data["access_token"] = tokens["access_token"]
        self.data["expires"] = time.time() + int(tokens.get("expires_in", 3600)) - 60

    def _token_request(self, fields: dict) -> dict:
        body = urllib.parse.urlencode({**fields, "client_id": self.client_id,
                                       "client_secret": self.client_secret}).encode()
        status, _, data = self._http("POST", self.oauth + "/token", body,
                                     {"Content-Type": "application/x-www-form-urlencoded"})
        if status != 200:
            raise DriveError("Google said no to the sign-in. Connect Google Drive again in Settings.", "auth")
        return json.loads(data)

    def _access_token(self) -> str:
        with self.lock:
            if not self.connected:
                raise DriveError("Google Drive isn't connected. Connect it in Settings.", "auth")
            if self.data.get("access_token") and time.time() < self.data.get("expires", 0):
                return self.data["access_token"]
            refresh = self.data["refresh_token"]
        tokens = self._token_request({"refresh_token": refresh, "grant_type": "refresh_token"})
        with self.lock:
            self._took(tokens)
            self._save()
            return self.data["access_token"]

    # ----- HTTP --------------------------------------------------------------------------
    def _http(self, method: str, url: str, body=None, headers: dict | None = None,
              length: int | None = None) -> tuple[int, dict, bytes]:
        u = urllib.parse.urlsplit(url)
        conn_cls = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
        conn = conn_cls(u.netloc, timeout=self.timeout)
        headers = dict(headers or {})
        if length is not None:
            headers["Content-Length"] = str(length)
        elif body is None and method in ("POST", "PUT"):
            headers["Content-Length"] = "0"
        try:
            conn.request(method, u.path + (f"?{u.query}" if u.query else ""), body=body, headers=headers)
            resp = conn.getresponse()
            data = resp.read()
            return resp.status, {k.lower(): v for k, v in resp.getheaders()}, data
        except (OSError, http.client.HTTPException) as e:
            raise DriveError("Can't reach Google Drive. Check the internet connection.", "net") from e
        finally:
            conn.close()

    def _check(self, status: int, data: bytes, what: str) -> None:
        if status < 400:
            return
        reason = ""
        try:
            err = json.loads(data).get("error", {})
            reason = (err.get("errors") or [{}])[0].get("reason", "") or str(err.get("status", ""))
        except (ValueError, AttributeError):
            pass
        if status == 401:
            with self.lock:
                self.data.pop("access_token", None)
            raise DriveError("Google Drive needs you to sign in again. Reconnect it in Settings.", "auth")
        if reason in ("storageQuotaExceeded", "quotaExceeded") or "storageQuota" in reason:
            raise DriveError("Your Google Drive is full. Free up space or pick fewer files.", "full")
        if status == 429 or status >= 500 or reason in ("rateLimitExceeded", "userRateLimitExceeded",
                                                         "backendError"):
            raise DriveError("Google Drive is busy. Trying again shortly.", "net")
        if status == 404:
            raise DriveError(f"Google Drive doesn't have that {what} any more.", "gone")
        raise DriveError(f"Google Drive refused to {what} (error {status}).")

    def _json(self, method: str, path: str, payload: dict | None = None, what: str = "do that") -> dict:
        headers = {"Authorization": f"Bearer {self._access_token()}"}
        body = None
        if payload is not None:
            body = json.dumps(payload).encode()
            headers["Content-Type"] = "application/json; charset=UTF-8"
        status, _, data = self._http(method, self.api + path, body, headers)
        if status == 401:  # the access token ran out early: get a new one and try once more
            with self.lock:
                self.data.pop("access_token", None)
            headers["Authorization"] = f"Bearer {self._access_token()}"
            status, _, data = self._http(method, self.api + path, body, headers)
        self._check(status, data, what)
        return json.loads(data) if data else {}

    # ----- folders and sharing -----------------------------------------------------------
    def ensure_root(self, name: str) -> str:
        """offload's own folder in your Drive, made the first time it's needed."""
        root = self.data.get("root")
        if root and root.get("name") == name:
            try:
                info = self._json("GET", f"/drive/v3/files/{root['id']}?fields=id,trashed", what="folder")
                if not info.get("trashed"):
                    return root["id"]
            except DriveError as e:
                if e.kind != "gone":
                    raise
        folder_id = self.create_folder(name)
        with self.lock:
            self.data["root"] = {"id": folder_id, "name": name}
            self._save()
        return folder_id

    def create_folder(self, name: str, parent: str | None = None) -> str:
        meta = {"name": name, "mimeType": FOLDER_MIME}
        if parent:
            meta["parents"] = [parent]
        return self._json("POST", "/drive/v3/files?fields=id", meta, what="make a folder")["id"]

    def share(self, folder_id: str) -> str:
        """Let anyone with the link view the folder. Returns the link."""
        self._json("POST", f"/drive/v3/files/{folder_id}/permissions?fields=id",
                   {"role": "reader", "type": "anyone"}, what="share the folder")
        return folder_link(folder_id)

    def delete(self, file_id: str) -> None:
        try:
            self._json("DELETE", f"/drive/v3/files/{file_id}", what="delete a file")
        except DriveError as e:
            if e.kind != "gone":
                raise

    # ----- uploading -----------------------------------------------------------------------
    def upload(self, path: Path, name: str, parent: str, mime: str = "application/octet-stream",
               session: str | None = None, on_session: Callable[[str], None] = lambda s: None,
               on_progress: Callable[[int], None] = lambda n: None) -> dict:
        """Upload one file, carrying on with `session` if given. Returns {"id", "md5Checksum", "size"}.

        on_progress gets how many bytes of the file Google has (or is being sent), and may
        raise Stop to pause. A file that can't be read raises SourceError.
        """
        try:
            size = Path(path).stat().st_size
        except OSError as e:
            raise SourceError(str(e.strerror or e)) from e
        offset = 0
        if session:
            done, offset = self._session_status(session, size)
            if done is not None:
                on_progress(size)
                return done
            if offset is None:  # Google forgot it (sessions last about a week): start over
                session, offset = None, 0
        if not session:
            session = self._start_session(name, parent, mime, size)
            on_session(session)
        on_progress(offset)
        try:
            f = open(path, "rb")
        except OSError as e:
            raise SourceError(str(e.strerror or e)) from e
        with f:
            while True:
                try:
                    f.seek(offset)
                except OSError as e:
                    raise SourceError(str(e.strerror or e)) from e
                piece = min(CHUNK, size - offset)
                headers = {"Content-Range": f"bytes {offset}-{offset + piece - 1}/{size}" if piece
                           else f"bytes */{size}"}
                status, resp_headers, data = self._http("PUT", session, _Piece(f, offset, piece, on_progress),
                                                        headers, length=piece)
                if status in (200, 201):
                    on_progress(size)
                    return json.loads(data)
                if status == 308:
                    offset = _range_end(resp_headers.get("range"))
                    on_progress(offset)
                    continue
                if status in (404, 410):
                    raise DriveError("Google Drive forgot this upload. It starts again.", "gone")
                self._check(status, data, "upload a file")
                raise DriveError(f"Google Drive refused the upload (error {status}).")

    def _start_session(self, name: str, parent: str, mime: str, size: int) -> str:
        body = json.dumps({"name": name, "parents": [parent]}).encode()
        for attempt in range(2):
            headers = {"Authorization": f"Bearer {self._access_token()}",
                       "Content-Type": "application/json; charset=UTF-8",
                       "X-Upload-Content-Type": mime, "X-Upload-Content-Length": str(size)}
            status, resp_headers, data = self._http(
                "POST", self.api + "/upload/drive/v3/files?uploadType=resumable&fields=id,md5Checksum,size",
                body, headers)
            if status == 401 and attempt == 0:
                with self.lock:
                    self.data.pop("access_token", None)
                continue
            self._check(status, data, "start an upload")
            if not resp_headers.get("location"):
                raise DriveError("Google Drive didn't start the upload. Trying again shortly.", "net")
            return resp_headers["location"]
        raise DriveError("Google Drive needs you to sign in again. Reconnect it in Settings.", "auth")

    def _session_status(self, session: str, size: int) -> tuple[dict | None, int | None]:
        """(finished file, None) if Google has it all, (None, bytes it has), or (None, None) if gone."""
        status, headers, data = self._http("PUT", session, None, {"Content-Range": f"bytes */{size}"}, length=0)
        if status in (200, 201):
            return json.loads(data), None
        if status == 308:
            return None, _range_end(headers.get("range"))
        if status in (404, 410):
            return None, None
        self._check(status, data, "carry on with an upload")
        return None, None


def _range_end(value: str | None) -> int:
    """'bytes=0-1048575' means Google has the first 1048576 bytes."""
    if not value or "-" not in value:
        return 0
    return int(value.rsplit("-", 1)[1]) + 1


class FakeDrive:
    """A pretend Google Drive in a local folder, for the demo and the tests.

    Same calls as Drive. Uploads go at `speed` bytes a second so progress shows, and
    `fail` can make the next few calls fail like a dropped internet connection.
    """

    demo = True
    configured = True

    def __init__(self, root: Path, speed: float = 0, email: str = "you@example.com"):
        self.root = Path(root)
        self.speed = speed
        self._email = email
        self.fail = 0  # this many calls fail with "no internet"
        self.full = False
        self.calls: list[str] = []
        self.marker = self.root / ".connected"

    @property
    def connected(self) -> bool:
        return self.marker.exists()

    @property
    def email(self) -> str:
        return self._email if self.connected else ""

    def sign_in_url(self, redirect: str) -> str:
        return redirect + "?state=demo&code=demo"

    def finish_sign_in(self, state: str, code: str) -> str:
        self.root.mkdir(parents=True, exist_ok=True)
        self.marker.write_text(self._email, encoding="utf-8")
        return self._email

    def disconnect(self) -> None:
        try:
            self.marker.unlink()
        except OSError:
            pass

    def _call(self, what: str) -> None:
        self.calls.append(what)
        if not self.connected:
            raise DriveError("Google Drive isn't connected. Connect it in Settings.", "auth")
        if self.fail > 0:
            self.fail -= 1
            raise DriveError("Can't reach Google Drive. Check the internet connection.", "net")

    def _dir(self, folder_id: str) -> Path:
        return self.root / folder_id

    def ensure_root(self, name: str) -> str:
        self._call("root")
        (self.root / name).mkdir(parents=True, exist_ok=True)
        return name

    def create_folder(self, name: str, parent: str | None = None) -> str:
        self._call("folder")
        rel = f"{parent}/{name}" if parent else name
        folder = self._dir(rel)
        n = 2
        while folder.exists():  # Drive allows two folders with one name; a disk doesn't
            rel = f"{parent}/{name} ({n})" if parent else f"{name} ({n})"
            folder, n = self._dir(rel), n + 1
        folder.mkdir(parents=True)
        return rel

    def share(self, folder_id: str) -> str:
        self._call("share")
        return "https://drive.google.com/drive/folders/demo-" + hashlib.sha1(folder_id.encode()).hexdigest()[:20]

    def delete(self, file_id: str) -> None:
        self._call("delete")
        try:
            self._dir(file_id).unlink()
        except OSError:
            pass

    def upload(self, path: Path, name: str, parent: str, mime: str = "application/octet-stream",
               session: str | None = None, on_session: Callable[[str], None] = lambda s: None,
               on_progress: Callable[[int], None] = lambda n: None) -> dict:
        self._call("upload")
        if self.full:
            raise DriveError("Your Google Drive is full. Free up space or pick fewer files.", "full")
        on_session(f"fake-session:{parent}/{name}")
        dest = self._dir(parent) / name
        h = hashlib.md5()
        done = 0
        try:
            src = open(path, "rb")
        except OSError as e:
            raise SourceError(str(e.strerror or e)) from e
        with src, open(dest, "wb") as out:
            while True:
                try:
                    block = src.read(256 * 1024)
                except OSError as e:
                    raise SourceError(str(e.strerror or e)) from e
                if not block:
                    break
                out.write(block)
                h.update(block)
                if self.speed:
                    time.sleep(len(block) / self.speed)
                done += len(block)
                on_progress(done)
        return {"id": f"{parent}/{name}", "md5Checksum": h.hexdigest(), "size": str(dest.stat().st_size)}

    def reset(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)
