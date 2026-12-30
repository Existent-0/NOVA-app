"""Where the helmet is, from the game log's own lines."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from dudecmd.gamelog.helmet import HEAD, Helmet
from dudecmd.gamelog.parser import line_time

START = datetime(2026, 12, 30, 1, 0, tzinfo=UTC)
MINE, SPARE = "1013730112704", "1012605210211"


class Log:
    def __init__(self):
        self.h, self.now = Helmet(), START

    def line(self, text):
        line = f"<{self.now:%Y-%m-%dT%H:%M:%S}.000Z> [Notice] {text} [Team_X][Inventory]"
        self.h.feed(line, line_time(line))

    def gear(self, port, item="qrt_utility_heavy_helmet_01_03_01", item_id=MINE):
        self.line(
            f"<AttachmentReceived> Player[Someone] Attachment[{item}_{item_id}, {item}, "
            f"{item_id}] Status[persistent] Port[{port}] Elapsed[1.5]"
        )

    def body(self):
        self.gear("Body_ItemPort", "body_01_noMagicPocket", "1")

    def store(self, item_id=MINE):
        self.line(f"<StoreItem> Request[1] store 'x_{item_id}' [{item_id}] by 'Someone' [2] To")

    def after(self, seconds=0.0):
        self.now += timedelta(seconds=seconds)
        return self.h.worn(self.now)


def test_on_off_and_on_again():
    log = Log()
    assert log.after() is None
    log.body()
    log.gear(HEAD)
    assert log.after() is True
    log.gear("weapon_attach_hand_left")
    assert log.after(2) is None  # on its way somewhere
    log.gear("helmethook_attach")
    assert log.after() is False
    log.gear("weapon_attach_hand_left")
    log.after(2)
    log.gear(HEAD)
    assert log.after() is True
    log.gear("weapon_attach_hand_right")
    assert log.after(6) is False  # just carrying it


def test_loading_in():
    log = Log()
    log.body()
    log.gear("helmethook_attach")
    assert log.after() is False
    log.body()  # waking up in a hospital gown
    log.gear("Armor_Legs", "gown", "5")
    assert log.after(1) is None
    assert log.after(3) is False
    log.body()  # the next list starts over
    assert log.after() is None
    log.gear(HEAD)
    assert log.after(10) is True


def test_a_spare_or_looted_helmet_changes_nothing():
    log = Log()
    log.gear(HEAD)
    log.gear("weapon_attach_hand_left", item_id=SPARE)
    log.gear("helmethook_attach", item_id=SPARE)
    log.store(SPARE)
    assert log.after() is True
    log.store()
    assert log.after() is False


def test_an_old_log_says_nothing():
    log = Log()
    log.gear("helmethook_attach")
    assert log.after(599) is False
    assert log.after(2) is None  # the game closed, or it's another channel's log
    log.gear(HEAD)
    log.h.reset()
    assert log.after() is None
