"""Checksums used to prove a copy matches the card.

BLAKE2b is built into Python and hashes faster than SD cards can be read,
so it never slows the copy down. (Pro tools often use xxHash for the same job.)
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Callable

ALGO = "blake2b-128"
CHUNK = 4 * 1024 * 1024


def new():
    return hashlib.blake2b(digest_size=16)


def file_hash(path: Path, on_bytes: Callable[[int], None] | None = None, chunk: int = CHUNK) -> str:
    h = new()
    with open(path, "rb") as f:
        while block := f.read(chunk):
            h.update(block)
            if on_bytes:
                on_bytes(len(block))
    return h.hexdigest()
