"""Command line: `python -m offload` opens the dashboard; other commands work without it."""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import time
from pathlib import Path

from . import __version__
from . import config as config_mod
from .cards import card_for_path, list_cards
from .config import Config, Destination
from .job import Job, human_bytes
from .ledger import Ledger, card_status


def _say(text: str = "") -> None:
    print(text, flush=True)


def _progress_printer():
    last = [0.0]
    width = max(40, min(shutil.get_terminal_size((100, 20)).columns, 120) - 1)

    def show(job: Job) -> None:
        now = time.monotonic()
        if job.state in ("scanning", "copying") and now - last[0] < 0.25:
            return
        last[0] = now
        s = job.snapshot()
        if s["state"] == "scanning":
            line = f"Reading the card  {s['scan_done']}/{s['scan_total']}" if s["scan_total"] else "Reading the card"
        elif s["state"] == "copying":
            speed = f"{human_bytes(s['speed'])}/s" if s["speed"] else ""
            eta = f"{int(s['eta'] // 60)}m{int(s['eta'] % 60):02d}s left" if s["eta"] else ""
            line = f"{s['percent']:5.1f}%  {s['files_done']}/{s['files_total']} files  {speed}  {eta}  {s['current']}"
        else:
            return
        sys.stdout.write("\r" + line[:width].ljust(width))
        sys.stdout.flush()

    return show


def _load(args) -> Config:
    path = config_mod.find(args.config)
    return config_mod.load(path)


def cmd_run(args) -> int:
    cfg = _load(args)
    if args.dest:
        cfg.destinations = [Destination(f"Drive {i + 1}", Path(p)) for i, p in enumerate(args.dest)]
        cfg.min_copies = len(cfg.destinations)  # every folder named here gets a checked copy
    if not cfg.destinations:
        _say("Where should copies go? Pass --dest, or run: python -m offload init --dest D:\\Photos")
        return 2
    if args.min_copies:
        cfg.min_copies = args.min_copies
    try:
        card = card_for_path(args.source)
    except FileNotFoundError as e:
        _say(str(e))
        return 2
    _say(f"Offloading {card.label} ({card.root}) to " + ", ".join(f"{d.name} [{d.path}]" for d in cfg.destinations))
    job = Job(card, cfg, args.shoot).run(_progress_printer())
    sys.stdout.write("\r" + " " * (shutil.get_terminal_size((100, 20)).columns - 1) + "\r")
    s = job.snapshot()
    mark = {"done": "[OK]", "partial": "[!]", "failed": "[X]", "cancelled": "[-]"}.get(s["state"], "")
    _say(f"{mark} {s['message']}")
    for d in s["dests"]:
        state = f"{d['copied']} copied" + (f", {d['failed']} failed" if d["failed"] else "") if d["ok"] else d["error"]
        _say(f"    {d['name']}: {state}")
    if s["error_count"]:
        _say(f"    {s['error_count']} problem(s), latest:")
        for e in s["errors"]:
            _say(f"      - {e}")
    if s["open_path"]:
        _say(f"    Folder: {s['open_path']}")
    return 0 if s["state"] == "done" else 1


def cmd_status(args) -> int:
    cfg = _load(args)
    try:
        card = card_for_path(args.source)
    except FileNotFoundError as e:
        _say(str(e))
        return 2
    st = card_status(card.root, Ledger(card.id, card.label), cfg.min_copies, cfg.separate_drives)
    if st["empty"]:
        _say(f"{card.label}: there are no photos or videos on this card.")
        return 1
    if st["safe"]:
        _say(f"[OK] {card.label} is safe to format: {st['total']} files ({human_bytes(st['bytes'])}) "
             f"have {cfg.min_copies} checked copies each.")
        return 0
    _say(f"[!] {card.label} is NOT safe to format: {st['missing_count']} of {st['total']} files "
         f"({human_bytes(st['missing_bytes'])}) need {cfg.min_copies} checked copies.")
    for rel in st["missing"][:10]:
        _say(f"    {rel}")
    if st["missing_count"] > 10:
        _say(f"    ... and {st['missing_count'] - 10} more")
    return 1


def cmd_cards(args) -> int:
    cfg = _load(args)
    found = list_cards(cfg.extra_paths, [d.path for d in cfg.destinations])
    if not found:
        _say("No camera cards found. Plug one in (it needs a DCIM folder) and try again.")
        return 1
    for c in found:
        _say(f"{str(c.root):<6} {c.label:<20} {human_bytes(c.total):>9}   id {c.id}")
    return 0


def cmd_init(args) -> int:
    path = config_mod.find(args.config)
    if path.exists() and not args.force:
        _say(f"Settings already exist at {path}. Add --force to replace them.")
        return 1
    names = ["Photos", "Backup"] + [f"Drive {i}" for i in range(3, 10)]
    cfg = Config(destinations=[Destination(names[i], Path(p).expanduser().resolve()) for i, p in enumerate(args.dest)])
    cfg.min_copies = min(len(cfg.destinations), 5)  # a copy on every drive named here
    if args.topic:
        cfg.ntfy_topic = args.topic
    config_mod.save(cfg, path)
    _say(f"Saved settings to {path}")
    _say("Start offload with: python -m offload")
    return 0


def cmd_fake_card(args) -> int:
    from .fakecard import make_fake_card

    root = Path(args.folder)
    if root.exists() and any(root.iterdir()):
        _say(f"{root} isn't empty. Pick a new folder.")
        return 1
    _say("Making a fake card...")
    make_fake_card(root, photos=args.photos, raw_mb=args.raw_mb, videos=args.videos)
    _say(f"Done: {root.resolve()}")
    return 0


def cmd_dashboard(args) -> int:
    from .app import App
    from .server import serve

    cfg = _load(args)
    if args.watch:
        cfg.extra_paths = [*cfg.extra_paths, *[Path(p).resolve() for p in args.watch]]
    serve(lambda: App(cfg), args.port or cfg.port, open_browser=not args.no_browser)
    return 0


def cmd_app(args) -> int:
    from . import desktop
    from .app import App

    cfg = _load(args)
    return desktop.run(lambda: App(cfg), args.port or cfg.port, hidden=args.hidden)


def cmd_shortcut(args) -> int:
    import importlib.util

    from . import desktop, shortcut

    if not importlib.util.find_spec("webview"):
        _say(desktop.MISSING)
        return 1
    try:
        made = shortcut.make(config_mod.find(args.config))
    except (OSError, ValueError) as e:
        _say(f"Couldn't make the shortcut: {e}")
        return 1
    for path in made:
        _say(f"Made {path}")
    return 0


def cmd_demo(args) -> int:
    from .app import App
    from .fakecard import make_fake_card
    from .server import serve

    base = Path(args.dir).resolve()
    base.mkdir(parents=True, exist_ok=True)
    os.environ["OFFLOAD_HOME"] = str(base / ".state")  # keep the demo's memory apart from real cards
    card = base / "EOS_DIGITAL"
    if not card.exists():
        _say("Making a demo SD card (about 150 MB of fake photos and clips)...")
        make_fake_card(card)
    cfg_path = base / "offload.toml"
    if cfg_path.exists():
        cfg = config_mod.load(cfg_path)
    else:
        cfg = Config(
            destinations=[Destination("Photos", base / "Drive A" / "Photos"),
                          Destination("Backup", base / "Drive B" / "Backup")],
            separate_drives=False,  # both "drives" are folders on this disk
            min_copies=2,  # the demo shows off copying to two drives at once
            demo_read_speed=args.speed,
            path=cfg_path,
        )
        config_mod.save(cfg)
    _say(f"Demo files live in {base}")
    def make_app() -> App:
        return App(cfg, demo_dir=base)

    if args.app:
        from . import desktop
        return desktop.run(make_app, args.port or 8765)
    serve(make_app, args.port or 8765, open_browser=not args.no_browser)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="offload", description="Plug in an SD card and walk away.")
    p.add_argument("--version", action="version", version=f"offload {__version__}")
    p.add_argument("--config", help="Settings file to use (default: ./offload.toml or ~/.offload/offload.toml)")
    sub = p.add_subparsers(dest="cmd", metavar="command")

    d = sub.add_parser("dashboard", help="Open the dashboard and watch for cards (the default)")
    d.add_argument("--port", type=int)
    d.add_argument("--no-browser", action="store_true", help="Don't open the browser")
    d.add_argument("--watch", action="append", default=[], metavar="FOLDER", help="Also treat this folder like a card")
    d.set_defaults(func=cmd_dashboard)

    a = sub.add_parser("app", help="Open the dashboard in its own window instead of the browser")
    a.add_argument("--port", type=int)
    a.add_argument("--hidden", action="store_true", help="Start by the clock, without opening the window")
    a.add_argument("--config", default=argparse.SUPPRESS, help=argparse.SUPPRESS)  # also after "app", for offload-app
    a.set_defaults(func=cmd_app)

    k = sub.add_parser("shortcut", help="Put an offload icon on the desktop and in the Start menu (Windows)")
    k.set_defaults(func=cmd_shortcut)

    m = sub.add_parser("demo", help="Try offload with a fake SD card, no card reader needed")
    m.add_argument("--dir", default="demo", help="Where to put the demo files (default: ./demo)")
    m.add_argument("--speed", type=float, default=24.0, help="Pretend the card reads at this many MB/s")
    m.add_argument("--port", type=int)
    m.add_argument("--no-browser", action="store_true")
    m.add_argument("--app", action="store_true", help="Open the demo in its own window")
    m.set_defaults(func=cmd_demo)

    r = sub.add_parser("run", help="Offload a card or folder now, in the terminal")
    r.add_argument("source", help="A card's drive letter (E:) or a folder")
    r.add_argument("--shoot", default="", help="Shoot name, used in folder names")
    r.add_argument("--dest", action="append", metavar="FOLDER", help="Backup folder (repeat for each drive)")
    r.add_argument("--min-copies", type=int, help="Checked copies needed before it's safe to format")
    r.set_defaults(func=cmd_run)

    s = sub.add_parser("status", help="Is this card safe to format?")
    s.add_argument("source", help="A card's drive letter (E:) or a folder")
    s.set_defaults(func=cmd_status)

    c = sub.add_parser("cards", help="List camera cards that are plugged in")
    c.set_defaults(func=cmd_cards)

    i = sub.add_parser("init", help="Save your backup drives to a settings file")
    i.add_argument("--dest", action="append", required=True, metavar="FOLDER", help="Backup folder (repeat for each drive)")
    i.add_argument("--topic", help="ntfy topic for phone alerts")
    i.add_argument("--force", action="store_true")
    i.set_defaults(func=cmd_init)

    f = sub.add_parser("fake-card", help="Make a fake SD card folder for testing")
    f.add_argument("folder")
    f.add_argument("--photos", type=int, default=24)
    f.add_argument("--raw-mb", type=float, default=6.0)
    f.add_argument("--videos", type=int, default=2)
    f.set_defaults(func=cmd_fake_card)
    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except AttributeError:
            pass
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):  # plain `python -m offload` opens the dashboard
        args.func, args.port, args.no_browser, args.watch = cmd_dashboard, None, False, []
    try:
        return args.func(args)
    except KeyboardInterrupt:
        return 130
