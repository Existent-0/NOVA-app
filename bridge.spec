# PyInstaller spec for VoidCommand.exe, the bridge from NOVA's old program name
# (dudecmd/update/bridge.py). One small self-contained file, standard library only.
# Build with:  pyinstaller --noconfirm bridge.spec
import sys

sys.path.insert(0, "packaging")
from version_info import write as _write_version  # noqa: E402

VERSION_FILE = _write_version()

a = Analysis(
    ["dudecmd/update/bridge.py"],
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
    name="VoidCommand",
    console=False,
    icon="assets/icon.ico",
    version=VERSION_FILE,
)
