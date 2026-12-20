"""The mouse wheel never changes a field you happen to pass over.

Dropdowns, number boxes and sliders ignore the wheel everywhere in the app, even after
you've clicked into them, so scrolling a page never stops on one or changes its value.
An open dropdown's list still scrolls. A small list inside a scrolling page only takes
the wheel once you've clicked into it; until then the wheel scrolls the page.
"""

from __future__ import annotations

from PySide6.QtCore import QObject
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QAbstractSlider,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QScrollArea,
    QScrollBar,
    QWidget,
)

_TAKERS = (QComboBox, QAbstractSpinBox, QAbstractSlider, QAbstractScrollArea)


def _taker(w: QWidget | None) -> QWidget | None:
    """The wheel-using widget the event is for: the box itself, or the list whose
    viewport (or a widget inside it) is under the mouse."""
    while w is not None:
        if isinstance(w, QScrollBar):
            return None  # a scrollbar is always fair game
        if isinstance(w, _TAKERS):
            return w
        w = w.parentWidget()
    return None


def _page(w: QWidget) -> QScrollArea | None:
    """The scrolling page w sits in, if that page can scroll."""
    p = w.parentWidget()
    while p is not None:
        if isinstance(p, QScrollArea) and p is not w:
            bar = p.verticalScrollBar()
            if bar.maximum() > bar.minimum():
                return p
        p = p.parentWidget()
    return None


def _engaged(w: QWidget) -> bool:
    """Clicked into (has keyboard focus, itself or something inside it)."""
    f = QApplication.focusWidget()
    return f is not None and (f is w or w.isAncestorOf(f))


class WheelGuard(QObject):
    # Qt calls this for every event in the app, so the first check is the cheapest one.
    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt override
        if not isinstance(event, QWheelEvent) or not isinstance(obj, QWidget):
            return False
        w = _taker(obj)
        if w is None:
            return False
        field = isinstance(w, (QComboBox, QAbstractSpinBox, QAbstractSlider))
        page = _page(w)
        if page is None or w.window() is not page.window():
            # Nothing to scroll instead. (An open dropdown's list is its own window, and
            # isn't a field, so it scrolls as usual.)
            return field
        if not field and _engaged(w):
            return False
        # Scroll the page instead, by the same amount it would have scrolled itself.
        bar = page.verticalScrollBar()
        steps = event.angleDelta().y() / 120
        if not steps:
            return True
        lines = QApplication.wheelScrollLines()
        bar.setValue(bar.value() - round(steps * lines * bar.singleStep()))
        return True


def install(app: QApplication) -> None:
    """Once per app."""
    if getattr(app, "_wheel_guard", None) is None:
        app._wheel_guard = WheelGuard(app)
        app.installEventFilter(app._wheel_guard)
