"""A yes/no question in the app's own look: title, a line or two, and two buttons."""

from __future__ import annotations

from PySide6.QtWidgets import QDialog, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from dudecmd.ui.widgets.common import label


class ConfirmDialog(QDialog):
    def __init__(
        self,
        parent: QWidget | None,
        title: str,
        text: str,
        action: str,
        *,
        danger: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(420)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)
        lay.addWidget(label(title, "title"))
        lay.addWidget(label(text, "subtitle", wrap=True))
        lay.addSpacing(6)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.ok = QPushButton(action)
        self.ok.setObjectName("danger" if danger else "primary")
        self.ok.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(self.ok)
        buttons.addWidget(cancel)
        lay.addLayout(buttons)
        cancel.setDefault(True)  # Enter never deletes by accident
        cancel.setFocus()


def confirm(
    parent: QWidget | None, title: str, text: str, action: str, *, danger: bool = False
) -> bool:
    """Ask, and say whether the user clicked `action`."""
    return (
        ConfirmDialog(parent, title, text, action, danger=danger).exec()
        == QDialog.DialogCode.Accepted
    )
