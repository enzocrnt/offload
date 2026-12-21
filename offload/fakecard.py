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


# ----- demo photos that look like real shots ------------------------------------------
# (sky top, sky middle, horizon, sun) for a few times of day
_SKIES = [
    ((22, 30, 74), (214, 110, 92), (255, 186, 120), (255, 236, 190)),   # golden hour
    ((30, 24, 70), (186, 84, 128), (255, 150, 112), (255, 220, 180)),   # pink sunset
    ((10, 18, 46), (38, 66, 128), (128, 140, 196), (230, 230, 255)),    # blue hour
    ((54, 112, 196), (126, 176, 230), (214, 228, 242), (255, 252, 236)),  # clear day
    ((18, 48, 70), (86, 146, 160), (242, 204, 160), (255, 240, 210)),   # dawn
]
_SCENES = ["city", "mountains", "sea", "city", "hills", "mountains", "sea", "city"]


def _mix(a, b, t: float):
    return tuple(int(x + (y - x) * t) for x, y in zip(a, b))


def scene(index: int, w: int = 1500, h: int = 1000):
    """A made-up landscape (city, mountains, sea or hills) that looks like a photo."""
    from PIL import Image, ImageDraw, ImageFilter

    rng = random.Random(index * 7919)
    top, mid, horizon, sun_color = _SKIES[(index * 3 + index // 5) % len(_SKIES)]
    kind = _SCENES[index % len(_SCENES)]
    line = int(h * rng.uniform(0.56, 0.7))  # where the land starts

    # Sky: a three-stop gradient down to the horizon.
    col = Image.new("RGB", (1, h))
    for y in range(h):
        f = min(y / line, 1.0)
        col.putpixel((0, y), _mix(top, mid, f / 0.6) if f < 0.6 else _mix(mid, horizon, (f - 0.6) / 0.4))
    img = col.resize((w, h))

    def soft(draw_on_mask, blur: float):  # draw small, blur, scale up: fast soft shapes
        m = Image.new("L", (w // 4, h // 4), 0)
        draw_on_mask(ImageDraw.Draw(m), 0.25)
        return m.filter(ImageFilter.GaussianBlur(blur / 4)).resize((w, h), Image.BILINEAR)

    sx, sy = int(w * rng.uniform(0.2, 0.8)), int(line - h * rng.uniform(0.04, 0.22))
    glow = soft(lambda d, s: d.ellipse([(sx - 330) * s, (sy - 330) * s, (sx + 330) * s, (sy + 330) * s], fill=150), 130)
    img = Image.composite(Image.new("RGB", (w, h), sun_color), img, glow)
    ImageDraw.Draw(img).ellipse([sx - 46, sy - 46, sx + 46, sy + 46], fill=sun_color)

    def clouds(d, s):
        for _ in range(rng.randint(4, 9)):
            cx, cy = rng.uniform(0, w), rng.uniform(h * 0.08, line * 0.8)
            rx, ry = rng.uniform(90, 260), rng.uniform(14, 40)
            d.ellipse([(cx - rx) * s, (cy - ry) * s, (cx + rx) * s, (cy + ry) * s], fill=rng.randint(70, 150))
    img = Image.composite(Image.new("RGB", (w, h), _mix(horizon, (255, 255, 255), 0.35)), img, soft(clouds, 18))

    d = ImageDraw.Draw(img)
    dark = _mix(top, (0, 0, 0), 0.55)

    def ridge(base: int, rough: float, color, step: int = 12):
        y, pts = base, [(0, h)]
        for x in range(0, w + step, step):
            y += rng.uniform(-rough, rough) + (base - y) * 0.08
            pts.append((x, int(y)))
        d.polygon(pts + [(w, h)], fill=color)

    if kind in ("mountains", "hills"):
        rough = 26 if kind == "mountains" else 9
        for k, t_haze in enumerate((0.25, 0.55, 0.85)):
            color = _mix(horizon, dark, t_haze)
            if kind == "hills":
                color = _mix(color, (24, 70, 52), 0.35 * (k + 1) / 3)
            ridge(line - int(h * (0.16 - 0.06 * k)), rough * (1.3 - 0.3 * k), color)
    else:
        # Water below the horizon, with the sun's reflection.
        water_top, water_bottom = _mix(horizon, top, 0.45), _mix(top, (0, 0, 0), 0.5)
        for y in range(line, h):
            d.line([(0, y), (w, y)], fill=_mix(water_top, water_bottom, (y - line) / (h - line)))
        for k in range(rng.randint(40, 70)):
            y = rng.uniform(line + 4, h)
            half = rng.uniform(10, 90) * (1 - (y - line) / (h - line) * 0.6)
            x = sx + rng.uniform(-30, 30)
            d.line([(x - half, y), (x + half, y)], fill=_mix(sun_color, water_top, rng.uniform(0.1, 0.6)), width=2)
        if kind == "city":
            x = rng.uniform(-40, 0)
            lights = top[2] < 80  # evening: windows are lit
            while x < w:
                bw = rng.uniform(34, 96)
                bh = rng.uniform(60, 330) * (1.25 if abs(x - w * 0.5) < w * 0.18 else 1)
                d.rectangle([x, line - bh, x + bw, line], fill=dark)
                if rng.random() < 0.2:
                    d.rectangle([x + bw / 2 - 2, line - bh - rng.uniform(20, 60), x + bw / 2 + 2, line - bh], fill=dark)
                if lights:
                    for wy in range(int(line - bh + 10), int(line - 6), 14):
                        for wx in range(int(x + 6), int(x + bw - 8), 12):
                            if rng.random() < 0.32:
                                d.rectangle([wx, wy, wx + 5, wy + 7], fill=(255, 210, 140))
                x += bw + rng.uniform(2, 12)
        else:  # a thin far shore along the horizon
            shore, y = [], line - 6.0
            for x in range(0, w + 30, 30):
                y = min(line - 2, max(line - 16, y + rng.uniform(-3, 3)))
                shore.append((x, int(y)))
            d.polygon([(0, line)] + shore + [(w, line)], fill=_mix(horizon, dark, 0.7))

    # The ground gets darker towards the bottom of the frame.
    shade = Image.new("L", (1, h), 0)
    for y in range(line, h):
        shade.putpixel((0, y), int(110 * (y - line) / (h - line)))
    img = Image.composite(Image.new("RGB", (w, h), (0, 0, 0)), img, shade.resize((w, h)))

    # A soft vignette, like a real lens.
    vig = soft(lambda d2, s: d2.ellipse([-w * 0.15 * s, -h * 0.2 * s, w * 1.15 * s, h * 1.2 * s], fill=255), 160)
    return Image.composite(img, Image.new("RGB", (w, h), (0, 0, 0)), vig.point(lambda v: 90 + v * 165 // 255))


def _jpeg(when: datetime, make: str, model: str, lens: str, iso: int, index: int) -> bytes:
    block = b"Exif\0\0" + _exif_block(when, make, model, lens, iso)
    try:
        img = scene(index)
    except ImportError:  # no Pillow: a JPEG-shaped file is still fine for copying
        app1 = b"\xff\xe1" + struct.pack(">H", len(block) + 2) + block
        return b"\xff\xd8" + app1 + os.urandom(300 * 1024) + b"\xff\xd9"
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90, exif=block)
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


def _video(path: Path, when: datetime, seconds: int = 4, index: int = 0) -> None:
    """A short clip: a slow pan across a demo scene, or ffmpeg's test pattern without Pillow."""
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        utc = when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        source = ["-f", "lavfi", "-i", f"testsrc2=size=1280x720:rate=30:duration={seconds}"]
        still = path.with_name(path.stem + ".still.jpg")
        try:
            scene(index, 1600, 900).save(still, quality=92)  # the pan crops 1280x720 out of it
            pan = f"crop=w=1280:h=720:x='(iw-ow)*t/{seconds}':y='(ih-oh)/2'"
            source = ["-loop", "1", "-framerate", "30", "-t", str(seconds), "-i", str(still), "-vf", pan]
        except ImportError:
            pass
        cmd = [
            ffmpeg, "-v", "error", "-y", *source,
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-metadata", f"creation_time={utc}", str(path),
        ]
        try:
            if subprocess.run(cmd, capture_output=True, creationflags=_NO_WINDOW).returncode == 0:
                return
        finally:
            still.unlink(missing_ok=True)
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
        _video(clip, when, index=101 + i)
        _touch(clip, when)
        when += timedelta(minutes=3)

    # Camera clutter that isn't worth copying.
    (root / "MISC").mkdir(exist_ok=True)
    (root / "MISC" / "AUTOPLAY.MRK").write_bytes(b"[AUTOPLAY]\r\n")
    (root / "DCIM" / "Thumbs.db").write_bytes(b"\0" * 512)
    return root
