"""Notice when a camera card is plugged in or pulled out."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import string
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

# Folders cameras create at the root of a card.
CAMERA_DIRS = ("DCIM", "PRIVATE/M4ROOT", "PRIVATE/AVCHD", "XDROOT", "CONTENTS/CLIPS001", "MP_ROOT")


@dataclass
class Card:
    id: str
    root: Path
    label: str
    total: int = 0
    free: int = 0
    fs: str = ""
    removable: bool = True
    simulated: bool = False

    def as_dict(self) -> dict:
        return {
            "id": self.id, "root": str(self.root), "label": self.label, "total": self.total,
            "free": self.free, "fs": self.fs, "removable": self.removable, "simulated": self.simulated,
        }


def looks_like_card(root: Path) -> bool:
    try:
        return any((root / d).is_dir() for d in CAMERA_DIRS)
    except OSError:
        return False


if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    # Don't pop up "There is no disk in the drive" for empty card reader slots.
    _k32.SetErrorMode(0x0001 | 0x8000)
    _DRIVE_REMOVABLE, _DRIVE_FIXED = 2, 3

    def _drive_roots() -> Iterable[str]:
        mask = _k32.GetLogicalDrives()
        for i, letter in enumerate(string.ascii_uppercase):
            if mask & (1 << i):
                yield f"{letter}:\\"

    def volume_info(root: str) -> tuple[str, int, str] | None:
        name = ctypes.create_unicode_buffer(261)
        fs = ctypes.create_unicode_buffer(261)
        serial, maxlen, flags = wintypes.DWORD(), wintypes.DWORD(), wintypes.DWORD()
        ok = _k32.GetVolumeInformationW(
            ctypes.c_wchar_p(root), name, 261, ctypes.byref(serial),
            ctypes.byref(maxlen), ctypes.byref(flags), fs, 261,
        )
        if not ok:
            return None
        return name.value, serial.value, fs.value

    def _drive_type(root: str) -> int:
        return _k32.GetDriveTypeW(ctypes.c_wchar_p(root))
else:
    def volume_info(root: str):
        return None


def _simulated(path: Path) -> Card:
    path = Path(path)
    resolved = str(path.resolve()).lower()
    usage = shutil.disk_usage(path)
    return Card(
        id="SIM-" + hashlib.sha1(resolved.encode()).hexdigest()[:8].upper(),
        root=path, label=path.name or str(path), total=usage.total, free=usage.free,
        removable=False, simulated=True,
    )


def _windows_cards(exclude: set[str]) -> list[Card]:
    cards = []
    system = (os.environ.get("SystemDrive") or "C:").upper().rstrip("\\") + "\\"
    for root in _drive_roots():
        if root.upper() == system or root.upper() in exclude:
            continue
        dtype = _drive_type(root)
        if dtype not in (_DRIVE_REMOVABLE, _DRIVE_FIXED):
            continue
        info = volume_info(root)  # None means an empty card reader slot
        if info is None or not looks_like_card(Path(root)):
            continue
        label, serial, fs = info
        try:
            usage = shutil.disk_usage(root)
        except OSError:
            continue
        cards.append(Card(
            id=f"{serial:08X}", root=Path(root), label=label or f"Card {root[0]}",
            total=usage.total, free=usage.free, fs=fs, removable=dtype == _DRIVE_REMOVABLE,
        ))
    return cards


def _posix_cards(exclude: set[str]) -> list[Card]:
    bases = [Path("/Volumes")] if sys.platform == "darwin" else [
        Path("/media") / os.environ.get("USER", ""), Path("/run/media") / os.environ.get("USER", ""),
    ]
    cards = []
    for base in bases:
        if not base.is_dir():
            continue
        for root in sorted(base.iterdir()):
            if str(root).upper() in exclude or not looks_like_card(root):
                continue
            try:
                usage = shutil.disk_usage(root)
            except OSError:
                continue
            cid = hashlib.sha1(f"{root.name}-{usage.total}".encode()).hexdigest()[:8].upper()
            cards.append(Card(id=cid, root=root, label=root.name, total=usage.total, free=usage.free))
    return cards


def list_cards(extra: Iterable[Path] = (), exclude: Iterable[Path] = ()) -> list[Card]:
    """Cards plugged in right now, plus any extra folders being treated like cards."""
    skip = set()
    for p in exclude:
        anchor = Path(p).anchor.upper()
        if anchor and anchor != "/":
            skip.add(anchor)
    cards = _windows_cards(skip) if os.name == "nt" else _posix_cards(skip)
    for p in extra:
        if Path(p).is_dir():
            cards.append(_simulated(Path(p)))
    return cards


def card_for_path(path: str | Path) -> Card:
    """A Card for a drive letter (E:) or any folder given on the command line."""
    text = str(path)
    if os.name == "nt" and re.fullmatch(r"[A-Za-z]:\\?", text):
        root = text[0].upper() + ":\\"
        info = volume_info(root)
        if info:
            label, serial, fs = info
            usage = shutil.disk_usage(root)
            return Card(id=f"{serial:08X}", root=Path(root), label=label or f"Card {root[0]}",
                        total=usage.total, free=usage.free, fs=fs)
        raise FileNotFoundError(f"Nothing is in drive {root}")
    p = Path(path)
    if not p.is_dir():
        raise FileNotFoundError(f"{p} isn't a folder or a card")
    return _simulated(p)


class CardWatcher(threading.Thread):
    """Polls for cards every second or so and reports arrivals and removals."""

    def __init__(
        self,
        on_insert: Callable[[Card], None],
        on_remove: Callable[[Card], None],
        extra: Callable[[], Iterable[Path]] = lambda: (),
        exclude: Callable[[], Iterable[Path]] = lambda: (),
        interval: float = 1.0,
    ):
        super().__init__(daemon=True, name="card-watcher")
        self.on_insert, self.on_remove = on_insert, on_remove
        self.extra, self.exclude = extra, exclude
        self.interval = interval
        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        known: dict[str, Card] = {}
        while not self._stop_event.is_set():
            try:
                current = {c.id: c for c in list_cards(list(self.extra()), list(self.exclude()))}
            except Exception as e:  # keep watching even if one poll goes wrong
                print(f"[offload] card check failed: {e}", file=sys.stderr)
                current = known
            for cid, card in current.items():
                if cid not in known:
                    self.on_insert(card)
            for cid, card in known.items():
                if cid not in current:
                    self.on_remove(card)
            known = current
            self._stop_event.wait(self.interval)
