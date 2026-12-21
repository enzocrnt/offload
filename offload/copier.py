"""Copy one file from the card to several drives at once, then prove every copy matches.

The card is read only once: each block goes to every destination while it is hashed.
Each copy is written to a temporary ".offload-part" file, flushed to disk, read back
and hashed. Only a copy whose checksum matches the card gets its real name, so a
file with its final name is always a complete, checked copy.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import hashing

PART = ".offload-part"

# (kind, bytes, destination index): "read" from the card (index None),
# "write" to one destination, "verify" reading one copy back.
Progress = Callable[[str, int, "int | None"], None]


class Cancelled(Exception):
    pass


@dataclass
class DestResult:
    final: Path
    ok: bool = False
    status: str = ""  # copied | already-there | failed
    error: str | None = None


@dataclass
class CopyResult:
    hash: str
    dests: list[DestResult]


def unique_path(p: Path) -> Path:
    n = 2
    while True:
        candidate = p.with_name(f"{p.stem}_{n}{p.suffix}")
        if not candidate.exists():
            return candidate
        n += 1


def _remove(p: Path) -> None:
    try:
        p.unlink()
    except OSError:
        pass


def _why(e: OSError) -> str:
    return e.strerror or str(e)


def copy_verified(
    src: Path,
    finals: list[Path],
    on_progress: Progress | None = None,
    cancel: Callable[[], bool] | None = None,
    max_bytes_per_s: float = 0,
) -> CopyResult:
    st = os.stat(src)
    results = [DestResult(final=Path(p)) for p in finals]
    existing: dict[int, str] = {}
    handles: list[tuple[int, Path, object]] = []

    for i, r in enumerate(results):
        try:
            r.final.parent.mkdir(parents=True, exist_ok=True)
            if r.final.exists():
                if r.final.stat().st_size == st.st_size:
                    existing[i] = hashing.file_hash(r.final)  # maybe it's already there
                else:
                    r.final = unique_path(r.final)
            part = r.final.with_name(r.final.name + PART)
            handles.append((i, part, open(part, "wb")))
        except OSError as e:
            r.status, r.error = "failed", _why(e)

    def close_all(delete: bool) -> None:
        for _, part, fh in handles:
            try:
                fh.close()
            except OSError:
                pass
            if delete:
                _remove(part)

    chunk = 1024 * 1024 if max_bytes_per_s else hashing.CHUNK
    h = hashing.new()
    done = 0
    t0 = time.monotonic()
    try:
        with open(src, "rb") as f:
            while True:
                if cancel and cancel():
                    raise Cancelled()
                block = f.read(chunk)
                if not block:
                    break
                h.update(block)
                if on_progress:
                    on_progress("read", len(block), None)
                for i, _, fh in handles:
                    r = results[i]
                    if r.error:
                        continue
                    try:
                        fh.write(block)
                    except OSError as e:
                        r.status, r.error = "failed", _why(e)
                        continue
                    if on_progress:
                        on_progress("write", len(block), i)
                done += len(block)
                if max_bytes_per_s:
                    wait = done / max_bytes_per_s - (time.monotonic() - t0)
                    if wait > 0:
                        time.sleep(wait)
    except BaseException:
        close_all(delete=True)  # never leave half-written files behind
        raise

    digest = h.hexdigest()
    for i, part, fh in handles:
        r = results[i]
        try:
            if not r.error:
                fh.flush()
                os.fsync(fh.fileno())
        except OSError as e:
            r.status, r.error = "failed", _why(e)
        finally:
            fh.close()

    for i, part, _ in handles:
        r = results[i]
        if r.error:
            _remove(part)
            continue
        if existing.get(i) == digest:
            _remove(part)
            r.ok, r.status = True, "already-there"
            continue
        try:
            if i in existing:  # same size, different photo: keep both
                r.final = unique_path(r.final)
            report = (lambda n, i=i: on_progress("verify", n, i)) if on_progress else None
            if hashing.file_hash(part, on_bytes=report) != digest:
                _remove(part)
                r.status, r.error = "failed", "The copy didn't match the card (checksum mismatch)"
                continue
            os.replace(part, r.final)
            os.utime(r.final, (st.st_atime, st.st_mtime))
            r.ok, r.status = True, "copied"
        except OSError as e:
            _remove(part)
            r.status, r.error = "failed", _why(e)

    return CopyResult(hash=digest, dests=results)
