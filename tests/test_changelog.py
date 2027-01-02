"""CHANGELOG.md: the reader, and the rules every release's entry has to follow."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from dudecmd import __version__, changelog

ROOT = Path(__file__).resolve().parents[1]
# The version whose notes are checked: a small update (0.18.2.1) can go without its own.
NOTED = ".".join(__version__.split(".")[:3])

SAMPLE = """# Changelog

Intro text that isn't part of any version.

## 0.12.0 · January 10, 2027

Better matching.

### Highlights

- **Faster.** Commands land sooner.
- **Smarter.** It hears you better,
  even with a long wrapped line.

### Fixes

- A crash on start.

## 0.11.0 · December 3, 2026

### Improvements

- Smaller updates.

## 0.10.0

The Linux one.
"""


def test_parse_versions_sections_and_wrapped_bullets():
    rs = changelog.parse(SAMPLE)
    assert [r.version for r in rs] == ["0.12.0", "0.11.0", "0.10.0"]
    top = rs[0]
    assert top.date == "January 10, 2027" and top.summary == "Better matching."
    assert top.highlights == [
        "**Faster.** Commands land sooner.",
        "**Smarter.** It hears you better, even with a long wrapped line.",
    ]
    assert top.sections["Fixes"] == ["A crash on start."]
    assert rs[1].highlights == [] and rs[1].summary == ""  # no summary, no Highlights
    assert rs[2].date == "" and rs[2].summary == "The Linux one." and rs[2].sections == {}
    assert top.text.startswith("Better matching.")
    assert not any(line.startswith("## ") for line in top.text.splitlines())


def test_which_versions_are_new():
    rs = changelog.parse(SAMPLE)
    names = lambda seen, cur: [r.version for r in changelog.newer_than(rs, seen, cur)]  # noqa: E731
    assert names("0.10.0", "0.12.0") == ["0.12.0", "0.11.0"]  # skipped ones too
    assert names("0.11.0", "0.12.0") == ["0.12.0"]
    assert names("0.12.0", "0.12.0") == []
    assert names(None, "0.12.0") == ["0.12.0"]  # from before What's New: just this one
    assert names("0.12.0", "0.11.0") == []  # rolled back
    assert changelog.version_key("0.10.0") > changelog.version_key("0.9.1")


def test_the_real_changelog_reads_and_this_version_has_an_entry():
    rs = changelog.parse((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
    versions = [r.version for r in rs]
    assert versions == sorted(versions, key=changelog.version_key, reverse=True)
    entry = changelog.find(rs, NOTED)
    assert entry is not None, f"CHANGELOG.md needs a {NOTED} entry"
    assert entry.summary and len(entry.highlights) <= changelog.MAX_HIGHLIGHTS
    for r in rs:
        assert set(r.sections) <= set(changelog.SECTIONS), r.version


def _release_tool():
    spec = importlib.util.spec_from_file_location("release_tool", ROOT / "tools" / "release.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_release_needs_a_changelog_entry_and_the_page_shows_it():
    tool = _release_tool()
    assert any("CHANGELOG.md" in p for p in tool.release_blockers("0.99.0"))
    assert not tool.release_blockers("0.99.0.1")  # a small update: no notes needed
    assert "What's New" not in tool.release_notes("0.99.0.1", "owner/repo")
    assert tool.discord_message("0.99.0.1", "owner/repo") is None
    notes = tool.release_notes(NOTED, "owner/repo")
    assert notes.index("## Download") < notes.index(f"## What's New in {NOTED}")
    entry = changelog.find(changelog.load(), NOTED)
    # The first line of the entry, whichever section it's in (a fix-only release has
    # no Highlights).
    bullets = [b for name in changelog.SECTIONS for b in entry.sections.get(name, [])]
    assert bullets[0].split(".**")[0][:60] in notes and "owner/repo/blob/main/CHANGELOG.md" in notes


def test_discord_patch_notes_fit_one_embed_and_ping_nobody(monkeypatch):
    tool = _release_tool()
    msg = tool.discord_message(NOTED, "owner/repo")
    embed = msg["embeds"][0]
    assert NOTED in embed["title"] and embed["url"].endswith(f"/v{NOTED}")
    assert 0 < len(embed["description"]) <= tool.EMBED_LIMIT
    assert msg["allowed_mentions"] == {"parse": []}
    assert tool.discord_message("0.0.1", "owner/repo") is None
    # Without the secret it says so and posts nothing.
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)
    tool.cmd_announce(type("A", (), {"repo": "owner/repo"})())


def test_release_page_lists_only_the_downloads_with_checksums(tmp_path):
    tool = _release_tool()
    for name in ("NOVA-Setup-1.0.0.exe", "NOVA-1.0.0-x86_64.AppImage", "update.json"):
        (tmp_path / name).write_bytes(b"x")
    files = tool.downloads(tmp_path)
    assert [f.name for f in files] == [
        "NOVA-1.0.0-x86_64.AppImage",
        "NOVA-Setup-1.0.0.exe",
    ]
    notes = tool.release_notes(NOTED, "owner/repo", files)
    assert notes.index(f"## What's New in {NOTED}") < notes.index("## Checksums")
    assert "  NOVA-Setup-1.0.0.exe" in notes and "update.json" not in notes
