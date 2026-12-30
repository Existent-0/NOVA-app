"""Channel folder validation, extraction with a per-channel cache, and the full import."""

from __future__ import annotations

import hashlib
import json
import os
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from pathlib import Path

from dudecmd.importer import cryxml
from dudecmd.importer.actionmaps import parse_actionmaps
from dudecmd.importer.localization import DEFAULT_LANGUAGE, Labels, parse_global_ini, read_language
from dudecmd.importer.merge import merge
from dudecmd.importer.model import ActionIndex
from dudecmd.importer.p4k import P4kArchive, P4kError, fingerprint
from dudecmd.importer.profile import parse_profile

P4K_NAME = "Data.p4k"
ACTIONMAPS_REL = Path("user/client/0/Profiles/default/actionmaps.xml")
PROFILE_ENTRY = "Data/Libs/Config/defaultProfile.xml"
GLOBAL_INI_ENTRY = "Data/Localization/{language}/global.ini"

ERR_NOT_CHANNEL = "This isn't a Star Citizen channel folder."
WARN_NO_BINDS = "No custom binds found. Showing game defaults."


class ImportError_(Exception):
    """Import failed and no cached data could be used."""


@dataclass
class Validation:
    ok: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def validate_channel(channel: Path) -> Validation:
    v = Validation(ok=True)
    if not (channel / P4K_NAME).is_file():
        v.ok = False
        v.errors.append(ERR_NOT_CHANNEL)
        return v
    if not (channel / ACTIONMAPS_REL).is_file():
        v.warnings.append(WARN_NO_BINDS)
    return v


def default_cache_root() -> Path:
    from dudecmd import system
    from dudecmd.store.files import app_dir

    return app_dir(system.config_root()) / "cache"


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


@dataclass
class ExtractResult:
    profile_xml: bytes
    global_ini: bytes | None
    from_cache: bool
    warnings: list[str]


def extract_game_data(channel: Path, language: str, cache_dir: Path) -> ExtractResult:
    """Return defaultProfile.xml (as plain XML) and global.ini, using the cache when the
    p4k fingerprint is unchanged. On extraction failure, fall back to the last good cache.
    """
    p4k_path = channel / P4K_NAME
    fp_file = cache_dir / "fingerprint.json"
    prof_file = cache_dir / "defaultProfile.xml"
    ini_file = cache_dir / "global.ini"
    fp = asdict(fingerprint(p4k_path))
    fp["language"] = language
    cached_fp = None
    if fp_file.is_file():
        try:
            cached_fp = json.loads(fp_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cached_fp = None
    if cached_fp == fp and prof_file.is_file():
        return ExtractResult(
            prof_file.read_bytes(),
            ini_file.read_bytes() if ini_file.is_file() else None,
            True,
            [],
        )

    warnings: list[str] = []
    try:
        archive = P4kArchive(p4k_path)
        names = [PROFILE_ENTRY, GLOBAL_INI_ENTRY.format(language=language)]
        if language != DEFAULT_LANGUAGE:
            names.append(GLOBAL_INI_ENTRY.format(language=DEFAULT_LANGUAGE))
        found = archive.find(*names)
        if PROFILE_ENTRY not in found:
            raise P4kError("defaultProfile.xml was not found in Data.p4k.")
        root = cryxml.parse(archive.read(found[PROFILE_ENTRY]))
        profile_xml = ET.tostring(root, encoding="utf-8")
        ini_entry = found.get(names[1]) or (found.get(names[2]) if len(names) > 2 else None)
        if ini_entry is None:
            warnings.append("global.ini not found; showing internal action names.")
        elif ini_entry is not found.get(names[1]):
            warnings.append(f"No {language} labels found; using English.")
        global_ini = archive.read(ini_entry) if ini_entry else None
    except (OSError, P4kError, cryxml.CryXmlError) as exc:
        if prof_file.is_file():
            return ExtractResult(
                prof_file.read_bytes(),
                ini_file.read_bytes() if ini_file.is_file() else None,
                True,
                [f"Couldn't read the game files ({exc}). Using the last good import."],
            )
        raise ImportError_(f"Couldn't read the game files: {exc}") from exc

    _atomic_write(prof_file, profile_xml)
    if global_ini is not None:
        _atomic_write(ini_file, global_ini)
    _atomic_write(fp_file, json.dumps(fp).encode("utf-8"))
    return ExtractResult(profile_xml, global_ini, False, warnings)


BEFORE_FILE = "before_update.json"  # the last import before a game update (binds.moved)


def keep_before(index_file: Path, prev: dict, profile_id: str) -> None:
    """The game was updated since the last import: keep that one, with the player's keys as
    they were, until its moved keybinds are fixed. Keys lost in an update before this one,
    and not fixed yet, stay in it."""
    if not prev.get("actions") or prev.get("profile_id") == profile_id:
        return
    path = index_file.with_name(BEFORE_FILE)
    try:
        older = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        have = {a["id"]: a for a in prev["actions"]}
        for a in older.get("actions", []):
            mine = have.get(a["id"])
            if mine is None:
                prev["actions"].append(a)
            elif not any(b.get("source") == "user" for b in mine["binds"]):
                mine["binds"] = a["binds"]
        _atomic_write(path, json.dumps(prev, indent=1).encode("utf-8"))
    except (OSError, ValueError, KeyError, TypeError):
        pass  # never in the way of an import


def take_before(path: Path) -> bytes | None:
    """Fixed, or nothing to fix: forget the kept import. Returns it, for Undo."""
    try:
        data = path.read_bytes()
        path.unlink()
        return data
    except OSError:
        return None


def put_before(path: Path, data: bytes) -> None:
    _atomic_write(path, data)


def import_channel(
    channel: Path,
    *,
    cache_root: Path | None = None,
    include_hidden: bool = False,
) -> ActionIndex:
    channel = Path(channel)
    v = validate_channel(channel)
    if not v.ok:
        raise ImportError_(v.errors[0])
    language = read_language(channel)
    cache_dir = (cache_root or default_cache_root()) / channel.name
    extracted = extract_game_data(channel, language, cache_dir)

    profile = parse_profile(ET.fromstring(extracted.profile_xml))
    labels = Labels(parse_global_ini(extracted.global_ini) if extracted.global_ini else {})

    user = None
    am_path = channel / ACTIONMAPS_REL
    warnings = list(v.warnings) + extracted.warnings
    if am_path.is_file():
        try:
            user = parse_actionmaps(ET.fromstring(am_path.read_bytes()))
        except ET.ParseError as exc:
            warnings.append(f"actionmaps.xml couldn't be read ({exc}). Showing game defaults.")

    index_file = cache_dir / "actions.json"
    previous_ids = None
    profile_id = hashlib.sha1(extracted.profile_xml, usedforsecurity=False).hexdigest()
    if index_file.is_file():
        try:
            prev = json.loads(index_file.read_text(encoding="utf-8"))
            previous_ids = {a["id"] for a in prev.get("actions", [])}
            if not include_hidden:
                keep_before(index_file, prev, profile_id)
        except (OSError, ValueError, KeyError):
            previous_ids = None

    actions = merge(profile, user, labels, include_hidden=include_hidden, previous_ids=previous_ids)
    index = ActionIndex(
        channel=channel.name,
        language=language,
        actions=actions,
        activation_modes=profile.activation_modes,
        devices=user.devices if user else [],
        warnings=warnings,
        used_custom_binds=user is not None,
    )
    if not include_hidden:
        _atomic_write(
            index_file,
            json.dumps({**index.to_json(), "profile_id": profile_id}, indent=1).encode("utf-8"),
        )
    return index


def _live_hint() -> str:
    from dudecmd import system

    return (
        "Pick the LIVE folder inside your Star Citizen install, for example "
        f"{system.EXAMPLE_GAME_FOLDER}. It's the folder with Data.p4k in it."
    )


LIVE_HINT = _live_hint()


def resolve_channel(folder: Path) -> Path:
    """The channel folder the user meant: picking "StarCitizen" or "Roberts Space
    Industries" instead of LIVE is common, so look one or two levels down for LIVE."""
    for cand in (folder, folder / "LIVE", folder / "StarCitizen" / "LIVE"):
        if cand.is_dir() and validate_channel(cand).ok:
            return cand
    return folder
