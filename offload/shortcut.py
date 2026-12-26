"""Shortcuts to the app on the desktop and in the Start menu, with offload's own icon.

Windows makes shortcuts through COM: objects that any program can ask for by number. Python's
ctypes can call them, so this needs no extra packages.
"""
from __future__ import annotations

import ctypes
import os
import subprocess
from pathlib import Path

from . import startup
from .desktop import APP_ID, ICON


class _Guid(ctypes.Structure):
    _fields_ = [("data", ctypes.c_ubyte * 16)]


class _PropertyKey(ctypes.Structure):
    _fields_ = [("group", _Guid), ("number", ctypes.c_ulong)]


class _Text(ctypes.Structure):  # a PROPVARIANT that holds text
    _fields_ = [("kind", ctypes.c_ushort), ("unused", ctypes.c_ushort * 3),
                ("text", ctypes.c_wchar_p), ("more", ctypes.c_void_p)]


def _guid(text: str) -> _Guid:
    import uuid
    return _Guid.from_buffer_copy(uuid.UUID(text).bytes_le)


SHELL_LINK = "00021401-0000-0000-C000-000000000046"
I_SHELL_LINK = "000214F9-0000-0000-C000-000000000046"
I_PROPERTY_STORE = "886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"
I_PERSIST_FILE = "0000010B-0000-0000-C000-000000000046"
APP_ID_KEY = "9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"


def _call(obj, slot: int, *args) -> None:
    """Call a COM object's function by its place in its list of functions."""
    table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    kinds = [ctypes.c_void_p if hasattr(a, "_obj") else type(a) for a in args]
    ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *kinds)(table[slot])(obj, *args)


def _release(obj) -> None:
    if obj:
        table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(obj)


def write(path: Path, target: list[str]) -> None:
    """Make (or replace) one .lnk file that runs `target`."""
    text, number = ctypes.c_wchar_p, ctypes.c_int
    ole32 = ctypes.OleDLL("ole32")
    started = ctypes.windll.ole32.CoInitialize(None) >= 0
    link, store, file = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
    try:
        ole32.CoCreateInstance(ctypes.byref(_guid(SHELL_LINK)), None, 1, ctypes.byref(_guid(I_SHELL_LINK)), ctypes.byref(link))
        _call(link, 20, text(target[0]))  # SetPath
        _call(link, 11, text(subprocess.list2cmdline(target[1:])))  # SetArguments
        _call(link, 9, text(str(Path.home())))  # SetWorkingDirectory
        _call(link, 7, text("Back up your camera's cards"))  # SetDescription
        _call(link, 17, text(str(ICON)), number(0))  # SetIconLocation
        # The same name the window gives itself, so a pinned icon and the window share one button.
        _call(link, 0, ctypes.byref(_guid(I_PROPERTY_STORE)), ctypes.byref(store))
        _call(store, 6, ctypes.byref(_PropertyKey(_guid(APP_ID_KEY), 5)), ctypes.byref(_Text(kind=31, text=APP_ID)))
        _call(store, 7)  # Commit
        _call(link, 0, ctypes.byref(_guid(I_PERSIST_FILE)), ctypes.byref(file))
        _call(file, 6, text(str(path)), number(1))  # Save
    finally:
        for obj in (file, store, link):
            _release(obj)
        if started:
            ctypes.windll.ole32.CoUninitialize()


def _folder(number: int) -> Path:
    """Where Windows keeps one of its own folders: the desktop may be inside OneDrive."""
    buf = ctypes.create_unicode_buffer(260)
    ctypes.OleDLL("shell32").SHGetFolderPathW(None, number, None, 0, buf)
    return Path(buf.value)


def make(config: Path | None = None, folders: list[Path] | None = None) -> list[Path]:
    """Put an offload icon on the desktop and in the Start menu. Says where they are."""
    if os.name != "nt":
        raise ValueError("Shortcuts are only made on Windows.")
    made = []
    for folder in folders or [_folder(0x10), _folder(0x02)]:  # Desktop, Start menu > Programs
        path = folder / "offload.lnk"
        write(path, startup.way_in(config))
        made.append(path)
    return made
