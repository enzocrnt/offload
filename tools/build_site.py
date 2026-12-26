"""Build the project's website into _site/: the landing page, plus the online demo.

The demo is the real dashboard from offload/web, served as plain files, with replay.js
answering its requests from the recording that tools/record_demo.py made.

    python tools/build_site.py
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE, WEB, OUT = ROOT / "site", ROOT / "offload" / "web", ROOT / "_site"


def main() -> int:
    if OUT.exists():
        shutil.rmtree(OUT)
    shutil.copytree(SITE, OUT)
    shutil.copytree(WEB / "brand", OUT / "brand")
    (OUT / "img").mkdir()
    for shot in ("safe-to-format.jpg", "copying.jpg", "logs.jpg"):
        shutil.copy2(ROOT / "docs" / shot, OUT / "img" / shot)

    demo = OUT / "demo"
    shutil.copytree(WEB / "js", demo / "js")
    shutil.copytree(WEB / "brand", demo / "brand")
    shutil.copy2(WEB / "style.css", demo / "style.css")

    # The app is served from /static/ and its previews from /api/thumb/; here everything is a plain file.
    for path in [*(demo / "js").glob("*.js")]:
        text = path.read_text(encoding="utf-8")
        text = text.replace("/api/thumb/", "data/thumbs/").replace("/static/", "./")
        path.write_text(text, encoding="utf-8")
    html = (WEB / "index.html").read_text(encoding="utf-8").replace("/static/", "./")
    html = html.replace('<script type="module" src="./js/main.js">', '<script src="./replay.js"></script>\n  <script type="module" src="./js/main.js">')
    html = re.sub(r"<title>.*?</title>", "<title>offload · online demo</title>", html, count=1)
    (demo / "index.html").write_text(html, encoding="utf-8")

    missing = [p for p in ("demo/data/recording.json", "index.html") if not (OUT / p).exists()]
    if missing:
        raise SystemExit(f"Missing {missing}: run tools/record_demo.py first?")
    files = [p for p in OUT.rglob("*") if p.is_file()]
    print(f"Built {len(files)} files ({sum(p.stat().st_size for p in files) // 1024} KB) in {OUT.name}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
