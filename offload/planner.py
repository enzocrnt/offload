"""Decide where each file goes and what it's called, from the naming templates."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath

from .media import MediaFile

_INVALID = re.compile(r'[<>:"\\|?*\x00-\x1f]')


def clean(part: str) -> str:
    """Make one path piece safe on Windows, and tidy what empty placeholders leave behind."""
    part = _INVALID.sub("-", part)
    part = re.sub(r"\s+", " ", part)
    part = re.sub(r"([_-])[_-]+", r"\1", part)
    return part.strip(" ._-")


@dataclass
class PlanItem:
    src: MediaFile
    rel: PurePosixPath  # where it goes, relative to each destination folder


class Renderer:
    def __init__(self, folder: str, file: str, day_starts_at: int = 4, shoot: str = "", card: str = ""):
        self.folder = folder
        self.file = file
        self.day_starts_at = day_starts_at
        self.shoot = shoot.strip()
        self.card = card

    def values(self, f: MediaFile) -> dict:
        taken = f.taken or datetime.fromtimestamp(f.mtime)
        return {
            "date": taken,
            "day": taken - timedelta(hours=self.day_starts_at),
            "shoot": self.shoot,
            "camera": f.camera or "",
            "kind": f.kind or "other",
            "original": Path(f.rel).stem,
            "card": self.card,
            "ext": f.ext,
        }

    def relpath(self, f: MediaFile) -> PurePosixPath:
        values = self.values(f)
        try:
            folder = self.folder.format_map(values)
            name = self.file.format_map(values)
        except KeyError as e:
            raise ValueError(f"Unknown placeholder {{{e.args[0]}}} in a naming template") from None
        except (ValueError, IndexError) as e:
            raise ValueError(f"Naming template problem: {e}") from None
        parts = [p for p in (clean(x) for x in re.split(r"[\\/]", folder)) if p]
        name = clean(name) or clean(Path(f.rel).stem) or "file"
        return PurePosixPath(*parts, name + Path(f.rel).suffix)


def plan(files: list[MediaFile], renderer: Renderer) -> list[PlanItem]:
    items: list[PlanItem] = []
    used: dict[str, MediaFile] = {}
    for f in files:
        rel = renderer.relpath(f)
        n = 2
        while str(rel).lower() in used:
            base = renderer.relpath(f)
            rel = base.with_name(f"{base.stem}_{n}{base.suffix}")
            n += 1
        used[str(rel).lower()] = f
        items.append(PlanItem(src=f, rel=rel))
    return items
