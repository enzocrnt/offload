"""Record a run of the demo for the online demo on the project's website.

Starts `offload demo` in a throwaway folder, plugs in the demo card, shoots more photos,
pulls the card out and plugs it back in, and saves what the dashboard saw at each moment
(plus the photo previews) to site/demo/data. The website replays it with no server at all.

Real folder paths never leave this computer: every path is replaced with a made-up one,
and the script stops if anything from this computer's home folder is still in there.

    python tools/record_demo.py
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "site" / "demo" / "data"
PORT = 8791
URL = f"http://127.0.0.1:{PORT}"
ACTIVE = ("queued", "scanning", "copying", "verifying", "finalizing")


def get(path: str):
    with urllib.request.urlopen(URL + path, timeout=10) as r:
        return json.loads(r.read())


def post(path: str, body: dict | None = None):
    req = urllib.request.Request(URL + path, data=json.dumps(body or {}).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def busy(state: dict) -> bool:
    return any(j["state"] in ACTIVE for j in state["jobs"]) or any(c.get("checking") or c.get("ejecting") for c in state["cards"])


def record(name: str, action: str | None, done, tail: float = 2.0, limit: float = 180, body: dict | None = None) -> dict:
    """Do action, then save every change the dashboard would see until done(state) holds (plus a moment)."""
    t0 = time.time()
    if action:
        post(action, body)
    frames, last, last_hist, finished_at = [], None, None, None
    while True:
        now = time.time()
        state, hist = get("/api/state"), get("/api/history")
        text = json.dumps(state, sort_keys=True)
        htext = json.dumps(hist, sort_keys=True)
        if text != last or htext != last_hist:
            frames.append({"t": round(now - t0, 2), "state": state, "history": hist})
            last, last_hist = text, htext
        if finished_at is None and now - t0 > 1 and done(state):
            finished_at = now
        if finished_at is not None and now - finished_at >= tail:
            break
        if now - t0 > limit:
            jobs = [(j["id"], j["state"], j["files_total"]) for j in state["jobs"]]
            raise SystemExit(f"{name}: took too long. Cards: {len(state['cards'])}, jobs: {jobs}")
        time.sleep(0.25)
    print(f"  {name}: {len(frames)} frames over {frames[-1]['t']:.0f} s")
    return {"t0": t0, "frames": frames}


def scrubber(base: Path):
    """Swap this computer's paths for made-up ones that look like real drives."""
    home = Path.home()
    swaps = [(str(base / "Drive A"), "D:"), (str(base / "Drive B"), "E:"), (str(base), "C:\\offload-demo"),
             (str(home), "C:\\Users\\you")]

    def scrub(x):
        if isinstance(x, str):
            for a, b in swaps:
                x = re.sub(re.escape(a), lambda _m, b=b: b, x, flags=re.I)
            return x
        if isinstance(x, list):
            return [scrub(v) for v in x]
        if isinstance(x, dict):
            out = {k: scrub(v) for k, v in x.items()}
            if isinstance(out.get("drive"), str) and isinstance(out.get("path"), str) and re.match(r"[A-Z]:", out["path"]):
                out["drive"] = out["path"][:2]  # the made-up drive, not this computer's
            return out
        return x
    return scrub


def main() -> int:
    work = Path(tempfile.mkdtemp(prefix="offload-rec-"))
    base = work / "demo"
    server = subprocess.Popen([sys.executable, "-m", "offload", "demo", "--dir", str(base), "--no-browser", "--port", str(PORT)],
                              cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(240):
            try:
                get("/api/state")
                break
            except (urllib.error.URLError, ConnectionError):
                time.sleep(0.5)
        else:
            raise SystemExit("The demo didn't start.")
        print("Recording the demo...")
        card_in = lambda s: bool(s["cards"])  # noqa: E731
        safe = lambda s: card_in(s) and not busy(s) and s["jobs"] and s["jobs"][0]["state"] == "done"  # noqa: E731
        last_job = lambda: (get("/api/state")["jobs"] or [{"id": None}])[0]["id"]  # noqa: E731
        idle = record("idle", None, lambda s: not card_in(s), tail=0.5)
        # Sign in to the demo's pretend Google Drive, so sharing shows up in the recording.
        urllib.request.urlopen(post("/api/drive/connect")["url"], timeout=10).read()
        segments = {
            "idle": idle,
            "insert": record("insert", "/api/demo/insert", safe),
        }
        job = get("/api/state")["jobs"][0]["id"]
        preview = get(f"/api/share/preview?job={job}")
        segments["share"] = record("share", "/api/share", lambda s: s["shares"] and s["shares"][0]["state"] == "done",
                                   tail=1.5, body={"job": job, "photos": "small", "videos": True, "raw": False})
        link = get("/api/state")["shares"][0]["link"]
        with urllib.request.urlopen(f"{URL}/api/qr?text={urllib.parse.quote(link)}", timeout=10) as r:
            qr = r.read().decode()
        segments |= {
            "shoot": record("shoot", "/api/demo/shoot", lambda s, before=last_job(): safe(s) and s["jobs"][0]["id"] != before),
            "eject": record("eject", "/api/demo/eject", lambda s: not card_in(s) and not busy(s)),
            "reinsert": record("reinsert", "/api/demo/insert", lambda s: card_in(s) and not busy(s), tail=3),
        }
        about = get("/api/about")

        scrub = scrubber(base)
        data = scrub({"segments": segments, "about": about, "share_preview": preview, "qr": qr})
        text = json.dumps(data, separators=(",", ":"))
        leaks = [s for s in {str(Path.home()), str(base), str(work), Path.home().name} if s and s.lower() in text.lower()]
        if leaks:
            raise SystemExit(f"Stopped: the recording still mentions {leaks}")

        if OUT.exists():
            shutil.rmtree(OUT)
        (OUT / "thumbs").mkdir(parents=True)
        saved = 0
        for tid in sorted(set(re.findall(r"\b[0-9a-f]{16}\b", text))):
            try:
                with urllib.request.urlopen(f"{URL}/api/thumb/{tid}.jpg", timeout=10) as r:
                    (OUT / "thumbs" / f"{tid}.jpg").write_bytes(r.read())
                    saved += 1
            except urllib.error.HTTPError:
                pass
        (OUT / "recording.json").write_text(text, encoding="utf-8")
        size = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file())
        print(f"Saved {len(text) // 1024} KB of frames and {saved} previews ({size // 1024} KB in all) to {OUT.relative_to(ROOT)}")
        return 0
    finally:
        server.terminate()
        try:
            server.wait(10)
        except subprocess.TimeoutExpired:
            server.kill()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
