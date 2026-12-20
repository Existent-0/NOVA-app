"""Record a sequence: turn the keys someone presses into sequence steps.

The keys and mouse buttons come in as HookEvents (the same ones push-to-talk uses). Each
press becomes one step: the action bound to that key in Star Citizen, held as long as it
was held, with the pause before the next press as its "then wait". The person can fine-tune
the timings in the editor afterwards.

Two more kinds of step come out of a recording:
* A key held down while other things happen (holding F to interact while clicking) becomes
  a "hold down" step where it went down and a "let go" step where it came up.
* With mouse spots on, a left click becomes a Click At step where it was clicked, and a
  left-button drag becomes a Slide from where it went down to where it came up.
* A left click on a line of text can become a Click Text step for that text instead (the
  dialog reads the game window as it's clicked; see ocr/find.text_at), so it still finds
  the button if it moves.
* Keys typed right after a click (into a box it clicked, say) become one Type Text step
  (see merge_typing).

Switching windows isn't part of it: once anything is pressed in Star Citizen, only what
was pressed there is kept (see in_game_only).

Any key can also be kept as a Key Press: it presses that key as it is, whatever it's
bound to (Enter in a menu, a number key). A key with no keybind is left out unless it's
made generic.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from dudecmd.importer.model import MODIFIER_TOKENS, Action
from dudecmd.input.keymap import token_for_scan
from dudecmd.store.commands import (
    ACTION_STEP,
    CLICK_STEP,
    CLICK_TEXT_STEP,
    GENERIC,
    HOLD_DOWN,
    LET_GO,
    MAX_HOLD_MS,
    MIN_MOUSE_GAP_MS,
    SLIDE_STEP,
    TEXT_WAIT_MS,
    TYPE_STEP,
    SequenceStep,
    clean_caption,
)
from dudecmd.system.events import HookEvent

MODIFIERS = frozenset(MODIFIER_TOKENS)
# Held at least this long: a hold. Anything shorter is a tap, however long the finger
# lingered, so a sequence doesn't copy how slowly you happened to let go.
HELD_MS = 350  # the same 350 ms Star Citizen waits before it counts a hold
# Fingers rarely land together: a modifier that goes down this soon after a key still
# counts as part of it ("Q" then "Left Alt" 40 ms later is Left Alt + Q).
COMBO_MS = 120
MAX_GAP_MS = 10_000  # a longer pause is shortened to this
CLICK_SLOP_PX = 3  # moved less than this between down and up: a click, not a drag
PRESS = "press"
SHIFTS = frozenset({"lshift", "rshift"})
MIN_TYPED = 2  # characters in a row, after a click, before they count as typing


@dataclass
class Press:
    """One key, button or wheel notch, with the modifiers held at the time."""

    token: str
    modifiers: tuple[str, ...]
    down_t: float  # seconds
    up_t: float
    pos_down: tuple[int, int] | None = None  # mouse buttons: where the pointer was
    pos_up: tuple[int, int] | None = None

    @property
    def held_ms(self) -> int:
        return max(0, round((self.up_t - self.down_t) * 1000))

    @property
    def name(self) -> str:
        from dudecmd.triggers.joystick import trigger_label

        order = ("lctrl", "rctrl", "lalt", "ralt", "lshift", "rshift")
        mods = sorted(self.modifiers, key=lambda m: order.index(m) if m in order else 9)
        return trigger_label("+".join((*mods, self.token)))


def event_token(e: HookEvent) -> str | None:
    """The keymap token for a hook event, or None for anything we can't play back."""
    if e.kind == "key":
        return token_for_scan(e.scan, e.extended)
    if e.kind == "mouse" and 1 <= e.button <= 5:
        return f"mouse{e.button}"
    if e.kind == "wheel" and e.wheel:
        return "mwheel_up" if e.wheel > 0 else "mwheel_down"
    return None


def presses(events: Iterable[HookEvent], end_t: float | None = None) -> list[Press]:
    """Group raw downs and ups into presses, in the order they started.

    Modifiers (Ctrl, Alt, Shift, left or right, any mix) held while another key goes down
    become part of it: "Left Ctrl + Left Alt + Q". One that goes down within ``COMBO_MS``
    after the key counts too. A modifier pressed and let go on its own is a press of its
    own. Keys still down at the end are let go at ``end_t``.
    """
    held_mods: dict[str, float] = {}
    used_mods: set[str] = set()
    open_keys: dict[str, tuple[float, tuple[str, ...]]] = {}
    spots: dict[str, tuple[int, int] | None] = {}  # button -> where it went down
    out: list[Press] = []
    last_t = 0.0
    for e in events:
        if e.ours or e.injected:
            continue
        token = event_token(e)
        if token is None:
            continue
        last_t = e.t
        if e.kind == "wheel":
            mods = tuple(sorted(held_mods))
            used_mods.update(mods)
            out.append(Press(token, mods, e.t, e.t))
            continue
        if token in MODIFIERS:
            if e.down and token not in held_mods:
                # Just after a key went down: part of that key, as if pressed first.
                late = [
                    k
                    for k, (start, _m) in open_keys.items()
                    if 0 <= (e.t - start) * 1000 <= COMBO_MS
                ]
                for k in late:
                    start, mods = open_keys[k]
                    open_keys[k] = (start, tuple(sorted({*mods, token})))
                    used_mods.add(token)
                held_mods[token] = e.t
            else:
                start = held_mods.pop(token, None)
                if start is not None and token not in used_mods:
                    out.append(Press(token, (), start, e.t))
                used_mods.discard(token)
            continue
        spot = (e.x, e.y) if e.x is not None and e.y is not None else None
        if e.down:
            if token not in open_keys:  # a repeat while held is the same press
                mods = tuple(sorted(held_mods))
                used_mods.update(mods)
                open_keys[token] = (e.t, mods)
                spots[token] = spot
        elif token in open_keys:
            start, mods = open_keys.pop(token)
            out.append(Press(token, mods, start, e.t, spots.pop(token, None), spot))
    end = end_t if end_t is not None else last_t
    for token, (start, mods) in open_keys.items():
        out.append(Press(token, mods, start, max(start, end), spots.get(token)))
    for token, start in held_mods.items():
        if token not in used_mods:
            out.append(Press(token, (), start, max(start, end)))
    out.sort(key=lambda p: p.down_t)
    return out


# Where a press went down, noted as it happens (see in_game_only).
IN_GAME, IN_APP, ELSEWHERE = "game", "app", "elsewhere"


def in_game_only(events: list[HookEvent], where: list[str | None]) -> tuple[list[HookEvent], int]:
    """Leave out what happened while switching windows: the Alt+Tab, the taskbar click,
    the click on Stop. ``where`` says, for each event, where it went down.

    If anything was pressed in Star Citizen, only presses made there are kept. If the game
    never came up (keys tried out right here), every key is kept and only clicks on NOVA
    itself are left out. Releases are always kept (one with no press is ignored).
    Returns (events kept, presses left out)."""
    if len(where) != len(events):
        return list(events), 0
    game = any(w == IN_GAME for e, w in zip(events, where, strict=True) if e.down)
    kept, dropped = [], 0
    for e, w in zip(events, where, strict=True):
        if e.down and (w != IN_GAME if game else (w == IN_APP and e.kind == "mouse")):
            if not (e.ours or e.injected):
                dropped += 1
            continue
        kept.append(e)
    return kept, dropped


def drop_switching(found: list[Press]) -> list[Press]:
    """Alt+Tab and the Windows key are how you switch windows, not part of a sequence."""
    return [
        p
        for p in found
        if p.token not in ("lwin", "rwin")
        and not (p.token == "tab" and {"lalt", "ralt"} & set(p.modifiers))
    ]


def drop_stop_click(found: list[Press]) -> list[Press]:
    """The click on Stop is the last left click; it isn't part of the recording."""
    for i in range(len(found) - 1, -1, -1):
        if found[i].token == "mouse1" and not found[i].modifiers:
            return found[:i] + found[i + 1 :]
    return found


def matching_actions(press: Press, actions: Iterable[Action]) -> list[tuple[Action, object]]:
    """Every action bound to exactly this key and modifiers, with the matching bind."""
    want_mods = sorted(press.modifiers)
    out = []
    for a in actions:
        for b in a.binds:
            if b.is_voice_usable and b.input == press.token and sorted(b.modifiers) == want_mods:
                out.append((a, b))
                break
    return out


@dataclass
class Recorded:
    """One row of a recording, ready to become a step: a press, a key going down or coming
    up (around other presses), or a left click or drag at a spot."""

    press: Press
    choices: list[tuple[Action, object]] = field(default_factory=list)
    hold_ms: int | None = None
    delay_after_ms: int = 0
    overlapped: bool = False  # the next key went down before this one came up
    kind: str = PRESS  # PRESS | HOLD_DOWN | LET_GO | CLICK_STEP | SLIDE_STEP | TYPE_STEP
    partner: Recorded | None = field(default=None, repr=False)  # the other half of a hold
    generic: bool = False  # press the key as it is, not an action bound to it
    # A click: the text under it, if any; as_text makes it a Click Text step for that text.
    # Typing: what was typed.
    text: str = ""
    as_text: bool = False

    @property
    def is_generic(self) -> bool:
        if self.kind == LET_GO and self.partner is not None:
            return self.partner.generic
        return self.generic

    @property
    def usable(self) -> bool:
        if self.kind in (CLICK_STEP, SLIDE_STEP, TYPE_STEP):
            return True
        if self.kind == LET_GO and self.partner is not None:
            return self.partner.usable
        return self.generic or bool(self.choices)

    @property
    def is_mouse(self) -> bool:
        return self.kind in (CLICK_STEP, SLIDE_STEP)

    def mouse_step(self) -> SequenceStep:
        (x, y), (x2, y2) = self.press.pos_down, self.press.pos_up or self.press.pos_down
        if self.kind == CLICK_STEP and self.as_text and self.text:
            return SequenceStep(CLICK_TEXT_STEP, wait_ms=TEXT_WAIT_MS, text=self.text)
        if self.kind == CLICK_STEP:  # the text under it, if any, names it
            return SequenceStep(CLICK_STEP, x=x, y=y, caption=clean_caption(self.text))
        return SequenceStep(SLIDE_STEP, x=x, y=y, x2=x2, y2=y2)


def _spans_others(p: Press, found: list[Press]) -> bool:
    """Something else started while this key was down (and it isn't just a combo)."""
    return any(q is not p and p.down_t < q.down_t < p.up_t for q in found)


def build(
    found: list[Press],
    actions: Iterable[Action],
    rank=lambda action, bind: 0,
    *,
    mouse_spots: bool = True,
) -> list[Recorded]:
    """Presses to rows. ``rank`` orders the actions sharing one key (lower first).

    ``mouse_spots``: left clicks and drags with a known spot become Click At / Slide rows
    instead of the game action bound to the left button.
    """
    actions = list(actions)
    rows: list[tuple[float, float, int, Recorded]] = []  # start, end, order, row
    for p in found:
        if mouse_spots and p.token == "mouse1" and p.pos_down is not None:
            (x, y), (x2, y2) = p.pos_down, p.pos_up or p.pos_down
            moved = abs(x2 - x) > CLICK_SLOP_PX or abs(y2 - y) > CLICK_SLOP_PX
            r = Recorded(p, kind=SLIDE_STEP if moved else CLICK_STEP)
            rows.append((p.down_t, p.up_t, 1, r))
            continue
        choices = sorted(matching_actions(p, actions), key=lambda ab: rank(*ab))
        if p.token not in MODIFIERS and p.held_ms >= HELD_MS and _spans_others(p, found):
            down = Recorded(p, choices, kind=HOLD_DOWN)
            up = Recorded(p, choices, kind=LET_GO, partner=down)
            down.partner = up
            rows.append((p.down_t, p.down_t, 0, down))
            rows.append((p.up_t, p.up_t, 2, up))
            continue
        r = Recorded(p, choices)
        r.generic = p.token == "escape" and not p.modifiers  # backing out of a menu
        if p.held_ms >= HELD_MS:
            r.hold_ms = min(p.held_ms, MAX_HOLD_MS)
            rows.append((p.down_t, p.up_t, 1, r))
        else:  # a tap: the next step waits from when this key went down
            rows.append((p.down_t, p.down_t, 1, r))
    rows.sort(key=lambda row: (row[0], row[2]))
    out = [r for *_x, r in rows]
    for i, (_start, end, _o, r) in enumerate(rows[:-1]):
        gap = round((rows[i + 1][0] - end) * 100) * 10  # to the nearest 10 ms
        r.overlapped = gap < 0 and r.kind == PRESS and rows[i + 1][3].kind == PRESS
        r.delay_after_ms = max(0, min(gap, MAX_GAP_MS))
        if r.is_mouse:
            r.delay_after_ms = max(MIN_MOUSE_GAP_MS, r.delay_after_ms)
    return out


def typed_chars(char_key) -> dict[tuple[str, bool], str]:
    """(key, with Shift) -> the character it types, for the printable ASCII characters
    ``char_key`` (system.char_key) knows."""
    out: dict[tuple[str, bool], str] = {}
    for c in map(chr, range(32, 127)):
        k = char_key(c)
        if k is not None and k not in out:
            out[k] = c
    return out


def _typed(r: Recorded, chars: dict[tuple[str, bool], str]) -> str | None:
    """The character a row typed, if it's a quick press of a character key (Shift at most)."""
    p = r.press
    if r.kind != PRESS or r.hold_ms or (set(p.modifiers) - SHIFTS):
        return None
    return chars.get((p.token, bool(p.modifiers)))


def merge_typing(recorded: list[Recorded], chars: dict[tuple[str, bool], str]) -> list[Recorded]:
    """Characters typed right after a left click become one Type Text row: the click put
    the cursor in a box, and the keys after it are what went in. The run ends at the first
    key that isn't a character (Enter, Escape), which stays a step of its own. Enter
    straight after typing sends what was typed, so it's pressed as it is (generic). A
    single character is left alone: more likely a game key than typing."""
    out: list[Recorded] = []
    i = 0
    while i < len(recorded):
        r = recorded[i]
        out.append(r)
        i += 1
        if r.press.token != "mouse1" or r.kind not in (PRESS, CLICK_STEP):
            continue
        run: list[tuple[Recorded, str]] = []
        while i < len(recorded) and (ch := _typed(recorded[i], chars)) is not None:
            run.append((recorded[i], ch))
            i += 1
        if len(run) >= MIN_TYPED:
            text = "".join(ch for _r, ch in run)
            out.append(
                Recorded(
                    run[0][0].press,
                    kind=TYPE_STEP,
                    text=text,
                    delay_after_ms=run[-1][0].delay_after_ms,
                )
            )
            if i < len(recorded) and recorded[i].kind == PRESS:
                after = recorded[i]
                if after.press.token in ("enter", "np_enter") and not after.press.modifiers:
                    after.generic = True
        else:
            out.extend(q for q, _ch in run)
    return out


def to_steps(recorded: list[Recorded], picks: dict[int, int] | None = None) -> list[SequenceStep]:
    """Steps for the usable rows. ``picks`` maps row -> chosen index in its choices (a
    "let go" row follows the pick of its "hold down" row). A generic row presses its key.

    A row with no bound action is skipped, and its pause is added to the step before it
    so the timing of the rest stays the same.
    """
    from dudecmd.pipeline import bind_key, key_choice

    picks = picks or {}
    row_of = {id(r): i for i, r in enumerate(recorded)}
    steps: list[SequenceStep] = []
    for i, r in enumerate(recorded):
        if not r.usable:
            if steps:
                extra = ((r.hold_ms or 0) if r.kind == PRESS else 0) + r.delay_after_ms
                steps[-1].delay_after_ms = min(MAX_GAP_MS, steps[-1].delay_after_ms + extra)
            continue
        if r.is_mouse:
            st = r.mouse_step()
            st.delay_after_ms = max(MIN_MOUSE_GAP_MS, r.delay_after_ms)
            steps.append(st)
            continue
        if r.kind == TYPE_STEP:
            steps.append(SequenceStep(TYPE_STEP, text=r.text, delay_after_ms=r.delay_after_ms))
            continue
        if r.is_generic:
            action_id, choice = GENERIC, key_choice(r.press.token, r.press.modifiers)
        else:
            pick_row = i
            if r.kind == LET_GO and r.partner is not None:
                pick_row = row_of.get(id(r.partner), i)
            action, bind = r.choices[min(picks.get(pick_row, 0), len(r.choices) - 1)]
            action_id, choice = action.id, bind_key(bind)
        steps.append(
            SequenceStep(
                ACTION_STEP,
                action_id,
                choice,
                r.hold_ms if r.kind == PRESS else None,
                r.delay_after_ms,
                held=r.kind if r.kind in (HOLD_DOWN, LET_GO) else "",
            )
        )
    return steps


def as_tap(recorded: list[Recorded], row: int) -> list[Recorded]:
    """Make a Hold Down a single quick press, and drop its Let Go (its time goes into the
    wait before it, so nothing after moves)."""
    down = recorded[row]
    if down.kind != HOLD_DOWN:
        return list(recorded)
    up = down.partner
    down.kind, down.partner, down.hold_ms = PRESS, None, None
    if up is None or up not in recorded:
        return list(recorded)
    up.partner = None  # on its own now, so removing it leaves the press
    return remove(recorded, {recorded.index(up)})


def remove(recorded: list[Recorded], rows) -> list[Recorded]:
    """Drop rows (a stray key, say). Their time goes into the wait before them, so
    everything after still happens when it did. Taking out one half of a hold takes out
    the other half too."""
    gone = set(rows)
    for i in list(gone):
        partner = recorded[i].partner
        if partner is not None and partner in recorded:
            gone.add(recorded.index(partner))
    out: list[Recorded] = []
    for i, r in enumerate(recorded):
        if i not in gone:
            out.append(r)
        elif out:
            extra = ((r.hold_ms or 0) if r.kind == PRESS else 0) + r.delay_after_ms
            out[-1].delay_after_ms = min(MAX_GAP_MS, out[-1].delay_after_ms + extra)
    if out:
        out[-1].delay_after_ms = 0  # nothing comes after the last one
        out[-1].overlapped = False
    return out
