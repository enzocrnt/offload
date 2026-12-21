"""One offload: read the card, plan names, copy to every drive, check, report."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Callable

from . import copier, hashing, notify, thumbs
from .cards import Card
from .config import Config, Destination
from .ledger import Ledger, card_status
from .media import MediaFile, pair_key, scan_card
from .media import stats as media_stats
from .planner import Renderer, plan

ACTIVE = ("queued", "scanning", "copying")
MB = 1024 * 1024


class JobError(Exception):
    """A problem worth showing to the user as-is."""


def human_bytes(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


class RateMeter:
    def __init__(self, window: float = 3.0):
        self.window = window
        self.samples: deque[tuple[float, int]] = deque()

    def add(self, n: int) -> None:
        now = time.monotonic()
        self.samples.append((now, n))
        while self.samples and now - self.samples[0][0] > self.window:
            self.samples.popleft()

    def rate(self) -> float:
        now = time.monotonic()
        while self.samples and now - self.samples[0][0] > self.window:
            self.samples.popleft()
        if not self.samples:
            return 0.0
        span = max(now - self.samples[0][0], 0.5)
        return sum(n for _, n in self.samples) / span


def _existing_parent(p: Path) -> Path:
    while not p.exists() and p.parent != p:
        p = p.parent
    return p


def drive_of(path: Path) -> str:
    """'D:' on Windows, the volume name on macOS, else ''."""
    path = Path(path)
    if path.drive:
        return path.drive.upper()
    parts = path.parts
    return parts[2] if len(parts) > 2 and parts[1] == "Volumes" else ""


def destination_problem(dest: Path, card_root: Path) -> str | None:
    anchor = Path(dest.anchor) if dest.anchor else None
    if anchor and not anchor.exists():
        return f"Drive {dest.anchor.rstrip(os.sep)} isn't connected"
    try:
        d, c = dest.resolve(), card_root.resolve()
        if d == c or d.is_relative_to(c):
            return "This folder is on the card itself"
    except OSError:
        pass
    try:
        dest.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=dest, prefix=".offload-write-test-"):
            pass
    except OSError as e:
        return f"Can't write here: {e.strerror or e}"
    return None


def shot_info(f: MediaFile) -> dict:
    """What a photographer wants under a preview: camera, lens and exposure."""
    info = {k: v for k, v in f.info.items() if k in ("lens", "focal_mm", "f_number", "exposure_s", "iso", "duration_s")}
    info["camera"] = f.camera
    info["taken"] = f.taken.isoformat(timespec="seconds") if f.taken else None
    return info


class Job:
    def __init__(self, card: Card, cfg: Config, shoot: str = "", previews: bool = False):
        self.id = datetime.now().strftime("%Y%m%d-%H%M%S-") + card.id[-4:]
        self.card, self.cfg, self.shoot = card, cfg, shoot
        self.state = "queued"
        self.message = "Waiting to start"
        self.files_total = self.files_done = self.files_failed = self.files_already = 0
        self.bytes_total = self.bytes_done = 0
        self.work_total = self.work_done = 0
        self.scan_done = self.scan_total = 0
        self.current = ""
        self.started: float | None = None
        self.copy_started: float | None = None
        self.finished: float | None = None
        self.errors: list[str] = []
        self.status: dict | None = None
        self.stats: dict | None = None
        self.dests: list[dict] = []
        self.cameras: list[str] = []
        self.open_path: str | None = None
        self.items: list | None = None  # the plan, kept so the shoot can be renamed later
        self.used: list[Destination] = []  # the drives this offload copied to
        self._cancel = threading.Event()
        self._read_rate = RateMeter()
        self._work_rate = RateMeter()
        self._speeds: deque[int] = deque(maxlen=120)  # card read speed, twice a second
        self._last_sample = 0.0
        self.previews = previews
        self.recent: deque[dict] = deque(maxlen=12)  # the last shots copied, newest last
        self._has_jpeg: set[str] = set()

    # ----- progress -------------------------------------------------------
    def cancel(self) -> None:
        self._cancel.set()
        if self.state == "queued":
            self.state, self.message, self.finished = "cancelled", "Stopped before it started", time.time()

    def _progress(self, kind: str, n: int, dest: str | None = None) -> None:
        info = self._dest_info(dest) if dest else None
        if kind == "write":  # happens while the card is read, so it adds no extra work
            if info:
                info["written"] += n
            return
        if kind == "read":
            self.bytes_done += n
            self._read_rate.add(n)
        elif info:
            info["verified"] += n
        self.work_done += n
        self._work_rate.add(n)
        self._sample_speed()

    def _sample_speed(self) -> None:
        now = time.monotonic()
        if self.state == "copying" and now - self._last_sample >= 0.5:
            self._last_sample = now
            self._speeds.append(round(self._read_rate.rate()))

    def _dest_info(self, name: str) -> dict:
        return next(x for x in self.dests if x["name"] == name)

    def snapshot(self) -> dict:
        if self.state in ("done", "partial") or (self.work_total == 0 and self.state not in ACTIVE):
            percent = 100.0 if self.state in ("done", "partial") else 0.0
        else:
            percent = 100.0 * self.work_done / self.work_total if self.work_total else 0.0
        self._sample_speed()
        rate = self._work_rate.rate()
        eta = (self.work_total - self.work_done) / rate if rate > 0 and self.state == "copying" else None
        end = self.finished or time.time()
        copy_time = end - self.copy_started if self.copy_started else 0
        return {
            "id": self.id, "card_id": self.card.id, "card_label": self.card.label, "shoot": self.shoot,
            "state": self.state, "message": self.message,
            "files_total": self.files_total, "files_done": self.files_done,
            "files_failed": self.files_failed, "files_already": self.files_already,
            "bytes_total": self.bytes_total, "bytes_done": self.bytes_done,
            "scan_done": self.scan_done, "scan_total": self.scan_total,
            "percent": round(min(percent, 100.0), 1),
            "speed": self._read_rate.rate() if self.state == "copying" else 0,
            "speed_history": list(self._speeds),
            "avg_speed": self.bytes_done / copy_time if copy_time > 0.5 else None,
            "eta": eta, "current": self.current,
            "started": self.started, "finished": self.finished,
            "elapsed": end - self.started if self.started else None,
            "errors": self.errors[-5:], "error_count": len(self.errors),
            "status": self.status, "stats": self.stats,
            "dests": [dict(d) for d in self.dests], "cameras": self.cameras,
            "open_path": self.open_path,
            "recent": [{**e, "files": list(e["files"]), "ready": thumbs.has(e["thumb"])} for e in list(self.recent)],
        }

    # ----- the work ---------------------------------------------------------
    def run(self, on_update: Callable[["Job"], None] = lambda job: None) -> "Job":
        if self.state == "cancelled":
            return self
        self.started = time.time()
        try:
            self._run(on_update)
        except copier.Cancelled:
            self.state, self.message = "cancelled", "Files that finished copying are safe. Nothing half-copied was kept."
        except JobError as e:
            self.state, self.message = "failed", str(e)
        except Exception as e:  # show something useful instead of dying quietly
            self.state, self.message = "failed", f"Something went wrong: {e}"
            self.errors.append(repr(e))
        finally:
            self.finished = time.time()
            self.current = ""
            on_update(self)
        if self.state in ("failed", "cancelled"):
            self._notify()
        return self

    def _run(self, on_update: Callable[["Job"], None]) -> None:
        cfg = self.cfg
        if not cfg.destinations:
            raise JobError("No backup drives are set yet. Add them in Settings.")
        enabled = [d for d in cfg.destinations if d.enabled]
        if not enabled:
            raise JobError("All backup drives are turned off. Turn one on in Settings.")

        self.state, self.message = "scanning", "Reading the card"
        on_update(self)

        def scanned(i: int, total: int) -> None:
            self.scan_done, self.scan_total = i, total
            on_update(self)

        try:
            scan = scan_card(self.card.root, read_meta=True, on_progress=scanned)
        except OSError as e:
            raise JobError(f"Couldn't read the card: {e.strerror or e}") from None
        if not scan.files:
            raise JobError("There are no photos or videos on this card.")
        self.cameras = scan.cameras
        self.stats = media_stats(scan.files)

        # Which backup drives can we use right now?
        avail: list[Destination] = []
        for d in enabled:
            problem = destination_problem(d.path, self.card.root)
            self.dests.append({"name": d.name, "path": str(d.path), "drive": drive_of(d.path),
                               "ok": problem is None, "error": problem, "copied": 0, "failed": 0,
                               "total": 0, "written": 0, "verified": 0})
            if problem is None:
                avail.append(d)
        if not avail:
            raise JobError("None of your backup drives are connected.")

        ledger = Ledger(self.card.id, self.card.label)
        renderer = Renderer.from_config(cfg, self.shoot, self.card.label)
        try:
            items = plan(scan.files, renderer)
        except ValueError as e:
            raise JobError(str(e)) from None
        self.open_path = self._shoot_folder(avail[0], items)
        self._has_jpeg = {pair_key(i.src) for i in items
                          if i.src.kind == "photos" and not i.src.is_raw and not i.src.is_sidecar}

        def todo(dests: list[Destination]):
            out = []
            for item in items:
                have = ledger.dests_with_copy(item.src, dests)
                lacking = [d for d in dests if d.name not in have]
                if lacking:
                    out.append((item, lacking))
            return out

        work = todo(avail)

        # Check for space before writing anything.
        need = {d.name: 0 for d in avail}
        for item, lacking in work:
            for d in lacking:
                need[d.name] += item.src.size
        for d in list(avail):
            free = shutil.disk_usage(_existing_parent(d.path)).free
            if need[d.name] > free - 64 * MB:
                info = next(x for x in self.dests if x["name"] == d.name)
                info["ok"] = False
                info["error"] = f"Not enough space: needs {human_bytes(need[d.name])}, {human_bytes(free)} free"
                avail.remove(d)
        if not avail:
            raise JobError("There isn't enough space on any backup drive.")
        work = todo(avail)

        self.items, self.used = items, list(avail)
        self.files_total = len(work)
        self.files_already = len(items) - len(work)
        self.bytes_total = sum(item.src.size for item, _ in work)
        self.work_total = sum(item.src.size * (1 + len(lacking)) for item, lacking in work)
        for item, lacking in work:
            for d in lacking:
                self._dest_info(d.name)["total"] += item.src.size
        self.copy_started = time.time()
        self.state, self.message = "copying", "Copying and checking"
        on_update(self)

        reports: dict[str, list[dict]] = {d.name: [] for d in avail}
        try:
            self._copy_all(work, ledger, reports, on_update)
        finally:
            ledger.save()  # also when stopped or the card is pulled: never forget finished copies

        self.current = ""
        self.status = card_status(self.card.root, ledger, cfg.min_copies, cfg.separate_drives)
        self._finish_message()
        self._write_reports(avail, reports)
        self._notify()

    def _copy_all(self, work, ledger: Ledger, reports: dict[str, list[dict]], on_update) -> None:
        limit = self.cfg.demo_read_speed * MB if self.cfg.demo_read_speed else 0
        for item, lacking in work:
            if self._cancel.is_set():
                raise copier.Cancelled()
            self.current = item.src.rel
            on_update(self)
            finals = [d.path / item.rel for d in lacking]
            names = [d.name for d in lacking]

            def progress(kind: str, n: int, i: int | None = None, names=names) -> None:
                self._progress(kind, n, names[i] if i is not None else None)

            try:
                result = copier.copy_verified(item.src.path, finals, progress, self._cancel.is_set, limit)
            except copier.Cancelled:
                raise
            except OSError as e:
                if not self.card.root.exists():
                    raise JobError("The card was removed before the copy finished.") from None
                self.files_failed += 1
                self.files_done += 1
                self.errors.append(f"{item.src.rel}: couldn't read it from the card ({e.strerror or e})")
                continue

            good = []
            for d, r in zip(lacking, result.dests):
                info = self._dest_info(d.name)
                if r.ok:
                    good.append((d.name, r.final))
                    info["copied"] += 1
                else:
                    info["failed"] += 1
                    self.errors.append(f"{item.src.rel} -> {d.name}: {r.error}")
                reports[d.name].append({
                    "source": item.src.rel, "size": item.src.size, "hash": result.hash,
                    "copy": str(r.final), "status": r.status, "error": r.error,
                })
            if good:
                ledger.record(item.src, result.hash, good)
                if self.previews:
                    self._preview(item, good[0][1])
            if len(good) < len(lacking):
                self.files_failed += 1
            self.files_done += 1
            on_update(self)

    def _preview(self, item, copy: Path) -> None:
        """Remember the shot for the filmstrip and ask for its preview, made from the
        checked copy on the backup drive (faster than the card, and already cached)."""
        f = item.src
        if f.is_sidecar or f.kind not in ("photos", "videos"):
            return
        key = pair_key(f)
        entry = next((e for e in self.recent if e["key"] == key), None)
        if entry is None:
            entry = {"key": key, "name": item.rel.name, "kind": f.kind, "files": [],
                     "thumb": None, "info": shot_info(f), "at": time.time()}
            self.recent.append(entry)
        entry["files"].append(f.ext.upper())
        # One preview per shot: the JPG of a JPG + RAW pair, since it's quicker to read.
        if f.is_raw and key in self._has_jpeg:
            return
        if entry["thumb"] is None or not f.is_raw:
            tid = thumbs.thumb_id(self.card.id, f.rel, f.size, f.mtime)
            entry.update(thumb=tid, name=item.rel.name, info=shot_info(f))
            thumbs.request(tid, copy, f.ext, f.kind)

    # ----- wrap-up --------------------------------------------------------------
    def _shoot_folder(self, dest: Destination, items) -> str | None:
        try:
            return os.path.commonpath([str((dest.path / i.rel).parent) for i in items])
        except ValueError:
            return None

    def _finish_message(self) -> None:
        st = self.status or {}
        total, size = st.get("total", 0), human_bytes(st.get("bytes", 0))
        if st.get("safe"):
            self.state = "done"
            if self.files_total == 0:
                self.message = f"Everything was already backed up. Safe to format: {total} files ({size})."
            else:
                self.message = (f"Safe to format. {total} files ({size}) have {self.cfg.min_copies} "
                                f"checked copies each.")
            return
        self.state = "partial"
        missing = st.get("missing_count", 0)
        reason = ""
        offline = [d["name"] for d in self.dests if not d["ok"]]
        if offline:
            reason = " " + ", ".join(offline) + (" isn't" if len(offline) == 1 else " aren't") + " available."
        elif len(self.dests) < self.cfg.min_copies:
            reason = f" Add or turn on another backup drive in Settings ({self.cfg.min_copies} copies are needed)."
        elif self.cfg.separate_drives and len(self.dests) > 1:
            reason = " Check that your backup folders are on different drives."
        self.message = f"Not safe to format yet: {missing} of {total} files need another checked copy.{reason}"

    def _write_reports(self, avail: list[Destination], reports: dict[str, list[dict]]) -> None:
        for d in avail:
            folder = d.path / ".offload" / "reports"
            try:
                folder.mkdir(parents=True, exist_ok=True)
                (folder / f"{self.id}.json").write_text(json.dumps({
                    "job": self.id, "card": self.card.as_dict(), "shoot": self.shoot,
                    "started": datetime.fromtimestamp(self.started or time.time()).isoformat(timespec="seconds"),
                    "finished": datetime.now().isoformat(timespec="seconds"),
                    "checksum": hashing.ALGO, "result": self.state, "message": self.message,
                    "files": reports.get(d.name, []),
                }, indent=1), encoding="utf-8")
            except OSError as e:
                self.errors.append(f"Couldn't save the report on {d.name}: {e.strerror or e}")

    def _notify(self) -> None:
        label = self.card.label
        if self.state == "done":
            notify.send(self.cfg, f"{label}: safe to format", self.message, ["white_check_mark", "camera"])
        elif self.state == "partial":
            notify.send(self.cfg, f"{label}: not safe to format yet", self.message, ["warning"], 4)
        elif self.state == "failed":
            notify.send(self.cfg, f"{label}: offload failed", self.message, ["x"], 4)
