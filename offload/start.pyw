"""Opens offload's window without a console, from any folder. Windows runs this at sign-in,
and double-clicking it works too. It's also what offload.exe is built from."""
import sys
from pathlib import Path

if not getattr(sys, "frozen", False):  # offload.exe carries its own modules
    # Python looks for modules next to this file first. offload's own are found through the
    # folder above, so that they load as "offload.app" and not as "app".
    sys.path[0] = str(Path(__file__).resolve().parent.parent)

from offload.desktop import main  # noqa: E402

raise SystemExit(main())
