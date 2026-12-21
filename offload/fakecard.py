"""Make a realistic fake SD card folder, for demos and tests.

It looks like a Canon card: DCIM/100CANON with JPG + CR3 pairs that carry real
EXIF (camera, lens, capture time), MP4 clips (made with ffmpeg when it's there),
and the usual camera clutter that offload should skip.
"""
from __future__ import annotations

import io
import os
import random
import shutil
import struct
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import exif

MB = 1024 * 1024
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def build_tiff(ifd0: dict, exif_ifd: dict | None = None, big_endian: bool = False) -> bytes:
    """A minimal TIFF/EXIF block. Values: str -> ASCII, int -> SHORT."""
    e = ">" if big_endian else "<"

    def encode(entries: dict, offset: int, pointer: int | None) -> bytes:
        items = sorted(entries.items())
        if pointer is not None:
            items = sorted(items + [(exif.EXIF_IFD, pointer)])
        data_at = offset + 2 + len(items) * 12 + 4
        head, data = struct.pack(e + "H", len(items)), b""
        for tag, value in items:
            if tag == exif.EXIF_IFD:
                head += struct.pack(e + "HHII", tag, 4, 1, value)
            elif isinstance(value, str):
                raw = value.encode() + b"\0"
                if len(raw) <= 4:
                    head += struct.pack(e + "HHI", tag, 2, len(raw)) + raw.ljust(4, b"\0")
                else:
                    head += struct.pack(e + "HHII", tag, 2, len(raw), data_at + len(data))
                    data += raw + (b"\0" if len(raw) % 2 else b"")
            else:
                head += struct.pack(e + "HHI", tag, 3, 1) + struct.pack(e + "H", int(value)) + b"\0\0"
        return head + struct.pack(e + "I", 0) + data

    header = (b"MM" if big_endian else b"II") + struct.pack(e + "HI", 42, 8)
    if not exif_ifd:
        return header + encode(ifd0, 8, None)
    first = encode(ifd0, 8, 0)
    sub_at = 8 + len(first)
    return header + encode(ifd0, 8, sub_at) + encode(exif_ifd, sub_at, None)


def _exif_block(when: datetime, make: str, model: str, lens: str, iso: int) -> bytes:
    stamp = when.strftime("%Y:%m:%d %H:%M:%S")
    return build_tiff(
        {exif.MAKE: make, exif.MODEL: model, exif.DATETIME: stamp},
        {exif.DT_ORIGINAL: stamp, exif.LENS_MODEL: lens, exif.ISO: iso},
    )


def _jpeg(when: datetime, make: str, model: str, lens: str, iso: int, index: int) -> bytes:
    block = b"Exif\0\0" + _exif_block(when, make, model, lens, iso)
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:  # no Pillow: a JPEG-shaped file is still fine for copying
        app1 = b"\xff\xe1" + struct.pack(">H", len(block) + 2) + block
        return b"\xff\xd8" + app1 + os.urandom(300 * 1024) + b"\xff\xd9"

    import colorsys

    w, h = 1500, 1000
    hue = (index * 0.137) % 1.0
    top = tuple(int(c * 255) for c in colorsys.hsv_to_rgb(hue, 0.45, 0.95))
    bottom = tuple(int(c * 255) for c in colorsys.hsv_to_rgb((hue + 0.12) % 1.0, 0.8, 0.32))
    mask = Image.linear_gradient("L").resize((w, h))
    img = Image.composite(Image.new("RGB", (w, h), bottom), Image.new("RGB", (w, h), top), mask)
    draw = ImageDraw.Draw(img)
    sun = (int(w * (0.2 + 0.6 * ((index * 0.29) % 1))), int(h * 0.32))
    draw.ellipse([sun[0] - 90, sun[1] - 90, sun[0] + 90, sun[1] + 90], fill=(255, 244, 214))
    ridge = [(0, h)] + [(x, int(h * 0.62 + 70 * ((x * 7 + index * 131) % 97) / 97)) for x in range(0, w + 1, 75)] + [(w, h)]
    draw.polygon(ridge, fill=tuple(max(0, c - 40) for c in bottom))
    try:
        big, small = ImageFont.load_default(size=64), ImageFont.load_default(size=30)
    except TypeError:
        big = small = ImageFont.load_default()
    draw.text((64, h - 190), f"IMG_{index:04d}", fill="white", font=big)
    draw.text((68, h - 105), when.strftime("%d %b %Y   %H:%M:%S"), fill="white", font=small)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88, exif=block)
    return buf.getvalue()


def _cr3(when: datetime, make: str, model: str, lens: str, iso: int, size: int) -> bytes:
    """CR3-shaped: an ISO media box with Canon's CMT1/CMT2 TIFF blocks, then filler."""
    def box(name: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", 8 + len(payload)) + name + payload

    stamp = when.strftime("%Y:%m:%d %H:%M:%S")
    cmt1 = build_tiff({exif.MAKE: make, exif.MODEL: model, exif.DATETIME: stamp})
    cmt2 = build_tiff({exif.DT_ORIGINAL: stamp, exif.LENS_MODEL: lens, exif.ISO: iso})
    head = box(b"ftyp", b"crx \x00\x00\x00\x01crx isom")
    head += box(b"moov", box(b"uuid", bytes(16) + box(b"CMT1", cmt1) + box(b"CMT2", cmt2)))
    return head + os.urandom(max(size - len(head), 0))


def _video(path: Path, when: datetime, seconds: int = 4) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        utc = when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        cmd = [
            ffmpeg, "-v", "error", "-y", "-f", "lavfi",
            "-i", f"testsrc2=size=1280x720:rate=30:duration={seconds}",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-metadata", f"creation_time={utc}", str(path),
        ]
        if subprocess.run(cmd, capture_output=True, creationflags=_NO_WINDOW).returncode == 0:
            return
    path.write_bytes(os.urandom(3 * MB))


def _touch(path: Path, when: datetime) -> None:
    ts = when.timestamp()
    os.utime(path, (ts, ts))


LENSES = ["RF24-70mm F2.8 L IS USM", "RF50mm F1.8 STM", "RF70-200mm F2.8 L IS USM"]


def add_photos(root: Path, count: int, raw_mb: float = 6.0, start: datetime | None = None,
               make: str = "Canon", model: str = "Canon EOS R6") -> list[Path]:
    """Shoot `count` more JPG+CR3 pairs onto the card, numbered after the last one."""
    folder = Path(root) / "DCIM" / "100CANON"
    folder.mkdir(parents=True, exist_ok=True)
    existing = sorted(folder.glob("IMG_*.JPG"))
    index = int(existing[-1].stem[4:]) + 1 if existing else 1
    if start is None:
        start = datetime.fromtimestamp(existing[-1].stat().st_mtime) if existing else \
            datetime.now().replace(hour=14, minute=2, second=0, microsecond=0)
    rng = random.Random(index)
    when, made = start, []
    for _ in range(count):
        when += timedelta(seconds=rng.randint(6, 95))
        lens, iso = rng.choice(LENSES), rng.choice([100, 200, 400, 800, 1600])
        jpg = folder / f"IMG_{index:04d}.JPG"
        raw = folder / f"IMG_{index:04d}.CR3"
        jpg.write_bytes(_jpeg(when, make, model, lens, iso, index))
        raw.write_bytes(_cr3(when, make, model, lens, iso, int(raw_mb * MB)))
        for p in (jpg, raw):
            _touch(p, when)
        made += [jpg, raw]
        index += 1
    return made


def make_fake_card(root: Path, photos: int = 24, raw_mb: float = 6.0, videos: int = 2,
                   start: datetime | None = None) -> Path:
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    start = start or datetime.now().replace(hour=14, minute=2, second=0, microsecond=0)
    add_photos(root, photos, raw_mb, start)

    folder = root / "DCIM" / "100CANON"
    when = start + timedelta(minutes=40)
    for i in range(videos):
        clip = folder / f"MVI_{100 + i:04d}.MP4"
        _video(clip, when)
        _touch(clip, when)
        when += timedelta(minutes=3)

    # Camera clutter that isn't worth copying.
    (root / "MISC").mkdir(exist_ok=True)
    (root / "MISC" / "AUTOPLAY.MRK").write_bytes(b"[AUTOPLAY]\r\n")
    (root / "DCIM" / "Thumbs.db").write_bytes(b"\0" * 512)
    return root
