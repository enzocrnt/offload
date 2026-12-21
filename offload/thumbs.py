"""Small previews of photos and clips, so the dashboard can show the shoot as it's copied.

Pillow (optional) makes sharp previews from JPEGs and from the JPEG that most cameras
hide inside their RAW files. Without Pillow, photos fall back to the tiny preview
cameras store in the EXIF data. ffmpeg, when installed, grabs a frame from clips.
Previews are made in the background, newest first, so copying never waits for them.
"""
from __future__ import annotations

import hashlib
import io
import os
import shutil
import struct
import subprocess
import threading
from collections import deque
from pathlib import Path

from .paths import home

SIZE = 720  # longest side, in pixels
KEEP = 3000  # previews to keep on disk
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_FFMPEG = shutil.which("ffmpeg")
_PILLOW_EXTS = {"jpg", "jpeg", "png", "tif", "tiff", "webp"}

try:
    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = 400_000_000  # big sensors are fine
except ImportError:  # previews get simpler, nothing else changes
    Image = ImageOps = None


def folder() -> Path:
    d = home() / "thumbs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def thumb_id(card_id: str, rel: str, size: int, mtime: float) -> str:
    return hashlib.sha1(f"{card_id}|{rel}|{size}|{int(mtime)}".encode()).hexdigest()[:16]


def path_for(tid: str) -> Path:
    return folder() / f"{tid}.jpg"


def has(tid: str | None) -> bool:
    return bool(tid) and path_for(tid).exists()


def capabilities() -> dict:
    return {"photos": Image is not None, "videos": _FFMPEG is not None}


# ----- finding JPEGs inside files ----------------------------------------------------
_SOF = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


def jpeg_size(data: bytes, start: int = 0) -> tuple[int, int] | None:
    """Width and height of the JPEG starting at `start`, read from its frame header."""
    if data[start:start + 2] != b"\xff\xd8":
        return None
    i, n = start + 2, len(data)
    while i + 4 <= n:
        if data[i] != 0xFF:
            return None
        marker = data[i + 1]
        if marker == 0xFF:  # padding
            i += 1
            continue
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        length = int.from_bytes(data[i + 2:i + 4], "big")
        if length < 2:
            return None
        if marker in _SOF and i + 9 <= n:
            h, w = struct.unpack(">HH", data[i + 5:i + 9])
            return (w, h) if w and h else None
        if marker == 0xDA:  # image data before a frame header: not a real JPEG
            return None
        i += 2 + length
    return None


def embedded_jpegs(data: bytes, limit: int = 48) -> list[tuple[int, int, int]]:
    """(width, height, offset) of the JPEG previews inside a RAW file, biggest first."""
    found, start = [], 0
    while len(found) < limit:
        i = data.find(b"\xff\xd8\xff", start)
        if i < 0:
            break
        start = i + 3
        size = jpeg_size(data, i)
        if size and size[0] >= 120 and size[1] >= 80:
            found.append((size[0], size[1], i))
    return sorted(found, key=lambda s: -s[0] * s[1])


def exif_thumbnail(data: bytes) -> bytes | None:
    """The small JPEG preview in a JPEG's EXIF data (IFD1), if the camera stored one."""
    i = data.find(b"Exif\0\0", 0, 65536)
    if i < 0:
        return None
    base = i + 6
    tiff = data[base:]
    if tiff[:2] not in (b"II", b"MM"):
        return None
    e = "<" if tiff[:2] == b"II" else ">"
    try:
        (ifd0,) = struct.unpack_from(e + "I", tiff, 4)
        (count,) = struct.unpack_from(e + "H", tiff, ifd0)
        (ifd1,) = struct.unpack_from(e + "I", tiff, ifd0 + 2 + count * 12)
        if not ifd1:
            return None
        (count,) = struct.unpack_from(e + "H", tiff, ifd1)
        where = length = None
        for k in range(min(count, 64)):
            tag, typ, _, value = struct.unpack_from(e + "HHII", tiff, ifd1 + 2 + k * 12)
            if typ == 3:  # SHORT values sit in the first two bytes
                value = struct.unpack_from(e + "H", tiff, ifd1 + 2 + k * 12 + 8)[0]
            if tag == 0x0201:
                where = value
            elif tag == 0x0202:
                length = value
    except struct.error:
        return None
    if where is None or not length:
        return None
    thumb = tiff[where:where + length]
    return thumb if thumb[:2] == b"\xff\xd8" else None


# ----- making previews -----------------------------------------------------------------
def _save(img, out: Path) -> None:
    img = ImageOps.exif_transpose(img).convert("RGB")
    img.thumbnail((SIZE, SIZE))
    tmp = out.with_name(out.name + ".tmp")
    img.save(tmp, "JPEG", quality=82, optimize=True)
    os.replace(tmp, out)


def _write(out: Path, data: bytes) -> None:
    tmp = out.with_name(out.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, out)


def _photo(src: Path, ext: str, out: Path) -> bool:
    if Image is not None and ext in _PILLOW_EXTS:
        with Image.open(src) as img:
            img.draft("RGB", (SIZE, SIZE))  # JPEGs decode at 1/2, 1/4 or 1/8 size: fast
            _save(img, out)
        return True
    with open(src, "rb") as f:
        data = f.read(8 * 1024 * 1024)
    if ext in ("jpg", "jpeg"):
        thumb = exif_thumbnail(data)
        if thumb:
            _write(out, thumb)
            return True
        return False
    # RAW: use the preview JPEG the camera put inside.
    for w, h, at in embedded_jpegs(data):
        if Image is not None:
            try:
                with Image.open(io.BytesIO(data[at:])) as img:
                    img.draft("RGB", (SIZE, SIZE))
                    _save(img, out)
                return True
            except (OSError, ValueError, SyntaxError):
                continue
        elif w <= 2400:  # no Pillow: hand over a preview that isn't huge as-is
            end = data.find(b"\xff\xd9", at)
            if end > 0:
                _write(out, data[at:end + 2])
                return True
    return False


def _video(src: Path, out: Path) -> bool:
    if not _FFMPEG:
        return False
    tmp = out.with_name(out.stem + ".tmp.jpg")
    for at in ("1", "0"):  # a second in avoids black first frames; very short clips use frame one
        cmd = [_FFMPEG, "-v", "error", "-y", "-ss", at, "-i", str(src), "-frames:v", "1", "-an",
               "-vf", f"scale=w={SIZE}:h={SIZE}:force_original_aspect_ratio=decrease", "-q:v", "4", str(tmp)]
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=30, creationflags=_NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired):
            return False
        if r.returncode == 0 and tmp.exists() and tmp.stat().st_size:
            os.replace(tmp, out)
            return True
    return False


def make(tid: str, src: Path, ext: str, kind: str, out: Path | None = None) -> bool:
    """Make the preview for `tid` from `src`. False when this kind of file has none."""
    out = out or path_for(tid)
    if out.exists():
        return True
    try:
        return _video(src, out) if kind == "videos" else _photo(src, ext.lower(), out)
    except (OSError, ValueError, SyntaxError, MemoryError):
        return False


# ----- the background maker --------------------------------------------------------------
class _Maker(threading.Thread):
    def __init__(self) -> None:
        super().__init__(daemon=True, name="previews")
        self.pending: deque[tuple] = deque(maxlen=8)  # when behind, skip old ones
        self.cv = threading.Condition()
        self.failed: set[str] = set()
        self.working = False

    def request(self, tid: str, src: Path, ext: str, kind: str) -> None:
        if tid in self.failed or has(tid):
            return
        with self.cv:
            if all(p[0] != tid for p in self.pending):
                # Decide where it goes now: the offload folder can't change under us.
                self.pending.append((tid, Path(src), ext, kind, path_for(tid)))
                self.cv.notify_all()

    def run(self) -> None:
        _prune()
        while True:
            with self.cv:
                while not self.pending:
                    self.working = False
                    self.cv.notify_all()
                    self.cv.wait()
                self.working = True
                tid, src, ext, kind, out = self.pending.pop()  # newest first: that's what's on screen
            if not make(tid, src, ext, kind, out):
                self.failed.add(tid)

    def wait_idle(self, timeout: float = 30) -> bool:
        with self.cv:
            return self.cv.wait_for(lambda: not self.pending and not self.working, timeout)


_maker: _Maker | None = None
_lock = threading.Lock()


def maker() -> _Maker:
    global _maker
    with _lock:
        if _maker is None:
            _maker = _Maker()
            _maker.start()
        return _maker


def request(tid: str, src: Path, ext: str, kind: str) -> None:
    maker().request(tid, src, ext, kind)


def wait_idle(timeout: float = 30) -> bool:
    """For tests: wait until every requested preview is made (or given up on)."""
    return _maker is None or _maker.wait_idle(timeout)


def _prune() -> None:
    try:
        files = sorted(folder().glob("*.jpg"), key=lambda p: p.stat().st_mtime)
        for p in files[:max(0, len(files) - KEEP)]:
            p.unlink()
    except OSError:
        pass
