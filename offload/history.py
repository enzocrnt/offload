"""What happened: past offloads and the activity feed, kept as JSON lines on disk."""
from __future__ import annotations

import json
import threading
import time
from collections import deque
from pathlib import Path


class JsonLog:
    """An append-only list of dicts in a .jsonl file. Keeps the newest `keep` in memory."""

    def __init__(self, path: Path, keep: int = 500):
        self.path = Path(path)
        self.keep = keep
        self.items: deque[dict] = deque(maxlen=keep)
        self.lock = threading.Lock()
        self.seq = 0
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except OSError:
            lines = []
        good: list[dict] = []
        for line in reversed(lines):  # newest first, until we have enough
            if len(good) == keep:
                break
            try:
                good.append(json.loads(line))
            except ValueError:  # a half-written last line after a crash
                continue
        self.items.extend(reversed(good))
        if len(lines) > keep * 2:
            self._rewrite()
        self.seq = max((i.get("seq", 0) for i in self.items), default=0)

    def add(self, item: dict) -> dict:
        with self.lock:
            self.seq += 1
            item = {"seq": self.seq, "t": time.time(), **item}
            self.items.append(item)
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(item, default=str) + "\n")
            except OSError:
                pass  # the feed still works in memory
            return item

    def update(self, key: str, value, changes: dict) -> bool:
        """Change the item whose `key` is `value` (for example a renamed shoot)."""
        with self.lock:
            for item in self.items:
                if item.get(key) == value:
                    item.update(changes)
                    self._rewrite()
                    return True
        return False

    def newest(self, limit: int | None = None) -> list[dict]:
        with self.lock:
            items = list(self.items)
        items.reverse()
        return items[:limit] if limit else items

    def _rewrite(self) -> None:
        tmp = self.path.with_name(self.path.name + ".tmp")
        try:
            tmp.write_text("".join(json.dumps(i, default=str) + "\n" for i in self.items), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass
