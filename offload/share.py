"""Sharing a shoot to Google Drive with a link.

Uploads read from the backup copies, never the card, so the card can be ejected straight
away. The queue is saved to disk and carries on after a pause, a restart, a dropped
internet connection, or a backup drive that's unplugged and plugged back in. Each file
is checked after it's uploaded: Google's checksum has to match the file on your drive.
"""
from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import shutil
import threading
import time
import uuid
from pathlib import Path

from . import config as config_mod, notify
from .gdrive import DriveError, SourceError, Stop, md5_file
from .media import PHOTO, RAW, VIDEO
from .paths import home
from .thumbs import Image, ImageOps

SMALL = 2048  # longest side of a smaller copy: sharp on any phone, and on most laptops
SMALL_GUESS = 1_400_000  # roughly what a smaller copy weighs, before it's made
SMALL_EXTS = {"jpg", "jpeg", "png", "tif", "tiff", "webp"}
ACTIVE = ("queued", "uploading", "waiting", "paused")
GPS_IFD = 0x8825
ORIENTATION = 0x0112


def kind_of(name: str) -> str:
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext in RAW:
        return "raw"
    if ext in PHOTO:
        return "photo"
    if ext in VIDEO:
        return "video"
    return ""


def shoot_folder(open_path: str, kind_names) -> Path:
    """The shoot's own folder: offload opens Photos inside it when a card only had photos."""
    p = Path(open_path)
    names = {n.lower() for n in kind_names if n}
    return p.parent if p.name.lower() in names else p


def default_name(folder: Path) -> str:
    """'2026-12-21_Beach day' becomes '2026-12-21 Beach day'."""
    return folder.name.replace("_", " ").strip() or "Photos"


def list_files(folder: Path) -> list[dict]:
    out = []
    for dirpath, dirnames, filenames in os.walk(folder):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for name in sorted(filenames):
            kind = kind_of(name)
            if not kind or name.startswith("."):
                continue
            path = Path(dirpath) / name
            try:
                size = path.stat().st_size
            except OSError:
                continue
            out.append({"rel": path.relative_to(folder).as_posix(), "size": size, "kind": kind})
    return out


def make_small(src: Path, out: Path) -> int:
    """A 2048 px JPEG without the location. Keeps the date and camera. Returns its size."""
    with Image.open(src) as img:
        exif = img.getexif()
        img.draft("RGB", (SMALL, SMALL))  # JPEGs decode at a smaller size first: much faster
        img = ImageOps.exif_transpose(img)
        img.thumbnail((SMALL, SMALL), Image.LANCZOS)
        if img.mode != "RGB":
            img = img.convert("RGB")
        if GPS_IFD in exif:
            del exif[GPS_IFD]
        exif[ORIENTATION] = 1  # already turned the right way up
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(out.name + ".part")
        img.save(tmp, "JPEG", quality=86, optimize=True, progressive=True, exif=exif.tobytes())
    tmp.replace(out)
    return out.stat().st_size


class Shares:
    """The upload queue. One share uploads at a time, oldest first."""

    def __init__(self, app, drive, path: Path | None = None):
        self.app = app
        self.drive = drive
        self.path = path or home() / "shares.json"
        self.cache = self.path.parent / "share-cache"
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.items: list[dict] = []
        self.speed = 0.0  # last upload speed, for "about 4 min" before an upload starts
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.items = data.get("shares", [])
            self.speed = float(data.get("speed", 0))
        except (OSError, ValueError):
            pass
        for s in self.items:  # offload was closed mid-upload: carry on
            if s["state"] in ("uploading", "waiting"):
                s["state"] = "queued"
        self.thread = threading.Thread(target=self._work, daemon=True, name="offload-share")

    def start(self) -> None:
        if not self.thread.is_alive():
            self.thread.start()

    # ----- saving ------------------------------------------------------------------------
    def _save(self) -> None:
        with self.lock:
            data = json.dumps({"shares": self.items[-60:], "speed": round(self.speed)}, indent=0)
            self.items = self.items[-60:]
        tmp = self.path.with_name(self.path.name + ".tmp")
        try:
            tmp.write_text(data, encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass

    def _set(self, s: dict, save: bool = False, **changes) -> None:
        with self.lock:
            s.update(changes)
        if save:
            self._save()

    def get(self, share_id: str) -> dict | None:
        with self.lock:
            return next((s for s in self.items if s["id"] == share_id), None)

    # ----- what the page sees ------------------------------------------------------------
    def view(self, s: dict) -> dict:
        with self.lock:
            done = s["bytes_done"] + s.get("cur", 0)
            total = max(s["bytes_total"], done, 1)
            left = max(s["bytes_total"] - done, 0)
            speed = s.get("speed") or 0
            return {
                "id": s["id"], "job": s["job"], "name": s["name"], "state": s["state"],
                "message": s.get("message", ""), "waiting": s.get("waiting"),
                "files_total": len(s["files"]) if "files" in s else s.get("files_total", 0),
                "files_done": s["files_done"], "skipped": s.get("skipped", 0),
                "bytes_total": s["bytes_total"], "bytes_done": done,
                "percent": 100.0 if s["state"] == "done" else round(min(done / total, 1) * 100, 1),
                "speed": speed if s["state"] == "uploading" else 0,
                "eta": left / speed if s["state"] == "uploading" and speed > 0 else None,
                "link": s.get("link"), "demo": bool(getattr(self.drive, "demo", False)),
                "created": s["created"], "finished": s.get("finished"),
                "photos": s["photos"], "videos": s["videos"], "raw": s["raw"],
                "counts": s.get("counts", {}),
            }

    def snapshot(self) -> list[dict]:
        with self.lock:
            items = list(self.items)
        return [self.view(s) for s in reversed(items)][:30]

    # ----- what to share -----------------------------------------------------------------
    def _record(self, job_id: str) -> dict | None:
        return next((r for r in self.app.history.newest(500) if r.get("id") == job_id), None)

    def find_source(self, record: dict) -> tuple[Path | None, list[str]]:
        """The shoot folder on whichever backup drive is plugged in, or the drives to plug in."""
        if not record.get("open_path"):
            return None, []
        base = shoot_folder(record["open_path"], self.app.cfg.kind_folders.values())
        candidates, rel = [base], None
        dests = record.get("dests") or []
        for d in dests:
            try:
                rel = base.relative_to(Path(d["path"]))
                break
            except (ValueError, KeyError):
                continue
        if rel is not None:
            candidates += [Path(d["path"]) / rel for d in dests if d.get("path")]
        for c in candidates:
            try:
                if c.is_dir():
                    return c, []
            except OSError:
                continue
        names = [d["name"] + (f" ({d['drive']})" if d.get("drive") else "") for d in dests if d.get("ok", True)]
        return None, names or [str(base)]

    def preview(self, job_id: str) -> dict:
        record = self._record(job_id)
        if record is None:
            raise ValueError("That offload isn't in the history any more.")
        folder, missing = self.find_source(record)
        kinds = {k: {"count": 0, "bytes": 0, "small_bytes": 0} for k in ("photo", "raw", "video")}
        if folder is not None:
            for f in list_files(folder):
                k = kinds[f["kind"]]
                k["count"] += 1
                k["bytes"] += f["size"]
                k["small_bytes"] += min(f["size"], SMALL_GUESS)
        cfg = self.app.cfg
        latest = next((s for s in reversed(self.items) if s["job"] == job_id), None)
        return {
            "job": job_id, "name": default_name(folder) if folder else default_name(
                shoot_folder(record.get("open_path") or "Photos", cfg.kind_folders.values())),
            "folder": str(folder) if folder else None, "missing": missing, "kinds": kinds,
            "small": Image is not None, "photos": cfg.share_photos if Image is not None or cfg.share_photos != "small"
            else "full", "videos": cfg.share_videos, "raw": cfg.share_raw, "speed": self.speed or None,
            "connected": self.drive.connected, "email": self.drive.email, "demo": bool(self.drive.demo),
            "share": self.view(latest) if latest else None,
        }

    def create(self, job_id: str, name: str = "", photos: str | None = None, videos: bool | None = None,
               raw: bool | None = None, remember: bool = True) -> dict:
        cfg = self.app.cfg
        photos = photos if photos in ("small", "full", "none") else cfg.share_photos
        videos = cfg.share_videos if videos is None else bool(videos)
        raw = cfg.share_raw if raw is None else bool(raw)
        if photos == "small" and Image is None:
            photos = "full"  # smaller copies need Pillow: share the JPGs as they are
        if not self.drive.connected:
            raise ValueError("Connect Google Drive first, in Settings.")
        record = self._record(job_id)
        if record is None:
            raise ValueError("That offload isn't in the history any more.")
        with self.lock:
            if any(s["job"] == job_id and s["state"] in ACTIVE for s in self.items):
                raise ValueError("This shoot is already uploading.")
        folder, missing = self.find_source(record)
        if folder is None:
            raise ValueError(f"Plug in {' or '.join(missing)} first: that's where the photos are.")
        wanted = {"photo": photos != "none", "video": videos, "raw": raw}
        files = [dict(f, done=False) for f in list_files(folder) if wanted[f["kind"]]]
        if not files:
            raise ValueError("There's nothing to share with those choices.")
        for f in files:
            f["up"] = min(f["size"], SMALL_GUESS) if f["kind"] == "photo" and photos == "small" else f["size"]
        name = " ".join(str(name or "").split())[:120] or default_name(folder)
        counts = {k: sum(1 for f in files if f["kind"] == k) for k in ("photo", "raw", "video")}
        s = {
            "id": uuid.uuid4().hex[:12], "job": job_id, "name": name, "state": "queued", "message": "",
            "photos": photos, "videos": videos, "raw": raw, "files": files, "counts": counts,
            "files_done": 0, "skipped": 0, "bytes_done": 0, "bytes_total": sum(f["up"] for f in files),
            "folder_id": None, "link": None, "created": time.time(), "finished": None, "tries": 0,
        }
        with self.lock:
            self.items.append(s)
        self._save()
        if remember and (cfg.share_photos, cfg.share_videos, cfg.share_raw) != (photos, videos, raw):
            cfg.share_photos, cfg.share_videos, cfg.share_raw = photos, videos, raw
            try:
                config_mod.save(cfg)
            except OSError:
                pass
        what = ", ".join(f"{n} {label}" for n, label in (
            (counts["photo"], "photos"), (counts["video"], "clips"), (counts["raw"], "RAW files")) if n)
        self.app.log(f"Sharing {name} to Google Drive: {what}")
        self.wake.set()
        return self.view(s)

    # ----- controls ----------------------------------------------------------------------
    def pause(self, share_id: str) -> dict:
        s = self._must(share_id)
        if s["state"] in ("queued", "uploading", "waiting"):
            self._set(s, True, state="paused", message="Paused. Already uploaded files stay in Drive.")
        return self.view(s)

    def resume(self, share_id: str) -> dict:
        s = self._must(share_id)
        if s["state"] in ("paused", "failed", "waiting"):
            self._set(s, True, state="queued", message="", tries=0)
            self.wake.set()
        return self.view(s)

    def cancel(self, share_id: str) -> dict:
        s = self._must(share_id)
        if s["state"] in ACTIVE or s["state"] == "failed":
            self._set(s, True, state="cancelled", finished=time.time(),
                      message="Stopped. Files already uploaded stay in the Drive folder.")
            self._clean(s)
        return self.view(s)

    def _must(self, share_id: str) -> dict:
        s = self.get(share_id)
        if s is None:
            raise ValueError("That upload isn't here any more.")
        return s

    # ----- the worker --------------------------------------------------------------------
    def _next(self) -> dict | None:
        with self.lock:
            ready = [s for s in self.items if s["state"] in ("queued", "uploading")]
            if not ready:  # waiting ones get another try when their wait is over
                now = time.time()
                ready = [s for s in self.items if s["state"] == "waiting" and s.get("retry_at", 0) <= now]
            return ready[0] if ready else None

    def _work(self) -> None:
        while True:
            s = self._next()
            if s is None:
                self.wake.wait(2)
                self.wake.clear()
                continue
            try:
                self._run(s)
            except Exception as e:  # never let one share stop the queue
                self._set(s, True, state="failed", message=f"Upload stopped: {e}")
                self.app.log(f"Sharing {s['name']} stopped: {e}", "error")

    def _wait(self, s: dict, why: str, message: str, seconds: float) -> None:
        if s["state"] in ("paused", "cancelled"):
            return
        first = s["state"] != "waiting" or s.get("waiting") != why
        self._set(s, True, state="waiting", waiting=why, message=message, retry_at=time.time() + seconds, cur=0)
        if first:
            self.app.log(f"{s['name']}: {message}", "warn")

    def _stopping(self, s: dict) -> bool:
        return s["state"] in ("paused", "cancelled")

    def _run(self, s: dict) -> None:
        drive = self.drive
        if not drive.connected:
            self._wait(s, "google", "Connect Google Drive in Settings to carry on.", 30)
            return
        self._set(s, state="uploading", message="", waiting=None)
        try:
            if not s.get("folder_id"):
                root = drive.ensure_root(self.app.cfg.share_folder)
                self._set(s, True, folder_id=drive.create_folder(s["name"], root))
            if not s.get("link"):
                self._set(s, True, link=drive.share(s["folder_id"]))
            for f in s["files"]:
                if f["done"] or f.get("skipped"):
                    continue
                if self._stopping(s):
                    return
                folder = self._source(s)
                if folder is None:
                    return
                self._upload_one(s, f, folder)
            if not self._stopping(s):
                self._finish(s)
        except Stop:
            return
        except SourceError:  # the drive went away mid-file, or one file couldn't be read
            if self._source(s) is not None:
                self._wait(s, "source", "Couldn't read a file from the backup drive. Trying again.", 5)
        except DriveError as e:
            if self._stopping(s):
                return
            if e.retry:
                tries = s.get("tries", 0) + 1
                delay = min(5 * 2 ** (tries - 1), 120)
                self._set(s, tries=tries)
                self._wait(s, "internet", f"{e} Trying again in {_secs(delay)}.", delay)
            elif e.kind == "auth":
                self._wait(s, "google", str(e), 30)
            elif e.kind == "gone" and s.get("folder_id") and s.get("tries", 0) < 3:
                # the Drive folder was deleted: make a new one and upload everything again
                with self.lock:
                    for f in s["files"]:
                        f.update(done=False, session=None)
                    s.update(folder_id=None, link=None, files_done=0, bytes_done=0, cur=0,
                             tries=s.get("tries", 0) + 1, state="queued")
                self._save()
            else:
                self._set(s, True, state="failed", message=str(e), cur=0)
                self.app.log(f"Sharing {s['name']} stopped: {e}", "error")

    def _source(self, s: dict) -> Path | None:
        record = self._record(s["job"])
        if record is None:
            self._set(s, True, state="failed", message="That offload isn't in the history any more.")
            return None
        folder, missing = self.find_source(record)
        if folder is None:
            self._wait(s, "source", f"Plug in {' or '.join(missing)} to keep uploading.", 3)
        return folder

    def _upload_one(self, s: dict, f: dict, folder: Path) -> None:
        src = folder / f["rel"]
        if not src.exists():
            if not folder.exists():
                raise SourceError("The backup drive went away")
            with self.lock:  # deleted or moved since: leave it out
                f["skipped"] = True
                s["skipped"] = s.get("skipped", 0) + 1
                s["bytes_total"] -= f["up"]
            self._save()
            return
        path, name = src, src.name
        if f["kind"] == "photo" and s["photos"] == "small" and src.suffix.lower().lstrip(".") in SMALL_EXTS:
            path = self.cache / s["id"] / (hashlib.sha1(f["rel"].encode()).hexdigest()[:16] + ".jpg")
            name = src.stem + ".jpg"
            if not path.exists():
                try:
                    size = make_small(src, path)
                except OSError as e:
                    if not folder.exists():
                        raise SourceError(str(e)) from e
                    path, name, size = src, src.name, f["size"]  # can't shrink it: share it as it is
                with self.lock:
                    s["bytes_total"] += size - f["up"]
                    f["up"] = size
        mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
        last = [time.monotonic(), 0]

        def progress(n: int) -> None:
            if self._stopping(s):
                raise Stop()
            now = time.monotonic()
            with self.lock:
                s["cur"] = n
                gap = now - last[0]
                if gap >= 0.5 and n >= last[1]:
                    rate = (n - last[1]) / gap
                    s["speed"] = rate if not s.get("speed") else s["speed"] * 0.7 + rate * 0.3
                    last[0], last[1] = now, n

        def got_session(url: str) -> None:
            self._set(f, session=url)
            self._save()

        result = self.drive.upload(path, name, s["folder_id"], mime, session=f.get("session"),
                                   on_session=got_session, on_progress=progress)
        local = md5_file(path)
        if result.get("md5Checksum") and result["md5Checksum"] != local:
            self.drive.delete(result["id"])
            self._set(f, True, session=None, bad=f.get("bad", 0) + 1)
            if f["bad"] >= 3:
                raise DriveError(f"{name} kept arriving damaged in Google Drive.")
            raise DriveError("A file arrived damaged in Google Drive. Sending it again.", "net")
        with self.lock:
            f.update(done=True, drive_id=result.get("id"), session=None)
            s["files_done"] += 1
            s["bytes_done"] += f["up"]
            s["cur"] = 0
            s["tries"] = 0
            if s.get("speed"):
                self.speed = s["speed"]
        if path.parent == self.cache / s["id"]:
            try:
                path.unlink()
            except OSError:
                pass
        self._save()

    def _finish(self, s: dict) -> None:
        n = s["files_done"]
        note = f" {s['skipped']} missing files were left out." if s.get("skipped") else ""
        self._set(s, True, state="done", finished=time.time(), cur=0, waiting=None,
                  message=f"{n} files shared.{note}")
        self._clean(s)
        self.app.log(f"{s['name']} is on Google Drive: {s['link']}", "ok")
        notify.send(self.app.cfg, f"{s['name']} is on Google Drive",
                    f"{n} files, ready to share: {s['link']}", ["link"], click=s["link"])

    def _clean(self, s: dict) -> None:
        shutil.rmtree(self.cache / s["id"], ignore_errors=True)

    def reset(self) -> None:
        """The demo's Reset: forget every share."""
        with self.lock:
            for s in self.items:
                if s["state"] in ACTIVE:
                    s["state"] = "cancelled"
            self.items = []
        shutil.rmtree(self.cache, ignore_errors=True)
        self._save()


def _secs(seconds: float) -> str:
    return f"{int(seconds)} s" if seconds < 60 else f"{int(seconds // 60)} min"
