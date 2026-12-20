"""Release manifests (update.json) and install records (install.json).

Shared by the app (checking for updates) and tools/release.py (building them), so both
agree on how components are grouped, hashed and signed. See docs/UPDATES.md.
"""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path, PurePosixPath

from dudecmd.update import ed25519

MANIFEST_NAME = "update.json"
INSTALL_NAME = "install.json"
# Files in the install folder that belong to no component.
UNTRACKED = {INSTALL_NAME, "unins000.exe", "unins000.dat"}


def component_of(rel: str) -> str | None:
    """Which component a file (path relative to the install folder) belongs to."""
    p = PurePosixPath(rel)
    if rel in UNTRACKED:
        return None
    parts = p.parts
    if parts[0] == "_internal":
        # These few small files change on every build even when no library does, so they
        # travel with the app. Then the big runtime is only downloaded when a library
        # really changed.
        if parts[1:] == ("base_library.zip",) or (
            len(parts) > 2 and parts[1].endswith(".dist-info")
        ):
            return "app"
        return "runtime"
    if parts[0] == "models" and len(parts) > 2:
        return f"model-{parts[1]}"
    if parts[:2] == ("assets", "voices"):
        return "voices"
    return "app"


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def scan(root: Path) -> dict[str, dict[str, str]]:
    """{component: {relative path: sha256}} for every file under an install folder."""
    out: dict[str, dict[str, str]] = {}
    for f in sorted(root.rglob("*")):
        if not f.is_file():
            continue
        rel = f.relative_to(root).as_posix()
        comp = component_of(rel)
        if comp is not None:
            out.setdefault(comp, {})[rel] = file_sha256(f)
    return out


def content_hash(files: dict[str, str]) -> str:
    """One hash for a component: its file list and every file's hash."""
    text = "\n".join(f"{p}\t{h}" for p, h in sorted(files.items()))
    return hashlib.sha256(text.encode()).hexdigest()


def canonical(manifest: dict) -> bytes:
    """The bytes that are signed: everything except the signature, in a fixed form."""
    body = {k: v for k, v in manifest.items() if k != "signature"}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def sign_manifest(manifest: dict, secret: bytes) -> dict:
    out = dict(manifest)
    out["signature"] = base64.b64encode(ed25519.sign(secret, canonical(manifest))).decode()
    return out


def verify_manifest(manifest: dict, public: bytes) -> bool:
    try:
        sig = base64.b64decode(manifest.get("signature", ""), validate=True)
    except (ValueError, TypeError):
        return False
    return ed25519.verify(public, canonical(manifest), sig)


def parse_version(v: str) -> tuple[int, ...]:
    """ "1.2.0" -> (1, 2, 0). Anything after a '-' or '+' is ignored."""
    core = str(v).lstrip("vV").split("-")[0].split("+")[0]
    try:
        return tuple(int(x) for x in core.split("."))
    except ValueError:
        return (0,)


def newer(a: str, b: str) -> bool:
    """True if version a is newer than b."""
    return parse_version(a) > parse_version(b)


def read_install(root: Path) -> dict | None:
    try:
        return json.loads((root / INSTALL_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def install_record(version: str, components: dict[str, dict[str, str]]) -> dict:
    return {
        "version": version,
        "components": {
            name: {"sha256": content_hash(files), "files": files}
            for name, files in sorted(components.items())
        },
    }
