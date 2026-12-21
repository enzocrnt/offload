"""The ledger remembers, per card, which files have checked copies and where.

That's what lets offload say "safe to format": every file on the card has enough
checked copies that still exist, on enough different drives.
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime
from pathlib import Path

from . import hashing
from .config import Destination
from .media import MediaFile, scan_card
from .media import stats as media_stats
from .paths import home


class Ledger:
    def __init__(self, card_id: str, label: str = "", folder: Path | None = None):
        safe_id = re.sub(r"[^A-Za-z0-9_-]", "_", card_id)
        self.path = (folder or home() / "cards") / f"{safe_id}.json"
        self.data: dict = {"card_id": card_id, "label": label, "files": {}}
        if self.path.exists():
            try:
                self.data = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self.path.replace(self.path.with_suffix(".broken.json"))
        self.data["label"] = label or self.data.get("label", "")
        self._last_save = 0.0

    def _entry(self, f: MediaFile) -> dict | None:
        e = self.data["files"].get(f.rel)
        if not e or e.get("size") != f.size or abs(e.get("mtime", 0) - f.mtime) > 2:
            return None  # unknown, or the file on the card changed since
        return e

    def good_copies(self, f: MediaFile) -> list[dict]:
        """Recorded copies that still exist and are the right size."""
        e = self._entry(f)
        if not e:
            return []
        good = []
        for path, c in e.get("copies", {}).items():
            try:
                st = os.stat(path)
            except OSError:
                continue
            if st.st_size == f.size:
                good.append({"path": path, "dest": c.get("dest", ""), "dev": st.st_dev})
        return good

    def copy_count(self, f: MediaFile, separate_drives: bool = True) -> int:
        good = self.good_copies(f)
        return len({c["dev"] if separate_drives else c["dest"] for c in good})

    def dests_with_copy(self, f: MediaFile, dests: list[Destination]) -> set[str]:
        have = set()
        for c in self.good_copies(f):
            p = Path(c["path"])
            for d in dests:
                if p.is_relative_to(d.path):
                    have.add(d.name)
        return have

    def record(self, f: MediaFile, digest: str, copies: list[tuple[str, Path]]) -> None:
        e = self._entry(f)
        if e is None or e.get("hash") != digest:
            e = {"size": f.size, "mtime": f.mtime, "hash": digest, "algo": hashing.ALGO, "copies": {}}
            self.data["files"][f.rel] = e
        now = datetime.now().isoformat(timespec="seconds")
        for dest_name, path in copies:
            e["copies"][str(path)] = {"dest": dest_name, "verified": now}
        self.data["last_offload"] = now
        self.save(throttle=True)

    def save(self, throttle: bool = False) -> None:
        if throttle and time.monotonic() - self._last_save < 3:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(self.data, indent=1), encoding="utf-8")
        tmp.replace(self.path)
        self._last_save = time.monotonic()


def card_status(root: Path, ledger: Ledger, min_copies: int, separate_drives: bool = True) -> dict:
    """Is it safe to format this card? Looks at what's on the card right now."""
    scan = scan_card(root, read_meta=False)
    missing = [f for f in scan.files if ledger.copy_count(f, separate_drives) < min_copies]
    total = len(scan.files)
    photos = [f for f in scan.files if f.kind == "photos" and not f.is_sidecar]
    cover = max((f for f in photos if not f.is_raw), key=lambda f: f.mtime, default=None) \
        or max(photos, key=lambda f: f.mtime, default=None)
    return {
        "safe": total > 0 and not missing,
        "empty": total == 0,
        "total": total,
        "bytes": scan.total_bytes,
        "backed_up": total - len(missing),
        "missing_count": len(missing),
        "missing_bytes": sum(f.size for f in missing),
        "missing": [f.rel for f in missing[:20]],
        "skipped_count": len(scan.skipped),
        "skipped": scan.skipped[:20],
        "min_copies": min_copies,
        "checked_at": time.time(),
        "stats": media_stats(scan.files),
        # The newest photo, for the dashboard's preview of the card.
        "cover": {"rel": cover.rel, "size": cover.size, "mtime": cover.mtime, "ext": cover.ext} if cover else None,
    }
