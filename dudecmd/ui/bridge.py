"""Moves service callbacks (hook, audio, recognition threads) onto the Qt thread."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal, Slot

from dudecmd.service import VoiceService


class Bridge(QObject):
    state = Signal(str)
    entry = Signal(object)  # pipeline.LogEntry
    index = Signal(object)  # ActionIndex
    message = Signal(str)
    muted = Signal(bool)
    app = Signal(str)  # a spoken app command: commands, settings, show, mute...
    dictate = Signal(object)  # (text, at_cursor): words for a note
    price = Signal(str)  # a spoken price lookup: "quantainium"
    caption = Signal(str)  # what the voice just said
    prompt = Signal(str)  # "Say confirm to run X"
    seq_message = Signal(object)  # (SequenceStep, sequence name): a message step ran
    scan = Signal(object)  # signatures.Scan: a mining scan value read on screen
    contract_page = Signal(object)  # (title, objectives) read off a mobiGlas contract page
    partial = Signal(str)  # the words so far, while push-to-talk is held
    headtrack = Signal(object)  # head tracking's status dict, a few times a second
    _call = Signal(object)

    def __init__(self, service: VoiceService) -> None:
        super().__init__()
        self.service = service
        service.on_state.append(self.state.emit)
        service.on_entry.append(self.entry.emit)
        service.on_index.append(self.index.emit)
        service.on_message.append(self.message.emit)
        service.on_muted.append(self.muted.emit)
        service.on_app.append(self.app.emit)
        service.on_dictate.append(self.dictate.emit)
        service.on_price.append(self.price.emit)
        service.on_caption.append(self.caption.emit)
        service.on_seq_message.append(self.seq_message.emit)
        service.on_prompt.append(self.prompt.emit)
        service.on_scan.append(self.scan.emit)
        service.on_contract_page.append(self.contract_page.emit)
        service.on_partial.append(self.partial.emit)
        service.on_headtrack.append(self.headtrack.emit)
        self._call.connect(self._run)

    def later(self, fn) -> None:
        """Run fn() on the Qt thread. Safe to call from any thread."""
        self._call.emit(fn)

    @Slot(object)
    def _run(self, fn) -> None:
        fn()
