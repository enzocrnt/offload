"""Settings: where copies go, how files are named, and when a card counts as safe."""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .paths import home

DEFAULT_FOLDER = "{day:%Y}/{day:%Y-%m-%d}_{shoot}/{kind}"
DEFAULT_FILE = "{date:%Y%m%d-%H%M%S}_{camera}_{original}"
# What {kind} becomes. An empty name means "no folder for this kind".
DEFAULT_KIND_FOLDERS = {"photos": "Photos", "raw": "RAW", "videos": "Videos", "audio": "Audio"}


@dataclass
class Destination:
    name: str
    path: Path
    enabled: bool = True  # off: kept in settings, but nothing is copied there


@dataclass
class Config:
    destinations: list[Destination] = field(default_factory=list)
    folder: str = DEFAULT_FOLDER
    file: str = DEFAULT_FILE
    day_starts_at: int = 4
    kind_folders: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_KIND_FOLDERS))
    # Put RAW files (and their sidecars) in their own {kind} folder instead of with the JPGs.
    separate_raw: bool = False
    # Checked copies each file needs before the card is safe to format. One backup folder is
    # the simple start; adding a second drive in Settings makes it two.
    min_copies: int = 1
    # Two folders on the same physical drive only count as one copy.
    separate_drives: bool = True
    auto_start: bool = True
    # Eject the card as soon as it's safe to format, so it can just be pulled out.
    auto_eject: bool = False
    ntfy_topic: str = ""
    ntfy_server: str = "https://ntfy.sh"
    # Sharing to Google Drive. Photos: "small" (2048 px copies without location), "full"
    # (the JPGs as they are) or "none". The choices made in the share window are kept here.
    share_photos: str = "small"
    share_videos: bool = False
    share_raw: bool = False
    share_auto: bool = False  # upload on its own after every backup
    share_folder: str = "offload"  # the folder in your Drive that shared shoots go in
    google_client_id: str = ""
    google_client_secret: str = ""
    extra_paths: list[Path] = field(default_factory=list)
    port: int = 8765
    # Demo only: slow reads down so a fake card on a fast SSD behaves like a real one.
    demo_read_speed: float = 0.0
    path: Path | None = None


def find(explicit: str | None = None) -> Path:
    """The settings file to use: --config, ./offload.toml, else ~/.offload/offload.toml."""
    if explicit:
        return Path(explicit).expanduser()
    local = Path.cwd() / "offload.toml"
    if local.exists():
        return local
    return home() / "offload.toml"


def _resolve(base: Path, value: str) -> Path:
    p = Path(value).expanduser()
    return p if p.is_absolute() else (base / p)


def load(path: Path) -> Config:
    cfg = Config(path=path)
    if not path.exists():
        return cfg
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    base = path.parent

    dests = data.get("destinations", {})
    if isinstance(dests, dict):
        cfg.destinations = [Destination(str(k), _resolve(base, str(v))) for k, v in dests.items()]
    else:
        cfg.destinations = [
            Destination(str(d.get("name") or f"Drive {i + 1}"), _resolve(base, str(d["path"])),
                        bool(d.get("enabled", True)))
            for i, d in enumerate(dests)
        ]

    naming = data.get("naming", {})
    cfg.folder = str(naming.get("folder", cfg.folder))
    cfg.file = str(naming.get("file", cfg.file))
    cfg.day_starts_at = int(naming.get("day_starts_at", cfg.day_starts_at))
    cfg.separate_raw = bool(naming.get("separate_raw", cfg.separate_raw))
    kinds = naming.get("kind_folders", {})
    cfg.kind_folders.update({k: str(v) for k, v in kinds.items() if k in DEFAULT_KIND_FOLDERS})

    safety = data.get("safety", {})
    cfg.min_copies = int(safety.get("min_copies", cfg.min_copies))
    cfg.separate_drives = bool(safety.get("separate_drives", cfg.separate_drives))

    watch = data.get("watch", {})
    cfg.auto_start = bool(watch.get("auto_start", cfg.auto_start))
    cfg.auto_eject = bool(watch.get("auto_eject", cfg.auto_eject))
    cfg.extra_paths = [_resolve(base, str(p)) for p in watch.get("extra_paths", [])]

    notify = data.get("notify", {})
    cfg.ntfy_topic = str(notify.get("ntfy_topic", ""))
    cfg.ntfy_server = str(notify.get("ntfy_server", cfg.ntfy_server))

    share = data.get("share", {})
    if share.get("photos") in ("small", "full", "none"):
        cfg.share_photos = share["photos"]
    cfg.share_videos = bool(share.get("videos", cfg.share_videos))
    cfg.share_raw = bool(share.get("raw", cfg.share_raw))
    cfg.share_auto = bool(share.get("auto", cfg.share_auto))
    cfg.share_folder = str(share.get("folder", cfg.share_folder)).strip() or "offload"
    google = data.get("google", {})
    cfg.google_client_id = str(google.get("client_id", ""))
    cfg.google_client_secret = str(google.get("client_secret", ""))

    cfg.port = int(data.get("dashboard", {}).get("port", cfg.port))
    cfg.demo_read_speed = float(data.get("demo", {}).get("read_mb_per_s", 0))
    return cfg


def _str(s: str) -> str:
    """A TOML string. Literal strings keep Windows backslashes readable."""
    if "'" not in s and "\n" not in s:
        return f"'{s}'"
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def dumps(cfg: Config) -> str:
    out = [
        "# offload settings. Edit this file or use Settings in the dashboard.",
        "",
        "# Every file is copied to each of these folders, then checked against the card.",
        *[line for d in cfg.destinations for line in (
            "[[destinations]]",
            f"name = {_str(d.name)}",
            f"path = {_str(str(d.path))}",
            f"enabled = {'true' if d.enabled else 'false'}",
            "",
        )],
        "[naming]",
        "# {date} capture time, {day} shoot day, {shoot}, {camera}, {kind}, {original}, {seq}, {card}",
        f"folder = {_str(cfg.folder)}",
        f"file = {_str(cfg.file)}",
        "# Photos taken before this hour count as the day before, so late events stay together.",
        f"day_starts_at = {cfg.day_starts_at}",
        "# Give RAW files their own folder next to the JPGs.",
        f"separate_raw = {'true' if cfg.separate_raw else 'false'}",
        "",
        "# What {kind} turns into. Leave a name empty to skip that folder.",
        "[naming.kind_folders]",
        *[f"{k} = {_str(v)}" for k, v in cfg.kind_folders.items()],
        "",
        "[safety]",
        "# Checked copies needed before a card is safe to format.",
        f"min_copies = {cfg.min_copies}",
        "# Only count copies on different physical drives.",
        f"separate_drives = {'true' if cfg.separate_drives else 'false'}",
        "",
        "[watch]",
        "# Start copying as soon as a card is plugged in.",
        f"auto_start = {'true' if cfg.auto_start else 'false'}",
        "# Eject the card when it's safe to format.",
        f"auto_eject = {'true' if cfg.auto_eject else 'false'}",
        "# Extra folders to treat like cards (handy for testing without a card reader).",
        "extra_paths = [" + ", ".join(_str(str(p)) for p in cfg.extra_paths) + "]",
        "",
        "[notify]",
        "# Phone alerts with the free ntfy app. Pick a hard-to-guess topic name.",
        f"ntfy_topic = {_str(cfg.ntfy_topic)}",
        f"ntfy_server = {_str(cfg.ntfy_server)}",
        "",
        "[share]",
        "# Google Drive. photos: 'small' (2048 px, no location), 'full' or 'none'.",
        f"photos = {_str(cfg.share_photos)}",
        f"videos = {'true' if cfg.share_videos else 'false'}",
        f"raw = {'true' if cfg.share_raw else 'false'}",
        "# Upload on its own after every backup.",
        f"auto = {'true' if cfg.share_auto else 'false'}",
        "# The folder in your Drive that shared shoots go in.",
        f"folder = {_str(cfg.share_folder)}",
        "",
        "[dashboard]",
        f"port = {cfg.port}",
    ]
    if cfg.google_client_id:
        out += ["", "# Your own Google sign-in key (a Desktop app client from console.cloud.google.com).",
                "[google]", f"client_id = {_str(cfg.google_client_id)}",
                f"client_secret = {_str(cfg.google_client_secret)}"]
    if cfg.demo_read_speed:
        out += ["", "[demo]", f"read_mb_per_s = {cfg.demo_read_speed}"]
    return "\n".join(out) + "\n"


def save(cfg: Config, path: Path | None = None) -> Path:
    path = path or cfg.path or home() / "offload.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(dumps(cfg), encoding="utf-8")
    tmp.replace(path)
    cfg.path = path
    return path
