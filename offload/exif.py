"""A small EXIF reader: capture time, camera and lens from JPEG, TIFF-based RAW and CR3.

It needs no extra installs. It reads the TIFF structures that cameras embed:
at the start of JPEG files (APP1), as the whole header of NEF/ARW/CR2/DNG/ORF/RW2,
and inside CR3/HEIF containers (found by scanning for TIFF headers).
"""
from __future__ import annotations

import re
import struct
from datetime import datetime
from pathlib import Path

MAKE = 0x010F
MODEL = 0x0110
DATETIME = 0x0132
EXIF_IFD = 0x8769
EXPOSURE = 0x829A
FNUMBER = 0x829D
ISO = 0x8827
DT_ORIGINAL = 0x9003
FOCAL = 0x920A
BODY_SERIAL = 0xA431
LENS_MODEL = 0xA434

WANTED = {MAKE, MODEL, DATETIME, EXPOSURE, FNUMBER, ISO, DT_ORIGINAL, FOCAL, BODY_SERIAL, LENS_MODEL}
_TYPE_SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4}
_TIFF_MAGIC = {42, 0x4F52, 0x5352, 0x55}  # standard, Olympus ORF (x2), Panasonic RW2
_DT = re.compile(r"(\d{4})[:\-](\d{2})[:\-](\d{2})[ T](\d{2}):(\d{2}):(\d{2})")


def _value(buf: bytes, pos: int, typ: int, count: int, e: str):
    if typ == 2:
        return buf[pos:pos + count].split(b"\0", 1)[0].decode("utf-8", "replace").strip() or None
    if typ == 3:
        return struct.unpack_from(e + "H", buf, pos)[0]
    if typ in (4, 13):
        return struct.unpack_from(e + "I", buf, pos)[0]
    if typ in (5, 10):
        num, den = struct.unpack_from(e + ("II" if typ == 5 else "ii"), buf, pos)
        return num / den if den else None
    return None


def _read_ifd(buf: bytes, base: int, offset: int, e: str, out: dict, depth: int = 0) -> None:
    pos = base + offset
    if depth > 3 or offset <= 0 or pos + 2 > len(buf):
        return
    (count,) = struct.unpack_from(e + "H", buf, pos)
    if count == 0 or count > 1024:
        return
    for i in range(count):
        entry = pos + 2 + i * 12
        if entry + 12 > len(buf):
            return
        tag, typ, n = struct.unpack_from(e + "HHI", buf, entry)
        size = _TYPE_SIZES.get(typ)
        if size is None or n == 0:
            continue
        total = size * n
        if total <= 4:
            vpos = entry + 8
        else:
            vpos = base + struct.unpack_from(e + "I", buf, entry + 8)[0]
        if vpos + min(total, 64) > len(buf):
            continue
        if tag == EXIF_IFD and typ in (4, 13):
            _read_ifd(buf, base, struct.unpack_from(e + "I", buf, vpos)[0], e, out, depth + 1)
        elif tag in WANTED and tag not in out:
            value = _value(buf, vpos, typ, n, e)
            if value is not None:
                out[tag] = value


def parse_tiff(buf: bytes, start: int = 0) -> dict:
    """Read the tags we care about from a TIFF structure that starts at `start`."""
    if start + 8 > len(buf):
        return {}
    order = buf[start:start + 2]
    if order == b"II":
        e = "<"
    elif order == b"MM":
        e = ">"
    else:
        return {}
    magic, ifd0 = struct.unpack_from(e + "HI", buf, start + 2)
    if magic not in _TIFF_MAGIC:
        return {}
    out: dict = {}
    try:
        _read_ifd(buf, start, ifd0, e, out)
    except struct.error:
        pass
    return out


def _tiff_starts(buf: bytes):
    if buf[:2] == b"\xff\xd8":  # JPEG: walk the segments until the image data starts
        pos = 2
        while pos + 4 <= len(buf) and buf[pos] == 0xFF:
            marker = buf[pos + 1]
            if marker == 0xFF:
                pos += 1
                continue
            if marker in (0xD9, 0xDA):
                break
            (seglen,) = struct.unpack_from(">H", buf, pos + 2)
            if marker == 0xE1 and buf[pos + 4:pos + 10] == b"Exif\0\0":
                yield pos + 10
            pos += 2 + seglen
        return
    if buf[:4] in (b"II*\0", b"MM\0*", b"IIRO", b"IIRS", b"IIU\0"):
        yield 0
        return
    # Containers such as CR3 and HEIF keep EXIF as TIFF blocks inside boxes.
    tries = 0
    for sig in (b"II*\x00", b"MM\x00*"):
        i = buf.find(sig)
        while i != -1 and tries < 8:
            yield i
            tries += 1
            i = buf.find(sig, i + 4)


def parse_datetime(value) -> datetime | None:
    if not isinstance(value, str):
        return None
    m = _DT.search(value)
    if not m:
        return None
    try:
        return datetime(*map(int, m.groups()))
    except ValueError:  # "0000:00:00 00:00:00" and other placeholders
        return None


def read_bytes(buf: bytes) -> dict:
    tags: dict = {}
    for start in _tiff_starts(buf):
        for k, v in parse_tiff(buf, start).items():
            tags.setdefault(k, v)
        if DT_ORIGINAL in tags and MODEL in tags and LENS_MODEL in tags:
            break
    return {
        "taken": parse_datetime(tags.get(DT_ORIGINAL)) or parse_datetime(tags.get(DATETIME)),
        "make": tags.get(MAKE),
        "model": tags.get(MODEL),
        "lens": tags.get(LENS_MODEL),
        "focal_mm": tags.get(FOCAL),
        "f_number": tags.get(FNUMBER),
        "exposure_s": tags.get(EXPOSURE),
        "iso": tags.get(ISO),
        "serial": tags.get(BODY_SERIAL),
    }


def read(path: Path) -> dict:
    """EXIF summary for a file. Missing values are None; never raises on odd files."""
    with open(path, "rb") as f:
        buf = f.read(256 * 1024)
        info = read_bytes(buf)
        if info["taken"] is None and len(buf) == 256 * 1024:
            # Some RAW formats keep the EXIF block further in.
            buf += f.read(4 * 1024 * 1024)
            info = read_bytes(buf)
    return info
