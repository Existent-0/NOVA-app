"""The macro pad plug-ins: packing them, handing them to the macro pad app, and checking
what's installed.

One plug-in folder (assets/streamdeck) serves two apps, each with a plug-in file of its own:
- Elgato Stream Deck: a .streamDeckPlugin file, a zip holding the folder.
- VSD Stream Dock (VSD Craft): a .sdPlugin file, the same zip with Stream Dock's own
  manifest (its older SDK, Node.js 20) and PNG copies of the pictures.
NOVA packs them when you press Install, stamped with the app's version and
carrying the theme's fonts, so a plug-in always matches the app that made it.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

from dudecmd.store.files import data_root
from dudecmd.streamdeck import PLUGIN_UUID

ELGATO, DOCK = "elgato", "streamdock"
TARGETS = (ELGATO, DOCK)
FILE_NAMES = {
    ELGATO: "NOVA for Elgato Stream Deck.streamDeckPlugin",
    DOCK: "NOVA for VSD Stream Dock.sdPlugin",
}
FILE_NAME = FILE_NAMES[ELGATO]
PLUGIN_DIR = "Macro Pad Plug-ins"  # beside the app, where it's easy to find
# Stream Dock wants PNG pictures; these are the sizes they're drawn at (twice what shows).
DOCK_PNG = {"icon": 80, "category": 56, "key": 144}
DOCK_SOFTWARE = "3.10.0"  # VSD Craft with Node.js plug-ins
FOLDER = f"{PLUGIN_UUID}.sdPlugin"
FONTS = (
    "Lato-Regular.ttf",
    "Lato-Bold.ttf",
    "Lato-OFL.txt",
    "SairaSemiCondensed-SemiBold.ttf",
    "SairaSemiCondensed-OFL.txt",
)
SKIP = {"logs", "__pycache__"}


def _base() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parents[2]


def source_dir() -> Path:
    return _base() / "assets" / "streamdeck" / FOLDER


def fonts_dir() -> Path:
    return _base() / "themes" / "nova" / "fonts"


def package_path(target: str = ELGATO) -> Path:
    """Where Install and Show Plug-in File put the packed plug-in: its own folder in the
    app's folder. If that can't be written to (installed for all users), or with
    DUDECMD_HOME (tests, dev data), the data folder instead."""
    if not os.environ.get("DUDECMD_HOME"):
        folder = _base() / PLUGIN_DIR
        try:
            folder.mkdir(exist_ok=True)
            probe = folder / ".write-test"
            probe.write_bytes(b"")
            probe.unlink()
            return folder / FILE_NAMES[target]
        except OSError:
            pass
    return data_root() / "streamdeck" / FILE_NAMES[target]


def plugin_version(app_version: str | None = None) -> str:
    """Stream Deck wants four numbers: 0.13.0 -> 0.13.0.0 (anything after them is dropped).

    Run from source, the fourth number goes up whenever the plug-in's files change:
    Stream Deck skips installing a plug-in whose version it already has."""
    dev = app_version is None and not getattr(sys, "frozen", False)
    if app_version is None:
        from dudecmd import __version__ as app_version
    nums = [int(n) for n in re.findall(r"\d+", app_version.split("-")[0].split("+")[0])[:4]]
    nums += [0] * (4 - len(nums))
    if dev:
        nums[3] = _edited()
    return ".".join(map(str, nums))


def _edited() -> int:
    """When the plug-in's files last changed, in minutes since 2026 began."""
    newest = max((f.stat().st_mtime for f in source_dir().rglob("*") if f.is_file()), default=0)
    return max(0, int(newest - 1767225600) // 60)


def dock_manifest(manifest: dict) -> dict:
    """Elgato's manifest made into Stream Dock's: its older SDK, Node.js 20, and pictures
    named without an extension (it adds .png)."""
    m = {k: v for k, v in manifest.items() if k not in ("$schema", "Nodejs", "Software", "OS")}
    m.update(
        SDKVersion=1,
        CodePath=manifest["CodePath"],
        CodePathWin=manifest["CodePath"],
        Nodejs={"Version": "20"},
        Software={"MinimumVersion": DOCK_SOFTWARE},
        OS=[{"Platform": "windows", "MinimumVersion": "10"}],
        Description=manifest["Description"].replace("Stream Deck", "Stream Dock"),
    )
    m["Actions"] = [
        {
            **a,
            "Controllers": ["Keypad", "Information"],
            "SupportedInMultiActions": False,
            "UserTitleEnabled": True,
        }
        for a in manifest["Actions"]
    ]
    return m


def _png(svg: Path, size: int) -> bytes:
    """An SVG picture drawn as a PNG, for Stream Dock."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    QSvgRenderer(QByteArray(svg.read_bytes())).render(p)
    p.end()
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buf, "PNG")
    return bytes(buf.data())


def build(dest: Path | None = None, app_version: str | None = None, target: str = ELGATO) -> Path:
    """Pack the plug-in for Stream Deck (ELGATO) or Stream Dock (DOCK); returns the file."""
    src = source_dir()
    dest = dest or package_path(target)
    dest.parent.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((src / "manifest.json").read_text(encoding="utf-8"))
    manifest["Version"] = plugin_version(app_version)
    if target == DOCK:
        manifest = dock_manifest(manifest)
    tmp = dest.with_suffix(".tmp")
    files: dict[str, Path | bytes] = {}
    for path in sorted(src.rglob("*")):
        rel = path.relative_to(src)
        if path.is_file() and not SKIP & set(rel.parts) and rel.name != "manifest.json":
            files[rel.as_posix()] = path
    files["manifest.json"] = (json.dumps(manifest, indent=2) + "\n").encode()
    for name in FONTS:
        if (fonts_dir() / name).is_file():
            files[f"ui/fonts/{name}"] = fonts_dir() / name
    if target == DOCK:  # PNG copies of the pictures; the plug-in itself still sends SVG
        for rel, path in list(files.items()):
            if isinstance(path, Path) and rel.startswith("imgs/") and rel.endswith(".svg"):
                stem = rel.rsplit("/", 1)[1][:-4]
                size = DOCK_PNG.get(stem.split("-")[0], DOCK_PNG["icon"])
                files[rel[:-4] + ".png"] = _png(path, size)
    # Every folder gets an entry of its own, like Elgato's own packages.
    folders = {""}
    for rel in files:
        parts = rel.split("/")[:-1]
        folders |= {"/".join(parts[: i + 1]) for i in range(len(parts))}
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for folder in sorted(folders):
            z.writestr(f"{FOLDER}/{folder}/" if folder else f"{FOLDER}/", b"")
        for rel, data in sorted(files.items()):
            if isinstance(data, Path):
                z.write(data, f"{FOLDER}/{rel}")
            else:
                z.writestr(f"{FOLDER}/{rel}", data)
    os.replace(tmp, dest)
    return dest


# -- the macro pad apps on this PC -----------------------------------------------------------


def _appdata() -> Path:
    return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")


def installed_dir(target: str = ELGATO) -> Path:
    if target == DOCK:
        return _appdata() / "HotSpot" / "StreamDock" / "plugins" / FOLDER
    return _appdata() / "Elgato" / "StreamDeck" / "Plugins" / FOLDER


def app_installed(target: str = ELGATO) -> bool:
    """The macro pad's own app is on this PC (Windows only, for NOVA)."""
    from dudecmd import system

    if not system.IS_WINDOWS:
        return False
    if target == DOCK:
        x86 = Path(os.environ.get("ProgramFiles(x86)") or r"C:\Program Files (x86)")
        return (x86 / "VSD Craft" / "VSD Craft.exe").is_file() or (
            _appdata() / "HotSpot" / "StreamDock"
        ).is_dir()
    program_files = Path(os.environ.get("ProgramFiles") or r"C:\Program Files")
    return (program_files / "Elgato" / "StreamDeck" / "StreamDeck.exe").is_file() or (
        _appdata() / "Elgato" / "StreamDeck"
    ).is_dir()


def stream_deck_installed() -> bool:
    return app_installed(ELGATO)


def installed_version(target: str = ELGATO) -> str | None:
    """The version of the plug-in the macro pad app has, or None if it isn't installed."""
    try:
        data = json.loads((installed_dir(target) / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return str(data.get("Version") or "0") if isinstance(data, dict) else None


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", version)[:4])


def is_older(version: str | None) -> bool:
    """The installed plug-in is older than the one this NOVA brings."""
    return version is not None and _numbers(version) < _numbers(plugin_version())


def install(target: str = ELGATO) -> Path:
    """Pack the plug-in and open it: the macro pad app asks whether to install it.
    Raises OSError when Windows has nothing to open it with."""
    path = build(target=target)
    os.startfile(str(path))  # noqa: S606 - opens with the macro pad app, which installs it
    return path


def show_file(target: str = ELGATO) -> Path:
    """Pack both plug-ins and show this one in File Explorer, for installing by hand."""
    for other in TARGETS:
        if other != target:
            build(target=other)
    path = build(target=target)
    # One string, quoted after the comma: a list would quote "/select,..." as a whole,
    # which Explorer doesn't understand when the path has a space, and it opens
    # Documents instead.
    subprocess.Popen(f'explorer /select,"{path}"')  # noqa: S602, S603, S607
    return path
