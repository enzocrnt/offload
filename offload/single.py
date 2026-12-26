"""One offload at a time: a second start wakes the first one up instead of running beside it.

Two copies would both notice the same card and both start copying it. The first one holds a
lock on a small file, which the system lets go of even if offload crashes.
"""
from __future__ import annotations

import http.client
import json
import os
import time

from .paths import home

STUCK = "offload is already running but isn't answering. Quit it (or restart your computer) and try again."


class Claim:
    """Holds the lock. Keep it for as long as offload runs."""

    def __init__(self, file) -> None:
        self._file = file
        self._info = home() / "running.json"

    def tell(self, port: int) -> None:
        """Say where the dashboard is, for the next start to find."""
        self._info.write_text(json.dumps({"port": port, "pid": os.getpid()}), encoding="utf-8")

    def release(self) -> None:
        try:
            self._info.unlink()
        except OSError:
            pass
        self._file.close()


def claim() -> Claim | None:
    """The lock, or None when another offload has it."""
    file = open(home() / "running.lock", "a+b")
    try:
        if os.name == "nt":
            import msvcrt
            file.seek(0)
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        file.close()
        return None
    return Claim(file)


def _wake() -> dict | None:
    """Ask the running offload to show itself. {"port", "shown"}, or None if it didn't answer."""
    try:
        info = json.loads((home() / "running.json").read_text(encoding="utf-8"))
        port, pid = int(info["port"]), int(info["pid"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if os.name == "nt":  # Windows only lets the program just started hand over "being in front"
        import ctypes
        ctypes.windll.user32.AllowSetForegroundWindow(pid)
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("POST", "/api/show", b"{}", {"Content-Type": "application/json"})
        reply = json.loads(conn.getresponse().read())
        return {"port": port, "shown": bool(reply["shown"])}
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
        return None
    finally:
        conn.close()


def claim_or_wake(patience: float = 10) -> tuple[Claim | None, dict | None]:
    """(claim, None) when this is the only offload, (None, answer) when another one is running,
    and (None, None) when another one is running but stuck. Waits a little for one that is just
    starting or just quitting."""
    end = time.monotonic() + patience
    while True:
        mine = claim()
        if mine:
            return mine, None
        answer = _wake()
        if answer or time.monotonic() > end:
            return None, answer
        time.sleep(0.25)
