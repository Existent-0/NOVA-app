"""The Builder shell (DESIGN.md §11): one question per page, a step caption, a title and a
subtitle, and a footer with Back, Next (or Apply) and Cancel. The Keybind Builder uses it;
the pages only gather answers, and only the last page writes anything.

Choice cards live here too: a name, one muted line, picked with an accent edge. In a radio
group the arrows move between them and Space picks.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractButton,
    QButtonGroup,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from dudecmd.ui.widgets.common import MOTION, label


class ChoiceCard(QPushButton):
    """A big checkable button: a name and a line under it."""

    def __init__(self, title: str, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("choiceCard")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(title)
        self.setAccessibleDescription(text)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 11)
        lay.setSpacing(2)
        self.title = label(title, "cardTitle")
        self.text = label(text, "muted", wrap=True)
        for w in (self.title, self.text):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            lay.addWidget(w)
        self.text.setVisible(bool(text))

    def sizeHint(self):  # noqa: N802 - the labels decide the height
        return self.layout().sizeHint()

    def minimumSizeHint(self):  # noqa: N802
        return self.layout().minimumSize()

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, w: int) -> int:  # noqa: N802
        return self.layout().heightForWidth(w)

    def changeEvent(self, event) -> None:  # noqa: N802
        if event.type() == QEvent.Type.EnabledChange:
            for w in (self.title, self.text):
                w.setProperty("off", not self.isEnabled())
                w.style().unpolish(w)
                w.style().polish(w)
        super().changeEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        """Arrows move between the cards of one group, the way radio buttons do."""
        step = {
            Qt.Key.Key_Down: 1,
            Qt.Key.Key_Right: 1,
            Qt.Key.Key_Up: -1,
            Qt.Key.Key_Left: -1,
        }.get(event.key())
        group = self.group()
        if step is None or group is None:
            super().keyPressEvent(event)
            return
        cards = [b for b in group.buttons() if b.isEnabled() and b.isVisible()]
        if self in cards:
            nxt = cards[(cards.index(self) + step) % len(cards)]
            nxt.setFocus(Qt.FocusReason.TabFocusReason)
            if group.exclusive():
                nxt.setChecked(True)


def card_group(parent: QWidget, exclusive: bool = True) -> QButtonGroup:
    g = QButtonGroup(parent)
    g.setExclusive(exclusive)
    return g


class BuilderPage(QWidget):
    """One question. `changed` says the answer moved, so Next can wake up."""

    changed = Signal()
    optional = False  # shows Skip on the left
    apply_text = ""  # the last page's purple button, "Apply"

    def __init__(self, title: str, subtitle: str = "") -> None:
        super().__init__()
        self.title = title
        self.subtitle = subtitle
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(10)

    def complete(self) -> bool:
        """Next stays off until this is True."""
        return True

    def entering(self) -> None:
        """Just shown: fill in anything that depends on earlier pages."""

    def left(self) -> None:
        """No longer shown (another page, or the builder closed): stop listening."""


class BuilderShell(QDialog):
    """Pages, a caption and title above them, and the footer below."""

    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumSize(640, 520)
        self.resize(760, 640)
        self.pages: list[BuilderPage] = []
        self.index = -1
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 16)
        lay.setSpacing(4)
        self.step = label("", "statCaption")
        self.heading = label("", "title")
        self.sub = label("", "subtitle", wrap=True)
        lay.addWidget(self.step)
        lay.addWidget(self.heading)
        lay.addWidget(self.sub)
        lay.addSpacing(12)
        self.stack = QStackedWidget()
        lay.addWidget(self.stack, 1)
        lay.addSpacing(10)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.skip = QPushButton("Skip")
        self.skip.setObjectName("rowLink")
        self.skip.setCursor(Qt.CursorShape.PointingHandCursor)
        self.skip.clicked.connect(self.skip_page)
        foot.addWidget(self.skip)
        foot.addStretch(1)
        self.back = QPushButton("Back")
        self.back.clicked.connect(self.previous)
        self.next_btn = QPushButton("Next")
        self.next_btn.setObjectName("primary")
        self.next_btn.clicked.connect(self.next)
        self.cancel = QPushButton("Cancel")
        self.cancel.clicked.connect(self.reject)
        for b in (self.back, self.next_btn, self.cancel):
            b.setAutoDefault(False)
            foot.addWidget(b)
        lay.addLayout(foot)
        self.swap = None

    # -- pages --
    def set_pages(self, pages: list[BuilderPage]) -> None:
        """The pages from here on. Pages already in the stack are kept, the rest added."""
        for p in self.pages:
            if p not in pages:
                self.stack.removeWidget(p)
                if not self.keeps(p):
                    p.deleteLater()
        for p in pages:
            if self.stack.indexOf(p) < 0:
                self.stack.addWidget(p)
            if not p.property("wired"):
                p.changed.connect(self._update)
                p.setProperty("wired", True)
        self.pages = list(pages)
        self._update()

    def keeps(self, page: BuilderPage) -> bool:
        """Hook: a page that leaves the list but may come back (don't delete it)."""
        return False

    def page(self) -> BuilderPage | None:
        return self.pages[self.index] if 0 <= self.index < len(self.pages) else None

    def go(self, i: int) -> None:
        if not 0 <= i < len(self.pages):
            return
        way = 1 if i > self.index else -1
        old = self.stack.grab() if self.index >= 0 and not MOTION.get("reduced") else None
        if self.page() is not None and i != self.index:
            self.page().left()
        self.index = i
        page = self.pages[i]
        page.entering()
        self.stack.setCurrentWidget(page)
        self.heading.setText(page.title)
        self.sub.setText(page.subtitle)
        self.sub.setVisible(bool(page.subtitle))
        self._update()
        self.went(page)
        _focus_first(page)
        if old is not None:
            self._slide(old, way)

    def went(self, page: BuilderPage) -> None:
        """Hook: a page was just shown."""

    def _slide(self, old, way: int) -> None:
        from dudecmd.ui.widgets.chrome import PageSwap

        if self.swap is None:
            self.swap = PageSwap(self)
        rect = self.stack.geometry()
        new = self.grab(rect)
        self.swap.setGeometry(rect)
        self.swap.run(old, new, way)

    def next(self) -> None:
        page = self.page()
        if page is None or not page.complete():
            return
        if self.index == len(self.pages) - 1:
            self.finish()
            return
        self.leaving(page)
        self.go(self.index + 1)

    def skip_page(self) -> None:
        """Skip moves on from an optional page whether or not it was finished."""
        page = self.page()
        if page is None or not page.optional or self.index >= len(self.pages) - 1:
            return
        self.leaving(page)
        self.go(self.index + 1)

    def previous(self) -> None:
        if self.index > 0:
            self.go(self.index - 1)

    def leaving(self, page: BuilderPage) -> None:
        """Hook: Next was pressed on this page (it may change the pages after it)."""

    def count_known(self) -> bool:
        """Hook: False while a later answer can still add or remove pages."""
        return True

    def finish(self) -> None:
        """Hook: the last page's Apply."""
        self.accept()

    def _update(self) -> None:
        page = self.page()
        n = len(self.pages)
        of = f" of {n}" if self.count_known() else ""  # never a total that grows later
        self.step.setText(f"Step {self.index + 1}{of}" if page else "")
        self.back.setVisible(self.index > 0)
        last = self.index == n - 1
        self.next_btn.setText((page.apply_text or "Apply") if last and page else "Next")
        self.next_btn.setEnabled(bool(page) and page.complete())
        self.skip.setVisible(bool(page) and page.optional and not last)

    # -- leaving --
    def done(self, result: int) -> None:
        if self.page() is not None:
            self.page().left()
        super().done(result)

    def has_answers(self) -> bool:
        return False

    def reject(self) -> None:
        """Esc and Cancel ask first, when there's something to lose."""
        if self.has_answers():
            from dudecmd.ui.widgets.confirm import confirm

            if not confirm(
                self,
                "Stop Building?",
                "Your answers are kept, so you can pick up here next time.",
                "Stop",
            ):
                return
        super().reject()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.next_btn.isEnabled() and not isinstance(self.focusWidget(), QAbstractButton):
                self.next()
                return
            if isinstance(self.focusWidget(), ChoiceCard) and self.next_btn.isEnabled():
                self.next()
                return
        super().keyPressEvent(event)


def _focus_first(page: QWidget) -> None:
    """The picked card if there is one, else the first thing Tab reaches."""
    can = [
        w
        for w in page.findChildren(QWidget)
        if w.focusPolicy() & Qt.FocusPolicy.TabFocus and w.isEnabled()
    ]
    picked = [w for w in can if isinstance(w, ChoiceCard) and w.isChecked()]
    target = (picked or can or [page])[0]
    target.setFocus(Qt.FocusReason.TabFocusReason)


class _Column(QWidget):
    """Scrolls rather than squeezing its rows (segments have no height of their own)."""

    def minimumSizeHint(self):  # noqa: N802
        from PySide6.QtCore import QSize

        return QSize(0, self.layout().sizeHint().height())


def scroll_body(page: BuilderPage) -> QVBoxLayout:
    """A scrolling column for long pages (the essentials, the review)."""
    area = QScrollArea()
    area.setObjectName("builderArea")  # a scroll bar you can see (style.qss)
    area.setWidgetResizable(True)
    area.setFrameShape(QScrollArea.Shape.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    inner = _Column()
    inner.setObjectName("builderScroll")
    lay = QVBoxLayout(inner)
    lay.setContentsMargins(0, 0, 6, 0)
    lay.setSpacing(6)
    area.setWidget(inner)
    page.body.addWidget(area, 1)
    page.scroll_area = area
    return lay


def tag(text: str, name: str = "muted") -> QLabel:
    w = label(text, name)
    w.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
    return w


class SharedNote(QWidget):
    """A warning that folds: "⚠ Shared with 3 other actions", with an arrow that opens
    the whole list. Sharing a key is allowed; this only says so."""

    def __init__(self, parent: QWidget | None = None) -> None:
        from PySide6.QtWidgets import QToolButton

        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self.head = QToolButton()
        self.head.setObjectName("sharedToggle")
        self.head.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.head.setArrowType(Qt.ArrowType.RightArrow)
        self.head.setCheckable(True)
        self.head.setCursor(Qt.CursorShape.PointingHandCursor)
        self.head.toggled.connect(self._open)
        self.list = label("", "muted", wrap=True)
        self.list.setContentsMargins(18, 0, 0, 0)
        self.list.hide()
        self.fix = QPushButton("Unbind")  # beside the warning it answers
        self.fix.setObjectName("sharedFix")
        self.fix.setCursor(Qt.CursorShape.PointingHandCursor)
        self.fix.clicked.connect(self._fix)
        self.fix.hide()
        self.offers: list = []
        line = QHBoxLayout()
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(10)
        line.addWidget(self.head)
        line.addWidget(self.fix)
        line.addStretch(1)
        lay.addLayout(line)
        lay.addWidget(self.list)
        self.hide()

    def offer(self, offers: list) -> None:
        """(name, unbind it) for each other action on the button: one acts at once, more
        open a menu with each by name and all of them."""
        self.offers = offers
        self.fix.setVisible(bool(offers))
        if offers:
            many = len(offers) > 1
            self.fix.setToolTip(
                "Pick which of the others loses this button" if many
                else f"Take this button away from {offers[0][0]}"
            )  # fmt: skip
            self.fix.setAccessibleName(
                "Unbind the others from this button" if many else f"Unbind {offers[0][0]}"
            )

    def fix_items(self) -> list:
        """What Unbind opens when several share the button: each by name, then all."""
        out = [(f"Unbind From {name}", do) for name, do in self.offers]
        n = len(self.offers)
        out += [None, ("Unbind From Both" if n == 2 else f"Unbind From All {n}", self._all)]
        return out

    def _all(self) -> None:
        for _name, do in list(self.offers):
            do()

    def _fix(self) -> None:
        if len(self.offers) == 1:
            self.offers[0][1]()
            return
        from PySide6.QtWidgets import QMenu

        m = QMenu(self)
        for item in self.fix_items():
            m.addSeparator() if item is None else m.addAction(*item)
        m.exec(self.fix.mapToGlobal(self.fix.rect().bottomLeft()))

    def set(self, names: list[str], head: str = "") -> None:
        from dudecmd.binds.builder import shared_text

        self.setVisible(bool(names))
        if not names:
            return
        self.head.setText("⚠ " + (head or shared_text(names)))
        self.head.setAccessibleName(self.head.text())
        self.list.setText("\n".join(names))
        one = len(names) == 1 and not head  # the name is already in the line
        self.head.setArrowType(
            Qt.ArrowType.NoArrow if one else
            Qt.ArrowType.DownArrow if self.head.isChecked() else Qt.ArrowType.RightArrow
        )  # fmt: skip
        self.head.setCheckable(not one)  # never grayed out: the warning stays readable
        self.list.setVisible(self.head.isChecked() and not one)

    def _open(self, on: bool) -> None:
        self.head.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
        self.list.setVisible(on)
