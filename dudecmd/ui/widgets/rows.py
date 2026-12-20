"""How rows look in the app's lists: a bright edge on the selected row, binds drawn as
keycaps, a small status dot, and the theme's line icons for buttons."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTreeWidget,
    QWidget,
)

from dudecmd.ui.widgets.common import PALETTE

# Line icons: a touch taller than the words beside them, and bigger on a button that has
# only the icon, so it fills its button instead of floating in it.
ICON_SIZE = QSize(17, 17)
ICON_ONLY_SIZE = QSize(18, 18)
SMALL_ICON_SIZE = QSize(14, 14)  # the little play buttons beside a reply or a voice
_scale = {"text": 1.0}  # Settings › Accessibility › Text size: icons grow with the words


def icon_size(base: QSize) -> QSize:
    """`base` at the current text size."""
    k = _scale["text"]
    return QSize(round(base.width() * k), round(base.height() * k))


def size_icon(button: QAbstractButton, base: QSize) -> None:
    """Size a button's icon, and keep it in step when the text size changes."""
    button.setProperty("iconBase", base)
    button.setIconSize(icon_size(base))


def rescale_icons(app, factor: float) -> None:
    """The text size changed: every icon sized with size_icon follows it."""
    _scale["text"] = factor
    for w in app.allWidgets():
        base = w.property("iconBase")
        if isinstance(base, QSize) and isinstance(w, QAbstractButton):
            w.setIconSize(icon_size(base))


_icons: dict[str, QIcon] = {}


def _icon_dirs() -> list[Path]:
    from dudecmd.ui.theme import DEFAULT_THEME, theme_dirs

    return [d / "images" / "icons" for d in theme_dirs(DEFAULT_THEME)]


def theme_icon(name: str) -> QIcon:
    """A line icon from the theme (images/icons/<name>.svg), or an empty icon."""
    if name not in _icons:
        path = next((d / f"{name}.svg" for d in _icon_dirs() if (d / f"{name}.svg").exists()), None)
        _icons[name] = QIcon(str(path)) if path else QIcon()
    return _icons[name]


def set_icon(button: QAbstractButton, name: str, size: QSize | None = None) -> None:
    """The theme's icon, sized for the button: ICON_ONLY_SIZE when it has no words."""
    button.setIcon(theme_icon(name))
    size_icon(button, size or (ICON_SIZE if button.text() else ICON_ONLY_SIZE))


def _c(key: str, fallback: str) -> QColor:
    return QColor(PALETTE.get(key, fallback))


def _mix(a: QColor, b: QColor, t: float) -> QColor:
    return QColor(
        round(a.red() + (b.red() - a.red()) * t),
        round(a.green() + (b.green() - a.green()) * t),
        round(a.blue() + (b.blue() - a.blue()) * t),
    )


# -- the selected row's edge --------------------------------------------------------------


def _edge(painter, option) -> None:
    """NOVA: no bar on the side of a picked row; its tint says it's picked."""
    return
    if option.state & QStyle.StateFlag.State_Selected:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_c("accent_light", "#B497E0"))
        r = option.rect
        painter.drawRoundedRect(QRectF(1, r.top() + 3, 3, r.height() - 6), 1.5, 1.5)
        painter.restore()


class SelectionEdge(QStyledItemDelegate):
    """For the first column of a tree: a bright bar on the left edge of the selected row
    (lists get theirs from the stylesheet)."""

    def paint(self, painter, option, index) -> None:
        super().paint(painter, option, index)
        _edge(painter, option)


class TableRow(QStyledItemDelegate):
    """Rows of a table drawn like the app's lists: a selected row gets the purple tint
    (and, in the first column, the bright left edge) instead of the style's own solid
    highlight; a row under the mouse gets the raised color."""

    def __init__(self, parent=None, *, edge: bool = False) -> None:
        super().__init__(parent)
        self.edge = edge

    def paint(self, painter, option, index) -> None:
        o = QStyleOptionViewItem(option)
        self.initStyleOption(o, index)
        selected = bool(o.state & QStyle.StateFlag.State_Selected)
        hover = bool(o.state & QStyle.StateFlag.State_MouseOver)
        if selected:
            tint = _mix(_c("background", "#0E0C14"), _c("accent", "#7851A9"), 0.30)
            painter.fillRect(option.rect, tint)
        elif hover:
            painter.fillRect(option.rect, _c("raised", "#221D2E"))
        o.state &= ~(QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_MouseOver)
        o.backgroundBrush = Qt.BrushStyle.NoBrush
        if selected and index.data(Qt.ItemDataRole.ForegroundRole) is None:
            from PySide6.QtGui import QPalette

            o.palette.setColor(QPalette.ColorRole.Text, QColor("#FFFFFF"))
        style = option.widget.style() if option.widget else None
        if style is not None:
            style.drawControl(QStyle.ControlElement.CE_ItemViewItem, o, painter, option.widget)
        if self.edge:
            _edge(painter, option)


def _plain_background(delegate, painter, option, index) -> None:
    """The row's own background (selection, hover) without its text."""
    o = QStyleOptionViewItem(option)
    delegate.initStyleOption(o, index)
    o.text = ""
    style = option.widget.style() if option.widget else None
    if style is not None:
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, o, painter, option.widget)


# -- keycaps ------------------------------------------------------------------------------

_BADGE = re.compile(r"\[([^\]]+)\]\s*([^\[]*)")
_MORE = re.compile(r"\s+(\+\d+)\s*$")


@lru_cache(maxsize=4096)  # the same few hundred binds are drawn over and over
def parse_badges(
    text: str, plain: bool = False
) -> tuple[tuple[tuple[str, tuple[str, ...]], ...], str]:
    """'[KB] Left Ctrl + I  +2' -> ([('KB', ['Left Ctrl', 'I'])], '+2'). With plain, text
    without a [device] is keys too: 'Left Shift + U' -> ([('', ['Left Shift', 'U'])], '')."""
    if plain and "[" not in text:
        keys = tuple(k.strip() for k in text.split(" + ") if k.strip())
        return ((("", keys),) if keys else ()), ""  # tuples: the result is shared (cached)
    more = ""
    m = _MORE.search(text)
    if m:
        more, text = m.group(1), text[: m.start()]
    found = []
    for dev, keys in _BADGE.findall(text):
        parts = tuple(k.strip() for k in re.split(r"\s\+\s", keys.strip()) if k.strip())
        if parts:
            found.append((dev.strip(), parts))
    return tuple(found), more


def paint_keys(
    painter: QPainter, rect: QRectF, text: str, font: QFont, plain: bool = False
) -> float:
    """Draw bind text as keycaps inside rect, from the left. Returns the width used, or -1
    if the text isn't a bind (then nothing is drawn)."""
    badges, more = parse_badges(text, plain)
    if not badges:
        return -1
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    surface, raised = _c("surface", "#17141F"), _c("raised", "#221D2E")
    border, text_c = _c("border", "#2F2840"), _c("text", "#ECE8F4")
    face = _mix(raised, border, 0.35)
    shadow = _c("background", "#0E0C14")
    faint = _mix(_c("muted", "#9D96AE"), surface, 0.35)
    tag_font = QFont(font)
    tag_font.setPointSizeF(max(6.5, font.pointSizeF() - 2.5))
    tag_font.setBold(True)
    key_font = QFont(font)
    key_font.setPointSizeF(max(7.0, font.pointSizeF() - 0.5))
    tag_fm, key_fm = QFontMetrics(tag_font), QFontMetrics(key_font)
    h = min(20.0, rect.height() - 3)
    y = rect.top() + (rect.height() - h) / 2 - 0.5
    x = rect.left()
    right = rect.right()
    full = False
    for n, (dev, keys) in enumerate(badges):
        if n:
            x += 10
        if x >= right or full:
            break
        if dev:
            painter.setFont(tag_font)
            painter.setPen(faint)
            w = tag_fm.horizontalAdvance(dev)
            first = key_fm.horizontalAdvance(keys[0]) + 12 if keys else 0
            if x + w + 5 + first > right:  # not even the first key fits
                painter.setFont(key_font)
                painter.drawText(QRectF(x, y, 14, h), Qt.AlignmentFlag.AlignVCenter, "…")
                x += 14
                break
            painter.drawText(QRectF(x, y, w, h), Qt.AlignmentFlag.AlignVCenter, dev)
            x += w + 5
        for i, k in enumerate(keys):
            if i:
                painter.setFont(key_font)
                painter.setPen(faint)
                painter.drawText(QRectF(x, y, 10, h), Qt.AlignmentFlag.AlignCenter, "+")
                x += 11
            w = key_fm.horizontalAdvance(k) + 12
            if x + w > right:  # out of room: a fade-out "…" instead of a cut key
                painter.setPen(faint)
                painter.drawText(QRectF(x, y, 14, h), Qt.AlignmentFlag.AlignVCenter, "…")
                x += 14
                full = True
                break
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(shadow)
            painter.drawRoundedRect(QRectF(x, y + 1.5, w, h - 0.5), 4, 4)
            painter.setBrush(face)
            painter.setPen(QPen(border, 1))
            painter.drawRoundedRect(QRectF(x + 0.5, y + 0.5, w - 1, h - 1.5), 4, 4)
            painter.setFont(key_font)
            painter.setPen(text_c)
            painter.drawText(QRectF(x, y, w, h - 1), Qt.AlignmentFlag.AlignCenter, k)
            x += w + 2
    if more and x < right:
        painter.setFont(tag_font)
        painter.setPen(faint)
        painter.drawText(QRectF(x + 4, y, 30, h), Qt.AlignmentFlag.AlignVCenter, more)
        x += 4 + tag_fm.horizontalAdvance(more)
    painter.restore()
    return x - rect.left()


class KeycapDelegate(QStyledItemDelegate):
    """A column of binds drawn as keycaps. Anything that isn't a bind is drawn as usual.
    plain: the text is keys without a [device] ("Left Shift + U"). edge: this is the
    first column, so it also draws the selected row's edge."""

    def __init__(self, parent=None, *, plain: bool = False, edge: bool = False) -> None:
        super().__init__(parent)
        self.plain, self.edge = plain, edge

    def paint(self, painter, option, index) -> None:
        text = index.data() or ""
        fg = index.data(Qt.ItemDataRole.ForegroundRole)
        dimmed = fg is not None and fg.color() == _c("muted", "#9D96AE")
        if not parse_badges(text, self.plain)[0]:
            super().paint(painter, option, index)
        else:
            _plain_background(self, painter, option, index)
            r = QRectF(option.rect).adjusted(self._left, 0, -4, 0)
            painter.save()
            painter.setClipRect(option.rect)  # never spill into the next column
            if dimmed:  # already added, or not usable: same keycaps, faded
                painter.setOpacity(0.5)
            paint_keys(painter, r, text, option.font, self.plain)
            painter.restore()
        if self.edge:
            _edge(painter, option)

    @property
    def _left(self) -> int:
        return 9 if self.edge else 4  # clear of the selected row's edge

    def sizeHint(self, option, index):  # noqa: N802
        s = super().sizeHint(option, index)
        text = index.data() or ""
        width = s.width()
        if parse_badges(text, self.plain)[0]:  # as wide as the keycaps really are
            width = max(width, round(keys_width(text, option.font, self.plain)) + self._left + 8)
        return QSize(width, max(s.height(), 24))


def keys_width(text: str, font: QFont, plain: bool = False) -> float:
    """How wide paint_keys draws text, measured on a scrap image (once per text and font:
    rebuilding a list asks for every row's width)."""
    return _keys_width(text, font.key(), plain, font)


@lru_cache(maxsize=4096)
def _keys_width_cached(text: str, font_key: str, plain: bool) -> float:
    return _measure_keys(text, _FONTS[font_key], plain)


_FONTS: dict[str, QFont] = {}


def _keys_width(text: str, font_key: str, plain: bool, font: QFont) -> float:
    _FONTS.setdefault(font_key, QFont(font))
    return _keys_width_cached(text, font_key, plain)


def _measure_keys(text: str, font: QFont, plain: bool) -> float:
    from PySide6.QtGui import QImage

    img = QImage(1, 1, QImage.Format.Format_ARGB32)
    p = QPainter(img)
    try:
        return max(0.0, paint_keys(p, QRectF(0, 0, 10_000, 24), text, font, plain))
    finally:
        p.end()


class KeycapLabel(QWidget):
    """Binds as keycaps, one per line, for places that show an action's binds."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.lines: list[str] = []
        self.empty = ""
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_binds(self, lines: list[str], empty: str = "No binds") -> None:
        self.lines, self.empty = list(lines), empty
        self.setToolTip("\n".join(lines))
        self.updateGeometry()
        self.update()

    def text(self) -> str:
        return "\n".join(self.lines) if self.lines else self.empty

    def sizeHint(self):  # noqa: N802
        return QSize(200, 26 * max(1, len(self.lines)))

    def minimumSizeHint(self):  # noqa: N802
        return self.sizeHint()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        if not self.lines:
            p.setPen(_c("muted", "#9D96AE"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter, self.empty)
            return
        for i, line in enumerate(self.lines):
            r = QRectF(0, i * 26, self.width(), 26)
            if paint_keys(p, r, line, self.font()) < 0:
                p.setPen(_c("text", "#ECE8F4"))
                p.drawText(r, Qt.AlignmentFlag.AlignVCenter, line)
        p.end()


# -- status -------------------------------------------------------------------------------


class StatusDelegate(QStyledItemDelegate):
    """Status as a small dot: green and quiet when all is well, a hollow dot for unbound,
    and color only for what needs a look."""

    def __init__(self, ok=("Ready",), off=("Unbound",), parent=None) -> None:
        super().__init__(parent)
        self.ok, self.off = ok, off

    def paint(self, painter, option, index) -> None:
        text = index.data() or ""
        if not text:
            return super().paint(painter, option, index)
        word = text.lstrip("✓✕–! ").strip()  # with status symbols on: "✓ Ready"
        _plain_background(self, painter, option, index)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = option.rect
        cx, cy = r.left() + 10, r.center().y() + 0.5
        fg = index.data(Qt.ItemDataRole.ForegroundRole)
        own = fg.color() if fg is not None else _c("warning", "#E0A23A")
        if word in self.ok:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(_c("success", "#3FB68B"))
            color = _c("muted", "#9D96AE")
        elif word in self.off:
            painter.setPen(QPen(_mix(_c("muted", "#9D96AE"), _c("surface", "#17141F"), 0.4), 1.3))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            color = _mix(_c("muted", "#9D96AE"), _c("surface", "#17141F"), 0.3)
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(own)
            color = own
        painter.drawEllipse(QRectF(cx - 3.5, cy - 3.5, 7, 7))
        painter.setPen(color)
        painter.setFont(option.font)
        painter.drawText(
            QRectF(cx + 9, r.top(), r.width() - 22, r.height()),
            Qt.AlignmentFlag.AlignVCenter,
            QFontMetrics(option.font).elidedText(text, Qt.TextElideMode.ElideRight, r.width() - 22),
        )
        painter.restore()


def header_font(base: QFont) -> QFont:
    """Column headings: small bold capitals with a little spacing."""
    f = QFont(base)
    f.setPointSizeF(max(7.0, base.pointSizeF() - 1.5))
    f.setBold(True)
    f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.7)
    f.setCapitalization(QFont.Capitalization.AllUppercase)
    return f


class _HeaderFont(QObject):
    """Keeps a header's font in step with Settings › Accessibility › Text size. (A
    font per header, not a style hook, so painting the rows costs nothing extra; and
    QApplication.setFont(font, "QHeaderView") is ignored once a stylesheet is set.)"""

    WATCH = (QEvent.Type.ApplicationFontChange, QEvent.Type.FontChange, QEvent.Type.Polish)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        # Also when a parent hands its font down (a table set up later did, quietly).
        if event.type() in self.WATCH:
            want = header_font(QApplication.font())
            if obj.font() != want:
                obj.setFont(want)
        return False


_HEADER_FONT: _HeaderFont | None = None


def caps_header(view) -> None:
    """Give a tree's or table's column headings the app's small-capitals look."""
    global _HEADER_FONT
    h = view.header() if hasattr(view, "header") else view.horizontalHeader()
    if _HEADER_FONT is None:
        _HEADER_FONT = _HeaderFont(QApplication.instance())
    h.setFont(header_font(QApplication.font()))
    h.removeEventFilter(_HEADER_FONT)
    h.installEventFilter(_HEADER_FONT)


def style_tree(
    tree: QTreeWidget,
    *,
    binds: int | None = None,
    status: int | None = None,
    keys: int | None = None,
    edge: bool = True,
) -> None:
    """The app's row look for a tree: the selected row's edge (unless edge is off), and
    optional columns drawn as keycaps (binds: "[KB] Z", keys: plain "Left Shift + U") and
    status dots."""
    if edge:
        tree.setItemDelegateForColumn(0, SelectionEdge(tree))
    if not tree.isHeaderHidden():
        caps_header(tree)
    if binds is not None:
        tree.setItemDelegateForColumn(binds, KeycapDelegate(tree, edge=binds == 0))
    if keys is not None:
        tree.setItemDelegateForColumn(
            keys, KeycapDelegate(tree, plain=True, edge=edge and keys == 0)
        )
    if status is not None:
        tree.setItemDelegateForColumn(status, StatusDelegate(parent=tree))
