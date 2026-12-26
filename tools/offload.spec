# Builds dist/offload.exe: offload, Python and everything they need in one file.
#
#   pip install -e ".[app]" pyinstaller
#   python -m PyInstaller --noconfirm tools/offload.spec
#
# PyInstaller runs this file as Python, with Analysis, PYZ, EXE and SPECPATH already defined.
import re
from pathlib import Path

from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo)

root = Path(SPECPATH).parent
version = re.search(r'__version__ = "([^"]+)"', (root / "offload" / "__init__.py").read_text(encoding="utf-8")).group(1)
numbers = tuple(([int(n) for n in re.findall(r"\d+", version)] + [0] * 4)[:4])

# What Windows shows in the file's Properties, in Task Manager and in the Startup list.
about = VSVersionInfo(
    ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
    kids=[
        StringFileInfo([StringTable("040904B0", [
            StringStruct("FileDescription", "offload"),
            StringStruct("ProductName", "offload"),
            StringStruct("CompanyName", "enzocrnt"),
            StringStruct("FileVersion", version),
            StringStruct("ProductVersion", version),
            StringStruct("OriginalFilename", "offload.exe"),
        ])]),
        VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
    ],
)

found = Analysis(
    [str(root / "offload" / "start.pyw")],
    pathex=[str(root)],
    datas=[(str(root / "offload" / "web"), "offload/web")],  # the page isn't Python, so it's named here
    hiddenimports=["pystray._win32"],  # picked while running, so PyInstaller can't see it
    excludes=["tkinter", "numpy", "PIL.ImageQt", "PyQt5", "PyQt6", "PySide2", "PySide6", "IPython", "pytest"],
)

EXE(
    PYZ(found.pure),
    found.scripts,
    found.binaries,
    found.datas,
    name="offload",
    icon=str(root / "offload" / "web" / "brand" / "offload.ico"),
    version=about,
    console=False,  # no cmd window
    upx=False,  # squeezed files start slower and worry antivirus programs
)
