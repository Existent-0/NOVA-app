"""New command set: pick a name and how you want to work (Specific or Total Mapping)."""

from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QLineEdit,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from dudecmd.store.commands import SPECIFIC, STANDARD, TOTAL
from dudecmd.store.files import user_files_root
from dudecmd.ui.widgets.common import label

FILE_FILTER = "Command sets (*.json)"
MODE_INFO = {
    SPECIFIC: (
        "Specific Mapping",
        "Start with an empty list and add only the commands you want. Best for a handful "
        "of voice commands for things you do often.",
    ),
    STANDARD: (
        "Standard Mapping  (recommended)",
        "Lists every action you already have a keybind for in the same groups as the "
        "in-game keybind menu. Give phrases to the ones you want to say.",
    ),
    TOTAL: (
        "Total Mapping  (for full immersion)",
        "Lists every action in the game, bound or not. Phrases on unbound actions start "
        "working as soon as you bind a key in-game.",
    ),
}


def sets_dir() -> Path:
    d = user_files_root()
    d.mkdir(parents=True, exist_ok=True)
    return d


def safe_filename(name: str) -> str:
    base = re.sub(r"[^\w\- ]+", "", name).strip() or "commands"
    return base + ".json"


def as_set_path(path: str | Path) -> Path:
    """Command sets are plain .json files (older ones ending .dudecmd.json still open)."""
    p = Path(path)
    return p if p.suffix.lower() == ".json" else p.with_name(p.name + ".json")


class ModePicker(QWidget):
    """Two big radio choices with explanations."""

    def __init__(self, mode: str = STANDARD, parent=None) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.group = QButtonGroup(self)
        self.buttons: dict[str, QRadioButton] = {}
        for m in (SPECIFIC, STANDARD, TOTAL):
            title, text = MODE_INFO[m]
            box = QFrame()
            box.setObjectName("panel")
            bl = QVBoxLayout(box)
            rb = QRadioButton(title)
            rb.setStyleSheet("font-weight: 600;")
            self.group.addButton(rb)
            self.buttons[m] = rb
            bl.addWidget(rb)
            bl.addWidget(label(text, "muted", wrap=True))
            lay.addWidget(box)
        self.buttons.get(mode, self.buttons[STANDARD]).setChecked(True)

    def mode(self) -> str:
        return next(m for m, b in self.buttons.items() if b.isChecked())


class NewSetDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("New Command Set")
        self.resize(580, 500)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 14)
        lay.setSpacing(10)
        lay.addWidget(label("New Command Set", "title"))
        lay.addWidget(
            label(
                "A command set is your list of voice phrases. You can keep several (like "
                "one for mining, one for combat) and switch between them.",
                "subtitle",
                wrap=True,
            )
        )
        self.name = QLineEdit()
        self.name.setPlaceholderText("Name, e.g. “Combat”")
        lay.addWidget(self.name)
        lay.addWidget(label("How do you want to set it up?", "section"))
        self.picker = ModePicker()
        lay.addWidget(self.picker)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Create")
        buttons.button(QDialogButtonBox.StandardButton.Ok).setObjectName("primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def set_name(self) -> str:
        return self.name.text().strip() or "My Commands"

    def path(self) -> Path:
        p = sets_dir() / safe_filename(self.set_name())
        n = 2
        while p.exists():
            p = sets_dir() / safe_filename(f"{self.set_name()} {n}")
            n += 1
        return p
