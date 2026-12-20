"""Strict or relaxed matching for one phrase: right-click a phrase in a phrase list.

Strict: the phrase has to be heard almost exactly (good for risky commands).
Relaxed: a rougher match is enough (good for words the recognizer often gets wrong).
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import QListWidget, QMenu, QStyledItemDelegate

from dudecmd.ui.widgets.common import PALETTE

MODE_ROLE = Qt.ItemDataRole.UserRole + 7
LABELS = {"strict": "STRICT", "relaxed": "RELAXED"}
TIPS = {
    "strict": "Strict: only runs when this phrase is heard almost exactly.",
    "relaxed": "Relaxed: a rougher match is enough to run it.",
}


class PhraseModeDelegate(QStyledItemDelegate):
    """Draws a small STRICT or RELAXED tag at the right of a phrase."""

    def paint(self, p: QPainter, option, index) -> None:
        super().paint(p, option, index)
        mode = index.data(MODE_ROLE)
        if mode not in LABELS:
            return
        text = LABELS[mode]
        f = QFont(option.font)
        f.setPointSizeF(max(6.5, f.pointSizeF() * 0.72))
        f.setWeight(QFont.Weight.DemiBold)
        fm = QFontMetrics(f)
        w, h = fm.horizontalAdvance(text) + 10, fm.height() + 2
        r = option.rect
        box = QRectF(r.right() - w - 6, r.center().y() - h / 2 + 0.5, w, h)
        color = QColor(PALETTE["warning"] if mode == "strict" else PALETTE["accent_light"])
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(color)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(box, 3, 3)
        p.setFont(f)
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        p.restore()


def install(
    lst: QListWidget,
    get_modes: Callable[[], dict[str, str]],
    set_mode: Callable[[str, str], None],
) -> None:
    """Right-click menu and tags for a phrase list. `set_mode(phrase, "")` clears it."""
    lst.setItemDelegate(PhraseModeDelegate(lst))
    lst.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

    def menu(pos) -> None:
        item = lst.itemAt(pos)
        if item is None:
            return
        phrase = " ".join(item.text().split())
        now = get_modes().get(phrase, "")
        m = QMenu(lst)
        for mode, text in (
            ("", "Match Normally"),
            ("strict", "Match Strictly (needs a close match)"),
            ("relaxed", "Match Loosely (easier to trigger)"),
        ):
            a = m.addAction(text)
            a.setCheckable(True)
            a.setChecked(mode == now)
            a.triggered.connect(lambda _=False, md=mode: set_mode(phrase, md))
        m.exec(lst.viewport().mapToGlobal(pos))

    lst.customContextMenuRequested.connect(menu)
    lst.setToolTip(
        "Double-click a phrase to edit it. Right-click it to make it match strictly or loosely."
    )


def tag(lst: QListWidget, modes: dict[str, str]) -> None:
    """Show each phrase's mode (call after filling the list)."""
    for i in range(lst.count()):
        it = lst.item(i)
        mode = modes.get(" ".join(it.text().split()), "")
        it.setData(MODE_ROLE, mode or None)
        it.setToolTip(TIPS.get(mode, ""))


def prune(modes: dict[str, str], phrases: list[str]) -> dict[str, str]:
    """Forget modes for phrases that were removed or renamed."""
    return {p: m for p, m in modes.items() if p in phrases and m}
