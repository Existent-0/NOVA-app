"""Contract events folded into contracts.

- The game logs Contract Accepted again for every contract still held at login, so a
  contract is keyed by its mission id and keeps the earliest accept.
- A share arrives as a share push with the real id, then Contract Shared (all-zero id),
  then Contract Accepted with the real id about 10 s later: that accept is marked shared.
  A push for a contract already held is the player sharing their own, and changes nothing.
- A contract ends on EndMission / MissionEnded (by id) or Contract Complete (by title,
  when the line has no id and only one open contract has that title).
- Titles carry markup: "Haul Cargo <EM4>[300 Rep] [BP]*</EM4>". The title keeps the words;
  the bracketed bits go in tags.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from dudecmd.gamelog.parser import Event

SHARE_WINDOW = timedelta(seconds=30)
_MARKUP = re.compile(r"<EM\d>(.*?)</EM\d>")
_TAG = re.compile(r"\[([^\]]+)\]")
# MissionEnded's mission_state, in the game's own outcome words.
STATES = {"COMPLETED": "Complete", "ABANDONED": "Abandon", "FAILED": "Fail"}


def clean_title(raw: str) -> tuple[str, list[str]]:
    """The words of a contract title, and its tags ("300 Rep", "BP")."""
    tags = [t.strip() for m in _MARKUP.finditer(raw) for t in _TAG.findall(m.group(1))]
    title = " ".join(_MARKUP.sub("", raw).split())
    return title, tags


@dataclass
class Contract:
    mission_id: str
    title: str
    accepted: datetime | None
    shared: bool = False
    tags: list[str] = field(default_factory=list)
    objectives: list[str] = field(default_factory=list)
    template: str = ""  # the game's own name for it, from its map marker
    ended: datetime | None = None
    outcome: str | None = None  # Complete, Abandon, Fail... as the game says it

    @property
    def open(self) -> bool:
        return self.outcome is None


class ContractTracker:
    def __init__(self) -> None:
        self.contracts: dict[str, Contract] = {}
        self._shares: list[tuple[str, datetime | None]] = []  # (title, when)
        self._pushed: dict[str, datetime | None] = {}  # mission id -> when the share came
        self._last_accepted: str | None = None
        self._templates: dict[str, str] = {}  # mission id -> name, seen before the accept

    def open_contracts(self) -> list[Contract]:
        return [c for c in self.contracts.values() if c.open]

    def feed(self, event: Event) -> Contract | None:
        """The contract this event changed, if any."""
        handler = getattr(self, f"_on_{event.kind}", None)
        return handler(event) if handler else None

    def feed_all(self, events) -> None:
        for e in events:
            self.feed(e)

    # -- events --
    def _on_contract_accepted(self, e: Event) -> Contract | None:
        mid = e.mission_id
        if mid is None:
            return None
        title, tags = clean_title(e.fields.get("title", ""))
        known = self.contracts.get(mid)
        if known is not None:  # the login re-announce: keep the earliest
            if known.accepted and e.time and e.time < known.accepted:
                known.accepted = e.time
            self._last_accepted = mid
            return known
        shared = self._pushed.pop(mid, False) is not False or self._take_share(title, e.time)
        contract = Contract(mid, title, e.time, shared=shared, tags=tags)
        contract.template = self._templates.pop(mid, "")
        self.contracts[mid] = contract
        self._last_accepted = mid
        return contract

    def _on_contract_shared(self, e: Event) -> None:
        self._shares.append((clean_title(e.fields.get("title", ""))[0], e.time))

    def _on_share_push(self, e: Event) -> None:
        mid = e.mission_id
        if mid and mid not in self.contracts:  # held already: the player is sharing it out
            self._pushed[mid] = e.time

    def _on_contract_template(self, e: Event) -> Contract | None:
        """The marker comes just before the accept, and again for each objective."""
        mid, name = e.mission_id, e.fields.get("template", "")
        if not mid or not name:
            return None
        contract = self.contracts.get(mid)
        if contract is None:
            self._templates[mid] = name
            return None
        if contract.template:
            return None
        contract.template = name
        return contract

    def _on_new_objective(self, e: Event) -> Contract | None:
        contract = self.contracts.get(e.mission_id or self._last_accepted or "")
        text = e.fields.get("text")
        if contract is None or not text:
            return None
        if text not in contract.objectives:
            contract.objectives.append(text)
        return contract

    def _on_contract_complete(self, e: Event) -> Contract | None:
        contract = self.contracts.get(e.mission_id or "")
        if contract is None:
            title = clean_title(e.fields.get("title", ""))[0]
            matches = [c for c in self.open_contracts() if c.title == title]
            if len(matches) != 1:
                return None
            contract = matches[0]
        return self._end(contract, e.time, "Complete")

    def _on_end_mission(self, e: Event) -> Contract | None:
        contract = self.contracts.get(e.mission_id or "")
        if contract is None:
            return None
        return self._end(contract, e.time, e.fields.get("completion") or "Ended", replace=True)

    def _on_mission_ended(self, e: Event) -> Contract | None:
        contract = self.contracts.get(e.mission_id or "")
        if contract is None:
            return None
        state = e.fields.get("state", "")
        return self._end(contract, e.time, STATES.get(state, state.title() or "Ended"))

    # -- helpers --
    def _end(self, c: Contract, when, outcome: str, replace: bool = False) -> Contract:
        """EndMission's CompletionType is the most exact outcome, so it may overwrite."""
        if c.outcome is None or (replace and c.outcome in ("Complete", "Ended")):
            c.outcome = outcome
            c.ended = c.ended or when
        return c

    def _take_share(self, title: str, when: datetime | None) -> bool:
        for i, (t, at) in enumerate(self._shares):
            close = at is None or when is None or timedelta(0) <= when - at <= SHARE_WINDOW
            if t == title and close:
                del self._shares[i]
                return True
        return False
