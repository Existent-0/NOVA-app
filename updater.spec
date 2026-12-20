# PyInstaller spec for NOVAUpdater.exe: one small self-contained file (standard library
# only) that swaps files after NOVA quits. One-file on purpose: it must not load
# DLLs from the install folder it is replacing.
# Build with:  pyinstaller --noconfirm updater.spec
import sys

sys.path.insert(0, "packaging")
from version_info import write as _write_version  # noqa: E402

VERSION_FILE = _write_version()

a = Analysis(
    ["dudecmd/update/swap.py"],
    pathex=["."],
    excludes=["tkinter", "PySide6", "numpy", "dudecmd"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="NOVAUpdater",
    console=False,
    icon="assets/icon.ico",
    version=VERSION_FILE,
)
