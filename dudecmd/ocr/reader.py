"""The screen reader: runs only while it's turned on (Settings › Screen Reading), only
reads while Star Citizen is the active window, and only counts a scan while the HUD shows
scanning mode (SCN under SCM or NAV, left of the crosshair: see mode.py).

One background thread. Each pass grabs part of the game window, finds the short lines of
text (numbers, not sentences), reads them as numbers, and passes the mining scan value to
`on_scan`. Turned off, it stops the thread and lets the models go.

Where it looks: the game shows the scan value in the middle of the top half of the
screen, in yellow. The reader searches that part of the window (SEARCH_AREA). Once it
finds a value it locks on to a small box around it and reads just that; if the box has
nothing in it, it searches the whole area in the same pass, so a value that moved is
found again at once. After a while with no scan at all it lets go of the lock.

Flying fast, the value moves across the screen between passes. So while locked it reads
about three times a second (a small box is quick to read), and the box leads the way the
value has been moving and grows with its speed. A value it's already showing counts even
from a less sure read: blurred, it's still very unlikely to land on the same number.

Searching, it reads once a second; after two minutes with no scan, once every two; in an
armistice zone (the game log says), once every five.
It passes the value on every time it sees it, then
says once when it's gone (`on_gone`): Mining Signatures stays up while the scan does, and
fades 2 seconds after it goes.

The game shows one scan at a time. If more than one number fits, yellow text wins, then
the tallest. Yellow only breaks ties: the readout's color depends on the ship (it isn't
always yellow), so color alone never rules a number out.

With Game Link on, the game says whether the seat is in scanning mode, and the label isn't
read at all: no OCR runs until you switch to scanning mode. Without it, the label decides.

What counts, so a stray number on the HUD never shows as a scan:
- The HUD is in scanning mode. On foot, or in another mode, nothing is read at all but
  the mode label, about once a second. Once the label is found, a small box around it is
  read, like the scan value's.
- A value that isn't up yet must be read twice, close together and in about the same
  place, before it shows. The first read locks on, so the second comes a third of a
  second later. Distances, speeds, and timers change from pass to pass and never get
  past this; a scan value holds still.
- A percentage or a signed number ("12%", "+4,000") is never a scan.
- The value stands alone. A number with letters on its line is part of a name
  ("AX-4000-RT"), and a number in a row or column of others is part of a panel
  (ammo counts on the weapons display). The scan value has neither.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import Counter
from collections.abc import Callable

from dudecmd import system
from dudecmd.ocr import mode, signatures

log = logging.getLogger(__name__)

# (left, top, width, height) as fractions of the game window: the middle third across, the
# top half down, and a little past it in case the value sits on the line.
SEARCH_AREA = (0.30, 0.02, 0.40, 0.58)
# SEARCH_AREA suits an ultrawide window. A narrower one shows the same view in less width,
# so it's searched as far to each side of the middle as this many window heights.
SEARCH_REACH = 0.478
PASS_EVERY_S = 1.0  # searching: one pass a second, start to start
# No scan in a while (flying, trading, on foot): search half as often. A scan found
# goes straight back to full speed.
QUIET_AFTER_S = 120.0
QUIET_EVERY_S = 2.0
# In an armistice zone nothing can be mined: every 5 seconds. Not a full stop, since the
# game's "Leaving" notice is sometimes missed; a scan found brings back full speed.
CALM_EVERY_S = 5.0
LOCKED_EVERY_S = 0.33  # locked on: about three a second, never more than half its time
# Game Link says when you're scanning, for free, so the screen is only read then. While
# you're not, it checks the game's word often, to start the moment you switch; while you
# are, it searches more often than reading the HUD allows. Armistice and quiet spells
# don't slow it: the game says you're scanning right now.
GAME_WATCH_S = 0.1
GAME_SEARCH_EVERY_S = 0.4
SURE_KNOWN = 0.4  # a read this sure counts when it's the value already showing
TRACK_S = 2.0  # how the value moved counts for this long after the last read
LEAD = 1.5  # the box leads this many passes' worth of the value's movement
LET_GO_S = 30.0  # no scan in this long: drop the lock
# The HUD flickers and the ship moves: one pass can miss a scan that's still there.
GONE_AFTER_S = 4.0  # no read in this long: the scan has really gone
SAME_READS_TO_CHANGE = 2  # a new value replaces the one showing once read this many times
LOCK_PAD = (3.0, 2.0)  # the lock box: the value's width and height times this on each side
LOCK_MIN_PX = (160, 60)  # but at least this much on each side
IDLE_CHECK_S = 0.5  # how often it looks whether the game is in front again
FINDER_SIDE = 1920  # the finder's picture size; small HUD numbers need the detail
NUMBER_SHAPE = 6.0  # wider than this many times its height: a sentence, not a value
SURE = 0.6  # less sure than this of a read: ignore it
CONFIRM_S = 3.0  # a new value's second read counts if it comes within this long
CONFIRM_LATE_S = 15.0  # or, on a slow PC, on the very next pass, up to this long after
# and lands within this far of the first (plus the value's own height), in a window up to
# 1440 high. A taller one has the same view in more pixels, so it's further there.
CONFIRM_PX = 120
SURE_UNKNOWN = 0.9  # and read this surely, so a misread digit isn't told as one
UNKNOWN_READS = 3  # a number read this often that isn't a scan value is worth telling
YELLOW_SHARE = 0.05  # this much of a crop in the scan's yellow: the text is yellow
NEIGHBOR_GAP = 2.5  # another number nearer than this many text heights
LINE_UP = 0.25  # and lined up with it to within this many: part of a panel
MODE_EVERY_S = 1.0  # look at the mode label at most this often
# The label wasn't found (a flicker, a glance away): scanning mode counts for this long
# after it was last seen. A label that reads another mode ends it at once.
MODE_HOLD_S = 3.0
MODE_PAD = (1.5, 1.5)  # the label's lock box: its width and height times this on each side
MODE_MIN_PX = (80, 50)  # but at least this much on each side
# In scanning mode with the angle's spot not known yet, look for it across the whole
# area at most this often: it takes as long as a search for the label.
ANGLE_EVERY_S = 5.0

BLACK = 8  # nothing in the picture brighter than this: Windows gave us an empty one
FAILS_TO_TELL = 3  # this many passes failed in a row: say so, once

MISSING = "Optical character recognition can't start: its files are missing. Reinstall NOVA."
FAILED = "Mining Signatures can't read the screen. Diagnostics › Game Link says why."


class ScreenReader:
    def __init__(
        self,
        on_scan: Callable[[signatures.Scan], None],
        hide: Callable[[], tuple[int, ...]] = tuple,
        on_problem: Callable[[str], None] | None = None,
        engine=None,
        on_gone: Callable[[], None] | None = None,
        calm: Callable[[], bool] = bool,
        game: Callable[[], object] = lambda: None,
    ) -> None:
        self.on_scan = on_scan
        self.calm = calm  # True in an armistice zone (from the game log): search seldom
        self.game = game  # Game Link's situation.Live, or None: then the HUD label decides
        self.mode_source = "hud"  # "game" while Game Link says which mode the seat is in
        self._game_scanning = False  # Game Link says you're in scanning mode right now
        self.on_gone = on_gone or (lambda: None)  # the scan it last passed on has left
        self._showing = False
        self.hide = hide  # the overlays' window ids, painted over before reading
        self.on_problem = on_problem or (lambda _text: None)
        self._engine = engine
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.lock: tuple[float, float, float, float] | None = None  # fractions of the window
        self._seen = 0.0  # when it last found a scan
        self._started = 0.0
        self._shown = None  # the scan it last passed on
        self._new: tuple[int, int] = (0, 0)  # (a different value, times read in a row)
        # (value, x, y, when, which pass)
        self._first: tuple[int, float, float, float, int] | None = None
        self._search_next = False  # a locked pass found nothing: search the next one
        self._track: tuple[float, float, float] | None = None  # (x, y, when) last read, px
        self._velocity = (0.0, 0.0)  # how the value moves on screen, px a second
        self.mode_lock: tuple[float, float, float, float] | None = None  # the label's box
        self._mode_checked = float("-inf")  # when it last looked at the mode label
        self._mode_seen = float("-inf")  # when the label last read SCN
        self._label_seen = float("-inf")  # when it last found the label at all
        # The scan angle's box, noted once the label reads SCN: while scanning mode lasts,
        # an angle there keeps it going when the label can't be read.
        self.angle_lock: tuple[float, float, float, float] | None = None
        self._angle = (0.0, 0.0, 0.0)  # its center and height, in window pixels
        self._angle_looked = float("-inf")  # when it last looked for the angle everywhere
        self.passes = 0
        self.last_pass_ms = 0.0
        self._size: tuple[int, int] | None = None  # the game window's, from the last grab
        # For Diagnostics and app.log: how the reading is going.
        self.error = ""  # why the last pass failed, or "" when it worked
        self._fails = 0  # passes failed in a row
        self.black = False  # the last picture of the game was empty
        self.last_value: tuple[int, float] | None = None  # (value, time.time()) last shown
        self._looks = 0  # passes since scanning mode started
        self._values: set[int] = set()  # what it showed in that time
        self._passed_over: set[int] = set()  # scan values it saw but didn't count
        self._unknown: Counter[int] = Counter()  # numbers read that aren't scan values
        self._slowest_ms = 0.0

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        from dudecmd.ocr import engine

        if self._engine is None:
            if not engine.installed():
                self.on_problem(MISSING)
                return False
            self._engine = engine.Ocr(threads=engine.default_threads())
        self._stop.clear()
        self._started = time.monotonic()
        self._thread = threading.Thread(target=self._run, name="screen-reader", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        self._thread = None
        self._engine = None  # the models go with it

    def _run(self) -> None:
        while not self._stop.is_set():
            start = time.monotonic()
            try:
                read = self.read_once()
                self.error, self._fails = "", 0
            except Exception as exc:  # never take the app down over one bad picture
                self._failed(exc)
                read = False
            took = time.monotonic() - start
            if not read:
                rest = IDLE_CHECK_S
            elif self.mode_source == "game" and not self._game_scanning:
                rest = GAME_WATCH_S - took
            elif self.lock is not None:
                rest = max(LOCKED_EVERY_S - took, took)  # busy half the time at most
            elif self.mode_source == "game":
                rest = max(self.search_every() - took, took)  # the same: half at most
            else:
                rest = self.search_every() - took
            self._stop.wait(max(0.05, rest))

    def _failed(self, exc: Exception) -> None:
        """Note a failed pass. The first of a run goes to app.log, and a run of them is
        told to the player: the models may not load at all on this PC."""
        self.error = f"{type(exc).__name__}: {exc}"
        self._fails += 1
        if self._fails == 1:
            log.exception("Screen reading pass failed")
        if self._fails == FAILS_TO_TELL:
            self.on_problem(FAILED)

    def status(self) -> str:
        """How the reading is going, for Diagnostics."""
        if self._fails >= FAILS_TO_TELL:
            return f"Can't read the screen. {self.error}"
        if self.black:
            return (
                "The picture of the game comes back black. "
                "Set the game's Window Mode to Borderless."
            )
        if self.last_value is not None:
            value, when = self.last_value
            return f"Last read {value:,} at {time.strftime('%H:%M', time.localtime(when))}"
        odd = self._odd()
        if odd:
            return f"Read {odd[0]:,}, which isn't a scan value NOVA knows."
        if self.passes:
            return "Read the screen in scanning mode. No scan value found yet."
        return "Ready. Reads the screen while your ship is in scanning mode."

    def _odd(self) -> list[int]:
        """Numbers read over and over that aren't scan values, most often first."""
        return [v for v, n in self._unknown.most_common(5) if n >= UNKNOWN_READS]

    def _scan_over(self) -> None:
        """Scanning mode ended: one line in app.log on how it went."""
        if self._looks:
            log.info(
                "Mining scan: %d looks at a %s window, showed %s, passed over %s, "
                "not scan values %s, slowest look %.0f ms%s",
                self._looks,
                "x".join(map(str, self._size or ())),
                sorted(self._values) or "nothing",
                sorted(self._passed_over) or "nothing",
                self._odd() or "none",
                self._slowest_ms,
                ", picture black" if self.black else "",
            )
        self._looks = 0
        self._values.clear()
        self._passed_over.clear()
        self._slowest_ms = 0.0

    def search_every(self, now: float | None = None) -> float:
        now = time.monotonic() if now is None else now
        if self.mode_source == "game" and self._game_scanning:
            return GAME_SEARCH_EVERY_S
        recent = now - self._seen < QUIET_AFTER_S
        if self.calm() and not recent:
            return CALM_EVERY_S
        quiet = now - max(self._seen, self._started) > QUIET_AFTER_S
        return QUIET_EVERY_S if quiet else PASS_EVERY_S

    def read_once(self) -> bool:
        """One pass. False when there was nothing to read (the game isn't in front)."""
        scanning = self.scanning_mode(time.monotonic())
        if scanning is None:
            self._gone()
            return False
        if not scanning:  # no scan can count: let the one showing fade, and look no further
            self.lock = None
            self._first = None
            self._gone(time.monotonic())
            self._scan_over()
            return True
        if self._looks == 0:
            self._unknown.clear()  # kept until now, for Diagnostics
        search = search_area(self._size)
        locked = self.lock is not None and not self._search_next
        area = self.lock if locked else search
        grabbed = system.grab_game_window(tuple(self.hide()), area)
        if grabbed is None:
            self._gone()  # the game isn't in front: the scan isn't on screen either
            return False
        image, _start, size = grabbed
        self._size = size
        self.black = int(image.max(initial=0)) <= BLACK
        t = time.perf_counter()
        found = self.scan_in(image)
        if found is None and locked:  # it moved out of the box: look for it now
            again = system.grab_game_window(tuple(self.hide()), search)
            if again is not None:
                image, _start, size = again
                area = search
                found = self.scan_in(image)
        self.last_pass_ms = (time.perf_counter() - t) * 1000
        self._slowest_ms = max(self._slowest_ms, self.last_pass_ms)
        self.passes += 1
        self._looks += 1
        now = time.monotonic()
        if found is None:
            if self.lock is not None and now - self._seen > LET_GO_S:
                self.lock = None
            self._search_next = False  # it searched already, in this pass
            self._gone(now)
            return True
        scan, box = found
        self.lock = _lock_around(box, area, size, self._lead(box, area, size, now))
        self._search_next = False
        if not self._showing and not self._confirmed(scan, box, area, size, now):
            return True  # seen once: locked on, and read again next pass to be sure
        self._seen = now
        steady = self._steady(scan)
        self.last_value = (steady.value, time.time())
        self._values.add(steady.value)
        self.on_scan(steady)  # every time: it keeps Mining Signatures up
        self._showing = True
        return True

    def scanning_mode(self, now: float) -> bool | None:
        """Is the HUD in scanning mode? None when the game isn't in front. Game Link
        answers when it's on; otherwise it looks at the label at most once every
        MODE_EVERY_S, and in between the last answer stands."""
        try:
            told = self.game()
        except Exception:
            told = None
        if told is not None and told.scanning is not None:
            self.mode_source = "game"
            self._game_scanning = told.scanning and not told.menu_open
            if self._game_scanning:
                self._mode_seen = now
                return True
            self._mode_seen = float("-inf")
            self._drop_angle()
            return False
        self.mode_source = "hud"
        self._game_scanning = False
        if now - self._mode_checked >= MODE_EVERY_S:
            self._mode_checked = now
            areas = [self.mode_lock, mode.AREA] if self.mode_lock is not None else [mode.AREA]
            label = None
            for area in areas:  # the label's box first, then the whole area if it moved
                grabbed = system.grab_game_window(tuple(self.hide()), area)
                if grabbed is None:
                    return None
                image, _start, size = grabbed
                label = mode.find_label(self._engine, image, FINDER_SIDE)
                if label is not None:
                    break
            if label is not None:
                self._label_seen = now
                self.mode_lock = _lock_around(
                    label.box, area, size, pad=MODE_PAD, least=MODE_MIN_PX
                )
                if label.mode == mode.SCANNING:
                    self._mode_seen = now
                    # Keep the angle's spot current while the label reads: it moves with
                    # your head, and changes width with the angle. Lost: look again.
                    held = self.angle_lock is not None and self._angle_still_there()
                    if not held and now - self._angle_looked >= ANGLE_EVERY_S:
                        self._angle_looked = now
                        self._note_angle()
                else:
                    self._mode_seen = float("-inf")
                    self._drop_angle()
            else:
                if self.mode_lock is not None and now - self._label_seen > LET_GO_S:
                    self.mode_lock = None
                if self.angle_lock is not None and self._angle_still_there():
                    self._mode_seen = now
        scanning = now - self._mode_seen < MODE_HOLD_S
        if not scanning:
            self._drop_angle()  # the backup only carries on scanning mode, never starts it
        return scanning

    def _note_angle(self) -> None:
        """Find the scan angle, by its degree sign, and note where it is."""
        self._drop_angle()
        grabbed = system.grab_game_window(tuple(self.hide()), mode.AREA)
        if grabbed is None:
            return
        image, _start, size = grabbed
        box = mode.find_angle(self._engine, image, side=FINDER_SIDE)
        if box is not None:
            self._keep_angle(box, mode.AREA, size)

    def _angle_still_there(self) -> bool:
        """Does an angle still show where it was? Any of them: it may have changed. It
        follows small moves."""
        grabbed = system.grab_game_window(tuple(self.hide()), self.angle_lock)
        if grabbed is None:
            return False
        image, _start, size = grabbed
        ox, oy = _origin(self.angle_lock, size)
        cx, cy, h = self._angle
        box = mode.find_angle(self._engine, image, h, near=(cx - ox, cy - oy), side=FINDER_SIDE)
        if box is None:
            return False
        self._keep_angle(box, self.angle_lock, size)
        return True

    def _keep_angle(self, box, area, size) -> None:
        ox, oy = _origin(area, size)
        x, y, w, h = box
        self._angle = (ox + x + w / 2, oy + y + h / 2, h)
        self.angle_lock = _lock_around(box, area, size, pad=MODE_PAD, least=MODE_MIN_PX)

    def _drop_angle(self) -> None:
        self.angle_lock = None
        self._angle = (0.0, 0.0, 0.0)

    def _confirmed(self, scan, box, area, size, now: float) -> bool:
        """A value that isn't up yet shows on its second read: the same number, soon
        after, in about the same place. A HUD number that changes never gets there."""
        full_w, full_h = size
        x = box[0] + box[2] / 2 + area[0] * full_w
        y = box[1] + box[3] / 2 + area[1] * full_h
        first, self._first = self._first, (scan.value, x, y, now, self.passes)
        if first is None or first[0] != scan.value:
            return False
        limit = CONFIRM_LATE_S if self.passes - first[4] == 1 else CONFIRM_S
        if now - first[3] > limit:
            return False
        near = CONFIRM_PX * max(1.0, full_h / 1440) + box[3]
        if abs(x - first[1]) > near or abs(y - first[2]) > near:
            return False
        self._first = None
        return True

    def _lead(self, box, area, size, now: float) -> tuple[float, float]:
        """How far (px) the value will likely move by the next pass, from how it moved
        since the last read."""
        full_w, full_h = size
        x = box[0] + box[2] / 2 + area[0] * full_w
        y = box[1] + box[3] / 2 + area[1] * full_h
        last, self._track = self._track, (x, y, now)
        if last is None or now - last[2] > TRACK_S or now <= last[2]:
            self._velocity = (0.0, 0.0)
            return (0.0, 0.0)
        dt = now - last[2]
        vx, vy = (x - last[0]) / dt, (y - last[1]) / dt
        ox, oy = self._velocity
        self._velocity = (0.5 * (vx + ox), 0.5 * (vy + oy))  # smoothed: one jump isn't a trend
        step = LEAD * LOCKED_EVERY_S
        return (self._velocity[0] * step, self._velocity[1] * step)

    def _steady(self, scan):
        """The scan to show: a value that differs from the one up only takes over once
        it's read again, so one misread doesn't swap it for a moment."""
        shown = self._shown
        if not self._showing or shown is None or scan.value == shown.value:
            self._new = (0, 0)
            self._shown = scan
            return scan
        value, times = self._new
        times = times + 1 if value == scan.value else 1
        if times >= SAME_READS_TO_CHANGE:
            self._new = (0, 0)
            self._shown = scan
            return scan
        self._new = (scan.value, times)
        return shown

    def _gone(self, now: float | None = None) -> None:
        """The scan left. A pass that missed it doesn't count until GONE_AFTER_S has
        gone by without a read (now given); the game going away counts at once."""
        if now is not None and now - self._seen < GONE_AFTER_S:
            return
        if self._showing:
            self._showing = False
            self.on_gone()

    def scan_in(self, image):
        """(the scan value in a picture, where it is), or None. It stands alone: no
        letters on its line, no other numbers close by, and never a percentage or a
        signed number. If more than one number is a real scan value, yellow text wins,
        then the tallest, then the surest read."""
        from dudecmd.ocr.engine import NUMBERS

        boxes = [b for b in self._engine.find(image, FINDER_SIDE) if b[2] <= NUMBER_SHAPE * b[3]]
        if not boxes:
            return None
        crops = [image[y : y + h, x : x + w] for x, y, w, h in boxes]
        lines = self._engine.read_lines(crops, NUMBERS)
        # Numbers that could be counts on a panel. The Advanced HUD's own (pitch "-10",
        # altitude "0.72", fuel "98%") aren't, and nor is a smudge.
        numbers = [
            (b, crop)
            for b, crop, line in zip(boxes, crops, lines, strict=False)
            if line.score >= SURE_KNOWN
            and _has_digits(line.text)
            and not any(c in line.text for c in "%+-.")
        ]
        known = self._shown.value if self._showing and self._shown is not None else None
        found = []  # (rank, value, box, crop)
        for box, crop, line in zip(boxes, crops, lines, strict=False):
            if line.score < SURE_KNOWN or any(c in line.text for c in "%+-"):
                continue  # unsure, or a percentage or a change ("+4,000"): not a scan
            read = signatures.numbers_in(line.text)
            values = [v for v in read if signatures.identify(v)]
            if read and not values and line.score >= SURE_UNKNOWN:
                self._unknown[read[0]] += 1
            values = [v for v in values if line.score >= SURE or v == known]
            if len(read) != 1 or not values:
                continue  # no scan value, or more than one number on the line
            if any(
                other is not box
                and _near(box, other)
                and _lined_up(box, other)
                and (_yellow(look) or not _yellow(crop))
                for other, look in numbers
            ):
                self._passed_over.update(values)
                continue  # in a row or column of numbers: a panel, like ammo counts
            found.append(((_yellow(crop), box[3], line.score), values[0], box, crop))
        if not found:
            return None
        # Read the few that are left again, letters allowed: a number inside a name
        # ("AX-4000-RT") reads as digits alone when only digits are allowed.
        words = self._engine.read_lines([f[3] for f in found], None)
        alone = [f for f, w in zip(found, words, strict=False) if not _has_letters(w.text)]
        if not alone:
            return None
        _rank, value, box, _crop = max(alone, key=lambda f: f[0])
        return signatures.Scan(value, tuple(signatures.identify(value))), box


def _has_digits(text: str) -> bool:
    return any(c.isdigit() for c in text)


def _has_letters(text: str) -> bool:
    return any(c.isalpha() for c in text) or "-" in text


def _near(a, b) -> bool:
    """Is box b close around box a: within NEIGHBOR_GAP of a's height, on any side?"""
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    gap_x = max(0, max(ax, bx) - min(ax + aw, bx + bw))
    gap_y = max(0, max(ay, by) - min(ay + ah, by + bh))
    reach = NEIGHBOR_GAP * ah
    return gap_x < reach and gap_y < reach


def _lined_up(a, b) -> bool:
    """Are two boxes set out like numbers on a panel: in one column, sharing a left or
    right edge, or in one row? The compass and pitch ladder pass by a scan value without
    lining up with it."""
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    slack = LINE_UP * ah
    column = abs(ax - bx) < slack or abs(ax + aw - bx - bw) < slack
    row = abs(ay + ah / 2 - by - bh / 2) < slack
    return column or row


def search_area(size: tuple[int, int] | None) -> tuple[float, float, float, float]:
    """Where to look for the scan value in a window this big (see SEARCH_REACH)."""
    if not size or not all(size):
        return SEARCH_AREA
    left, top, width, height = SEARCH_AREA
    half = min(0.5, max(width / 2, SEARCH_REACH * size[1] / size[0]))
    return SEARCH_AREA if half - width / 2 < 0.005 else (0.5 - half, top, 2 * half, height)


def _yellow(crop) -> bool:
    """Is the text in this crop yellow? Enough of its pixels are the scan's yellow (red
    and green well above blue), wherever they fall: a bright sky or planet behind the
    letters doesn't hide them, and white or blue HUD text never passes."""
    import numpy as np

    px = crop.reshape(-1, 3).astype(np.int16)
    if not len(px):
        return False
    r, g, b = px[:, 0], px[:, 1], px[:, 2]
    yellow = (r > 140) & (g > 110) & (g >= r * 0.55) & (np.minimum(r, g) - b > 40)
    return bool(yellow.mean() >= YELLOW_SHARE)


def _lock_around(
    box, area, size, lead=(0.0, 0.0), pad=LOCK_PAD, least=LOCK_MIN_PX
) -> tuple[float, float, float, float]:
    """A box around where the value was, as fractions of the window. Moving, it's moved
    on by `lead` (px) and grown by as much, so the value is still inside next pass."""
    full_w, full_h = size
    ox, oy = _origin(area, size)
    x, y, w, h = box
    x, y = x + ox, y + oy
    dx, dy = lead
    x, y = x + dx, y + dy
    pad_x = max(least[0], pad[0] * w) + abs(dx)
    pad_y = max(least[1], pad[1] * h) + abs(dy)
    left, top = max(0.0, x - pad_x), max(0.0, y - pad_y)
    right, bottom = min(full_w, x + w + pad_x), min(full_h, y + h + pad_y)
    return (left / full_w, top / full_h, (right - left) / full_w, (bottom - top) / full_h)


def _origin(area, size) -> tuple[int, int]:
    """Where a grabbed area starts in the window (px), the same way the grab works it out."""
    full_w, full_h = size
    return (
        max(0, min(full_w - 1, round(area[0] * full_w))),
        max(0, min(full_h - 1, round(area[1] * full_h))),
    )
