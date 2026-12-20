"""The layout NOVA saves in the game's list before it first changes the keybinds."""

from __future__ import annotations

from pathlib import Path

BEFORE_NAME = "Before_NOVA"  # the layout saved before NOVA first changes binds
OLD_BEFORE_NAME = "Before_Void_Command"  # its name until 0.16.1


def rename_old_before(config: dict) -> list[str]:
    """The "Before" layouts saved before 0.16.1 carry the old name in the game's list.
    Give each the new one, file and label both. Returns the files renamed."""
    kept = config.get("binds", {}).get("before_layout", {})
    done = []
    for channel, value in list(kept.items()):
        old = Path(value) if value else None
        if old is None or OLD_BEFORE_NAME not in old.name or not old.is_file():
            continue
        new = old.with_name(old.name.replace(OLD_BEFORE_NAME, BEFORE_NAME))
        try:
            if not new.exists():
                text = old.read_text(encoding="utf-8")
                new.write_text(text.replace(f'"{OLD_BEFORE_NAME}"', f'"{BEFORE_NAME}"'), "utf-8")
            old.unlink()
        except OSError:
            continue
        kept[channel] = str(new)
        done.append(new.name)
    return done
