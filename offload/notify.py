"""Phone notifications through ntfy (https://ntfy.sh), a free push service with an app."""
from __future__ import annotations

import json
import urllib.request

from .config import Config


def send(cfg: Config, title: str, message: str, tags: list[str] | None = None, priority: int = 3,
         click: str | None = None) -> bool:
    """Send a push to the configured ntfy topic. Returns False when off or unreachable."""
    if not cfg.ntfy_topic:
        return False
    payload = {"topic": cfg.ntfy_topic, "title": title, "message": message,
               "tags": tags or [], "priority": priority}
    if click:
        payload["click"] = click  # tapping the alert opens this link
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        cfg.ntfy_server.rstrip("/") + "/", data=body,
        headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=6) as resp:
            return 200 <= resp.status < 300
    except OSError:
        return False
