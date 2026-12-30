# PyInstaller spec: one-folder build (keeps the Qt libraries replaceable, as LGPL requires).
# Build with:  pyinstaller --noconfirm dudecmd.spec   (on Windows or Linux)
# assets/, themes/ and models/ are not bundled here: tools/release.py stage copies them
# next to NOVA(.exe), where the app looks for them, so each can update on its own.
import glob
import sys

IS_WINDOWS = sys.platform == "win32"
VERSION_FILE = None
if IS_WINDOWS:
    sys.path.insert(0, "packaging")
    from version_info import write as _write_version  # noqa: E402

    VERSION_FILE = _write_version()


def _portaudio():
    """Linux: the audio library's PortAudio isn't in its wheel there, so bring the
    system's copy (the app points the audio library at it, see dudecmd/system/linux.py)."""
    if IS_WINDOWS:
        return []
    for pattern in ("/usr/lib64/libportaudio.so.2*", "/usr/lib/x86_64-linux-gnu/libportaudio.so.2*"):
        found = sorted(glob.glob(pattern))
        if found:
            return [(found[0], ".")]
    raise SystemExit("PortAudio not found: install portaudio (dnf) or libportaudio2 (apt).")


from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_dynamic_libs

# Head tracking's camera library is optional (pip install -e ".[headtrack]"). When it's
# installed on the build machine it goes into the build, about 240 MB; when it isn't, the
# Head Tracking page says the library is missing and the rest of NOVA is unaffected.
try:
    _mp_datas, _mp_binaries, _mp_hidden = collect_all("mediapipe")
except Exception:
    _mp_datas, _mp_binaries, _mp_hidden = [], [], []

block_cipher = None

a = Analysis(
    ["dudecmd/app.py"],
    pathex=["."],
    # SDL2.dll for joystick push-to-talk ships inside the pysdl2-dll package.
    binaries=[
        *collect_dynamic_libs("sdl2dll"),
        *collect_dynamic_libs("ctranslate2"),
        *_portaudio(),
        *_mp_binaries,
    ],
    datas=[
        *collect_data_files("sdl2dll"),
        *collect_data_files("faster_whisper"),
        ("dudecmd/binds/*.json", "dudecmd/binds"),  # reserved keys, contexts
        ("dudecmd/binds/device_maps", "dudecmd/binds/device_maps"),  # stick button names
        ("dudecmd/gamelog/*.json", "dudecmd/gamelog"),  # Game.log patterns
        ("dudecmd/market/*.json", "dudecmd/market"),  # UEX Lookup aliases
        # CIG's licence and SDK version for the telemetry schema the generated code is made from
        ("dudecmd/telemetry/schema/*.txt", "dudecmd/telemetry/schema"),
        ("dudecmd/routes/*.json", "dudecmd/routes"),  # quantum drives for the route planner
        ("dudecmd/headtrack/data/*.json", "dudecmd/headtrack/data"),  # the mask's shape
        *_mp_datas,
    ],
    hiddenimports=["sdl2", "sdl2dll", *_mp_hidden],
    # PyAV (FFmpeg, ~68 MB) is left out: Custom Voices read audio with miniaudio, and
    # faster-whisper only needs PyAV for reading files, which the app never asks it to do.
    runtime_hooks=["packaging/rthook_no_av.py"],
    excludes=[
        "av",
        "tkinter",
        "pytest",
        "PyInstaller",
        "hf_xet",
        "PySide6.QtNetwork",
        "PySide6.QtQml",
        "PySide6.QtQuick",
        "PySide6.QtPdf",
    ],
)
# Qt parts NOVA never uses (QML, Quick, PDF, network, software OpenGL, the
# on-screen keyboard). Dropping them saves ~60 MB; the Qt DLLs that stay are untouched.
# On Linux the same Qt parts are libQt6*.so; libasound is left to the system, because
# its sound plugins (PipeWire, PulseAudio) must match the system's own copy.
DROP_FILES = ("opengl32sw.dll", "qpdf.dll", "qtvirtualkeyboardplugin.dll", "libasound.so.2")
QT_UNUSED = ("Qt6Pdf", "Qt6Qml", "Qt6Quick", "Qt6VirtualKeyboard", "Qt6Network")
DROP_PREFIXES = (*QT_UNUSED, *(f"lib{q}" for q in QT_UNUSED), "libqtvirtualkeyboard")
DROP_FOLDERS = ("networkinformation", "tls", "translations")


def _keep(dest: str) -> bool:
    parts = dest.replace("\\", "/").split("/")
    name = parts[-1]
    if name in DROP_FILES or name.startswith(DROP_PREFIXES):
        return False
    return not any(f in parts[:-1] for f in DROP_FOLDERS if "PySide6" in parts)


a.binaries = [b for b in a.binaries if _keep(b[0])]
a.datas = [d for d in a.datas if _keep(d[0])]
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="NOVA",
    console=False,
    icon="assets/icon.ico" if IS_WINDOWS else None,  # made by tools/make_icon.py
    version=VERSION_FILE,
)
coll = COLLECT(exe, a.binaries, a.datas, name="NOVA")
