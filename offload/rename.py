"""Rename a shoot after it was copied: move the files to the folder (and names) the new
shoot name gives, on every backup drive, and update the ledger to match.

Only this card's files that sit where the offload put them are moved. Nothing is ever
overwritten, and only folders left empty are removed.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from .copier import unique_path
from .ledger import Ledger
from .planner import Renderer, plan


class RenameError(Exception):
    """A reason the shoot can't be renamed, worth showing as-is."""


def _remove_empty(folder: Path, stop: Path) -> None:
    """Remove `folder` and its parents while they're empty, never `stop` or above."""
    folder, stop = Path(folder), Path(stop)
    while folder != stop and folder.is_relative_to(stop):
        try:
            os.rmdir(folder)  # only succeeds when empty
        except OSError:
            return
        folder = folder.parent


def rename_shoot(job, new_shoot: str) -> dict:
    """Rename `job`'s shoot. Returns {"moved": files moved, "drives": drives touched}."""
    if not getattr(job, "items", None) or not getattr(job, "used", None):
        raise RenameError("Nothing was copied in this offload, so there's nothing to rename.")
    new_shoot = new_shoot.strip()
    renderer = Renderer.from_config(job.cfg, new_shoot, job.card.label)
    new_items = plan([i.src for i in job.items], renderer)
    if all(a.rel == b.rel for a, b in zip(job.items, new_items)):
        if new_shoot == job.shoot:
            return {"moved": 0, "drives": 0}
        raise RenameError("Your folder and file names don't use the shoot name, so there's nothing to rename.")

    ledger = Ledger(job.card.id, job.card.label)
    moved: dict[str, str] = {}
    drives: set[str] = set()
    emptied: set[tuple[Path, Path]] = set()
    for old, new in zip(job.items, new_items):
        entry = ledger.data["files"].get(old.src.rel)
        if not entry:
            continue
        for dest in job.used:
            old_final, new_final = dest.path / old.rel, dest.path / new.rel
            for copy in list(entry.get("copies", {})):
                p = Path(copy)
                if p.parent != old_final.parent or not p.exists():
                    continue  # not where this offload put it: leave it alone
                target = new_final.parent / (new_final.name if p.name == old_final.name else p.name)
                if target == p:
                    continue
                if target.exists():
                    try:
                        if os.path.samefile(p, target):  # only the letter case changed
                            continue
                    except OSError:
                        pass
                    target = unique_path(target)
                target.parent.mkdir(parents=True, exist_ok=True)
                os.rename(p, target)
                entry["copies"][str(target)] = entry["copies"].pop(copy)
                moved[copy] = str(target)
                drives.add(dest.name)
                emptied.add((p.parent, dest.path))
    ledger.save()
    for folder, root in sorted(emptied, key=lambda x: -len(x[0].parts)):
        _remove_empty(folder, root)

    job.shoot, job.items = new_shoot, new_items
    if job.open_path:
        job.open_path = job._shoot_folder(job.used[0], new_items)
    _update_reports(job, moved)
    return {"moved": len(moved), "drives": len(drives)}


def _update_reports(job, moved: dict[str, str]) -> None:
    """Point the receipts on each drive at the new places."""
    for dest in job.used:
        report = dest.path / ".offload" / "reports" / f"{job.id}.json"
        try:
            data = json.loads(report.read_text(encoding="utf-8"))
            data["shoot"] = job.shoot
            for f in data.get("files", []):
                f["copy"] = moved.get(f.get("copy"), f.get("copy"))
            report.write_text(json.dumps(data, indent=1), encoding="utf-8")
        except (OSError, ValueError):
            continue
