"""The Contract Board overlay (spec 7.5, 7.6)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QCheckBox, QLabel
from test_contracts import game
from test_ui import qapp, service  # noqa: F401
from test_voice import index  # noqa: F401

from dudecmd.contracts.model import Contract, ContractStore


@pytest.fixture
def focus_calls(monkeypatch):
    from dudecmd import system

    calls = []
    monkeypatch.setattr(system, "active_window", lambda: 4242)
    monkeypatch.setattr(system, "focus_window", lambda h: calls.append(h) or True)
    return calls


def _store(tmp_path) -> ContractStore:
    store = ContractStore(tmp_path / "contracts.json")
    for cid, title, legs in (
        ("a", "Covalex A", [("Waste", 12, "Brookfield", "Waukesha")]),
        ("b", "Covalex B", [("Potassium", 8, "Milwaukee", "Waukesha")]),
    ):
        c = Contract(cid, title=title, accepted_at=cid)
        for cargo, scu, frm, to in legs:
            lg = c.add_leg()
            lg.put("cargo", cargo)
            lg.put("scu", scu)
            lg.put("pickup", frm)
            lg.put("dropoff", to)
        store.active[cid] = c
    return store


def _board(service, tmp_path, store=None):  # noqa: F811
    from dudecmd.ui.overlays.contracts import ContractBoard

    store = store or _store(tmp_path)
    return ContractBoard(service, store, game=game), store


def _texts(board) -> str:
    return " | ".join(w.text() for w in board.scroll.widget().findChildren(QLabel))


def test_opens_takes_input_and_closes_back_to_the_game(service, qapp, tmp_path, focus_calls):  # noqa: F811
    board, _ = _board(service, tmp_path)
    assert board.windowFlags() & Qt.WindowType.WindowTransparentForInput and not board.isVisible()
    board.start_editing()
    assert board.isVisible() and not board.windowFlags() & Qt.WindowType.WindowTransparentForInput
    QTest.keyClick(board, Qt.Key.Key_Escape)
    assert not board.editing and not board.isVisible() and focus_calls == [4242]


def test_by_stop_lists_what_to_do_where(service, qapp, tmp_path, focus_calls):  # noqa: F811
    board, store = _board(service, tmp_path)
    board.start_editing()
    text = _texts(board)
    assert "Brookfield" in text and "PICK UP" in text and "12 SCU Waste" in text
    order = [text.index(f"<b>{p}</b>") for p in ("Brookfield", "Milwaukee", "Waukesha")]
    assert order == sorted(order)
    # Under each place, a PICK UP and a DROP OFF section, each line saying the other end.
    assert text.index("PICK UP") < text.index("12 SCU Waste") < text.index("DROP OFF")
    assert "to Waukesha" in text
    board.set_view("route")
    routes = _texts(board)
    assert "Brookfield" in routes and "→" in routes and "12 SCU Waste" in routes
    board.set_view("contract")
    assert "Covalex A" in _texts(board) and service.config["contracts"]["board"]["view"] == (
        "contract"
    )
    board.set_view("cargo")
    assert "Potassium" in _texts(board) and "Milwaukee → Waukesha" in _texts(board)
    board.stop_editing()


def test_crossing_off_saves_and_finished_stops_go_last(service, qapp, tmp_path, focus_calls):  # noqa: F811
    board, store = _board(service, tmp_path)
    board.start_editing()
    first = board.scroll.widget().findChildren(QCheckBox)[0]
    first.setChecked(True)  # Brookfield's pickup
    assert store.active["a"].legs[0].done
    assert ContractStore(tmp_path / "contracts.json").active["a"].legs[0].done
    assert [p for p, _r in board._stop_rows][-1] in ("Brookfield", "Waukesha")
    assert "<s>" in _texts(board)  # crossed off by shape, not only color
    board.stop_editing()


def test_stops_move_and_keep_their_order(service, qapp, tmp_path, focus_calls):  # noqa: F811
    board, store = _board(service, tmp_path)
    board.start_editing()
    board.move_to("Waukesha", 0)
    assert [p for p, _r in board._stop_rows] == ["Waukesha", "Brookfield", "Milwaukee"]
    board.move_to("Waukesha", 3)  # to the end (a drop position below the last)
    assert [p for p, _r in board._stop_rows] == ["Brookfield", "Milwaukee", "Waukesha"]
    assert ContractStore(tmp_path / "contracts.json").stop_order == store.stop_order
    board.stop_editing()


def test_unsure_fields_say_so_in_plain_text(service, qapp, tmp_path, focus_calls):  # noqa: F811
    """A guess is muted with "~"; an SCU the game didn't log says so. Nothing opens a box:
    a tip says what helps, and Hide Tip keeps it hidden."""
    store = ContractStore(tmp_path / "contracts.json")
    c = Contract("x", title="Red Wind")
    lg = c.add_leg()
    lg.put("cargo", "Agricum", "guess")
    lg.put("dropoff", "Port Tressler")
    store.active["x"] = c
    service.config["contracts"]["read_screen"] = False  # pages aren't read: the tip helps
    board, _ = _board(service, tmp_path, store)
    board.start_editing()
    text = _texts(board)
    assert "~Agricum" in text and "SCU not logged" in text and "<a " not in text
    assert (
        "Track the contract in mobiGlas" in board.footer.text()
        and "Hide&nbsp;Tip" in board.footer.text()
    )
    board._footer_link("tip")
    assert "Track the contract" not in board.footer.text()
    assert service.config["contracts"]["board"]["scu_tip"] is False
    board.stop_editing()


def test_hide_show_and_remove_contracts(service, qapp, tmp_path, focus_calls):  # noqa: F811
    board, store = _board(service, tmp_path)
    board.start_editing()
    board.hide_contract("a")
    assert [c.id for c in store.board()] == ["b"] and "1 hidden" in board.footer.text()
    board._footer_link("unhide")
    assert len(store.board()) == 2
    assert board.remove_contract("b", ask=False)
    assert list(store.active) == ["a"]
    board.stop_editing()


def test_the_empty_board_says_why(service, qapp, tmp_path):  # noqa: F811
    service.config["active_channel"] = ""
    board, _ = _board(service, tmp_path, ContractStore(tmp_path / "none.json"))
    assert "game folder" in _texts(board)
    service.config["active_channel"] = str(tmp_path)
    board.refresh()
    assert "No contracts yet" in _texts(board)


def test_amounts_are_the_total_only(service, qapp, tmp_path):  # noqa: F811
    """The log says how much, not which boxes, so no box breakdown is guessed."""
    service.config.setdefault("contracts", {})["show_boxes"] = True  # an old setting
    board, _ = _board(service, tmp_path)
    assert "× 8" not in _texts(board) and "12 SCU" in _texts(board)


def test_a_pinned_board_stays_on_screen_while_you_play(service, qapp, tmp_path, focus_calls):  # noqa: F811
    from dudecmd.ui.overlays.manager import OverlayManager

    m = OverlayManager(service)
    board, store = _board(service, tmp_path)
    m.register(board, "Contract Board", interactive=True)
    board.show_pinned()
    assert not board.isVisible() and board.status == "idle"  # not pinned: hidden closed
    board.pin.setChecked(True)
    assert board.isVisible() and service.config["contracts"]["pinned"] is True
    assert board.windowFlags() & Qt.WindowType.WindowTransparentForInput  # click-through
    assert board.status == "pinned"
    m.set_hidden(True)
    assert not board.isVisible()
    m.set_hidden(False)
    assert board.isVisible()  # Hide All brings a pinned board back
    board.start_editing()
    board.stop_editing()
    assert board.isVisible()  # closed again: still on screen
    board.pin.setChecked(False)
    assert not board.isVisible()
    service.config["contracts"]["pinned"] = True  # from Settings
    board.show_pinned()
    assert board.isVisible() and board.pin.isChecked()
    board.pin.setChecked(False)


def test_board_joins_the_overlay_system(service, qapp, tmp_path, focus_calls):  # noqa: F811
    from dudecmd.ui.overlays.manager import OverlayManager

    m = OverlayManager(service)
    board, store = _board(service, tmp_path)
    m.register(board, "Contract Board", interactive=True)
    assert m.toggle_focus() is True and board.editing  # Overlay Focus opens it too
    m.toggle_focus()
    assert not board.editing
    assert int(board.winId()) in service.overlay_windows  # masked from OCR


def test_contract_phrases_are_app_commands():
    from dudecmd.pipeline import APP_PHRASES

    assert APP_PHRASES["app:show_contracts"] == ["show contracts"]
    assert APP_PHRASES["app:hide_contracts"] == ["hide contracts"]
    assert APP_PHRASES["app:next_stop"] == ["next stop"]


def test_edit_notes_opens_only_the_notes(service, qapp, tmp_path, focus_calls):  # noqa: F811
    from dudecmd.ui.overlays.manager import OverlayManager
    from dudecmd.ui.overlays.notes import Notes

    m = OverlayManager(service)
    board, _ = _board(service, tmp_path)
    m.register(board, "Contract Board", interactive=True)
    (tmp_path / "notes").mkdir()
    notes = Notes(service, m, tmp_path / "notes")
    box = notes.new_note("Run", editing=False)
    assert notes.edit_all() is True and box.editing and not board.editing
    notes.edit_all()
    assert not box.editing


def test_pinned_overlays_show_over_the_game_only(service, qapp, tmp_path, monkeypatch, focus_calls):  # noqa: F811
    """Alt-tab away from Star Citizen and a pinned board goes; come back and it's there.
    Arrange All has a pin you can click, since nothing else in the box takes clicks."""
    from dudecmd import system
    from dudecmd.ui.overlays.manager import OverlayManager

    front = [True]
    monkeypatch.setattr(system, "game_focused", lambda: front[0])
    m = OverlayManager(service)
    board, store = _board(service, tmp_path)
    m.register(board, "Contract Board", interactive=True)
    board.pin.setChecked(True)
    m.watch_game()
    assert board.isVisible()
    front[0] = False
    m._check_game()
    assert not board.isVisible() and m.away
    board.start_editing()  # opening it counts as in the game
    m._check_game()
    assert board.isVisible() and not m.away
    board.stop_editing()
    m._check_game()
    assert not board.isVisible()  # closed while away: it goes too
    front[0] = True
    m._check_game()
    assert board.isVisible()
    m.set_hidden(True)
    front[0] = False
    m._check_game()
    front[0] = True
    m._check_game()
    assert not board.isVisible()  # Hide All still holds
    m.set_hidden(False)
    assert board.isVisible()

    m.arrange_all()
    pin = board._arrange_pin
    assert pin.isVisible() and pin.isChecked()
    assert board.childAt(pin.geometry().center()) is pin  # it takes the click
    pin.click()
    assert not board.pinned and not board.pin.isChecked()
    m.end_arrange_all()
    assert not board.isVisible()
    m.watch_game(False)


def test_the_board_stays_open_when_the_game_takes_focus_back(service, qapp, tmp_path, focus_calls):  # noqa: F811
    """Star Citizen can take focus back the moment the board opens. That alone mustn't
    close it (it did, leaving a pinned board you couldn't click): it stays open and
    clickable. Only a click somewhere else closes it."""
    board, _store = _board(service, tmp_path)
    board.start_editing()
    assert board.has_keys
    board._focus_went()  # focus went elsewhere, with no click
    assert board.editing and not board.has_keys
    assert not board.windowFlags() & Qt.WindowType.WindowTransparentForInput
    board.stop_editing()


def test_routes_merge_the_same_cargo_and_other_contracts_show(service, qapp, tmp_path, focus_calls):  # noqa: F811
    """Two contracts carrying Waste on the same route are one Routes line, with both
    ticked off at once. A contract with nothing to haul is listed under Other Contracts
    in every view, with what the game said to do."""
    store = ContractStore(tmp_path / "contracts.json")
    for cid, scu in (("a", 7), ("b", 5)):
        c = Contract(cid, title=f"Junior | Small Haul | Everus Harbor > Port Tressler {cid}")
        lg = c.add_leg()
        lg.put("cargo", "Waste")
        lg.put("scu", scu)
        lg.put("pickup", "Everus Harbor")
        lg.put("dropoff", "Port Tressler")
        store.active[cid] = c
    bounty = Contract("z", title="Bounty | Kill Vlk Juvenile", objectives=["Kill 3 Vlk"])
    store.active["z"] = bounty
    board, _ = _board(service, tmp_path, store)
    board.start_editing()
    board.set_view("route")
    text = _texts(board)
    assert "12 SCU Waste" in text and "2 contracts" in text
    assert "OTHER CONTRACTS" in text and "Kill Vlk Juvenile" in text and "Kill 3 Vlk" in text
    board.cross_off_all(("a:1", "b:1"), True)
    assert all(lg.done for c in ("a", "b") for lg in store.active[c].legs)
    board.set_view("stop")
    assert "OTHER CONTRACTS" in _texts(board)
    board.stop_editing()


def test_same_titled_contracts_say_when_they_were_accepted():
    from dudecmd.contracts.board import short_name

    a = Contract("a", title="Junior | Small Haul | X > Y", accepted_at="2026-12-12T06:30:08+00:00")
    b = Contract("b", title="Junior | Small Haul | X > Y", accepted_at="2026-12-12T06:31:33+00:00")
    c = Contract("c", title="Junior | Extra Small Haul | Z")
    assert short_name(c, [a, b, c]) == "Extra Small Haul"
    assert short_name(a, [a, b, c]).startswith("Small Haul · ")
    assert short_name(a, [a, b, c]) != short_name(b, [a, b, c])


def test_the_cursor_is_a_plain_arrow_inside_the_board(service, qapp, tmp_path, focus_calls):  # noqa: F811
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    board, _ = _board(service, tmp_path)
    board.start_editing()
    board.resize(400, 300)
    for x, y, shape in (
        (200, 150, Qt.CursorShape.ArrowCursor),
        (2, 150, Qt.CursorShape.SizeHorCursor),
    ):
        ev = QMouseEvent(
            QMouseEvent.Type.MouseMove,
            QPointF(x, y),
            QPointF(x, y),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        board.mouseMoveEvent(ev)
        assert board.cursor().shape() == shape
    board.stop_editing()


def test_the_board_has_an_opacity_slider(service, qapp, tmp_path, focus_calls):  # noqa: F811
    board, _ = _board(service, tmp_path)
    board.start_editing()
    assert board.opacity() == board.OPACITY
    board.opacity_slider.setValue(55)
    assert board.cfg["opacity"] == 0.55 and board._background().alphaF() == pytest.approx(
        0.55, abs=0.01
    )
    board.opacity_slider.setValue(10)  # the slider stops at 30
    assert board.opacity() == 0.3
    board.stop_editing()


def test_clear_board_asks_inside_the_board_then_empties_it(service, qapp, tmp_path, focus_calls):  # noqa: F811
    board, store = _board(service, tmp_path)
    board.start_editing()
    assert "Clear&nbsp;Board" in board.footer.text()
    board._footer_link("clear")
    assert board._asking is not None and board._asking.parent() is board
    board._asking.no.click()
    assert store.board()
    board._footer_link("clear")
    board._asking.yes.click()
    assert not store.board() and all(c.status == "cleared" for c in store.history)
    assert not ContractStore(tmp_path / "contracts.json").active  # saved
    board.stop_editing()


def test_ticking_a_box_never_deletes_it_during_the_click(service, qapp, tmp_path, focus_calls):  # noqa: F811
    """Ticking rebuilds the board. The box being clicked lives until the click is over:
    deleting it inside its own click crashed Qt."""
    import shiboken6

    board, store = _board(service, tmp_path)
    board.start_editing()
    tick = board.scroll.widget().findChildren(QCheckBox)[0]
    QTest.mouseClick(tick, Qt.MouseButton.LeftButton)
    assert shiboken6.isValid(tick)  # still there right after the click
    assert any(lg.done for c in store.active.values() for lg in c.legs)
    qapp.sendPostedEvents(None, 0)  # deleteLater runs here
    from PySide6.QtCore import QEvent

    qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    assert board.scroll.widget().findChildren(QCheckBox)
    board.stop_editing()


def _gap_store(tmp_path) -> ContractStore:
    store = ContractStore(tmp_path / "contracts.json")
    c = Contract("x", title="Red Wind")
    lg = c.add_leg()
    lg.put("cargo", "Agricum")
    lg.put("dropoff", "Port Tressler")
    store.active["x"] = c
    return store


def test_reads_say_open_in_mobiglas(service, qapp, tmp_path, focus_calls, monkeypatch):  # noqa: F811
    """With mobiGlas pages read, a missing SCU says to open it there: where the gap is,
    in every view, not in a footer tip."""
    monkeypatch.setattr(service, "contract_reading_on", lambda: True)
    board, _ = _board(service, tmp_path, _gap_store(tmp_path))
    board.start_editing()
    for view in ("stop", "contract", "route"):
        board.set_view(view)
        assert "open in mobiGlas for SCU" in _texts(board), view
    assert "Track the contract" not in board.footer.text()
    board.stop_editing()


def test_a_read_contract_stands_out(service, qapp, tmp_path, focus_calls, monkeypatch):  # noqa: F811
    from dudecmd.ui.overlays import contracts

    board, store = _board(service, tmp_path)
    board.start_editing()
    clock = [100.0]
    monkeypatch.setattr(contracts.time, "monotonic", lambda: clock[0])
    board.mark_read("a")  # read from a mobiGlas page
    board.refresh()
    text = _texts(board)
    assert text.count("read from mobiGlas") == 2  # Covalex A, at its pickup and drop-off
    clock[0] += contracts.FRESH_S + 1
    board._fresh_over()
    assert "read from mobiGlas" not in _texts(board) and not board.fresh
    board.stop_editing()


def test_cargo_view_has_no_question_marks(service, qapp, tmp_path, focus_calls, monkeypatch):  # noqa: F811
    monkeypatch.setattr(service, "contract_reading_on", lambda: False)
    store = _gap_store(tmp_path)
    store.active["x"].legs[0].put("cargo", None)
    board, _ = _board(service, tmp_path, store)
    board.start_editing()
    board.set_view("cargo")
    text = _texts(board)
    assert "?" not in text.replace("?>", "") and "SCU not logged" in text
    board.stop_editing()


def test_reading_a_page_tells_the_board_which_contract(tmp_path, monkeypatch):
    from test_contracts import game as game_data

    from dudecmd.contracts import board
    from dudecmd.contracts.live import LogWatch

    monkeypatch.setattr(board, "from_screen", lambda c, objectives, game: True)

    channel = tmp_path / "LIVE"
    channel.mkdir()
    (channel / "Game.log").write_text("", encoding="utf-8")
    store = _gap_store(tmp_path)
    store.active["x"].title = "Rookie | Medium Haul | from Port Tressler"
    read = []
    w = LogWatch(channel, store, game_data(), on_read=read.append)
    w.screen_read(
        "Rookie | Medium Haul | from Port Tressler",
        ["Deliver 0/6 SCU of Agricum to Port Tressler"],
    )
    assert read == ["x"]


def test_the_title_gives_way_to_the_tabs(service, qapp, tmp_path, focus_calls):  # noqa: F811
    board, _ = _board(service, tmp_path)
    board.start_editing()
    board.resize(1000, 300)
    qapp.processEvents()
    assert board.title.shown_text() == "Contract Board"
    board.title.resize(40, board.title.height())  # far too tight: gone, not under the tabs
    assert board.title.shown_text() == ""
    board.stop_editing()


def test_cargo_view_marks_guesses_and_fresh_reads(service, qapp, tmp_path, focus_calls):  # noqa: F811
    store = _store(tmp_path)
    store.active["b"].legs[0].sure["cargo"] = "guess"
    board, _ = _board(service, tmp_path, store)
    board.start_editing()
    board.set_view("cargo")
    assert "~Potassium" in _texts(board)
    board.mark_read("a")
    board.refresh()
    assert "read from mobiGlas" in _texts(board)
    board.stop_editing()
