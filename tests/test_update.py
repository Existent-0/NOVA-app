"""Updates: signing, manifests, the check, downloads, and the file swap with rollback."""

from __future__ import annotations

import importlib.util
import io
import json
import os
from pathlib import Path

import pytest

from dudecmd.update import client, ed25519, swap
from dudecmd.update.manifest import (
    component_of,
    install_record,
    newer,
    scan,
    sign_manifest,
    verify_manifest,
)

ROOT = Path(__file__).resolve().parents[1]
SECRET = bytes.fromhex("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb")
PUBLIC = ed25519.public_key(SECRET)
REPO = "someone/nova-app"


def _release_tool():
    spec = importlib.util.spec_from_file_location("release_tool", ROOT / "tools" / "release.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# -- Ed25519 (RFC 8032 section 7.1) ----------------------------------------------------


@pytest.mark.parametrize(
    ("secret", "public", "msg", "sig"),
    [
        (
            "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
            "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a",
            "",
            "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
            "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b",
        ),
        (
            "4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
            "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c",
            "72",
            "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
            "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00",
        ),
    ],
)
def test_ed25519_rfc8032_vectors(secret, public, msg, sig):
    sk, m = bytes.fromhex(secret), bytes.fromhex(msg)
    assert ed25519.public_key(sk).hex() == public
    assert ed25519.sign(sk, m).hex() == sig
    assert ed25519.verify(bytes.fromhex(public), m, bytes.fromhex(sig))
    bad = bytearray(bytes.fromhex(sig))
    bad[5] ^= 1
    assert not ed25519.verify(bytes.fromhex(public), m, bytes(bad))
    assert not ed25519.verify(bytes.fromhex(public), m + b"x", bytes.fromhex(sig))


def test_shipped_public_key_is_valid():
    from dudecmd.update import PUBLIC_KEY

    assert len(PUBLIC_KEY) == 32 and ed25519._decompress(PUBLIC_KEY) is not None


def test_manifest_signature_covers_everything():
    m = sign_manifest({"version": "1.0.0", "components": {"app": {"sha256": "aa"}}}, SECRET)
    assert verify_manifest(m, PUBLIC)
    tampered = json.loads(json.dumps(m))
    tampered["components"]["app"]["sha256"] = "bb"
    assert not verify_manifest(tampered, PUBLIC)
    assert not verify_manifest({**m, "signature": "not base64!"}, PUBLIC)


def test_components_and_versions():
    assert component_of("NOVA.exe") == "app"
    assert component_of("themes/void/style.qss") == "app"
    assert component_of("assets/benchmark.wav") == "app"
    assert component_of("assets/voices/ops/confirmed.wav") == "voices"
    assert component_of("_internal/python312.dll") == "runtime"
    # Rebuilt every time even when no library changed: kept out of the big runtime.
    assert component_of("_internal/base_library.zip") == "app"
    assert component_of("_internal/numpy-2.5.5.dist-info/RECORD") == "app"
    assert component_of("_internal/numpy/core/_multiarray_umath.pyd") == "runtime"
    assert component_of("models/base.en/model.bin") == "model-base.en"
    assert component_of("install.json") is None
    assert newer("1.10.0", "1.9.3") and not newer("1.0.0", "1.0.0") and newer("v0.9", "0.8.5")


# -- a whole update, end to end ---------------------------------------------------------


def _write(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")


V1 = {
    "NOVA.exe": "app v1",
    "themes/void/style.qss": "old style",
    "themes/void/old.png": "dropped in v2",
    "_internal/python312.dll": "runtime",
    "assets/voices/ops/confirmed.wav": "ops",
    "models/base.en/model.bin": "standard model",
}
V2 = {
    **{k: v for k, v in V1.items() if k != "themes/void/old.png"},
    "NOVA.exe": "app v2",
    "themes/void/style.qss": "new style",
    "themes/void/new.png": "added in v2",
    "models/tiny.en/model.bin": "light model the user never installed",
}


class FakeResponse(io.BytesIO):
    def __init__(self, data: bytes, status: int = 200) -> None:
        super().__init__(data)
        self.status = status


@pytest.fixture
def release(tmp_path, monkeypatch):
    """v1 installed in tmp/app; v1 and v2 releases published to a fake GitHub."""
    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path / "home"))
    tool = _release_tool()
    installed = tmp_path / "app"
    _write(installed, V1)
    (installed / "install.json").write_text(json.dumps(install_record("1.0.0", scan(installed))))
    stage1, stage2 = tmp_path / "stage1", tmp_path / "stage2"
    _write(stage1, V1)
    (stage1 / "install.json").write_text(json.dumps(install_record("1.0.0", scan(stage1))))
    _write(stage2, V2)
    (stage2 / "install.json").write_text(json.dumps(install_record("2.0.0", scan(stage2))))
    out1, out2 = tmp_path / "rel1", tmp_path / "rel2"
    m1 = tool.build_manifest(stage1, out1, "1.0.0", REPO, SECRET)
    m2 = tool.build_manifest(stage2, out2, "2.0.0", REPO, SECRET, previous=m1)
    assets = {}
    for folder, ver in ((out1, "1.0.0"), (out2, "2.0.0")):
        for f in folder.iterdir():
            if f.is_file():
                assets[f"https://github.com/{REPO}/releases/download/v{ver}/{f.name}"] = (
                    f.read_bytes()
                )
        for f in (folder / "packages").iterdir():  # every version's zips share one release
            assets[f"https://github.com/{REPO}/releases/download/update-files/{f.name}"] = (
                f.read_bytes()
            )
    latest = {
        "html_url": f"https://github.com/{REPO}/releases/tag/v2.0.0",
        "assets": [
            {
                "name": "update.json",
                "browser_download_url": f"https://github.com/{REPO}/releases/download/v2.0.0/update.json",
            }
        ],
    }
    served = {f"https://api.github.com/repos/{REPO}/releases/latest": json.dumps(latest).encode()}
    served.update(assets)
    calls = []

    def get(url):
        return served[url]

    def opener(url, start=0):
        calls.append((url, start))
        data = served[url]
        return FakeResponse(data[start:], 206 if start else 200)

    return {
        "installed": installed,
        "m1": m1,
        "m2": m2,
        "get": get,
        "opener": opener,
        "calls": calls,
        "out2": out2,
    }


def _check(release, current="1.0.0"):
    return client.check(
        current, release["installed"], get=release["get"], repo=REPO, public_key=PUBLIC
    )


def test_release_reuses_unchanged_components(release):
    m1, m2 = release["m1"], release["m2"]
    for name in ("runtime", "voices", "model-base.en"):
        assert m2["components"][name] == m1["components"][name]
    for comp in m2["components"].values():  # the version's own page only has the installer
        assert "/releases/download/update-files/pkg-" in comp["url"]
    assert not list(release["out2"].glob("pkg-*.zip"))
    zips = {f.name for f in (release["out2"] / "packages").glob("pkg-*.zip")}
    assert len(zips) == 2  # app and the new model tier only


def test_older_release_layout_is_zipped_again(release, tmp_path):
    """Pieces from before the shared update-files release get re-uploaded there."""
    tool = _release_tool()
    old = json.loads(json.dumps(release["m1"]))
    for comp in old["components"].values():
        comp["url"] = comp["url"].replace("/update-files/", "/v1.0.0/")
    stage = tmp_path / "stage1"
    m = tool.build_manifest(stage, tmp_path / "rel3", "1.0.1", REPO, SECRET, previous=old)
    assert all("/update-files/" in c["url"] for c in m["components"].values())
    assert len(list((tmp_path / "rel3" / "packages").glob("pkg-*.zip"))) == len(m["components"])


def test_release_notes_point_at_the_installer():
    tool = _release_tool()
    text = tool.release_notes("1.2.3", REPO)
    assert text.startswith("## Download")
    url = f"https://github.com/{REPO}/releases/download/v1.2.3/NOVA-Setup-1.2.3.exe"
    assert url in text and "{" not in text
    appimage = f"https://github.com/{REPO}/releases/download/v1.2.3/NOVA-1.2.3-x86_64.AppImage"
    assert appimage in text and f"https://github.com/{REPO}#linux-setup" in text


def test_appimage_folder_has_what_linux_needs(tmp_path):
    tool = _release_tool()
    stage = tmp_path / "stage"
    stage.mkdir()
    (stage / "NOVA").write_bytes(b"app")
    appdir = tool.build_appdir(stage, tmp_path / "AppDir")
    for name in ("NOVA", "AppRun", "nova.desktop", "nova.png", ".DirIcon"):
        assert (appdir / name).is_file(), name
    run = (appdir / "AppRun").read_bytes()
    assert run.startswith(b"#!/bin/sh\n") and b"\r" not in run
    desktop = (appdir / "nova.desktop").read_bytes()
    assert b"Icon=nova\n" in desktop and b"\r" not in desktop
    assert tool.appimage_name("1.2.3") == "NOVA-1.2.3-x86_64.AppImage"


def test_check_offers_only_what_changed(release):
    offer = _check(release)
    assert offer.version == "2.0.0" and not offer.full_install_only
    assert offer.changed == ["app"]  # the Light model isn't installed, so it's skipped
    assert offer.size == release["m2"]["components"]["app"]["size"]
    assert _check(release, current="2.0.0") is None


def test_check_finds_update_json_on_the_update_files_release(release):
    """Version pages only carry the downloads; update.json sits on update-files."""
    base = f"https://api.github.com/repos/{REPO}/releases"
    url = f"https://github.com/{REPO}/releases/download/update-files/update.json"
    served = {
        f"{base}/tags/update-files": json.dumps(
            {"assets": [{"name": "update.json", "browser_download_url": url}]}
        ).encode(),
        f"{base}/latest": json.dumps({"assets": [{"name": "NOVA-Setup.exe"}]}).encode(),
        url: (release["out2"] / "update.json").read_bytes(),
    }
    offer = client.check(
        "1.0.0", release["installed"], get=served.__getitem__, repo=REPO, public_key=PUBLIC
    )
    assert offer is not None and offer.version == "2.0.0"


def test_check_says_why_when_github_cant_be_reached(release):
    def offline(url):
        raise OSError("no network")

    with pytest.raises(OSError, match="no network"):
        client.check("1.0.0", release["installed"], get=offline, repo=REPO, public_key=PUBLIC)


def test_check_rejects_a_bad_signature(release):
    def get(url):
        data = release["get"](url)
        if url.endswith("update.json"):
            m = json.loads(data)
            m["components"]["app"]["url"] = "https://evil.example/pkg.zip"
            data = json.dumps(m).encode()
        return data

    with pytest.raises(client.UpdateError):
        client.check("1.0.0", release["installed"], get=get, repo=REPO, public_key=PUBLIC)


def test_update_then_roll_back(release):
    installed = release["installed"]
    offer = _check(release)
    staged = client.download(offer, opener=release["opener"])
    pending = client.prepare(offer, staged, installed, restart=False)
    assert swap.run(pending, wait=False, start_app=False)
    files = {p.relative_to(installed).as_posix() for p in installed.rglob("*") if p.is_file()}
    assert (installed / "NOVA.exe").read_text() == "app v2"
    assert (installed / "themes/void/new.png").exists()
    assert "themes/void/old.png" not in files
    assert "models/tiny.en/model.bin" not in files  # never installed, never downloaded
    record = json.loads((installed / "install.json").read_text())
    assert record["version"] == "2.0.0"
    assert set(record["components"]) == {"app", "runtime", "voices", "model-base.en"}
    assert record["components"]["app"]["sha256"] == release["m2"]["components"]["app"]["sha256"]
    assert _check(release, current="2.0.0") is None

    assert client.rollback_version() == "1.0.0"
    assert swap.run(client.prepare_rollback(installed), wait=False, start_app=False)
    for rel, text in V1.items():
        assert (installed / rel).read_text() == text
    assert not (installed / "themes/void/new.png").exists()
    assert json.loads((installed / "install.json").read_text())["version"] == "1.0.0"
    assert client.rollback_version() is None


def test_failed_swap_puts_everything_back(release, monkeypatch):
    installed = release["installed"]
    offer = _check(release)
    staged = client.download(offer, opener=release["opener"])
    (staged / "themes/void/new.png").unlink()  # the swap will fail on this file
    pending = client.prepare(offer, staged, installed, restart=False)
    assert not swap.run(pending, wait=False, start_app=False)
    for rel, text in V1.items():
        assert (installed / rel).read_text() == text
    assert json.loads((installed / "install.json").read_text())["version"] == "1.0.0"
    assert "failed" in (client.updates_root() / "updater.log").read_text()


def _hold(monkeypatch, *names):
    """Windows, with these files held open by another program: they can't be deleted,
    and no folder they're in can be deleted or moved."""
    real = {n: getattr(os, n) for n in ("unlink", "rmdir", "rename", "replace")}

    def guard(name):
        def call(path, *args, **kw):
            if name == "unlink" and Path(path).name in names:
                raise PermissionError(13, "Access is denied", str(path))
            if name in ("rename", "replace") and Path(path).is_dir():
                if any(p.name in names for p in Path(path).rglob("*")):
                    raise PermissionError(13, "Access is denied", str(path))
            return real[name](path, *args, **kw)

        return call

    for n in real:
        monkeypatch.setattr(os, n, guard(n))


def test_a_held_backup_does_not_stop_the_update(release, monkeypatch):
    """A file held in the last update's backup stopped the update to 0.18.2."""
    installed, root = release["installed"], client.updates_root()
    old = root / "backup"
    (old / "files").mkdir(parents=True)
    (old / "files" / "held.ogg").write_text("held")
    (old / "files" / "free.ogg").write_text("free")
    (old / "rollback.json").write_text(json.dumps({"version": "0.9.0"}))
    with monkeypatch.context() as m:
        _hold(m, "held.ogg")
        offer = _check(release)
        staged = client.download(offer, opener=release["opener"])
        pending = client.prepare(offer, staged, installed, restart=False)
        assert swap.run(pending, wait=False, start_app=False)
        assert (installed / "NOVA.exe").read_text() == "app v2"
        assert client.rollback_version() == "1.0.0"  # the new backup, not the held one
        client.cleanup("2.0.0")  # still held: what can go goes, and it's never offered
        assert [p.name for p in old.rglob("*") if p.is_file()] == ["held.ogg"]
        assert client.rollback_version() == "1.0.0"
    client.cleanup("2.0.0")  # a later start, once nothing holds it
    assert not old.exists() and client.rollback_version() == "1.0.0"
    assert swap.run(client.prepare_rollback(installed), wait=False, start_app=False)
    assert (installed / "NOVA.exe").read_text() == "app v1"
    assert client.rollback_version() is None


@pytest.mark.skipif(os.name != "nt", reason="only Windows refuses to delete an open file")
def test_a_really_held_backup_on_windows(release):
    installed, root = release["installed"], client.updates_root()
    old = root / "backup"
    (old / "files").mkdir(parents=True)
    (old / "rollback.json").write_text("{}")
    with open(old / "files" / "held.ogg", "w") as held:
        held.write("held")
        offer = _check(release)
        staged = client.download(offer, opener=release["opener"])
        pending = client.prepare(offer, staged, installed, restart=False)
        assert swap.run(pending, wait=False, start_app=False)
        client.cleanup("2.0.0")
        assert old.exists() and client.rollback_version() == "1.0.0"
    client.cleanup("2.0.0")
    assert not old.exists() and client.rollback_version() == "1.0.0"


def test_a_fourth_number_is_a_small_update():
    assert newer("0.18.2.1", "0.18.2") and newer("0.18.2.1", "0.18.0")
    assert newer("0.18.3", "0.18.2.1") and not newer("0.18.2", "0.18.2.1")


def test_trying_again_works_with_the_last_try_still_held(release, monkeypatch):
    installed = release["installed"]
    offer = _check(release)
    first = client.download(offer, opener=release["opener"])
    with monkeypatch.context() as m:
        _hold(m, "new.png")
        again = client.download(offer, opener=release["opener"])
        assert again != first
    pending = client.prepare(offer, again, installed, restart=False)
    assert swap.run(pending, wait=False, start_app=False)
    assert (installed / "themes/void/new.png").exists()


def test_cleanup_keeps_only_the_last_backup(release):
    root = client.updates_root()
    for name in ("backup", "backup-100", "backup-200", "backup-300"):
        (root / name).mkdir(parents=True)
        if name != "backup-300":  # cut short: no rollback.json
            (root / name / "rollback.json").write_text(json.dumps({"version": name}))
    assert client.rollback_version() == "backup-200"
    (root / "pending.json").write_text("{}")
    client.cleanup("2.0.0")  # opened while an update is swapping files: hands off
    assert len(list(root.glob("backup*"))) == 4
    client.cleanup("2.0.0")
    assert [p.name for p in root.glob("backup*")] == ["backup-200"]


def test_a_failed_update_offers_the_installer(monkeypatch):
    from PySide6.QtWidgets import QApplication, QMessageBox

    from dudecmd import app

    _app = QApplication.instance() or QApplication([])
    opened, press = [], []
    monkeypatch.setattr("webbrowser.open", opened.append)

    monkeypatch.setattr(QMessageBox, "exec", lambda box: 0)
    monkeypatch.setattr(
        QMessageBox,
        "clickedButton",
        lambda box: next(b for b in box.buttons() if press[0] in b.text()),
    )
    for press[:] in (["Close"], ["Get the Installer"]):
        app.update_failed(None)
    from dudecmd.update import REPO as real

    assert opened == [f"https://github.com/{real}/releases/latest"]


def test_download_resumes_and_rejects_damage(release):
    offer = _check(release)
    comp = offer.manifest["components"]["app"]
    folder = client.updates_root() / offer.version
    folder.mkdir(parents=True)
    whole = release["get"](comp["url"])
    (folder / (Path(comp["url"]).name + ".part")).write_bytes(whole[:10])
    client.download(offer, opener=release["opener"])
    assert release["calls"][-1] == (comp["url"], 10)  # picked up where it stopped

    def broken(url, start=0):
        return FakeResponse(b"x" * 50)

    (folder / Path(comp["url"]).name).unlink()
    with pytest.raises(client.UpdateError):
        client.download(offer, opener=broken)


def test_too_old_to_update_needs_the_installer(release):
    def get(url):
        data = release["get"](url)
        if url.endswith("update.json"):
            m = json.loads(data)
            m["min_updatable_from"] = "1.5.0"
            data = json.dumps(sign_manifest(m, SECRET)).encode()
        return data

    offer = client.check("1.0.0", release["installed"], get=get, repo=REPO, public_key=PUBLIC)
    assert offer.full_install_only


def test_cleanup_keeps_a_newer_partial_download(tmp_path, monkeypatch):
    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path))
    root = client.updates_root()
    for d in ("0.7.0", "0.8.0", "9.9.9", "backup"):
        (root / d).mkdir(parents=True)
    (root / "backup" / "rollback.json").write_text("{}")
    client.cleanup("0.8.0")
    assert sorted(p.name for p in root.iterdir()) == ["9.9.9", "backup"]


def test_files_moving_from_runtime_to_app_survive_the_update(tmp_path, monkeypatch):
    """Updating from 0.10.0, whose base_library.zip was still part of the runtime."""
    from dudecmd.update import manifest as man

    monkeypatch.setenv("DUDECMD_HOME", str(tmp_path / "home"))
    tool = _release_tool()
    v1 = {**V1, "_internal/base_library.zip": "stdlib v1"}
    v2 = {**V1, "NOVA.exe": "app v2", "_internal/base_library.zip": "stdlib v2"}
    new_rule = man.component_of

    def old_rule(rel):
        return "runtime" if rel.startswith("_internal/") else new_rule(rel)

    installed, stage1, stage2 = tmp_path / "app", tmp_path / "s1", tmp_path / "s2"
    _write(installed, v1)
    _write(stage1, v1)
    _write(stage2, v2)
    monkeypatch.setattr(man, "component_of", old_rule)
    (installed / "install.json").write_text(json.dumps(install_record("1.0.0", scan(installed))))
    (stage1 / "install.json").write_text(json.dumps(install_record("1.0.0", scan(stage1))))
    m1 = tool.build_manifest(stage1, tmp_path / "r1", "1.0.0", REPO, SECRET)
    monkeypatch.setattr(man, "component_of", new_rule)
    (stage2 / "install.json").write_text(json.dumps(install_record("2.0.0", scan(stage2))))
    m2 = tool.build_manifest(stage2, tmp_path / "r2", "2.0.0", REPO, SECRET, previous=m1)
    assert "_internal/base_library.zip" in m2["components"]["app"]["files"]
    assert "_internal/base_library.zip" not in m2["components"]["runtime"]["files"]

    served = {
        f"https://github.com/{REPO}/releases/download/update-files/{f.name}": f.read_bytes()
        for f in (tmp_path / "r2" / "packages").iterdir()
    }
    offer = client.Offer("2.0.0", "1.0.0", "", m2, client.changed_components(m2, json.loads(
        (installed / "install.json").read_text())))  # fmt: skip
    assert set(offer.changed) == {"app", "runtime"}  # once, while the file moves over
    staged = client.download(
        offer, opener=lambda url, start=0: FakeResponse(served[url][start:], 200)
    )
    pending = client.prepare(offer, staged, installed, restart=False)
    assert swap.run(pending, wait=False, start_app=False)
    assert (installed / "_internal/base_library.zip").read_text() == "stdlib v2"
    assert (installed / "_internal/python312.dll").read_text() == "runtime"
    record = json.loads((installed / "install.json").read_text())
    assert "_internal/base_library.zip" in record["components"]["app"]["files"]


def test_version_1_needs_the_donation_link(monkeypatch):
    """A reminder that can't be missed: 1.0 doesn't ship without the Donate link."""
    import dudecmd

    tool = _release_tool()
    monkeypatch.setattr(dudecmd, "DONATE_URL", "")
    assert not any("DONATE_URL" in p for p in tool.release_blockers("0.10.0"))
    assert any("DONATE_URL" in p for p in tool.release_blockers("1.0.0"))
    monkeypatch.setattr(dudecmd, "DONATE_URL", "https://ko-fi.com/nova")
    assert not any("DONATE_URL" in p for p in tool.release_blockers("1.0.0"))


def test_this_version_is_ready_to_ship():
    assert _release_tool().release_blockers() == []


# -- Linux: the AppImage replaces itself ------------------------------------------------------


def _with_appimage(release, tmp_path, monkeypatch, data=b"new appimage " * 5000):
    """Add a v2 AppImage to update.json the way the release workflow does, serve it, and
    pretend we're running from an old AppImage in ~/Apps."""
    tool = _release_tool()
    built = tmp_path / "built" / "NOVA-2.0.0-x86_64.AppImage"
    built.parent.mkdir()
    built.write_bytes(data)
    m = tool.add_appimage(release["m2"], built, "2.0.0", REPO, SECRET)
    url = f"https://github.com/{REPO}/releases/download/v2.0.0/update.json"
    served = {
        url: json.dumps(m).encode(),
        m["linux"]["appimage"]["url"]: data,
    }
    old_get, old_open = release["get"], release["opener"]
    release["get"] = lambda u: served.get(u) or old_get(u)
    release["opener"] = lambda u, start=0: (
        FakeResponse(served[u][start:], 206 if start else 200)
        if u in served
        else old_open(u, start)
    )
    running = tmp_path / "Apps" / "NOVA.AppImage"
    running.parent.mkdir()
    running.write_bytes(b"old appimage")
    running.chmod(0o755)
    monkeypatch.setenv("APPIMAGE", str(running))
    return m, running, data


def test_signed_update_json_carries_the_appimage(release, tmp_path, monkeypatch):
    m, running, data = _with_appimage(release, tmp_path, monkeypatch)
    assert verify_manifest(m, PUBLIC)  # still valid for every older app too
    entry = m["linux"]["appimage"]
    assert entry["url"].endswith("/v2.0.0/NOVA-2.0.0-x86_64.AppImage")
    assert entry["size"] == len(data)
    offer = _check(release)
    assert offer.appimage == entry and offer.size == len(data)
    monkeypatch.delenv("APPIMAGE")  # not run as an AppImage: nothing to swap
    assert _check(release).appimage is None


def test_appimage_downloads_checks_and_swaps_in(release, tmp_path, monkeypatch):
    m, running, data = _with_appimage(release, tmp_path, monkeypatch)
    offer = _check(release)
    seen = []
    path = client.update_appimage(offer, lambda d, t: seen.append((d, t)), release["opener"])
    assert path == running and running.read_bytes() == data
    assert seen[-1] == (len(data), len(data))
    assert not list(running.parent.glob(".*.part"))
    if os.name != "nt":
        assert running.stat().st_mode & 0o111  # still runnable


def test_appimage_download_resumes(release, tmp_path, monkeypatch):
    m, running, data = _with_appimage(release, tmp_path, monkeypatch)
    offer = _check(release)
    part = running.parent / f".{running.name}.part"
    part.write_bytes(data[:1000])
    client.update_appimage(offer, None, release["opener"])
    assert running.read_bytes() == data


def test_a_damaged_appimage_is_never_swapped_in(release, tmp_path, monkeypatch):
    m, running, data = _with_appimage(release, tmp_path, monkeypatch)
    offer = _check(release)

    def bad(url, start=0):
        return FakeResponse(b"x" * len(data), 200)

    with pytest.raises(client.UpdateError, match="damaged"):
        client.update_appimage(offer, None, bad)
    assert running.read_bytes() == b"old appimage"
    assert not list(running.parent.glob(".*.part"))


def test_appimage_restart_waits_and_starts_clean(monkeypatch, tmp_path):
    started = {}

    class Popen:
        def __init__(self, args, **kw):
            started.update(args=args, **kw)

    monkeypatch.setattr(client.subprocess, "Popen", Popen)
    monkeypatch.setenv("APPDIR", "/tmp/.mount_old")
    monkeypatch.setenv("LD_LIBRARY_PATH", "/tmp/.mount_old/_internal")
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/usr/local/lib")
    target = tmp_path / "NOVA.AppImage"
    client.restart_appimage(target, pid=4321)
    assert started["args"][-2:] == ["4321", str(target)]  # waits for us to close first
    env = started["env"]
    assert "APPDIR" not in env and env["LD_LIBRARY_PATH"] == "/usr/local/lib"
    assert "LD_LIBRARY_PATH_ORIG" not in env and started["start_new_session"]


def test_screen_reading_models_come_to_every_install():
    """A speech tier you don't have stays away; the OCR models come along regardless."""
    manifest = {
        "components": {
            "app": {"sha256": "a2"},
            "model-small.en": {"sha256": "s1"},
            "model-ocr": {"sha256": "o1"},
        }
    }
    install = {"components": {"app": {"sha256": "a1"}}}
    assert client.changed_components(manifest, install) == ["app", "model-ocr"]
    install["components"]["model-ocr"] = {"sha256": "o1"}
    assert client.changed_components(manifest, install) == ["app"]
    assert component_of("models/ocr/en_PP-OCRv5_mobile_rec_onnx/inference.onnx") == "model-ocr"


def test_the_backup_holds_no_program_anything_could_start(release):
    """The old program went into the backup whole, and a shortcut or search could
    start it there, without the files that stayed put: "Failed to load Python DLL"."""
    installed = release["installed"]
    offer = _check(release)
    staged = client.download(offer, opener=release["opener"])
    assert swap.run(client.prepare(offer, staged, installed, restart=False), wait=False,
                    start_app=False)  # fmt: skip
    backup = client.last_backup() / "files"
    assert not list(backup.rglob("*.exe"))
    assert (backup / "NOVA.exe.old").read_text() == "app v1"
    assert swap.run(client.prepare_rollback(installed), wait=False, start_app=False)
    assert (installed / "NOVA.exe").read_text() == "app v1"


def test_a_backup_from_before_still_rolls_back(release):
    installed = release["installed"]
    offer = _check(release)
    staged = client.download(offer, opener=release["opener"])
    assert swap.run(client.prepare(offer, staged, installed, restart=False), wait=False,
                    start_app=False)  # fmt: skip
    backup = client.last_backup() / "files"
    (backup / "NOVA.exe.old").rename(backup / "NOVA.exe")  # the old layout
    assert swap.run(client.prepare_rollback(installed), wait=False, start_app=False)
    assert (installed / "NOVA.exe").read_text() == "app v1"


def test_nothing_is_swapped_while_another_process_runs_from_the_install(release, monkeypatch):
    """The Macro Pad helper, say: its files would move to the backup under it."""
    installed = release["installed"]
    offer = _check(release)
    staged = client.download(offer, opener=release["opener"])
    pending = client.prepare(offer, staged, installed, restart=True)
    started = []
    monkeypatch.setattr(swap, "running_from", lambda root: [4242])
    monkeypatch.setattr(swap, "OTHERS_WAIT_S", 0.0)
    monkeypatch.setattr(swap, "wait_for_exit", lambda pid, timeout_s=60.0: True)
    monkeypatch.setattr(swap, "restart", lambda p, *args: started.append(args))
    assert not swap.run(pending, wait=True)
    for rel, text in V1.items():
        assert (installed / rel).read_text() == text
    assert started == [("--update-failed",)] and not pending.exists()
    assert "still running" in (client.updates_root() / "updater.log").read_text()


def test_running_from_finds_this_python():
    import subprocess
    import sys
    from pathlib import Path

    if sys.platform != "win32":
        pytest.skip("Windows only")
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"])
    try:
        found = swap.running_from(Path(sys.executable).parent)
        assert child.pid in found or any(found)  # the venv launcher may start the child
    finally:
        child.kill()


def test_shortcuts_carry_the_apps_taskbar_identity():
    from pathlib import Path

    iss = (Path(__file__).parents[1] / "packaging" / "installer.iss").read_text()
    icons = iss.split("[Icons]")[1].split("[")[0]
    lines = [x for x in icons.splitlines() if x.startswith("Name:")]
    assert lines and all('AppUserModelID: "Existent0.VoidCommand"' in x for x in lines)
