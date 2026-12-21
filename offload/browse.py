"""Browse this computer's drives and folders, for choosing where backups go."""
from __future__ import annotations

import os
import re
import shutil
import string
import sys
from pathlib import Path

from .cards import looks_like_card, volume_info

_HIDDEN = {"system volume information", "$recycle.bin", "$windows.~ws", "recovery", "config.msi", "msocache",
           "programdata", "windows", "program files", "program files (x86)", "perflogs", "appdata", "node_modules"}
_BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


def _usage(path: Path) -> tuple[int | None, int | None]:
    try:
        u = shutil.disk_usage(path)
        return u.free, u.total
    except OSError:
        return None, None


def _drives() -> list[dict]:
    out = []
    if os.name == "nt":
        from .cards import _drive_type, _k32

        system = (os.environ.get("SystemDrive") or "C:").upper().rstrip("\\") + "\\"
        mask = _k32.GetLogicalDrives()
        for i, letter in enumerate(string.ascii_uppercase):
            if not mask & (1 << i):
                continue
            root = f"{letter}:\\"
            kind = {2: "removable", 3: "fixed", 4: "network"}.get(_drive_type(root))
            info = volume_info(root) if kind else None
            if not kind or info is None:  # CD drives, empty card readers
                continue
            free, total = _usage(Path(root))
            label = info[0] or {"removable": "USB drive", "fixed": "Local Disk", "network": "Network drive"}[kind]
            out.append({"name": f"{label} ({letter}:)", "path": root, "kind": kind,
                        "free": free, "total": total, "system": root == system,
                        "card": looks_like_card(Path(root))})
    else:
        user = os.environ.get("USER", "")
        mac = sys.platform == "darwin"
        if not mac:  # On a Mac the main disk is already in /Volumes.
            free, total = _usage(Path("/"))
            out.append({"name": "This computer", "path": "/", "kind": "fixed", "free": free, "total": total,
                        "system": True, "card": False})
        bases = [Path("/Volumes")] if mac else [Path("/media") / user, Path("/run/media") / user, Path("/mnt")]
        for base in bases:
            if base.is_dir():
                for root in sorted(base.iterdir()):
                    try:
                        if not root.is_dir():
                            continue
                        system = root.resolve() == Path("/")  # "Macintosh HD" links to /
                    except OSError:
                        continue
                    free, total = _usage(root)
                    out.append({"name": root.name, "path": str(root), "kind": "fixed" if system else "removable",
                                "free": free, "total": total, "system": system,
                                "card": not system and looks_like_card(root)})
    return out


def places() -> dict:
    """Where to start looking: drives, plus a few folders everyone has."""
    home = Path.home()
    folders = []
    for name in ("Pictures", "Videos", "Desktop", "Documents"):
        p = home / name
        if p.is_dir():
            folders.append({"name": name, "path": str(p)})
    folders.append({"name": "Home", "path": str(home)})
    return {"drives": _drives(), "folders": folders}


def _crumbs(path: Path) -> list[dict]:
    crumbs = []
    for p in [*reversed(path.parents), path]:
        crumbs.append({"name": p.name or str(p).rstrip("\\/") or str(p), "path": str(p)})
    return crumbs


def listing(path: str) -> dict:
    """The folders inside `path`, for the folder picker."""
    p = Path(path).expanduser()
    if not p.is_absolute():
        raise ValueError("Pick a folder from the list.")
    if not p.is_dir():
        raise ValueError("That folder isn't there anymore.")
    folders = []
    try:
        with os.scandir(p) as it:
            for e in it:
                name = e.name
                if name.startswith((".", "$", "~")) or name.lower() in _HIDDEN:
                    continue
                try:
                    if e.is_dir():
                        folders.append({"name": name, "path": e.path})
                except OSError:
                    continue
    except PermissionError:
        raise ValueError("offload isn't allowed to look inside this folder.") from None
    folders.sort(key=lambda f: f["name"].lower())
    free, total = _usage(p)
    anchor = Path(p.anchor) if p.anchor else p
    return {
        "path": str(p), "name": p.name or str(p), "parent": str(p.parent) if p.parent != p else None,
        "crumbs": _crumbs(p), "folders": folders[:1000], "more": max(0, len(folders) - 1000),
        "free": free, "total": total, "on_card": looks_like_card(anchor),
    }


def make_folder(parent: str, name: str) -> str:
    """Create `name` inside `parent` and return its path."""
    name = name.strip()
    if not name or _BAD_NAME.search(name) or name.rstrip(". ") != name or name.lower().split(".")[0] in _RESERVED:
        raise ValueError("Use a folder name without / \\ : * ? \" < > | and not ending in a dot.")
    base = Path(parent)
    if not base.is_absolute() or not base.is_dir():
        raise ValueError("That folder isn't there anymore.")
    target = base / name
    try:
        target.mkdir()
    except FileExistsError:
        raise ValueError(f"There's already a folder called {name} here.") from None
    except OSError as e:
        raise ValueError(f"Couldn't create the folder: {e.strerror or e}") from None
    return str(target)
