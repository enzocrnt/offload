"""Where offload keeps its own files (settings, the card ledger)."""
from __future__ import annotations

import os
from pathlib import Path


def home() -> Path:
    """~/.offload, or $OFFLOAD_HOME when set (tests and the demo use their own)."""
    env = os.environ.get("OFFLOAD_HOME")
    path = Path(env) if env else Path.home() / ".offload"
    path.mkdir(parents=True, exist_ok=True)
    return path
