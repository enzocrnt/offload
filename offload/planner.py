"""Decide where each file goes and what it's called, from the naming templates."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath

from .config import DEFAULT_KIND_FOLDERS, Config
from .media import MediaFile, pair_key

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
    def __init__(self, folder: str, file: str, day_starts_at: int = 4, shoot: str = "", card: str = "",
                 kind_folders: dict[str, str] | None = None, separate_raw: bool = False):
        self.folder = folder
        self.file = file
        self.day_starts_at = day_starts_at
        self.shoot = shoot.strip()
        self.card = card
        self.kind_folders = {**DEFAULT_KIND_FOLDERS, **(kind_folders or {})}
        self.separate_raw = separate_raw

    @classmethod
    def from_config(cls, cfg: Config, shoot: str = "", card: str = "") -> "Renderer":
        return cls(cfg.folder, cfg.file, cfg.day_starts_at, shoot, card, cfg.kind_folders, cfg.separate_raw)

    def kind(self, f: MediaFile) -> str:
        key = f.kind or "other"
        if self.separate_raw and (f.is_raw or f.with_raw):
            key = "raw"
        return self.kind_folders.get(key, key.title())

    def values(self, f: MediaFile, seq: int = 1) -> dict:
        taken = f.taken or datetime.fromtimestamp(f.mtime)
        return {
            "date": taken,
            "day": taken - timedelta(hours=self.day_starts_at),
            "shoot": self.shoot,
            "camera": f.camera or "",
            "kind": self.kind(f),
            "original": Path(f.rel).stem,
            "card": self.card,
            "ext": f.ext,
            "seq": seq,
        }

    def relpath(self, f: MediaFile, seq: int = 1) -> PurePosixPath:
        values = self.values(f, seq)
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


def numbers(files: list[MediaFile]) -> dict[str, int]:
    """{seq} for each shot, in the order they were taken. A JPG + RAW pair shares a number."""
    first: dict[str, float] = {}
    for f in files:
        key = pair_key(f)
        when = (f.taken or datetime.fromtimestamp(f.mtime)).timestamp()
        if not f.is_sidecar or key not in first:
            first[key] = min(first.get(key, when), when)
    return {key: i for i, key in enumerate(sorted(first, key=lambda k: (first[k], k)), 1)}


def plan(files: list[MediaFile], renderer: Renderer) -> list[PlanItem]:
    items: list[PlanItem] = []
    used: dict[str, MediaFile] = {}
    seq = numbers(files)
    for f in files:
        n_seq = seq[pair_key(f)]
        rel = renderer.relpath(f, n_seq)
        n = 2
        while str(rel).lower() in used:
            base = renderer.relpath(f, n_seq)
            rel = base.with_name(f"{base.stem}_{n}{base.suffix}")
            n += 1
        used[str(rel).lower()] = f
        items.append(PlanItem(src=f, rel=rel))
    return items
