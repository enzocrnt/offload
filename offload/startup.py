"""Start with Windows: one line in the registry's "Run" list, which Windows reads at sign-in.

It's per user, so it needs no administrator, and it shows in Task Manager's Startup tab.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

from .paths import home

NAME = "offload"
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
# Turning an app off in Task Manager leaves the Run list alone and makes a note here instead.
APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"


def supported() -> bool:
    return os.name == "nt"


def way_in(config: Path | None = None, *options: str) -> list[str]:
    """How to open the app from anywhere, with the settings used now."""
    if getattr(sys, "frozen", False):  # offload.exe
        parts = [sys.executable]
    else:  # pythonw is Python without a console window
        quiet = Path(sys.executable).with_name("pythonw.exe")
        parts = [str(quiet if quiet.exists() else sys.executable), str(Path(__file__).with_name("start.pyw"))]
    parts += options
    # Windows starts it from another folder, so a settings file found "here" has to be named.
    if config and config.resolve() != (home() / "offload.toml").resolve():
        parts += ["--config", str(config.resolve())]
    return parts


def command(config: Path | None = None) -> str:
    """What Windows should run at sign-in: offload, waiting by the clock."""
    return subprocess.list2cmdline(way_in(config, "--hidden"))


def _read(key: str):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            return winreg.QueryValueEx(k, NAME)[0]
    except OSError:
        return None


def _remove(key: str) -> None:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, NAME)
    except FileNotFoundError:
        pass  # it wasn't there


def is_on() -> bool:
    """Will Windows start offload at the next sign-in?"""
    if not _read(RUN):
        return False
    note = _read(APPROVED)  # its first byte is odd when Task Manager turned the app off
    return not (isinstance(note, bytes) and note and note[0] & 1)


def turn(on: bool, config: Path | None = None) -> None:
    import winreg
    try:
        if on:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN) as k:
                winreg.SetValueEx(k, NAME, 0, winreg.REG_SZ, command(config))
        else:
            _remove(RUN)
        _remove(APPROVED)
    except OSError as e:
        raise ValueError(f"Windows didn't allow that change: {e.strerror or e}") from e


def repair(config: Path | None = None) -> None:
    """If offload (or its settings file) moved since the switch was turned on, point Windows at it again."""
    line = _read(RUN)
    if not line:
        return
    paths = [a or b for a, b in re.findall(r'"([^"]+)"|(\S+)', line)]
    if any(not Path(p).exists() for p in paths if Path(p).is_absolute()):
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN, 0, winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, NAME, 0, winreg.REG_SZ, command(config))
        except OSError:
            pass  # it can be turned on again in Settings
