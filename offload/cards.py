"""Notice when a camera card is plugged in or pulled out."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import string
import subprocess
import sys
import threading
import time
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

    _k32.CreateFileW.restype = wintypes.HANDLE
    _k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                 wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    _k32.DeviceIoControl.restype = wintypes.BOOL
    _k32.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                                     wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID]
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _INVALID_HANDLE = wintypes.HANDLE(-1).value
    _LOCK, _DISMOUNT = 0x00090018, 0x00090020  # FSCTL_LOCK_VOLUME, FSCTL_DISMOUNT_VOLUME
    _MEDIA_REMOVAL, _EJECT = 0x002D4804, 0x002D4808  # IOCTL_STORAGE_MEDIA_REMOVAL, _EJECT_MEDIA

    def _ioctl(handle, code: int, buf=None, size: int = 0) -> bool:
        out = wintypes.DWORD()
        return bool(_k32.DeviceIoControl(handle, code, buf, size, None, 0, ctypes.byref(out), None))

    def _eject_with_ioctls(letter: str) -> bool:
        """Lock, dismount and eject the volume, like Windows does. False if Windows says no."""
        handle = _k32.CreateFileW(f"\\\\.\\{letter}:", 0x80000000 | 0x40000000, 0x1 | 0x2, None, 3, 0, None)
        if handle in (None, _INVALID_HANDLE):
            return False
        try:
            for _ in range(8):  # something may be reading the card for a moment
                if _ioctl(handle, _LOCK):
                    break
                time.sleep(0.25)
            else:
                return False
            if not _ioctl(handle, _DISMOUNT):
                return False
            allow = ctypes.c_ubyte(0)
            _ioctl(handle, _MEDIA_REMOVAL, ctypes.byref(allow), 1)
            return _ioctl(handle, _EJECT)
        finally:
            _k32.CloseHandle(handle)

    def _eject_with_explorer(letter: str) -> None:
        """Ask Explorer to eject the drive: the same as right-click > Eject."""
        script = (
            f"$d = (New-Object -ComObject Shell.Application).Namespace(17).ParseName('{letter}:\\'); "
            "$v = $d.Verbs() | Where-Object { $_.Name -replace '&', '' -match '^(Eject|Auswerfen|Éjecter|Expulsar|Espulsione|Ejetar|Uitwerpen|Wysuń)$' } | Select-Object -First 1; "
            "if ($v) { $v.DoIt() } else { $d.InvokeVerb('Eject') }"
        )
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                       capture_output=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
else:
    def volume_info(root: str):
        return None


def _gone(root: Path, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if (volume_info(str(root)) if os.name == "nt" else None) is None and not looks_like_card(root):
            return True
        time.sleep(0.25)
    return False


def _device_of(root: Path) -> str:
    """The block device a Linux mount point comes from (/dev/sdb1), or "" if unknown."""
    try:
        for line in Path("/proc/mounts").read_text().splitlines():
            parts = line.split()
            if len(parts) > 1 and parts[1].replace("\\040", " ") == str(root):
                return parts[0] if parts[0].startswith("/dev/") else ""
    except OSError:
        pass
    return ""


def eject(card: Card) -> str | None:
    """Eject a card so it can be pulled out safely. Returns a problem to show, or None."""
    if card.simulated:
        return "This is a folder, not a card, so there's nothing to eject."
    root = Path(card.root)
    try:
        if os.name == "nt":
            letter = str(root)[0].upper()
            if _eject_with_ioctls(letter) and _gone(root, 4):
                return None
            _eject_with_explorer(letter)
            if _gone(root, 8):
                return None
        elif sys.platform == "darwin":
            r = subprocess.run(["diskutil", "eject", str(root)], capture_output=True, text=True, timeout=30)
            if r.returncode == 0:
                return None
        else:
            # Linux: gio is on most desktops and needs no password; umount works where a user may unmount.
            for cmd in (["gio", "mount", "--eject", str(root)], ["udisksctl", "unmount", "--block-device", _device_of(root)], ["umount", str(root)]):
                if not cmd[-1]:
                    continue
                try:
                    if subprocess.run(cmd, capture_output=True, text=True, timeout=30).returncode == 0 and _gone(root, 4):
                        return None
                except FileNotFoundError:
                    continue
            return "The card couldn't be ejected here. Eject it from your file manager."
    except (OSError, subprocess.SubprocessError):
        pass
    return "The card couldn't be ejected. Close any windows or apps using it and try again."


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


def list_cards(extra: Iterable[Path] = (), exclude: Iterable[Path] = (), real: bool = True) -> list[Card]:
    """Cards plugged in right now (unless `real` is off), plus extra folders treated like cards."""
    skip = set()
    for p in exclude:
        anchor = Path(p).anchor.upper()
        if anchor and anchor != "/":
            skip.add(anchor)
    cards = []
    if real:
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
        real: bool = True,
        misses: int = 3,
    ):
        super().__init__(daemon=True, name="card-watcher")
        self.on_insert, self.on_remove = on_insert, on_remove
        self.extra, self.exclude = extra, exclude
        self.interval = interval
        self.real = real
        # A busy card can miss one check (Windows is still reading it, or the reader hiccups).
        # Only call it removed after this many misses in a row, or it would "plug in" again and again.
        self.misses = max(1, misses)
        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        known: dict[str, Card] = {}
        missed: dict[str, int] = {}
        while not self._stop_event.is_set():
            try:
                current = {c.id: c for c in list_cards(list(self.extra()), list(self.exclude()), self.real)}
            except Exception as e:  # keep watching even if one poll goes wrong
                print(f"[offload] card check failed: {e}", file=sys.stderr)
                current = dict(known)
            for cid, card in current.items():
                missed.pop(cid, None)
                if cid not in known:
                    self.on_insert(card)
                known[cid] = card
            for cid in [c for c in known if c not in current]:
                missed[cid] = missed.get(cid, 0) + 1
                if missed[cid] >= self.misses:
                    del missed[cid]
                    self.on_remove(known.pop(cid))
            self._stop_event.wait(self.interval)
