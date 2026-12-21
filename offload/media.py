"""Find the photos, videos and audio on a card, and work out when and with what they were shot."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

from . import exif

PHOTO = {"jpg", "jpeg", "heic", "heif", "hif", "png", "tif", "tiff", "webp"}
RAW = {
    "cr2", "cr3", "crw", "nef", "nrw", "arw", "srf", "sr2", "raf", "orf", "rw2", "pef", "dng",
    "srw", "x3f", "3fr", "fff", "iiq", "rwl", "gpr", "erf", "kdc", "mos", "mrw",
}
VIDEO = {"mp4", "mov", "mts", "m2ts", "avi", "mxf", "m4v", "insv", "insp", "360", "crm", "braw", "r3d", "mkv", "3gp"}
AUDIO = {"wav", "mp3", "m4a", "aac", "flac", "bwf"}
SIDECAR = {"xmp", "thm", "lrv", "xml"}

SKIP_DIRS = {
    "system volume information", "$recycle.bin", ".trashes", ".spotlight-v100",
    ".fseventsd", ".temporaryitems", ".offload",
}
SKIP_FILES = {".ds_store", "thumbs.db", "desktop.ini"}

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_FFPROBE = shutil.which("ffprobe")


@dataclass
class MediaFile:
    rel: str  # path on the card, with forward slashes
    path: Path
    size: int
    mtime: float
    ext: str  # lowercase, no dot
    kind: str = ""  # photos | videos | audio
    is_raw: bool = False
    is_sidecar: bool = False
    with_raw: bool = False  # a sidecar that belongs to a RAW file
    taken: datetime | None = None
    camera: str | None = None
    info: dict = field(default_factory=dict)


@dataclass
class CardScan:
    files: list[MediaFile]
    skipped: list[str]  # camera system files that aren't photos or videos

    @property
    def total_bytes(self) -> int:
        return sum(f.size for f in self.files)

    @property
    def cameras(self) -> list[str]:
        counts = Counter(f.camera for f in self.files if f.camera and not f.is_sidecar)
        return [name for name, _ in counts.most_common()]


def stats(files: list[MediaFile]) -> dict:
    """What's on a card, the way a photographer counts it: a JPG + RAW pair is one photo."""
    def count(kind: str) -> list[MediaFile]:
        return [f for f in files if f.kind == kind and not f.is_sidecar]

    def size(kind: str) -> int:
        return sum(f.size for f in files if f.kind == kind)

    photos = count("photos")
    return {
        "photos": len({pair_key(f) for f in photos}), "photo_files": len(photos),
        "raw": sum(1 for f in photos if f.is_raw), "photo_bytes": size("photos"),
        "videos": len(count("videos")), "video_bytes": size("videos"),
        "audio": len(count("audio")), "audio_bytes": size("audio"),
        "files": len(files), "bytes": sum(f.size for f in files),
    }


def classify(ext: str) -> tuple[str, bool]:
    if ext in RAW:
        return "photos", True
    if ext in PHOTO:
        return "photos", False
    if ext in VIDEO:
        return "videos", False
    if ext in AUDIO:
        return "audio", False
    return "", False


def pair_key(f: MediaFile) -> str:
    """Files that belong together (IMG_0001.JPG + .CR3, C0001.MP4 + C0001M01.XML) share a key."""
    stem = Path(f.rel).stem.upper()
    if f.ext == "xml":
        m = re.fullmatch(r"(.+?)M\d\d", stem)
        if m:
            stem = m.group(1)
    if re.fullmatch(r"G[XHL]\d{6}", stem):  # GoPro: GX010001.MP4 + GL010001.LRV
        stem = "G?" + stem[2:]
    parent = str(Path(f.rel).parent).upper()
    return f"{parent}/{stem}"


def scan_card(root: Path, read_meta: bool = True, on_progress: Callable[[int, int], None] | None = None) -> CardScan:
    root = Path(root)
    files: list[MediaFile] = []
    sidecars: list[MediaFile] = []
    skipped: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d.lower() not in SKIP_DIRS and not d.startswith("._"))
        for name in sorted(filenames):
            if name.lower() in SKIP_FILES or name.startswith("._") or name.endswith(".offload-part"):
                continue
            full = Path(dirpath) / name
            rel = full.relative_to(root).as_posix()
            ext = full.suffix[1:].lower()
            try:
                st = full.stat()
            except OSError:
                skipped.append(rel)
                continue
            kind, is_raw = classify(ext)
            mf = MediaFile(rel=rel, path=full, size=st.st_size, mtime=st.st_mtime, ext=ext, kind=kind, is_raw=is_raw)
            if kind:
                files.append(mf)
            elif ext in SIDECAR:
                mf.is_sidecar = True
                sidecars.append(mf)
            else:
                skipped.append(rel)

    owners = {}
    raw_keys = {pair_key(f) for f in files if f.is_raw}
    for f in files:
        owners.setdefault(pair_key(f), f)
    for s in sidecars:
        owner = owners.get(pair_key(s))
        if owner is not None:
            s.kind = owner.kind
            s.with_raw = pair_key(s) in raw_keys
            files.append(s)
        elif s.ext == "xmp":  # edits made in camera: keep them even without a match
            s.kind = "photos"
            files.append(s)
        else:
            skipped.append(s.rel)

    files.sort(key=lambda f: f.rel)
    if read_meta:
        read_metadata(files, on_progress)
    return CardScan(files=files, skipped=sorted(skipped))


def camera_name(make: str | None, model: str | None) -> str | None:
    """'Canon' + 'Canon EOS R6' -> 'EOS-R6'. Short and safe for file names."""
    make = (make or "").strip()
    model = (model or "").strip()
    if not make and not model:
        return None
    brand = make.split()[0] if make else ""
    if brand and model.lower().startswith(brand.lower()):
        model = model[len(brand):].strip()
    slug = re.sub(r"[^A-Za-z0-9]+", "-", model or make).strip("-")
    return slug or None


def video_info(path: Path) -> dict:
    if not _FFPROBE:
        return {}
    try:
        r = subprocess.run(
            [_FFPROBE, "-v", "quiet", "-print_format", "json", "-show_format", str(path)],
            capture_output=True, timeout=15, creationflags=_NO_WINDOW,
        )
        fmt = json.loads(r.stdout or b"{}").get("format", {})
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {}
    tags = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
    taken = None
    stamp = tags.get("com.apple.quicktime.creationdate") or tags.get("creation_time")
    if stamp:
        try:
            dt = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            taken = dt.astimezone().replace(tzinfo=None) if dt.tzinfo else dt
        except ValueError:
            taken = None
    if taken and taken.year < 1990:  # cameras with an unset clock
        taken = None
    try:
        duration = float(fmt.get("duration")) if fmt.get("duration") else None
    except ValueError:
        duration = None
    return {
        "taken": taken,
        "make": tags.get("com.apple.quicktime.make") or tags.get("make"),
        "model": tags.get("com.apple.quicktime.model") or tags.get("model"),
        "duration_s": duration,
    }


def _priority(f: MediaFile) -> int:
    if f.is_sidecar:
        return 3
    if f.is_raw:
        return 0
    return 1 if f.kind == "photos" else 2


def read_metadata(files: list[MediaFile], on_progress: Callable[[int, int], None] | None = None) -> None:
    total = len(files)
    for i, f in enumerate(files, 1):
        if not f.is_sidecar:
            try:
                if f.kind == "photos":
                    info = exif.read(f.path)
                elif f.kind == "videos":
                    info = video_info(f.path)
                else:
                    info = {}
            except OSError:
                info = {}
            f.taken = info.get("taken")
            f.camera = camera_name(info.get("make"), info.get("model"))
            f.info = {k: v for k, v in info.items() if v is not None and k not in ("taken", "make", "model")}
        if on_progress and (i % 10 == 0 or i == total):
            on_progress(i, total)

    # Most cards live in one camera: use it for clips that don't say which camera shot them.
    counts = Counter(f.camera for f in files if f.camera)
    main_camera = counts.most_common(1)[0][0] if counts else None

    groups: dict[str, list[MediaFile]] = {}
    for f in files:
        groups.setdefault(pair_key(f), []).append(f)
    for group in groups.values():
        ranked = sorted(group, key=_priority)
        taken = next((f.taken for f in ranked if f.taken), None)
        if taken is None:
            taken = datetime.fromtimestamp(ranked[0].mtime)
        camera = next((f.camera for f in ranked if f.camera), None) or main_camera
        for f in group:  # pairs share one time and camera so their new names match
            f.taken = taken
            f.camera = camera
