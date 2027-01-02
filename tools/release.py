"""Build a release: stage the install folder, make component zips and a signed update.json.

    python tools/release.py stage    --dist dist --models tiny.en base.en
    python tools/release.py notices  --out out/stage/THIRD_PARTY_NOTICES.txt
    python tools/release.py manifest --previous out/prev/update.json
    python tools/release.py notes    --out out/notes.md --downloads out/release
    python tools/release.py appimage --tool appimagetool   (Linux)
    python tools/release.py announce                       (needs DISCORD_WEBHOOK_URL)

Run by .github/workflows/release.yml; works the same on a PC. The signing key comes from
the UPDATE_SIGNING_KEY environment variable (64 hex characters) and never touches disk
here. See docs/UPDATES.md and docs/RELEASING.md.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata as md
import json
import os
import re
import shutil
import sys
import tomllib
import zipfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dudecmd import __version__  # noqa: E402
from dudecmd.update import REPO  # noqa: E402
from dudecmd.update.manifest import (  # noqa: E402
    INSTALL_NAME,
    MANIFEST_NAME,
    content_hash,
    file_sha256,
    install_record,
    scan,
    sign_manifest,
    verify_manifest,
)

STAGE = ROOT / "out" / "stage"
RELEASE = ROOT / "out" / "release"
PACKAGES = ROOT / "out" / "packages"
# Component zips all live on one pre-release with this tag, so each version's own release
# page only shows the installer. Zips are named by content, so an unchanged component is
# uploaded once and shared by every version that has it.
UPDATE_FILES_TAG = "update-files"
DEFAULT_MODELS = ("tiny.en", "base.en")  # Light and Standard; Accurate is too big to ship


# -- stage ------------------------------------------------------------------------------


def is_small(version: str) -> bool:
    """A fourth number, like 0.18.2.1: a small update that can go out without notes."""
    return version.count(".") > 2


def release_blockers(version: str = __version__) -> list[str]:
    """Things that must be done before this version can ship."""
    import dudecmd
    from dudecmd import changelog

    out = []
    entry = changelog.find(changelog.parse((ROOT / "CHANGELOG.md").read_text("utf-8")), version)
    if entry is None and is_small(version):
        pass  # no patch notes: nothing in What's New or on Discord
    elif entry is None:
        out.append(f"Add a {version} entry to CHANGELOG.md (see docs/WHATS_NEW.md).")
    elif len(entry.highlights) > changelog.MAX_HIGHLIGHTS:
        out.append(
            f"CHANGELOG.md: {version} has {len(entry.highlights)} Highlights; keep it to "
            f"{changelog.MAX_HIGHLIGHTS}."
        )
    if int(version.split(".")[0]) >= 1 and not dudecmd.donations_ready():
        out.append(
            "Set DONATE_URL in dudecmd/__init__.py to your Ko-fi page "
            "(https://ko-fi.com/yourname) before 1.0."
        )
    return out


def cmd_stage(args) -> None:
    """dist/NOVA (+ NOVAUpdater.exe and the VoidCommand.exe bridge) + assets, themes,
    models -> out/stage."""
    for problem in release_blockers():
        sys.exit(problem)
    dist = Path(args.dist)
    stage = Path(args.out)
    if stage.exists():
        shutil.rmtree(stage)
    shutil.copytree(dist / "NOVA", stage)
    if sys.platform == "win32":  # Linux builds point to the new download instead
        for name, spec in (("NOVAUpdater.exe", "updater.spec"), ("VoidCommand.exe", "bridge.spec")):
            if not (dist / name).exists():
                sys.exit(f"Missing {dist / name}. Build it with: pyinstaller {spec}")
            shutil.copy2(dist / name, stage / name)
    ignore = shutil.ignore_patterns("README*.txt", "*.md", "__pycache__")
    shutil.copytree(ROOT / "assets", stage / "assets", ignore=ignore)
    # The Markdown files the app reads: the user guide (F1), What's New, and the privacy
    # policy (menu › Privacy Policy).
    shutil.copy2(ROOT / "assets" / "guide.md", stage / "assets" / "guide.md")
    shutil.copy2(ROOT / "CHANGELOG.md", stage / "assets" / "CHANGELOG.md")
    shutil.copy2(ROOT / "docs" / "PRIVACY_POLICY.md", stage / "assets" / "PRIVACY_POLICY.md")
    shutil.copytree(ROOT / "themes", stage / "themes", ignore=shutil.ignore_patterns("*.md"))
    models = Path(args.models_dir)
    for name in args.models:
        src = models / name
        if not (src / "model.bin").is_file():
            sys.exit(f"Missing model {src}. Run: python tools/fetch_models.py {name}")
        shutil.copytree(
            src, stage / "models" / name, ignore=shutil.ignore_patterns(".cache", ".gitattributes")
        )
    # Screen Reading's two small text models (about 13 MB). Off until the user turns it on.
    sys.path.insert(0, str(ROOT))
    from dudecmd.ocr.engine import installed

    if not installed(models / "ocr"):
        sys.exit("Missing the OCR models. Run: python tools/fetch_models.py ocr")
    shutil.copytree(models / "ocr", stage / "models" / "ocr")
    shutil.copy2(ROOT / "LICENSE", stage / "LICENSE.txt")
    write_notices(stage / "THIRD_PARTY_NOTICES.txt")
    record = install_record(__version__, scan(stage))
    (stage / INSTALL_NAME).write_text(json.dumps(record, indent=1), encoding="utf-8")
    size = sum(f.stat().st_size for f in stage.rglob("*") if f.is_file())
    print(f"Staged {__version__} in {stage} ({size / 1e6:.0f} MB)")
    for name, comp in record["components"].items():
        print(f"  {name:16} {len(comp['files']):5} files  {comp['sha256'][:16]}")


# -- third-party notices ----------------------------------------------------------------

EXTRA_NOTICES = """Lato font (themes/void/fonts)
  Copyright (c) 2010-2015 Lukasz Dziedzic. SIL Open Font License 1.1 (Lato-OFL.txt).
Saira Semi Condensed font (themes/void/fonts)
  Copyright 2016 The Saira Project Authors. SIL Open Font License 1.1
  (SairaSemiCondensed-OFL.txt).
\
Whisper speech models (tiny.en, base.en; CTranslate2 conversions by Systran)
  Copyright (c) 2022 OpenAI. MIT License (text below under "MIT License").
  https://github.com/openai/whisper  https://huggingface.co/Systran

PP-OCRv5 text models (models/ocr: PP-OCRv5_mobile_det, en_PP-OCRv5_mobile_rec)
  Copyright (c) PaddlePaddle Authors. Apache License 2.0.
  https://www.apache.org/licenses/LICENSE-2.0
  https://github.com/PaddlePaddle/PaddleOCR  https://huggingface.co/PaddlePaddle

PortAudio (bundled inside sounddevice)
  Copyright (c) 1999-2011 Ross Bencina and Phil Burk. MIT-style license.
  http://www.portaudio.com/license.html

SDL2 (bundled inside pysdl2-dll)
  Copyright (C) 1997-2024 Sam Lantinga. zlib License.
  https://www.libsdl.org/license.php

Qt for Python (PySide6) and the Qt libraries
  The Qt Company Ltd. LGPL-3.0. NOVA uses the Qt libraries as separate DLLs in
  the _internal folder; you may replace them with your own builds of the same version.
  Source: https://code.qt.io  https://download.qt.io/official_releases/QtForPython/

Python
  Copyright (c) 2001-2024 Python Software Foundation. PSF License Agreement.

Voice packs
  Commander, Officer, Deckhand, Ops and Burnout: voices generated with ElevenLabs by the
  NOVA author; used under that account's ElevenLabs plan. Not for reuse outside
  NOVA without checking those terms.
  Beeps, Cockpit and Radio: synthesised by tools/make_tone_packs.py. CC0.

Star Citizen
  NOVA is an unofficial fan-made tool, not affiliated with, endorsed by, or
  supported by Cloud Imperium Games or Roberts Space Industries. Star Citizen, Roberts
  Space Industries and Cloud Imperium are trademarks of Cloud Imperium Rights LLC. No game
  files are included.

Head tracking library (assets/headtrack/NPClient64.dll)
  opentrack's TrackIR-compatible client library, unchanged, from opentrack 2026.1.0
  (https://github.com/opentrack/opentrack). Written by uglyDwarf for linuxtrack (MIT
  License). The licence and credit files are beside it in assets/headtrack. NOVA is not
  affiliated with opentrack, linuxtrack or NaturalPoint.

Head tracking models (models/headtrack, downloaded when head tracking is set up)
  MediaPipe Face Landmarker: Copyright Google LLC. Apache-2.0.
  https://ai.google.dev/edge/mediapipe
  6DRepNet head pose model (MobileNetV3): Copyright (c) Yakhyokhuja Valikhujaev. MIT
  License. https://github.com/yakhyo/head-pose-estimation

Face mask shape (dudecmd/headtrack/data/face_mesh.json)
  MediaPipe's canonical face model and its edge list: Copyright Google LLC. Apache-2.0.
  https://github.com/google-ai-edge/mediapipe

Star Citizen icons (assets/keyart/cig)
  Copyright (c) Cloud Imperium Games. All rights reserved. Icons from CIG's StarDeck
  plug-in (https://github.com/cig-oss/sc-stardeck-plugin, tools/sc-icons), used under
  CIG's asset licence, which allows them in software that works with Star Citizen. The
  full licence is assets/keyart/cig/LICENSE.md. NOVA recolors them for its keys.

Star Citizen telemetry schema (dudecmd/telemetry/schema)
  Copyright (c) Cloud Imperium Games. The .proto files from CIG's Star Citizen SDK
  (https://github.com/cig-oss/starcitizen-sdk), and the code generated from them, used
  under the Star Citizen Developer Terms and Licence, included as
  dudecmd/telemetry/schema/LICENSE.txt.
"""

LICENSE_FILE = re.compile(r"(^|/)(LICEN[CS]E|COPYING|NOTICE|AUTHORS)[^/]*$", re.IGNORECASE)


def _requirement_name(req: str) -> str | None:
    if ";" in req and "extra ==" in req.split(";", 1)[1]:
        return None
    m = re.match(r"\s*([A-Za-z0-9_.\-]+)", req)
    return m.group(1) if m else None


def runtime_distributions() -> list[md.Distribution]:
    """NOVA's runtime dependencies and theirs (from pyproject.toml)."""
    deps = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    queue = [_requirement_name(r) for r in deps["project"]["dependencies"]]
    # Head tracking's camera library is in the build when it's installed (dudecmd.spec).
    queue += [_requirement_name(r) for r in deps["project"]["optional-dependencies"]["headtrack"]]
    seen: dict[str, md.Distribution] = {}
    while queue:
        name = queue.pop()
        if not name:
            continue
        key = re.sub(r"[-_.]+", "-", name).lower()
        if key in seen:
            continue
        try:
            dist = md.distribution(name)
        except md.PackageNotFoundError:
            continue
        seen[key] = dist
        queue += [_requirement_name(r) for r in dist.requires or []]
    return sorted(seen.values(), key=lambda d: d.metadata["Name"].lower())


def _license_of(dist: md.Distribution) -> str:
    meta = dist.metadata
    expr = meta.get("License-Expression")
    if expr:
        return expr
    lic = (meta.get("License") or "").strip()
    if lic and len(lic) < 80 and "\n" not in lic:
        return lic
    classifiers = [c.split("::")[-1].strip() for c in meta.get_all("Classifier") or []]
    found = [c for c in classifiers if "License" in c or "GPL" in c or "BSD" in c]
    return ", ".join(found) or "see license text"


def write_notices(path: Path) -> None:
    parts = [
        "NOVA — third-party notices",
        "=" * 34,
        "",
        "NOVA includes the software and data listed here. Each part keeps its own",
        "license; the full texts follow.",
        "",
        EXTRA_NOTICES,
    ]
    for dist in runtime_distributions():
        name, version = dist.metadata["Name"], dist.version
        parts += ["", "-" * 78, f"{name} {version}  ({_license_of(dist)})"]
        home = dist.metadata.get("Home-page") or next(
            (u.split(",", 1)[1].strip() for u in dist.metadata.get_all("Project-URL") or []),
            "",
        )
        if home:
            parts.append(home)
        texts = []
        for f in dist.files or []:
            if LICENSE_FILE.search(str(f).replace("\\", "/")):
                try:
                    texts.append(
                        Path(f.locate()).read_text(encoding="utf-8", errors="replace").strip()
                    )
                except (OSError, FileNotFoundError):
                    continue
        if texts:
            parts += ["", *dict.fromkeys(texts)]
    py_license = Path(sys.base_prefix) / "LICENSE.txt"
    if py_license.exists():
        parts += ["", "-" * 78, "Python", "", py_license.read_text(errors="replace").strip()]
    parts += ["", "-" * 78, "MIT License (Whisper models)", "", MIT_TEXT]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(parts) + "\n", encoding="utf-8")


MIT_TEXT = """\
Permission is hereby granted, free of charge, to any person obtaining a copy of this
software and associated documentation files (the "Software"), to deal in the Software
without restriction, including without limitation the rights to use, copy, modify, merge,
publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons
to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or
substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED,
INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR
PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE
FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER
DEALINGS IN THE SOFTWARE."""


def cmd_notices(args) -> None:
    write_notices(Path(args.out))
    print(f"Wrote {args.out}")


# -- manifest ---------------------------------------------------------------------------


def _zip_component(stage: Path, files: dict[str, str], dest: Path) -> None:
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for rel in sorted(files):
            zf.write(stage / rel, rel)


def build_manifest(
    stage: Path,
    out: Path,
    version: str,
    repo: str,
    secret: bytes,
    previous: dict | None = None,
    released: str | None = None,
    min_updatable_from: str = "0.8.0",
    packages: Path | None = None,
) -> dict:
    """Zip changed components into `packages`, reuse unchanged ones, write the signed
    update.json into `out` and return it."""
    out.mkdir(parents=True, exist_ok=True)
    packages = packages or out / "packages"
    packages.mkdir(parents=True, exist_ok=True)
    base = f"https://github.com/{repo}/releases/download/{UPDATE_FILES_TAG}/"
    record = json.loads((stage / INSTALL_NAME).read_text(encoding="utf-8"))
    prev = (previous or {}).get("components", {})
    components = {}
    for name, comp in record["components"].items():
        h = comp["sha256"]
        assert h == content_hash(comp["files"])
        old = prev.get(name)
        if old and old.get("sha256") == h and str(old.get("url", "")).startswith(base):
            components[name] = old  # unchanged: already uploaded
            print(f"  {name:16} unchanged (reusing {old['url'].rsplit('/', 1)[-1]})")
            continue
        zname = f"pkg-{h[:16]}.zip"
        dest = packages / zname
        _zip_component(stage, comp["files"], dest)
        components[name] = {
            "sha256": h,
            "zip_sha256": file_sha256(dest),
            "size": dest.stat().st_size,
            "url": base + zname,
            "files": comp["files"],
        }
        print(f"  {name:16} new zip {zname} ({dest.stat().st_size / 1e6:.1f} MB)")
    manifest = {
        "version": version,
        "released": released or date.today().isoformat(),
        "notes_url": f"https://github.com/{repo}/releases/tag/v{version}",
        "min_updatable_from": min_updatable_from,
        "components": components,
    }
    manifest = sign_manifest(manifest, secret)
    (out / MANIFEST_NAME).write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest


def _secret() -> bytes:
    key = os.environ.get("UPDATE_SIGNING_KEY", "").strip()
    if not re.fullmatch(r"[0-9a-fA-F]{64}", key):
        sys.exit("Set UPDATE_SIGNING_KEY to the 64-hex-character signing key.")
    return bytes.fromhex(key)


def cmd_manifest(args) -> None:
    from dudecmd.update import PUBLIC_KEY, ed25519

    secret = _secret()
    if ed25519.public_key(secret) != PUBLIC_KEY:
        sys.exit("UPDATE_SIGNING_KEY doesn't match the public key in dudecmd/update/__init__.py.")
    previous = None
    if args.previous and Path(args.previous).is_file():
        previous = json.loads(Path(args.previous).read_text(encoding="utf-8"))
        if not verify_manifest(previous, PUBLIC_KEY):
            print("  ! previous update.json has a bad signature; ignoring it")
            previous = None
    manifest = build_manifest(
        Path(args.stage),
        Path(args.out),
        __version__,
        args.repo,
        secret,
        previous,
        packages=Path(args.packages),
    )
    print(f"Wrote {Path(args.out) / MANIFEST_NAME} for {manifest['version']}")


def add_appimage(manifest: dict, appimage: Path, version: str, repo: str, secret: bytes) -> dict:
    """update.json with the Linux AppImage added (it lives on the version's own page), signed
    again. The app checks the download against this before swapping it in."""
    body = {k: v for k, v in manifest.items() if k != "signature"}
    name = appimage.name
    body["linux"] = {
        "appimage": {
            "name": name,
            "url": f"https://github.com/{repo}/releases/download/v{version}/{name}",
            "sha256": file_sha256(appimage),
            "size": appimage.stat().st_size,
        }
    }
    return sign_manifest(body, secret)


def cmd_add_appimage(args) -> None:
    from dudecmd.update import PUBLIC_KEY

    secret = _secret()
    path = Path(args.manifest)
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if not verify_manifest(manifest, PUBLIC_KEY):
        sys.exit(f"{path} has a bad signature.")
    found = sorted(Path(args.downloads).glob("*.AppImage"))
    if len(found) != 1:
        sys.exit(f"Expected one AppImage in {args.downloads}, found {len(found)}.")
    manifest = add_appimage(manifest, found[0], manifest["version"], args.repo, secret)
    path.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    print(f"Added {found[0].name} to {path}")


# Shown at the top of each release page; the version's CHANGELOG.md entry follows.
RELEASE_NOTES = [
    "## Download",
    "- **Windows 10 or 11:**"
    " [NOVA-Setup-{version}.exe]({download}/v{version}/NOVA-Setup-{version}.exe)."
    " Run it and a short setup takes it from there.",
    "- **Linux:** [NOVA-{version}-x86_64.AppImage]"
    "({download}/v{version}/NOVA-{version}-x86_64.AppImage)."
    " Do the one-time [Linux Setup](https://github.com/{repo}#linux-setup) first."
    " Linux support is best effort.",
    "Already using NOVA? The app offers this update itself."
    " On Windows it only"
    " downloads what changed; on Linux it replaces your AppImage with the new one.",
    "Windows may show **“Windows protected your PC”** because the app isn't code-signed."
    " Click **More info**, then **Run anyway**.",
]

UPDATE_FILES_NOTES = (
    "These files are used by NOVA's in-app updater. You don't need anything here:"
    " to install NOVA, get it from the"
    " [latest release](https://github.com/{repo}/releases/latest)."
)

DOWNLOAD_TYPES = (".exe", ".AppImage")  # the only files on a version's release page


def downloads(folder: Path) -> list[Path]:
    return sorted(f for f in Path(folder).iterdir() if f.is_file() and f.suffix in DOWNLOAD_TYPES)


def checksums(files: list[Path]) -> str:
    """A SHA-256 section for the release page, so a download can be checked."""
    lines = [f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.name}" for f in files]
    return (
        "## Checksums\n\nSHA-256 of each download, to check it arrived intact:\n\n```\n"
        + "\n".join(lines)
        + "\n```"
    )


def release_notes(version: str, repo: str, files: list[Path] | None = None) -> str:
    download = f"https://github.com/{repo}/releases/download"
    text = "\n\n".join(RELEASE_NOTES).format(version=version, download=download, repo=repo)
    # Then what's new in this version, straight from CHANGELOG.md.
    from dudecmd import changelog

    entry = changelog.find(changelog.parse((ROOT / "CHANGELOG.md").read_text("utf-8")), version)
    if entry is not None:
        text += f"\n\n## What's New in {version}\n\n{entry.text}"
        text += (
            f"\n\nEvery version: [CHANGELOG.md](https://github.com/{repo}/blob/main/CHANGELOG.md)"
        )
    if files:
        text += "\n\n" + checksums(files)
    return text + "\n"


def cmd_notes(args) -> None:
    text = (
        UPDATE_FILES_NOTES.format(repo=args.repo) + "\n"
        if args.update_files
        else release_notes(
            __version__, args.repo, downloads(args.downloads) if args.downloads else None
        )
    )
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(text, encoding="utf-8")
    print(f"Wrote {args.out}")


# -- Discord patch notes -------------------------------------------------------------------

# Discord caps an embed's description at 4096 characters.
EMBED_LIMIT = 4096
EMBED_COLOR = 0x8B5CF6  # the purple of the logo


def discord_message(version: str, repo: str) -> dict | None:
    """The webhook payload announcing `version`: its CHANGELOG.md entry as one embed, linked
    to the release page. None when the changelog has no entry for it."""
    from dudecmd import changelog

    entry = changelog.find(changelog.parse((ROOT / "CHANGELOG.md").read_text("utf-8")), version)
    if entry is None:
        return None
    parts = [entry.summary] if entry.summary else []
    for section, items in entry.sections.items():
        if items:
            parts.append(f"**{section}**\n" + "\n".join(f"- {i}" for i in items))
    url = f"https://github.com/{repo}/releases/tag/v{version}"
    text = "\n\n".join(parts)
    if len(text) > EMBED_LIMIT:
        more = f"\n\n[Read the rest]({url})"
        text = text[: EMBED_LIMIT - len(more) - 1].rsplit("\n", 1)[0] + more
    return {
        "username": "Patch Notes",
        "embeds": [
            {
                "title": f"NOVA {version}",
                "url": url,
                "description": text,
                "color": EMBED_COLOR,
            }
        ],
        "allowed_mentions": {"parse": []},  # never ping anyone from changelog text
    }


def cmd_announce(args) -> None:
    import urllib.request

    hook = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if not hook:
        print("DISCORD_WEBHOOK_URL isn't set; not posting to Discord.")
        return
    payload = discord_message(__version__, args.repo)
    if payload is None:
        print(f"CHANGELOG.md has no entry for {__version__}; not posting to Discord.")
        return
    req = urllib.request.Request(  # noqa: S310 - the URL is our own webhook secret
        hook,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "User-Agent": "release-script"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310
        print(f"Posted {__version__} to Discord ({r.status}).")


# -- Linux AppImage ------------------------------------------------------------------------

APPRUN = """#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/NOVA" "$@"
"""

DESKTOP = """[Desktop Entry]
Type=Application
Name=NOVA
Comment=Voice commands for Star Citizen
Exec=NOVA
Icon=nova
Terminal=false
Categories=Game;Utility;
StartupWMClass=NOVA
"""


def appimage_name(version: str = __version__) -> str:
    return f"NOVA-{version}-x86_64.AppImage"


def build_appdir(stage: Path, appdir: Path) -> Path:
    """The staged app plus what an AppImage needs at its top: AppRun, a .desktop file
    and the icon."""
    if appdir.exists():
        shutil.rmtree(appdir)
    shutil.copytree(stage, appdir)
    run = appdir / "AppRun"
    run.write_bytes(APPRUN.encode())  # bytes: Unix line endings even when built on Windows
    run.chmod(0o755)
    (appdir / "nova.desktop").write_bytes(DESKTOP.encode())
    shutil.copy2(ROOT / "assets" / "icon.png", appdir / "nova.png")
    shutil.copy2(ROOT / "assets" / "icon.png", appdir / ".DirIcon")
    return appdir


def cmd_appimage(args) -> None:
    import subprocess

    appdir = build_appdir(Path(args.stage), Path(args.appdir))
    out = Path(args.out) / appimage_name()
    out.parent.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "ARCH": "x86_64"}
    # --appimage-extract-and-run: the build machine has no FUSE, which appimagetool,
    # itself an AppImage, would otherwise need.
    cmd = [args.tool, "--appimage-extract-and-run", str(appdir), str(out)]
    subprocess.run(cmd, check=True, env=env)  # noqa: S603
    print(f"Wrote {out} ({out.stat().st_size / 1e6:.0f} MB)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("stage", help="assemble the install folder in out/stage")
    s.add_argument("--dist", default=str(ROOT / "dist"))
    s.add_argument("--out", default=str(STAGE))
    s.add_argument("--models", nargs="+", default=list(DEFAULT_MODELS))
    s.add_argument("--models-dir", default=str(ROOT / "models"))
    n = sub.add_parser("notices", help="write THIRD_PARTY_NOTICES.txt")
    n.add_argument("--out", default=str(STAGE / "THIRD_PARTY_NOTICES.txt"))
    m = sub.add_parser("manifest", help="component zips + signed update.json")
    m.add_argument("--stage", default=str(STAGE))
    m.add_argument("--out", default=str(RELEASE))
    m.add_argument("--repo", default=REPO)
    m.add_argument("--previous", help="the last release's update.json, to reuse components")
    m.add_argument("--packages", default=str(PACKAGES), help="where the component zips go")
    t = sub.add_parser("notes", help="write the release notes")
    t.add_argument("--out", default=str(ROOT / "out" / "notes.md"))
    t.add_argument("--repo", default=REPO)
    t.add_argument("--update-files", action="store_true", help="notes for the update-files release")
    t.add_argument("--downloads", help="folder with the .exe and .AppImage, for checksums")
    x = sub.add_parser("add-appimage", help="add the AppImage to update.json and sign it again")
    x.add_argument("--manifest", default=str(RELEASE / MANIFEST_NAME))
    x.add_argument("--downloads", default=str(RELEASE), help="folder with the .AppImage")
    x.add_argument("--repo", default=REPO)
    d = sub.add_parser("announce", help="post this version's patch notes to Discord")
    d.add_argument("--repo", default=REPO)
    a = sub.add_parser("appimage", help="wrap out/stage into a Linux AppImage")
    a.add_argument("--stage", default=str(STAGE))
    a.add_argument("--appdir", default=str(ROOT / "out" / "AppDir"))
    a.add_argument("--out", default=str(RELEASE))
    a.add_argument("--tool", default="appimagetool", help="path to appimagetool")
    args = ap.parse_args()
    commands = {
        "stage": cmd_stage,
        "notices": cmd_notices,
        "manifest": cmd_manifest,
        "notes": cmd_notes,
        "appimage": cmd_appimage,
        "add-appimage": cmd_add_appimage,
        "announce": cmd_announce,
    }
    commands[args.cmd](args)


if __name__ == "__main__":
    main()
