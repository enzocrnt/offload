"""Make offload.ico, the Windows icon, from the logo's SVG. Run it again if the logo changes.

Uses Microsoft Edge (part of Windows) to draw the SVG, and Pillow to make each size.

    python tools/make_icon.py
"""
from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

BRAND = Path(__file__).resolve().parent.parent / "offload" / "web" / "brand"
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)  # what Windows asks for at different screen scales
BIG = 1024


def edge() -> str:
    for var in ("ProgramFiles(x86)", "ProgramFiles"):
        path = Path(os.environ.get(var, "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        if path.exists():
            return str(path)
    raise SystemExit("Microsoft Edge is needed to draw the logo.")


def draw(svg: Path) -> Image.Image:
    """The logo as one big picture with a see-through background."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        page, shot = Path(tmp, "logo.html"), Path(tmp, "logo.png")
        page.write_text(f"<style>body{{margin:0}}svg{{display:block;width:{BIG}px;height:{BIG}px}}</style>"
                        + svg.read_text(encoding="utf-8"), encoding="utf-8")
        subprocess.run([edge(), "--headless", "--disable-gpu", f"--user-data-dir={Path(tmp, 'profile')}",
                        "--default-background-color=00000000", "--force-device-scale-factor=1",
                        f"--window-size={BIG},{BIG}", f"--screenshot={shot}", page.as_uri()],
                       check=True, capture_output=True, timeout=45)
        return Image.open(shot).convert("RGBA").crop((0, 0, BIG, BIG))


def main() -> int:
    big = draw(BRAND / "logo.svg")
    if big.getpixel((0, 0))[3] or not big.getpixel((BIG // 2, 40))[3]:
        raise SystemExit("The logo didn't come out right: expected round, see-through corners.")
    pictures = [big.resize((n, n), Image.Resampling.LANCZOS) for n in SIZES]
    out = BRAND / "offload.ico"
    pictures[-1].save(out, sizes=[(n, n) for n in SIZES], append_images=pictures[:-1])
    print(f"Saved {out.name}: {', '.join(map(str, SIZES))} px, {out.stat().st_size // 1024} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
