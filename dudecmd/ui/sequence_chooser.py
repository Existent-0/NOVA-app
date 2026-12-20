"""Pick which sequences to export or import: one, a few, or all of them."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
)

from dudecmd.ui.widgets.common import PALETTE, label, row

INDEX_ROLE = Qt.ItemDataRole.UserRole
SEARCH_ROLE = Qt.ItemDataRole.UserRole + 1
TEXT_ROLE = Qt.ItemDataRole.UserRole + 2


TAG = "   · added "


class OrderTag(QStyledItemDelegate):
    """Draws "added 1st" after a ticked sequence's name in the accent color, so the
    order stands out."""

    def paint(self, p, option, index) -> None:
        text = index.data(Qt.ItemDataRole.DisplayRole) or ""
        name, _, rest = text.partition("\n")
        if TAG not in name:
            super().paint(p, option, index)
            return
        plain, _, when = name.partition(TAG)
        opt = type(option)(option)
        self.initStyleOption(opt, index)
        opt.text = plain + "\n" + rest if rest else plain
        style = opt.widget.style() if opt.widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, p, opt.widget)
        r = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, opt, opt.widget)
        fm = opt.fontMetrics
        x = r.left() + 4 + fm.horizontalAdvance(plain) + fm.horizontalAdvance("   ")
        p.save()
        f = QFont(opt.font)
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        p.setPen(QColor(PALETTE.get("accent_light", PALETTE["text"])))
        top = r.top() + (r.height() - fm.height() * (2 if rest else 1)) // 2
        p.drawText(x, top + fm.ascent(), f"added {when}")
        p.restore()


def ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


class SequenceChooser(QDialog):
    """A tick box per sequence, with a search box to narrow the list.
    `checked`: positions ticked to start with (None: all). `details`: an optional second
    line per sequence (its phrases and steps), which search also looks through."""

    def __init__(
        self,
        parent,
        title: str,
        text: str,
        names: list[str],
        ok_text: str,
        checked: set[int] | None = None,
        details: list[str] | None = None,
        ordered: bool = False,
    ) -> None:
        """ordered: chosen() lists them in the order they were ticked, and each row says
        where it comes (Add Sequence copies them in that order)."""
        super().__init__(parent)
        self.ordered = ordered
        self.order: list[int] = []  # ticked positions, first ticked first
        self.setWindowTitle(title)
        self.resize(500, 540)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 14)
        lay.setSpacing(10)
        lay.addWidget(label(title, "title"))
        lay.addWidget(label(text, "subtitle", wrap=True))
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search sequences by name or phrase")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        lay.addWidget(self.search)
        self.list = QListWidget()
        self.list.setObjectName("keyList")
        if ordered:
            self.list.setItemDelegate(OrderTag(self.list))
        for i, name in enumerate(names):
            extra = details[i] if details and i < len(details) else ""
            it = QListWidgetItem(f"{name}\n{extra}" if extra else name)
            it.setData(INDEX_ROLE, i)
            it.setData(TEXT_ROLE, it.text())
            it.setData(SEARCH_ROLE, f"{name} {extra}".lower())
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            on = checked is None or i in checked
            it.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
            self.list.addItem(it)
        self.list.itemChanged.connect(lambda _it: self._update())
        self.list.itemDoubleClicked.connect(self._flip_row)
        lay.addWidget(self.list, 1)
        all_ = QPushButton("Select All")
        all_.setToolTip("Ticks every sequence the search is showing.")
        all_.clicked.connect(lambda: self._set_shown(True))
        none = QPushButton("Select None")
        none.setToolTip("Unticks every sequence the search is showing.")
        none.clicked.connect(lambda: self._set_shown(False))
        self.count = label("", "muted")
        lay.addLayout(row(all_, none, self.count, spacing=8))
        buttons = QDialogButtonBox()
        self.ok = buttons.addButton(ok_text, QDialogButtonBox.ButtonRole.AcceptRole)
        self.ok.setObjectName("primary")
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self._update()

    def _flip_row(self, it: QListWidgetItem) -> None:
        """Double-clicking a row ticks or unticks it, as well as the tick box itself."""
        on = it.checkState() == Qt.CheckState.Checked
        it.setCheckState(Qt.CheckState.Unchecked if on else Qt.CheckState.Checked)

    def _filter(self, text: str) -> None:
        words = text.lower().split()
        for i in range(self.list.count()):
            it = self.list.item(i)
            hay = it.data(SEARCH_ROLE)
            it.setHidden(not all(w in hay for w in words))
        self._update()

    def _set_shown(self, on: bool) -> None:
        state = Qt.CheckState.Checked if on else Qt.CheckState.Unchecked
        for i in range(self.list.count()):
            it = self.list.item(i)
            if not it.isHidden():
                it.setCheckState(state)

    def chosen(self) -> list[int]:
        """Positions of the ticked sequences, hidden by the search or not. In the order
        they were ticked when the chooser is ordered."""
        if self.ordered:
            return list(self.order)
        return [
            self.list.item(i).data(INDEX_ROLE)
            for i in range(self.list.count())
            if self.list.item(i).checkState() == Qt.CheckState.Checked
        ]

    def _sync_order(self) -> None:
        ticked = {
            self.list.item(i).data(INDEX_ROLE)
            for i in range(self.list.count())
            if self.list.item(i).checkState() == Qt.CheckState.Checked
        }
        self.order = [i for i in self.order if i in ticked]
        # Newly ticked go last; ones ticked together (Select All) go in list order.
        self.order += sorted(ticked - set(self.order))
        self.list.blockSignals(True)
        for r in range(self.list.count()):
            it = self.list.item(r)
            idx = it.data(INDEX_ROLE)
            text = it.data(TEXT_ROLE)
            if idx in self.order:
                name, _, rest = text.partition("\n")
                text = f"{name}{TAG}{ordinal(self.order.index(idx) + 1)}" + (
                    f"\n{rest}" if rest else ""
                )
            it.setText(text)
        self.list.blockSignals(False)

    def _update(self) -> None:
        if self.ordered:
            self._sync_order()
        n = len(self.chosen())
        shown = sum(not self.list.item(i).isHidden() for i in range(self.list.count()))
        total = self.list.count()
        text = f"{n} of {total} picked"
        if shown < total:
            text += f" · showing {shown}"
        self.count.setText(text)
        self.ok.setEnabled(n > 0)
