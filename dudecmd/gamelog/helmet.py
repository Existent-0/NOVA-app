"""Is your helmet on? Game Link doesn't say, but the game log names every piece of gear as it
moves: onto your head, into your hand, onto its hook, or into an inventory.

Checked against 608 real sessions. When you load in or wake up, the game lists everything you
wear in one go, from your body on. 2,226 of 2,240 lists said where the helmet was; the other
14 were people with none, like in a hospital gown.

Answers None whenever it isn't sure. A wrong "your helmet's off" is worse than none.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

HEAD = "Armor_Helmet"
_BODY = "Body_ItemPort"  # the first line of a full list
LIST_S = 3.0  # a full list is written at once: this long after it, it's complete
IN_HAND_S = 5.0  # in your hand this long, it isn't on its way to your head
STALE_S = 600.0  # the game never goes this long without a line, so it's another session

_ATTACHED = re.compile(
    r"<AttachmentReceived> .*?Attachment\[[^,\]]*, (?P<item>[^,\]]*), (?P<id>\d+)\]"
    r".*? Port\[(?P<port>[^\]]*)\]"
)
_STORED = re.compile(r"<StoreItem> .*? \[(?P<id>\d+)\] by ")


class Helmet:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        """A new session: nothing is known until the game lists what you wear."""
        self._on: bool | None = None
        self._id = ""  # the helmet last on your head
        self._listed: datetime | None = None  # a list that hasn't named a helmet yet
        self._in_hand: datetime | None = None
        self._latest: datetime | None = None

    def feed(self, line: str, when: datetime | None) -> None:
        if when is None:
            return
        self._latest = when
        if "<AttachmentReceived>" in line:
            m = _ATTACHED.search(line)
            if m:
                self._attached(m["item"].lower(), m["id"], m["port"], when)
        elif self._on and "<StoreItem>" in line:
            m = _STORED.search(line)
            if m and m["id"] == self._id:
                self._on, self._in_hand = False, None

    def _attached(self, item: str, item_id: str, port: str, when: datetime) -> None:
        if port == _BODY:
            self._on, self._in_hand, self._listed = None, None, when
        elif port == HEAD:
            self._on, self._id = True, item_id
            self._in_hand = self._listed = None
        elif "helmet" in item and (not self._on or item_id == self._id):
            # Yours came off, or it's on its hook. With one on your head, any other is a spare.
            self._on, self._listed = False, None
            self._in_hand = when if "hand" in port else None

    def worn(self, now: datetime | None = None) -> bool | None:
        """True, False, or None when the log doesn't say for sure."""
        now = now or datetime.now(UTC)
        if self._latest is None or abs((now - self._latest).total_seconds()) > STALE_S:
            return None
        if self._listed is not None:
            return False if (now - self._listed).total_seconds() >= LIST_S else None
        if self._in_hand is not None and (now - self._in_hand).total_seconds() < IN_HAND_S:
            return None
        return self._on
