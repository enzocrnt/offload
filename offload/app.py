"""What the dashboard shows: cards, jobs and drives, kept up to date in the background."""
from __future__ import annotations

import os
import platform
import queue
import re
import shutil
import sys
import threading
import time
from pathlib import Path

from . import config as config_mod
from . import cards as cards_mod
from . import fakecard, gdrive, qr, startup, thumbs
from .cards import Card, CardWatcher
from .config import Config, Destination
from .history import JsonLog
from .job import ACTIVE, Job, human_bytes
from .ledger import Ledger, card_status
from .media import MediaFile
from .paths import home
from .planner import Renderer
from .rename import RenameError, rename_shoot
from .share import Shares


def took(seconds: float) -> str:
    s = max(1, round(seconds))
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min {s % 60} s" if s % 60 else f"{s // 60} min"
    return f"{s // 3600} h {s % 3600 // 60} min"


def _names(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _kind_folders(data, current: dict[str, str]) -> dict[str, str]:
    """Folder names for {kind}, checked so each one is a single, valid folder name."""
    if not isinstance(data, dict):
        return dict(current)
    out = dict(current)
    for key in config_mod.DEFAULT_KIND_FOLDERS:
        if key in data:
            name = str(data[key] or "").strip()
            if re.search(r'[<>:"/\\|?*]', name):
                raise ValueError(f"{name!r} can't be a folder name: leave out / \\ : * ? \" < > |")
            out[key] = name
    return out


class App:
    def __init__(self, cfg: Config, demo_dir: Path | None = None):
        self.cfg = cfg
        self.demo_dir = demo_dir
        self.lock = threading.RLock()
        self.cards: dict[str, dict] = {}
        self.jobs: list[Job] = []
        self.queue: "queue.Queue[Job]" = queue.Queue()
        self.watcher = CardWatcher(
            self._on_insert, self._on_remove,
            extra=lambda: list(self.cfg.extra_paths),
            exclude=lambda: [d.path for d in self.cfg.destinations],
            # The demo's "drives" are folders on one disk that Reset deletes: never let a
            # real card be called safe to format because of them.
            real=demo_dir is None,
        )
        self.worker = threading.Thread(target=self._work, daemon=True, name="offload-worker")
        self.next_shoot = ""  # a shoot name for the next card that starts on its own
        self.files_lock = threading.Lock()  # held while copying or renaming: never both at once
        self.history = JsonLog(home() / "history.jsonl", keep=500)  # finished offloads
        self.activity = JsonLog(home() / "activity.jsonl", keep=300)  # the live feed
        self.port = cfg.port  # the server says which port it really got
        if demo_dir is not None:  # the demo shares to a pretend Drive in the demo folder
            self.drive = gdrive.FakeDrive(demo_dir / "Google Drive", speed=1_000_000)
        else:
            self.drive = gdrive.Drive(home() / "google.json", *self._google_key(cfg))
        self.shares = Shares(self, self.drive)
        self.desktop = False  # True when offload runs in its own window, not a browser
        self.show_window = None  # brings that window to the front
        self.on_finished = []  # functions to call with each job that stops

    def startup_allowed(self) -> bool:
        """"Start with Windows" is for the app window with real cards, not a browser tab or the demo."""
        return self.desktop and self.demo_dir is None and startup.supported()

    def set_startup(self, on: bool) -> None:
        if not self.startup_allowed():
            raise ValueError("Only the offload app on Windows can do that.")
        startup.turn(on, self.cfg.path)

    def log(self, text: str, level: str = "info", card: Card | None = None) -> None:
        """Add a line to the activity feed. level: info, ok, warn or error."""
        self.activity.add({"level": level, "text": text, "card": card.label if card else None})

    @staticmethod
    def _google_key(cfg: Config) -> tuple[str, str]:
        """Settings first, then environment variables, then the key that comes with offload."""
        if cfg.google_client_id:
            return cfg.google_client_id, cfg.google_client_secret
        env = os.environ.get("OFFLOAD_GOOGLE_CLIENT_ID", "")
        if env:
            return env, os.environ.get("OFFLOAD_GOOGLE_CLIENT_SECRET", "")
        return gdrive.BUILTIN_CLIENT_ID, gdrive.BUILTIN_CLIENT_SECRET

    def start(self) -> None:
        self.shares.start()
        self.watcher.start()
        self.worker.start()

    # ----- cards ----------------------------------------------------------------
    def _on_insert(self, card: Card) -> None:
        with self.lock:
            self.cards[card.id] = {"card": card, "present": True, "status": None,
                                   "checking": True, "inserted": time.time(), "removed": None}
        self.log(f"{card.label} plugged in", card=card)
        threading.Thread(target=self._arrived, args=(card.id,), daemon=True).start()

    def _arrived(self, card_id: str) -> None:
        status = self.check(card_id)
        card = self.cards[card_id]["card"]
        if status and status["empty"]:
            self.log(f"{card.label} has no photos or videos on it", card=card)
        elif status and status["safe"]:
            self.log(f"{card.label} is already backed up: safe to format", "ok", card)
        elif status:
            self.log(f"{card.label}: {status['missing_count']} files ({human_bytes(status['missing_bytes'])}) "
                     f"aren't backed up yet", card=card)
        cfg = self.cfg
        if status and not status["safe"] and not status["empty"] and cfg.auto_start \
                and any(d.enabled for d in cfg.destinations):
            self.start_job(card_id, self.next_shoot)

    def _on_remove(self, card: Card) -> None:
        with self.lock:
            entry = self.cards.get(card.id)
            if entry:
                entry["present"], entry["removed"] = False, time.time()
            busy = any(j.card.id == card.id and j.state in ("scanning", "copying") for j in self.jobs)
            for job in self.jobs:
                if job.card.id == card.id and job.state == "queued":
                    job.cancel()
        if busy:
            self.log(f"{card.label} was removed while it was being copied", "warn", card)
        elif not (entry and entry.get("ejected")):
            self.log(f"{card.label} removed", card=card)

    def check(self, card_id: str) -> dict | None:
        with self.lock:
            entry = self.cards.get(card_id)
            if not entry:
                return None
            entry["checking"] = True
        card = entry["card"]
        try:
            status = card_status(card.root, Ledger(card.id, card.label), self.cfg.min_copies, self.cfg.separate_drives)
        except OSError:
            status = None
        cover = (status or {}).get("cover")
        if cover:
            tid = thumbs.thumb_id(card.id, cover["rel"], cover["size"], cover["mtime"])
            thumbs.request(tid, card.root / cover["rel"], cover["ext"], "photos")
            entry["cover"] = tid
        with self.lock:
            entry["status"], entry["checking"] = status, False
        return status

    # ----- jobs ------------------------------------------------------------------
    def start_job(self, card_id: str, shoot: str = "") -> Job | None:
        with self.lock:
            entry = self.cards.get(card_id)
            if not entry or not entry["present"]:
                return None
            for job in self.jobs:
                if job.card.id == card_id and job.state in ACTIVE:
                    return job
            job = Job(entry["card"], self.cfg, shoot, previews=True)
            self.jobs.insert(0, job)
            del self.jobs[25:]
        self.queue.put(job)
        return job

    def cancel_job(self, job_id: str) -> bool:
        with self.lock:
            for job in self.jobs:
                if job.id == job_id and job.state in ACTIVE:
                    job.cancel()
                    return True
        return False

    def job(self, job_id: str) -> Job | None:
        with self.lock:
            return next((j for j in self.jobs if j.id == job_id), None)

    def open_path_for(self, job_id: str) -> str | None:
        """The shoot folder of an offload: from this run, or from the history of past ones."""
        job = self.job(job_id)
        if job is not None:
            return job.open_path
        record = next((r for r in self.history.newest(500) if r.get("id") == job_id), None)
        return record.get("open_path") if record else None

    def _work(self) -> None:
        while True:
            job = self.queue.get()
            seen = [job.state]

            def update(j: Job) -> None:
                if j.state != seen[0]:
                    seen[0] = j.state
                    if j.state == "copying":
                        drives = [d["name"] for d in j.dests if d["ok"]]
                        if j.files_total:
                            self.log(f"Copying {j.files_total} files ({human_bytes(j.bytes_total)}) from "
                                     f"{j.card.label} to {_names(drives)}", card=j.card)

            with self.files_lock:
                job.run(update)
                if job.started:
                    self._finished(job)  # still holding the lock, so quitting waits for the history
            if job.started and job.state == "done" and self.cfg.auto_eject:
                self.eject(job.card.id)
            with self.lock:
                entry = self.cards.get(job.card.id)
                if entry and job.status is not None:
                    entry["status"] = job.status
            if entry and entry["present"] and job.status is None:
                self.check(job.card.id)

    def busy(self) -> list[str]:
        """What would be interrupted by quitting now, in words. Empty when it's fine to quit."""
        with self.lock:
            copying = [j.card.label for j in self.jobs if j.state in ACTIVE]
        out = [f"copying {_names(copying)}"] if copying else []
        sending = [s["name"] for s in self.shares.snapshot() if s["state"] in ("queued", "uploading")]
        if sending:
            out.append(f"uploading {_names(sending)} to Google Drive")
        return out

    def stop_copying(self, timeout: float = 10) -> bool:
        """Stop every copy and wait until its half-copied file is cleaned up."""
        with self.lock:
            for job in self.jobs:
                if job.state in ACTIVE:
                    job.cancel()
        end = time.monotonic() + timeout
        if not self.files_lock.acquire(timeout=max(0, end - time.monotonic())):
            return False
        self.files_lock.release()
        return True

    def eject(self, card_id: str) -> str | None:
        """Eject a card. Returns a problem to show, or None when it can be pulled out."""
        with self.lock:
            entry = self.cards.get(card_id)
            if not entry or not entry["present"]:
                return "That card isn't plugged in anymore."
            if any(j.card.id == card_id and j.state in ACTIVE for j in self.jobs):
                return "Stop the copy first, then eject the card."
            card = entry["card"]
            entry["ejecting"] = True
        try:
            if self._is_demo(card):
                self.demo_eject()
                problem = None
            else:
                problem = cards_mod.eject(card)
        finally:
            entry["ejecting"] = False
        if problem:
            self.log(f"Couldn't eject {card.label}: {problem}", "warn", card)
            return problem
        entry["ejected"] = True
        if entry["status"] and entry["status"]["safe"]:
            self.log(f"{card.label} ejected. It's safe to format.", "ok", card)
        else:
            self.log(f"{card.label} ejected. Some files on it aren't backed up yet.", "warn", card)
        return None

    def set_next_shoot(self, shoot: str) -> None:
        shoot = str(shoot or "").strip()
        if len(shoot) > 60:
            raise ValueError("Keep the shoot name under 60 characters.")
        self.next_shoot = shoot

    def folder_preview(self, shoot: str) -> str:
        """Where a shoot taken now would go, without the per-kind folder: 2026/2026-12-21_Graduation."""
        sample = MediaFile(rel="DCIM/100CANON/IMG_0001.JPG", path=Path("IMG_0001.JPG"), size=0,
                           mtime=time.time(), ext="jpg", kind="photos", camera="EOS-R6")
        r = Renderer.from_config(self.cfg, shoot)
        r.kind_folders = {k: "" for k in r.kind_folders}
        try:
            return str(r.relpath(sample).parent)
        except ValueError:
            return ""

    def rename_shoot(self, job_id: str, shoot: str) -> dict:
        """Give a finished offload a (new) shoot name, moving its folders on every drive."""
        shoot = str(shoot or "").strip()
        if len(shoot) > 60:
            raise ValueError("Keep the shoot name under 60 characters.")
        job = self.job(job_id)
        if job is None:
            raise ValueError("That offload was before offload last started, so it can't be renamed here.")
        if not self.files_lock.acquire(blocking=False):
            raise ValueError("Wait for the copy to finish, then rename the shoot.")
        try:
            with self.lock:
                if any(j.card.id == job.card.id and j.state in ACTIVE for j in self.jobs):
                    raise ValueError("Wait for the copy to finish, then rename the shoot.")
            old = job.shoot
            try:
                result = rename_shoot(job, shoot)
            except RenameError as e:
                raise ValueError(str(e)) from None
            except OSError as e:
                self.log(f"Couldn't finish renaming {job.card.label}'s shoot: {e.strerror or e}", "error", job.card)
                raise ValueError(f"Some files couldn't be moved: {e.strerror or e}") from None
        finally:
            self.files_lock.release()
        self.history.update("id", job.id, {"shoot": job.shoot, "open_path": job.open_path})
        if result["moved"]:
            self.log(f"Renamed the shoot {old or '(no name)'} to {shoot or '(no name)'}: moved "
                     f"{result['moved']} files on {result['drives']} drive{'s' if result['drives'] != 1 else ''}",
                     "ok", job.card)
        return {**result, "shoot": job.shoot, "open_path": job.open_path}

    def _is_demo(self, card: Card) -> bool:
        demo = self._demo_card()
        return bool(card.simulated and demo is not None and Path(card.root) == demo)

    def _finished(self, job: Job) -> None:
        s = job.snapshot()
        label = job.card.label
        if s["state"] == "done":
            copied = s["files_done"] - s["files_failed"]
            if copied:
                self.log(f"{label} is safe to format. Copied {copied} files ({human_bytes(s['bytes_done'])}) "
                         f"in {took(s['elapsed'] or 0)}", "ok", job.card)
            else:
                self.log(f"{label} was already backed up: safe to format", "ok", job.card)
        elif s["state"] == "cancelled":
            self.log(f"Stopped copying {label}. {s['message']}", card=job.card)
        else:
            self.log(f"{label}: {s['message']}", "warn" if s["state"] == "partial" else "error", job.card)

        record = {k: s[k] for k in (
            "id", "card_id", "card_label", "shoot", "state", "message", "files_total", "files_done",
            "files_failed", "files_already", "bytes_total", "bytes_done", "started", "finished", "elapsed",
            "avg_speed", "speed_history", "stats", "cameras", "open_path", "error_count", "errors")}
        record["dests"] = [{k: d[k] for k in ("name", "path", "drive", "ok", "error", "copied", "failed")}
                           for d in s["dests"]]
        photos = [e["thumb"] for e in s["recent"] if e["kind"] == "photos" and e["thumb"]]
        record["cover"] = photos[-1] if photos else None
        record["safe"] = bool(s["status"] and s["status"]["safe"])
        self.history.add(record)
        for fn in self.on_finished:
            try:
                fn(job)
            except Exception as e:  # an alert that fails must not stop the backups
                print(f"[offload] alert failed: {e}", file=sys.stderr)
        copied = s["files_done"] - s["files_failed"]
        if self.cfg.share_auto and s["state"] in ("done", "partial") and copied and s["open_path"]:
            if not self.drive.connected:
                self.log("Didn't upload to Google Drive: connect it in Settings first.", "warn", job.card)
            else:
                try:
                    self.shares.create(job.id, remember=False)
                except ValueError as e:
                    self.log(f"Didn't upload to Google Drive: {e}", "warn", job.card)

    def about(self) -> dict:
        """For the About page: version, what previews can be made, and where things are kept."""
        from . import __version__
        from .hashing import ALGO
        return {
            "version": __version__, "previews": thumbs.capabilities(), "checksum": ALGO,
            "data_folder": str(home()), "config_path": str(self.cfg.path) if self.cfg.path else None,
            "python": platform.python_version(), "system": f"{platform.system()} {platform.release()}",
            "demo": self.demo_dir is not None,
        }

    def history_snapshot(self) -> dict:
        return {
            "offloads": [{**r, "cover_ready": thumbs.has(r.get("cover"))} for r in self.history.newest(200)],
            "activity": self.activity.newest(300),
        }

    # ----- what the page sees ------------------------------------------------------
    def _destinations(self) -> list[dict]:
        out, devices = [], {}
        for d in self.cfg.destinations:
            info = {"name": d.name, "path": str(d.path), "enabled": d.enabled, "connected": False,
                    "free": None, "total": None, "warning": None}
            anchor = Path(d.path.anchor) if d.path.anchor else d.path
            try:
                if anchor.exists():
                    probe = d.path if d.path.exists() else anchor
                    usage = shutil.disk_usage(probe)
                    info.update(connected=True, free=usage.free, total=usage.total)
                    dev = probe.stat().st_dev
                    if d.enabled and self.cfg.separate_drives and dev in devices:
                        info["warning"] = f"Same drive as {devices[dev]}: only counts as one copy"
                    if d.enabled:
                        devices.setdefault(dev, d.name)
            except OSError:
                pass
            out.append(info)
        return out

    def snapshot(self) -> dict:
        now = time.time()
        with self.lock:
            for cid in [c for c, e in self.cards.items() if not e["present"] and now - e["removed"] > 8]:
                if not any(j.card.id == cid and j.state in ACTIVE for j in self.jobs):
                    del self.cards[cid]
            jobs = [j.snapshot() for j in self.jobs]
            cards = []
            for cid, e in sorted(self.cards.items(), key=lambda kv: -kv[1]["inserted"]):
                latest = next((j for j in jobs if j["card_id"] == cid), None)
                cover = e.get("cover")
                card = e["card"]
                cards.append({**card.as_dict(), "present": e["present"], "checking": e["checking"],
                              "status": e["status"], "job": latest,
                              "cover": cover if thumbs.has(cover) else None,
                              "ejectable": (card.removable and not card.simulated) or self._is_demo(card),
                              "ejecting": bool(e.get("ejecting")), "ejected": bool(e.get("ejected"))})
        return {
            "cards": cards,
            "jobs": jobs[:12],
            "destinations": self._destinations(),
            "settings": self.settings(),
            "activity": self.activity.newest(40),
            "next_shoot": self.next_shoot,
            "next_folder": self.folder_preview(self.next_shoot),
            "demo": self._demo_state(),
            "drive": self.drive_info(),
            "shares": self.shares.snapshot(),
            "desktop": self.desktop,
            "startup": startup.is_on() if self.startup_allowed() else None,  # None: not offered here
            "time": now,
        }

    # ----- Google Drive -------------------------------------------------------------
    def drive_info(self) -> dict:
        d = self.drive
        return {"connected": d.connected, "email": d.email, "configured": d.configured,
                "demo": bool(d.demo), "folder": self.cfg.share_folder}

    def drive_connect(self) -> str:
        """The Google page to sign in on. Google sends the browser back to /oauth/google."""
        if not self.drive.configured:
            raise ValueError("Add a Google sign-in key in Settings first.")
        return self.drive.sign_in_url(f"http://127.0.0.1:{self.port}/oauth/google")

    def drive_signed_in(self, state: str, code: str) -> str:
        email = self.drive.finish_sign_in(state, code)
        self.log(f"Connected Google Drive ({email})" if email else "Connected Google Drive", "ok")
        self.shares.wake.set()  # uploads that were waiting for this carry on
        return email

    def drive_disconnect(self) -> None:
        self.drive.disconnect()
        self.log("Disconnected Google Drive")

    @staticmethod
    def qr_svg(text: str) -> str:
        return qr.svg(text)

    # ----- settings -----------------------------------------------------------------
    def settings(self) -> dict:
        c = self.cfg
        return {
            "destinations": [{"name": d.name, "path": str(d.path), "enabled": d.enabled} for d in c.destinations],
            "folder": c.folder, "file": c.file, "day_starts_at": c.day_starts_at,
            "kind_folders": dict(c.kind_folders), "separate_raw": c.separate_raw,
            "min_copies": c.min_copies, "separate_drives": c.separate_drives,
            "auto_start": c.auto_start, "auto_eject": c.auto_eject, "ntfy_topic": c.ntfy_topic,
            "share_auto": c.share_auto, "share_folder": c.share_folder, "share_photos": c.share_photos,
            "share_videos": c.share_videos, "share_raw": c.share_raw,
            "google_client_id": c.google_client_id, "google_secret_set": bool(c.google_client_secret),
            "config_path": str(c.path) if c.path else None,
        }

    def update_settings(self, data: dict) -> dict:
        dests, names = [], set()
        for i, d in enumerate(data.get("destinations") or []):
            path = str(d.get("path") or "").strip().strip('"')
            if not path:
                continue
            name = str(d.get("name") or "").strip() or f"Drive {i + 1}"
            if name.lower() in names:
                raise ValueError(f"Two drives are both called {name!r}. Give each a different name.")
            names.add(name.lower())
            if not Path(path).is_absolute():
                raise ValueError(f"Use a full path for {name}, like D:\\Photos")
            dests.append(Destination(name, Path(path), bool(d.get("enabled", True))))

        new = Config(**{**self.cfg.__dict__})
        new.destinations = dests
        new.folder = str(data.get("folder") or config_mod.DEFAULT_FOLDER)
        new.file = str(data.get("file") or config_mod.DEFAULT_FILE)
        new.day_starts_at = int(data.get("day_starts_at", new.day_starts_at))
        new.kind_folders = _kind_folders(data.get("kind_folders"), new.kind_folders)
        new.separate_raw = bool(data.get("separate_raw", new.separate_raw))
        new.min_copies = int(data.get("min_copies", new.min_copies))
        new.auto_start = bool(data.get("auto_start", new.auto_start))
        new.auto_eject = bool(data.get("auto_eject", new.auto_eject))
        new.separate_drives = bool(data.get("separate_drives", new.separate_drives))
        new.ntfy_topic = str(data.get("ntfy_topic") or "").strip()
        new.share_auto = bool(data.get("share_auto", new.share_auto))
        new.share_folder = " ".join(str(data.get("share_folder") or new.share_folder).split())[:80] or "offload"
        if data.get("share_photos") in ("small", "full", "none"):
            new.share_photos = data["share_photos"]
        new.share_videos = bool(data.get("share_videos", new.share_videos))
        new.share_raw = bool(data.get("share_raw", new.share_raw))
        if "google_client_id" in data:
            new.google_client_id = str(data.get("google_client_id") or "").strip()
            if not new.google_client_id:
                new.google_client_secret = ""
        if data.get("google_client_secret"):
            new.google_client_secret = str(data["google_client_secret"]).strip()
        if new.google_client_id and not new.google_client_id.endswith(".apps.googleusercontent.com"):
            raise ValueError("A Google client ID ends in .apps.googleusercontent.com")
        if not 0 <= new.day_starts_at <= 12:
            raise ValueError("A new day should start between 0 and 12 o'clock.")
        if not 1 <= new.min_copies <= 5:
            raise ValueError("Copies needed should be between 1 and 5.")
        if new.ntfy_topic and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", new.ntfy_topic):
            raise ValueError("The ntfy topic can only use letters, numbers, - and _.")
        sample = MediaFile(rel="DCIM/100CANON/IMG_0001.CR3", path=Path("IMG_0001.CR3"), size=0,
                           mtime=time.time(), ext="cr3", kind="photos", camera="EOS-R6")
        sample.taken = None
        Renderer.from_config(new, "Graduation", "EOS_DIGITAL").relpath(sample)

        config_mod.save(new)
        had_drives = any(d.enabled for d in self.cfg.destinations)
        key_changed = (new.google_client_id, new.google_client_secret) != (
            self.cfg.google_client_id, self.cfg.google_client_secret)
        self.cfg = new
        if key_changed and isinstance(self.drive, gdrive.Drive):
            self.drive.client_id, self.drive.client_secret = self._google_key(new)
        self.log("Settings saved")
        if not had_drives and new.auto_start and any(d.enabled for d in new.destinations):
            self._start_waiting_cards()
        return self.settings()

    def _start_waiting_cards(self) -> None:
        """Cards plugged in before there was anywhere to copy to start as soon as there is."""
        with self.lock:
            waiting = [cid for cid, e in self.cards.items()
                       if e["present"] and e["status"] and not e["status"]["safe"] and not e["status"]["empty"]]
        for cid in waiting:
            self.start_job(cid, self.next_shoot)

    def preview_name(self, data: dict) -> str:
        sample = MediaFile(rel="DCIM/100CANON/IMG_0042.CR3", path=Path("IMG_0042.CR3"), size=0,
                           mtime=time.time(), ext="cr3", kind="photos", camera="EOS-R6")
        r = Renderer(str(data.get("folder") or ""), str(data.get("file") or ""),
                     int(data.get("day_starts_at") or 0), str(data.get("shoot") or ""), "EOS_DIGITAL",
                     _kind_folders(data.get("kind_folders"), self.cfg.kind_folders),
                     bool(data.get("separate_raw", self.cfg.separate_raw)))
        return str(r.relpath(sample))

    # ----- demo mode: a fake card you can "plug in" from the page ---------------------
    def _demo_card(self) -> Path | None:
        return self.demo_dir / "EOS_DIGITAL" if self.demo_dir else None

    def _demo_state(self) -> dict | None:
        card = self._demo_card()
        if card is None:
            return None
        return {"inserted": any(Path(p) == card for p in self.cfg.extra_paths), "exists": card.exists()}

    def demo_insert(self) -> None:
        card = self._demo_card()
        if card is None:
            return
        if not card.exists():
            fakecard.make_fake_card(card)
        if not any(Path(p) == card for p in self.cfg.extra_paths):
            self.cfg.extra_paths = [*self.cfg.extra_paths, card]

    def demo_eject(self) -> None:
        card = self._demo_card()
        if card is None:
            return
        with self.lock:
            for job in self.jobs:
                if job.card.root == card and job.state in ACTIVE:
                    job.cancel()
        self.cfg.extra_paths = [p for p in self.cfg.extra_paths if Path(p) != card]

    def demo_shoot_more(self, count: int = 3) -> None:
        card = self._demo_card()
        if card is None or not card.exists():
            return
        fakecard.add_photos(card, count, raw_mb=6.0)
        with self.lock:
            ids = [cid for cid, e in self.cards.items() if e["card"].root == card and e["present"]]
        for cid in ids:
            status = self.check(cid)
            if status and not status["safe"] and self.cfg.auto_start:
                self.start_job(cid)

    def demo_reset(self) -> None:
        if self.demo_dir is None:
            return
        self.demo_eject()
        time.sleep(0.3)
        root = self.demo_dir.resolve()
        targets = [self._demo_card()] + [d.path for d in self.cfg.destinations] + [home() / "cards"]
        for target in targets:
            t = Path(target).resolve()
            if t.exists() and t.is_relative_to(root):  # only ever delete inside the demo folder
                shutil.rmtree(t, ignore_errors=True)
        with self.lock:
            self.jobs.clear()
        self.shares.reset()
        if isinstance(self.drive, gdrive.FakeDrive):
            self.drive.reset()
