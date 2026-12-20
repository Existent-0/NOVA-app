"""The Bind Writer: the only code that changes a Star Citizen file (DESIGN.md §12 draft,
spec 3.2).

Rules it keeps:
* Only actionmaps.xml, and in it only <rebind> elements.
* Never while the game runs: changes wait in a queue (queue.py) until it closes.
* A backup before every write (backups.py).
* The smallest change: the file is edited as text, so every line it doesn't touch stays
  exactly as it was. Written to a temporary file beside it, flushed, then swapped in.
* Checked after writing: the result is read back with the importer, and if anything moved
  besides the intended changes, the backup goes back and the write is reported as failed.

Not here yet: Save as Layout File (needs a real exported layout from the game to copy the
format from), and joystick axes, inversion and curves (Epic B, after real before/after
files are recorded in game).
"""

from __future__ import annotations

import html
import os
import re
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from dudecmd.binds.backups import Backups
from dudecmd.binds.combo import Combo
from dudecmd.importer.actionmaps import Rebind, UserActionMaps, parse_actionmaps

PREFIX = {"keyboard": "kb", "mouse": "mo", "joystick": "js", "gamepad": "gp"}


class WriteError(Exception):
    """Nothing was changed (or it was put back). The message says why, for the player."""


@dataclass(frozen=True)
class Change:
    """Set one device slot of one action. combo=None clears the slot (kb1_ )."""

    action_map: str
    action: str
    combo: Combo | None
    device: str = "keyboard"
    instance: int = 1
    activation_mode: str | None = None  # None: leave the game's own

    @property
    def input_text(self) -> str:
        body = self.combo.game_text() if self.combo is not None else " "
        return f"{PREFIX[self.device]}{self.instance}_{body}"

    def to_json(self) -> dict:
        return {
            "action_map": self.action_map,
            "action": self.action,
            "combo": self.combo.game_text() if self.combo else None,
            "device": self.device,
            "instance": self.instance,
            "activation_mode": self.activation_mode,
        }

    @classmethod
    def from_json(cls, d: dict) -> Change:
        combo = d.get("combo")
        return cls(
            d["action_map"],
            d["action"],
            Combo.parse(combo) if combo else None,
            d.get("device", "keyboard"),
            int(d.get("instance", 1)),
            d.get("activation_mode"),
        )


@dataclass(frozen=True)
class OptionChange:
    """Set an axis's invert or curve, as the game keeps them:
    <options type="joystick" instance="2"><flight_move_pitch invert="1"/></options>.
    `group` is the action's optionGroup. None leaves that attribute as it is."""

    device: str
    instance: int
    group: str
    invert: bool | None = None
    exponent: float | None = None
    action: str = ""  # the action it's for, to name it in messages

    def attrs(self) -> dict[str, str]:
        out = {}
        if self.invert is not None:
            out["invert"] = "1" if self.invert else "0"
        if self.exponent is not None:
            out["exponent"] = f"{self.exponent:g}"
        return out

    def to_json(self) -> dict:
        return {
            "option": self.group,
            "device": self.device,
            "instance": self.instance,
            "invert": self.invert,
            "exponent": self.exponent,
            "action": self.action,
        }


def slot(c: Change | OptionChange) -> tuple:
    """What a change sets: a later change to the same slot replaces it."""
    if isinstance(c, OptionChange):
        return ("<options>", c.group, c.device, c.instance)
    return (c.action_map, c.action, c.device, c.instance)


def change_from_json(d: dict) -> Change | OptionChange:
    if "option" in d:
        return OptionChange(
            d.get("device", "joystick"),
            int(d.get("instance", 1)),
            d["option"],
            d.get("invert"),
            d.get("exponent"),
            d.get("action", ""),
        )
    return Change.from_json(d)


# -- finding things in the text --
def _attr(name: str, value: str) -> str:
    return rf'\b{name}\s*=\s*["\']{re.escape(html.escape(value, quote=True))}["\']'


def _element(text: str, tag: str, name: str, start: int, end: int) -> tuple[int, int, int] | None:
    """(start of the open tag, end of the open tag, end of the element) for the first
    <tag name="..."> between start and end. Self-closing tags end where they open."""
    m = re.compile(rf"<{tag}\b[^>]*{_attr('name', name)}[^>]*?(/?)>", re.DOTALL).search(
        text, start, end
    )
    if not m:
        return None
    if m.group(1) == "/":
        return m.start(), m.end(), m.end()
    close = text.find(f"</{tag}>", m.end(), end)
    if close < 0:
        raise WriteError(f'actionmaps.xml looks damaged near <{tag} name="{name}">.')
    return m.start(), m.end(), close + len(f"</{tag}>")


def _line_indent(text: str, pos: int) -> str:
    line_start = text.rfind("\n", 0, pos) + 1
    m = re.match(r"[ \t]*", text[line_start:pos])
    return m.group(0) if m else ""


def _step(text: str) -> str:
    """The file's own indent step (the game uses one space)."""
    m = re.search(r"\n([ \t]+)<ActionProfiles", text) or re.search(r"\n([ \t]+)<", text)
    return m.group(1) if m else " "


def _profile_span(text: str) -> tuple[int, int]:
    m = re.search(r"<ActionProfiles\b[^>]*>", text)
    if not m:
        return 0, len(text)
    close = text.find("</ActionProfiles>", m.end())
    return m.end(), close if close >= 0 else len(text)


def _rebind_tag(change: Change, indent: str) -> str:
    attrs = f'input="{html.escape(change.input_text, quote=True)}"'
    if change.activation_mode:
        attrs += f' activationMode="{html.escape(change.activation_mode, quote=True)}"'
    return f"{indent}<rebind {attrs}/>"


def _expand(text: str, start: int, open_end: int, tag: str) -> tuple[str, int]:
    """Turn a self-closing <tag .../> into <tag ...></tag> so children can go in.
    Returns the new text and where the closing tag starts."""
    head = text[start:open_end]
    if not head.endswith("/>"):
        close = text.find(f"</{tag}>", open_end)
        return text, close
    indent = _line_indent(text, start)
    opened = head[:-2].rstrip() + ">"
    new = text[:start] + opened + "\n" + indent + f"</{tag}>" + text[open_end:]
    return new, start + len(opened) + 1 + len(indent)


def apply_text(text: str, change: Change | OptionChange) -> str:
    """The file's text with one change made, everything else untouched. New lines use
    the file's own line ending."""
    how = _apply_option if isinstance(change, OptionChange) else _apply_lf
    if "\r\n" in text:
        return how(text.replace("\r\n", "\n"), change).replace("\n", "\r\n")
    return how(text, change)


def _tag_attrs(tag: str) -> dict[str, str]:
    return {k: html.unescape(v) for k, _q, v in re.findall(r'([\w:.-]+)\s*=\s*(["\'])(.*?)\2', tag)}


def _set_attrs(tag: str, attrs: dict[str, str]) -> str:
    """The open tag with these attributes set (replaced where it has them)."""
    end = "/>" if tag.endswith("/>") else ">"
    body = tag[: -len(end)].rstrip()
    for k, v in attrs.items():
        val = html.escape(v, quote=True)
        pat = re.compile(rf'(\s{re.escape(k)}\s*=\s*)(["\']).*?\2', re.DOTALL)
        if pat.search(body):
            body = pat.sub(lambda m, val=val: f'{m.group(1)}"{val}"', body, count=1)
        else:
            body += f' {k}="{val}"'
    return body + end


def _options_el(text: str, device: str, instance: int, start: int, end: int):
    for m in re.compile(r"<options\b[^>]*?/?>", re.DOTALL).finditer(text, start, end):
        a = _tag_attrs(m.group(0))
        if a.get("type") == device and a.get("instance", "1") == str(instance):
            return m
    return None


def _apply_option(text: str, change: OptionChange) -> str:
    step = _step(text)
    p_start, p_end = _profile_span(text)
    m = _options_el(text, change.device, change.instance, p_start, p_end)
    if m is None:  # the game writes one per device; make it, next to the others
        others = list(re.finditer(r"</options>|<options\b[^>]*?/>", text[:p_end]))
        others = [o for o in others if o.start() >= p_start]
        if others:
            at = text.find("\n", others[-1].end()) + 1
        else:
            first = re.compile(r"<actionmap\b").search(text, p_start, p_end)
            at = text.rfind("\n", 0, first.start() if first else p_end) + 1
        indent = _line_indent(text, others[-1].start()) if others else (
            _line_indent(text, p_end) + step
        )  # fmt: skip
        dev = html.escape(change.device, quote=True)
        block = f'{indent}<options type="{dev}" instance="{change.instance}">\n{indent}</options>\n'
        text = text[:at] + block + text[at:]
        p_start, p_end = _profile_span(text)
        m = _options_el(text, change.device, change.instance, p_start, p_end)
    text, close = _expand(text, m.start(), m.end(), "options")
    g = re.compile(rf"<{re.escape(change.group)}\b[^>]*?/?>", re.DOTALL).search(
        text, m.end(), close
    )
    if g is not None:
        return text[: g.start()] + _set_attrs(g.group(0), change.attrs()) + text[g.end() :]
    indent = _line_indent(text, m.start()) + step
    tag = _set_attrs(f"<{change.group}/>", change.attrs())
    line_start = text.rfind("\n", 0, close) + 1
    return text[:line_start] + indent + tag + "\n" + text[line_start:]


def read_options(text: str) -> dict[tuple[str, str, str], dict[str, str]]:
    """(device, instance, group) -> its attributes, from <options> in the file."""
    root = ET.fromstring(text)
    profile = root.find("ActionProfiles")
    out = {}
    for o in (profile if profile is not None else root).findall("options"):
        for g in o:
            out[(o.get("type", ""), o.get("instance", "1"), g.tag)] = dict(g.attrib)
    return out


def _apply_lf(text: str, change: Change) -> str:
    step = _step(text)
    p_start, p_end = _profile_span(text)
    amap = _element(text, "actionmap", change.action_map, p_start, p_end)
    if amap is None:
        indent = _line_indent(text, p_end) + step if p_end < len(text) else step
        block = (
            f'{indent}<actionmap name="{html.escape(change.action_map, quote=True)}">\n'
            f'{indent}{step}<action name="{html.escape(change.action, quote=True)}">\n'
            f"{_rebind_tag(change, indent + step + step)}\n"
            f"{indent}{step}</action>\n"
            f"{indent}</actionmap>\n"
        )
        line_start = text.rfind("\n", 0, p_end) + 1
        return text[:line_start] + block + text[line_start:]
    a_start, a_open_end, _a_end = amap
    text, a_close = _expand(text, a_start, a_open_end, "actionmap")
    act = _element(text, "action", change.action, a_open_end, a_close)
    map_indent = _line_indent(text, a_start)
    if act is None:
        indent = map_indent + step
        block = (
            f'{indent}<action name="{html.escape(change.action, quote=True)}">\n'
            f"{_rebind_tag(change, indent + step)}\n"
            f"{indent}</action>\n"
        )
        line_start = text.rfind("\n", 0, a_close) + 1
        return text[:line_start] + block + text[line_start:]
    c_start, c_open_end, _c_end = act
    text, c_close = _expand(text, c_start, c_open_end, "action")
    prefix = f"{PREFIX[change.device]}{change.instance}_"
    rb = re.compile(r"<rebind\b[^>]*?/?>", re.DOTALL)
    for m in rb.finditer(text, c_open_end, c_close):
        im = re.search(r'\binput\s*=\s*(["\'])(.*?)\1', m.group(0), re.DOTALL)
        if im and html.unescape(im.group(2)).startswith(prefix):
            new_tag = _rebind_tag(change, "")
            if change.activation_mode is None:  # keep what the slot had
                old_mode = re.search(r'\sactivationMode\s*=\s*(["\']).*?\1', m.group(0))
                if old_mode and change.combo is not None:
                    new_tag = new_tag[:-2] + old_mode.group(0) + "/>"
            return text[: m.start()] + new_tag + text[m.end() :]
    action_indent = _line_indent(text, c_start)
    siblings = list(rb.finditer(text, c_open_end, c_close))
    indent = _line_indent(text, siblings[-1].start()) if siblings else action_indent + step
    line_start = text.rfind("\n", 0, c_close) + 1
    return text[:line_start] + _rebind_tag(change, indent) + "\n" + text[line_start:]


# -- checking --
def _rebinds(parsed: UserActionMaps) -> dict[tuple[str, str, str, int], Rebind]:
    out = {}
    for (amap, action), rbs in parsed.rebinds.items():
        for r in rbs:
            out[(amap, action, r.device, r.instance)] = r
    return out


def _parse(text: str) -> UserActionMaps:
    try:
        return parse_actionmaps(ET.fromstring(text))
    except ET.ParseError as exc:
        raise WriteError(f"actionmaps.xml couldn't be read ({exc}). Nothing was changed.") from exc


def _option_values(text: str) -> dict:
    """Device options that carry a setting, as a layout file keeps them."""
    return {k: v for k, v in read_options(text).items() if v}


def check_options(before: str, after: str, changes: list[OptionChange]) -> list[str]:
    old, new = read_options(before), read_options(after)
    want = {k: dict(v) for k, v in old.items()}
    for c in changes:
        want.setdefault((c.device, str(c.instance), c.group), {}).update(c.attrs())
    problems = []
    for c in changes:
        got = new.get((c.device, str(c.instance), c.group), {})
        if any(got.get(k) != v for k, v in c.attrs().items()):
            problems.append(f"{c.action or c.group} didn't keep its axis setting.")
    for key, attrs in new.items():
        if want.get(key, {}) != attrs:
            problems.append(f"{key[2]} changed without being asked to.")
    for key in want:
        if key not in new:
            problems.append(f"{key[2]} went missing.")
    return problems


def check(before: str, after: str, changes: list[Change | OptionChange]) -> list[str]:
    """Problems, in plain words: each change reads back exactly, and nothing else moved."""
    options = [c for c in changes if isinstance(c, OptionChange)]
    changes = [c for c in changes if not isinstance(c, OptionChange)]
    old, new = _rebinds(_parse(before)), _rebinds(_parse(after))  # refuses damaged files
    opt_problems = check_options(before, after, options)
    expected = dict(old)
    for c in changes:
        expected[(c.action_map, c.action, c.device, c.instance)] = None  # placeholder
    problems = []
    for c in changes:
        key = (c.action_map, c.action, c.device, c.instance)
        got = new.get(key)
        if got is None:
            problems.append(f"{c.action} didn't get its keybind.")
            continue
        want = None if c.combo is None else c.combo
        have = None if got.bind is None else Combo.from_bind(got.bind)
        if c.device == "keyboard" and have != want:
            problems.append(f"{c.action} read back as something else.")
        if c.activation_mode and got.bind and got.bind.activation_mode != c.activation_mode:
            problems.append(f"{c.action} lost its activation mode.")
    for key, r in old.items():
        if key in {(c.action_map, c.action, c.device, c.instance) for c in changes}:
            continue
        nr = new.get(key)
        if nr is None or nr != r:
            problems.append(f"{key[1]} changed without being asked to.")
    for key in new:
        if key not in expected:
            problems.append(f"{key[1]} got a keybind it wasn't meant to.")
    return problems + opt_problems


# -- writing --
def _atomic_write(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(prefix=".actionmaps-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


@dataclass
class Result:
    changed: int
    backup: Path | None


def write_changes(path: Path, changes: list[Change], backups: Backups, summary: str) -> Result:
    """Back up, change, check. Raises WriteError (with the file as it was) on any problem.
    The caller makes sure the game isn't running (queue.py)."""
    if not changes:
        return Result(0, None)
    raw = path.read_bytes()
    try:
        before = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise WriteError("actionmaps.xml isn't plain text. Nothing was changed.") from exc
    _parse(before)  # refuse a damaged file before touching anything
    after = before
    for c in changes:
        after = apply_text(after, c)
    problems = check(before, after, changes)
    if problems:
        raise WriteError("Nothing was changed: " + " ".join(problems[:3]))
    backup = backups.take(path, summary)
    _atomic_write(path, after)
    on_disk = path.read_bytes().decode("utf-8")
    problems = check(before, on_disk, changes)
    if problems:
        _atomic_write(path, before)
        raise WriteError("Your keybinds were put back: " + " ".join(problems[:3]))
    return Result(len(changes), backup)


def save_layout(actionmaps: Path, changes: list[Change], name: str, folder: Path) -> Path:
    """Save as Layout File: a new layout in Controls/Mappings/ (`folder`) holding the
    player's keybinds plus `changes`. Never replaces a file that's there, and never touches
    actionmaps.xml, so it's safe while the game runs. Checked by reading it back."""
    from dudecmd.binds.layout import layout_text, safe_name

    before = actionmaps.read_bytes().decode("utf-8")
    text = layout_text(before, changes, name)
    after = before
    for c in changes:
        after = apply_text(after, c)
    if _rebinds(_parse(text)) != _rebinds(_parse(after)) or _option_values(text) != (
        _option_values(after)
    ):
        raise WriteError("The layout file didn't come out right, so it wasn't saved.")
    folder.mkdir(parents=True, exist_ok=True)
    base = f"layout_{safe_name(name)}"
    path = folder / f"{base}.xml"
    n = 2
    while path.exists():
        path = folder / f"{base}_{n}.xml"
        n += 1
    _atomic_write(path, text)
    return path


def restore(path: Path, backup: Path, backups: Backups) -> Path:
    """Put a backup back. Takes a backup of the current file first, so it can be undone."""
    text = backup.read_bytes().decode("utf-8")  # before the new backup can prune this one
    current = backups.take(path, "Before restoring a backup")
    _atomic_write(path, text)
    return current
