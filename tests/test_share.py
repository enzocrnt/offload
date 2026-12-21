"""Sharing to Google Drive: the queue, unplugged drives, dropped internet, and the real upload protocol."""
import hashlib
import json
import shutil
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from offload import qr
from offload.app import App
from offload.config import Config, Destination
from offload.gdrive import Drive, DriveError, FakeDrive
from offload.share import Shares, default_name, shoot_folder
from offload.thumbs import Image
from tests.test_copy_and_jobs import Temp


def jpeg(path: Path, size=(3000, 2000), gps: bool = True) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if Image is None:
        path.write_bytes(b"\xff\xd8 not really a jpeg " + path.name.encode() * 2000)
        return path
    img = Image.new("RGB", size, (40, 90, 160))
    exif = Image.Exif()
    exif[0x0110] = "ZV-E10"  # camera model
    if gps:
        exif[0x8825] = {1: "N", 2: (14.0, 35.0, 0.0)}
    img.save(path, "JPEG", quality=90, exif=exif.tobytes())
    return path


class ShareTests(Temp):
    def setUp(self):
        super().setUp()
        self.a, self.b = self.tmp / "A", self.tmp / "B"
        cfg = Config(destinations=[Destination("Photos", self.a), Destination("Backup SSD", self.b)],
                     path=self.tmp / "offload.toml")
        self.app = App(cfg)
        self.drive = FakeDrive(self.tmp / "Drive")
        self.drive.finish_sign_in("", "")
        self.app.drive = self.app.shares.drive = self.drive
        self.shares: Shares = self.app.shares
        rel = Path("2026") / "2026-12-21_Beach day"
        for root in (self.a, self.b):  # the same shoot on both backup drives
            for i in range(3):
                jpeg(root / rel / "Photos" / f"DSC0000{i}.JPG")
            (root / rel / "Photos" / "DSC00000.ARW").write_bytes(b"raw" * 1000)
            (root / rel / "Videos").mkdir(parents=True)
            (root / rel / "Videos" / "C0001.MP4").write_bytes(b"clip" * 5000)
            (root / rel / "Photos" / ".hidden.JPG").write_bytes(b"x")
        self.app.history.add({"id": "job1", "card_label": "Untitled", "shoot": "Beach day", "state": "done",
                              "open_path": str(self.a / rel / "Photos"),
                              "dests": [{"name": "Photos", "path": str(self.a), "drive": "", "ok": True},
                                        {"name": "Backup SSD", "path": str(self.b), "drive": "E:", "ok": True}]})

    def drain(self, limit: int = 50) -> dict:
        """Run the queue here instead of in its thread, skipping the waits."""
        for _ in range(limit):
            s = self.shares._next()
            if s is None:
                break
            self.shares._run(s)
            if s["state"] == "waiting":
                return s
        return self.shares.items[-1]

    def uploaded(self, s: dict) -> list[str]:
        return sorted(p.name for p in (self.drive.root / s["folder_id"]).iterdir())

    def test_shoot_folder_and_name(self):
        photos = str(Path("2026") / "2026-12-21_Beach" / "Photos")  # this computer's kind of path
        self.assertEqual(shoot_folder(photos, ["Photos", "Videos"]).name, "2026-12-21_Beach")
        self.assertEqual(shoot_folder(str(Path("2026") / "2026-12-21_Beach"), ["Photos"]).name, "2026-12-21_Beach")
        self.assertEqual(default_name(Path("2026-12-21_Beach day")), "2026-12-21 Beach day")

    def test_preview_counts_what_can_be_shared(self):
        p = self.shares.preview("job1")
        self.assertEqual(p["name"], "2026-12-21 Beach day")
        self.assertEqual((p["kinds"]["photo"]["count"], p["kinds"]["raw"]["count"], p["kinds"]["video"]["count"]), (3, 1, 1))
        self.assertTrue(p["connected"])

    @unittest.skipIf(Image is None, "smaller copies need Pillow")
    def test_smaller_copies_are_2048_px_without_location(self):
        s = self.shares.create("job1", "Beach day", photos="small", videos=False, raw=False)
        s = self.drain()
        self.assertEqual(s["state"], "done", s.get("message"))
        self.assertEqual(self.uploaded(s), ["DSC00000.jpg", "DSC00001.jpg", "DSC00002.jpg"])
        with Image.open(self.drive.root / s["folder_id"] / "DSC00000.jpg") as img:
            self.assertEqual(max(img.size), 2048)
            exif = img.getexif()
            self.assertNotIn(0x8825, exif)  # no location
            self.assertEqual(exif.get(0x0110), "ZV-E10")  # the camera is kept
        self.assertTrue(s["link"].startswith("https://drive.google.com/drive/folders/"))
        self.assertFalse((self.shares.cache / s["id"]).exists())  # the smaller copies are cleaned up
        self.assertEqual(self.app.cfg.share_photos, "small")

    def test_full_size_and_clips_upload_as_they_are(self):
        s = self.shares.create("job1", "", photos="full", videos=True, raw=True)
        self.assertEqual(s["name"], "2026-12-21 Beach day")
        s = self.drain()
        self.assertEqual(s["state"], "done")
        self.assertEqual(self.uploaded(s), ["C0001.MP4", "DSC00000.ARW", "DSC00000.JPG", "DSC00001.JPG", "DSC00002.JPG"])
        src = self.a / "2026" / "2026-12-21_Beach day" / "Photos" / "DSC00001.JPG"
        self.assertEqual((self.drive.root / s["folder_id"] / "DSC00001.JPG").read_bytes(), src.read_bytes())
        self.assertEqual(self.shares.view(s)["percent"], 100.0)

    def test_reads_from_the_other_backup_drive_when_one_is_unplugged(self):
        shutil.rmtree(self.a)
        s = self.shares.create("job1", "x", photos="full", videos=False, raw=False)
        self.assertEqual(self.drain()["state"], "done")
        self.assertEqual(len(self.uploaded(self.shares.get(s["id"]))), 3)

    def test_waits_for_a_drive_to_be_plugged_back_in(self):
        s = self.shares.create("job1", "x", photos="full", videos=False, raw=False)
        hidden = self.tmp / "unplugged"
        self.a.rename(hidden)
        shutil.rmtree(self.b)
        s = self.drain()
        self.assertEqual(s["state"], "waiting")
        self.assertIn("Plug in Photos or Backup SSD (E:)", s["message"])
        hidden.rename(self.a)  # plugged back in
        s["retry_at"] = 0
        self.assertEqual(self.drain()["state"], "done")

    def test_carries_on_after_the_internet_drops(self):
        s = self.shares.create("job1", "x", photos="full", videos=False, raw=False)
        self.drive.fail = 2
        s = self.drain()
        self.assertEqual((s["state"], s["waiting"]), ("waiting", "internet"))
        self.assertIn("Trying again in 5 s", s["message"])
        for _ in range(3):
            s["retry_at"] = 0
            s = self.drain()
        self.assertEqual(s["state"], "done")
        self.assertEqual(len(self.uploaded(s)), 3)  # nothing uploaded twice

    def test_pause_resume_and_cancel(self):
        s = self.shares.create("job1", "x", photos="full", videos=False, raw=False)
        self.shares.pause(s["id"])
        self.assertIsNone(self.shares._next())
        self.shares.resume(s["id"])
        self.assertEqual(self.drain()["state"], "done")
        s2 = self.shares.create("job1", "y", photos="full", videos=False, raw=False)
        self.shares.cancel(s2["id"])
        self.assertEqual(self.shares.get(s2["id"])["state"], "cancelled")
        self.assertIsNone(self.shares._next())

    def test_one_upload_per_shoot_at_a_time(self):
        self.shares.create("job1", "x", photos="full", videos=False, raw=False)
        with self.assertRaises(ValueError):
            self.shares.create("job1", "x")

    def test_a_restart_carries_on_where_it_stopped(self):
        s = self.shares.create("job1", "x", photos="full", videos=False, raw=False)
        live = self.shares.get(s["id"])
        live["state"] = "uploading"
        self.shares._save()
        again = Shares(self.app, self.drive, self.shares.path)
        self.assertEqual(again.get(s["id"])["state"], "queued")

    def test_needs_drive_connected(self):
        self.drive.disconnect()
        with self.assertRaises(ValueError):
            self.shares.create("job1", "x")

    def test_auto_upload_is_off_unless_turned_on(self):
        self.assertFalse(Config().share_auto)


class QRTests(unittest.TestCase):
    def test_a_drive_link_fits_with_finder_squares(self):
        code = qr.QR("https://drive.google.com/drive/folders/1aBcD3fGh1JkLmN0pQrStUvWxYz012345")
        self.assertEqual(code.version, 5)
        m = code.modules
        for x, y in ((0, 0), (code.size - 7, 0), (0, code.size - 7)):  # the three corner squares
            self.assertTrue(all(m[y][x + i] and m[y + 6][x + i] and m[y + i][x] and m[y + i][x + 6] for i in range(7)))
            self.assertFalse(m[y + 1][x + 1])
        self.assertIn("<svg", qr.svg("hi"))

    def test_too_long(self):
        with self.assertRaises(ValueError):
            qr.QR("x" * 300)


# ----- the real Drive client against a pretend Google ---------------------------------------
class FakeGoogle(BaseHTTPRequestHandler):
    """Just enough of Google's token, Drive and resumable upload endpoints."""
    files: dict = {}
    sessions: dict = {}
    drop_after_first_piece = False
    log: list = []

    def log_message(self, *a):
        pass

    def _reply(self, code, body=b"", headers=None):
        self.send_response(code)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def do_POST(self):
        body = self._body()
        FakeGoogle.log.append(("POST", self.path))
        if self.path == "/token":
            fields = dict(p.split("=", 1) for p in body.decode().split("&"))
            out = {"access_token": "tok", "expires_in": 3600}
            if fields.get("grant_type") == "authorization_code":
                out["refresh_token"] = "refresh"
            return self._reply(200, json.dumps(out).encode())
        if self.headers.get("Authorization") != "Bearer tok":
            return self._reply(401, b"{}")
        if self.path.startswith("/upload/drive/v3/files?uploadType=resumable"):
            sid = f"s{len(FakeGoogle.sessions)}"
            FakeGoogle.sessions[sid] = {"meta": json.loads(body), "data": b"",
                                        "size": int(self.headers["X-Upload-Content-Length"])}
            port = self.server.server_address[1]
            return self._reply(200, b"", {"Location": f"http://127.0.0.1:{port}/session/{sid}"})
        if self.path.startswith("/drive/v3/files?"):
            fid = f"f{len(FakeGoogle.files)}"
            FakeGoogle.files[fid] = json.loads(body)
            return self._reply(200, json.dumps({"id": fid}).encode())
        if self.path.startswith("/drive/v3/files/") and "/permissions" in self.path:
            return self._reply(200, b'{"id": "anyone"}')
        self._reply(404, b"{}")

    def do_GET(self):
        FakeGoogle.log.append(("GET", self.path))
        if self.path.startswith("/drive/v3/about"):
            return self._reply(200, b'{"user": {"emailAddress": "you@gmail.com"}}')
        if self.path.startswith("/drive/v3/files/"):
            return self._reply(200, b'{"id": "x", "trashed": false}')
        self._reply(404, b"{}")

    def do_PUT(self):
        body = self._body()
        FakeGoogle.log.append(("PUT", self.path))
        sid = self.path.rsplit("/", 1)[-1]
        s = FakeGoogle.sessions[sid]
        rng = self.headers["Content-Range"]
        if rng.startswith("bytes */"):  # "how much do you have?"
            pass
        else:
            start = int(rng.split(" ")[1].split("-")[0])
            assert start == len(s["data"]), (start, len(s["data"]))
            if FakeGoogle.drop_after_first_piece and s["data"]:
                FakeGoogle.drop_after_first_piece = False
                self.close_connection = True
                self.wfile.flush()
                self.connection.close()  # the internet drops mid-piece
                return
            s["data"] += body
        if len(s["data"]) >= s["size"]:
            md5 = hashlib.md5(s["data"]).hexdigest()
            return self._reply(200, json.dumps({"id": "file-" + sid, "md5Checksum": md5,
                                                "size": str(len(s["data"]))}).encode())
        headers = {"Range": f"bytes=0-{len(s['data']) - 1}"} if s["data"] else {}
        self._reply(308, b"", headers)


class DriveClientTests(Temp):
    def setUp(self):
        super().setUp()
        FakeGoogle.files, FakeGoogle.sessions, FakeGoogle.log = {}, {}, []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeGoogle)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.drive = Drive(self.tmp / "google.json", "id.apps.googleusercontent.com", "secret",
                           api=base, oauth=base, timeout=5)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        super().tearDown()

    def sign_in(self):
        url = self.drive.sign_in_url("http://127.0.0.1:8765/oauth/google")
        self.assertIn("scope=https%3A%2F%2Fwww.googleapis.com%2Fauth%2Fdrive.file", url)
        self.assertIn("code_challenge_method=S256", url)
        state = next(iter(self.drive.pending))
        self.assertEqual(self.drive.finish_sign_in(state, "code"), "you@gmail.com")

    def test_sign_in_keeps_a_lasting_token(self):
        self.sign_in()
        self.assertTrue(self.drive.connected)
        again = Drive(self.tmp / "google.json", "id", "secret")
        self.assertEqual((again.connected, again.email), (True, "you@gmail.com"))
        with self.assertRaises(DriveError):
            self.drive.finish_sign_in("made-up-state", "code")

    def test_upload_in_pieces_and_share(self):
        self.sign_in()
        folder = self.drive.create_folder("Beach day", self.drive.ensure_root("offload"))
        self.assertEqual(FakeGoogle.files[folder]["parents"], ["f0"])
        src = self.tmp / "big.bin"
        src.write_bytes(bytes(range(256)) * 80_000)  # 20 MB: three pieces
        seen = []
        result = self.drive.upload(src, "big.bin", folder, on_progress=seen.append)
        self.assertEqual(result["md5Checksum"], hashlib.md5(src.read_bytes()).hexdigest())
        self.assertEqual(seen[-1], src.stat().st_size)
        self.assertEqual(sum(1 for m, _ in FakeGoogle.log if m == "PUT"), 3)  # 8 + 8 + 4 MB
        self.assertTrue(self.drive.share(folder).endswith("/folders/" + folder))

    def test_an_upload_carries_on_after_the_connection_drops(self):
        self.sign_in()
        src = self.tmp / "big.bin"
        src.write_bytes(b"x" * 20_000_000)
        sessions = []
        FakeGoogle.drop_after_first_piece = True
        with self.assertRaises(DriveError) as e:
            self.drive.upload(src, "big.bin", "f0", on_session=sessions.append)
        self.assertTrue(e.exception.retry)
        sid = sessions[0].rsplit("/", 1)[-1]
        self.assertEqual(len(FakeGoogle.sessions[sid]["data"]), 8 * 1024 * 1024)  # Google kept the first piece
        result = self.drive.upload(src, "big.bin", "f0", session=sessions[0])
        self.assertEqual(result["md5Checksum"], hashlib.md5(src.read_bytes()).hexdigest())
        self.assertEqual(len(FakeGoogle.sessions), 1)  # same upload, not a second copy

    def test_not_signed_in(self):
        with self.assertRaises(DriveError) as e:
            self.drive.create_folder("x")
        self.assertEqual(e.exception.kind, "auth")


if __name__ == "__main__":
    unittest.main()
