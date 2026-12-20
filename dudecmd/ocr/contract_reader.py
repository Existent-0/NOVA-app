"""Reads mobiGlas contract pages, for exact cargo and SCU on the Contract Board.

The game's log doesn't always say a contract's cargo and SCU; its mobiGlas page always
does. Runs while the Contract Board and its screen reading are on, and only reads while
Star Citizen is the active window.

One background thread. Every LOOK_EVERY_S it looks for the PRIMARY OBJECTIVES heading in
the middle of the window: it finds the boxes of text there (quick) and reads only the
ones shaped like the heading (reading is the slow part). With a contract page open, it
then reads the objectives under the heading and the title beside it, and passes them to
`on_page`, unless the page looks the same as the last one it read. Nothing else on
screen is read, and the overlays are painted over first.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

from dudecmd import system
from dudecmd.contracts import screen

log = logging.getLogger(__name__)

# (left, top, width, height) as fractions of the game window: where the heading can be.
LOOK_AREA = (0.20, 0.06, 0.75, 0.42)
LOOK_EVERY_S = 2.0
FINDER_SIDE = 1280  # the finder's picture size for a look; 960 finds it but crops less cleanly
READ_SIDE = 1920
SAME_PAGE = 2.0  # mean pixel change under this (0-255): the page hasn't changed
SURE = 0.6


class ContractReader:
    def __init__(
        self,
        on_page: Callable[[str, list[str]], None],
        engine,
        hide: Callable[[], tuple[int, ...]] = tuple,
    ) -> None:
        self.on_page = on_page
        self._engine = engine
        self.hide = hide
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last = None  # a small copy of the last page read
        self.passes = 0
        self.pages = 0

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        if self._engine is None:
            return False
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="contract-reader", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        self._thread = None

    def _run(self) -> None:
        while not self._stop.is_set():
            start = time.monotonic()
            try:
                self.read_once()
            except Exception:  # never take the app down over one bad picture
                log.exception("Contract page reading failed")
            self._stop.wait(max(0.2, LOOK_EVERY_S - (time.monotonic() - start)))

    def read_once(self) -> bool:
        """One look. True when it read a contract page."""
        grabbed = system.grab_game_window(tuple(self.hide()), LOOK_AREA)
        if grabbed is None:
            return False
        look, _origin, (w, h) = grabbed
        self.passes += 1
        heading = self.find_heading(look, h)
        if heading is None:
            self._last = None
            return False
        whole = system.grab_game_window(tuple(self.hide()), None)
        if whole is None:
            return False
        image = whole[0]
        hx, hy, hw, hh = heading
        heading = (hx + round(LOOK_AREA[0] * w), hy + round(LOOK_AREA[1] * h), hw, hh)
        page = self._crop(image, screen.region(heading, screen.OBJECTIVES))
        if page is None or self._same_page(page):
            return False
        lines = self._engine.read(page, max_side=READ_SIDE, min_score=SURE)
        objectives = screen.objectives(lines)
        top = self._crop(image, screen.region(heading, screen.TITLE))
        title = screen.title(self._engine.read(top, min_score=SURE)) if top is not None else ""
        if not (title and objectives):
            return False
        self.pages += 1
        self.on_page(title, objectives)
        return True

    def find_heading(self, look, window_height: int):
        """The PRIMARY OBJECTIVES heading's box in `look`, or None."""
        boxes = self._engine.find(look, FINDER_SIDE)
        boxes = [b for b in boxes if screen.heading_like(b, window_height)]
        if not boxes:
            return None
        crops = [look[y : y + bh, x : x + bw] for x, y, bw, bh in boxes]
        for box, line in zip(boxes, self._engine.read_lines(crops), strict=True):
            if line.score >= SURE and screen.is_heading(line.text):
                return box
        return None

    @staticmethod
    def _crop(image, box):
        x, y, w, h = box
        H, W = image.shape[:2]  # noqa: N806 - the picture's size
        x0, y0, x1, y1 = max(0, x), max(0, y), min(W, x + w), min(H, y + h)
        if x1 - x0 < 20 or y1 - y0 < 10:
            return None
        return image[y0:y1, x0:x1]

    def _same_page(self, page) -> bool:
        """The page looks as it did last read (nothing scrolled or changed)."""
        import numpy as np

        small = page[::8, ::8].astype(np.int16)
        last, self._last = self._last, small
        return (
            last is not None
            and last.shape == small.shape
            and (float(np.abs(small - last).mean()) < SAME_PAGE)
        )
