"""The connection to the game's telemetry service, kept up on a background thread.

Link finds the passphrase in the player's profile, opens the stream, and keeps the newest
frame. When the game isn't running, is still loading, or the player regenerates the
passphrase, it waits and tries again on its own, so the rest of the app only reads
link.status and link.frame.

trigger() performs one game action the player asked for, right now. Only
input.game_action calls it; see the package docstring for why a frame must never lead to one.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from dudecmd.telemetry import HOST, PORT, passphrase

log = logging.getLogger(__name__)

# What link.status can be. Diagnostics shows each in words (status_text).
OFF = "off"
NO_GAME = "no_game"  # no Star Citizen folder to read the passphrase from
NO_PASSPHRASE = "no_passphrase"  # Game Telemetry hasn't been turned on in the game yet
CONNECTING = "connecting"
WAITING = "waiting"  # the game isn't running, or its telemetry service is off
WRONG_PASSPHRASE = "wrong_passphrase"
CONNECTED = "connected"  # frames are arriving

RETRY_S = (1.0, 2.0, 3.0, 5.0)  # waits between tries, then the last one over and over
EVENTS = {
    "GAME_EVENT_TYPE_ACTOR_SPAWN": "Spawned",
    "GAME_EVENT_TYPE_ACTOR_DEAD": "Died",
    "GAME_EVENT_TYPE_ACTOR_ENTER_SEAT": "Sat down",
    "GAME_EVENT_TYPE_ACTOR_LEAVE_SEAT": "Left a seat",
    "GAME_EVENT_TYPE_ACTOR_RESPAWN": "Respawned",
    "GAME_EVENT_TYPE_ACTOR_DOWNED": "Downed",
}
STALE_S = 2.0  # no frame for this long while connected: the game has stalled or closed
TRIGGER_TIMEOUT_S = 0.5


@dataclass(frozen=True)
class Result:
    """What the game said about one trigger. ok: it performed the action.
    status: OK, FILTERED, MAP_INACTIVE, RATE_LIMITED, UNKNOWN_ACTION, HOLD_NOT_ALLOWED,
    FAILED, or, without a reply, NOT_CONNECTED, TIMEOUT, ERROR."""

    status: str
    message: str = ""
    ms: float = 0.0

    @property
    def ok(self) -> bool:
        return self.status == "OK"

    @property
    def reached_game(self) -> bool:
        """The game answered. After a TIMEOUT it may still have done it."""
        return self.status not in ("NOT_CONNECTED", "TIMEOUT", "ERROR")


def status_text(status: str, detail: str = "") -> str:
    return {
        OFF: "Off",
        NO_GAME: "No Star Citizen folder found",
        NO_PASSPHRASE: "Set Game Telemetry to Yes in the game: Options › Comms, FOIP, VR & "
        "Head Tracking, near the bottom",
        CONNECTING: "Connecting…",
        WAITING: "Waiting for the game",
        WRONG_PASSPHRASE: "The game didn't accept the passphrase. Regenerated it? NOVA "
        "picks up the new one once the game saves it.",
        CONNECTED: "Connected" + (f" to {detail}" if detail else ""),
    }.get(status, status)


def _grpc():
    import grpc

    from dudecmd.telemetry.schema import api_pb2, api_pb2_grpc

    return grpc, api_pb2, api_pb2_grpc


class Link:
    """Owns the background thread. start() and stop() from the UI thread; status, frame and
    the callbacks are safe to read from anywhere (callbacks run on the link's thread)."""

    def __init__(
        self,
        channels: Callable[[], list[Path]],
        *,
        host: str = HOST,
        port: int = PORT,
        on_frame: Callable | None = None,
        on_status: Callable[[str], None] | None = None,
        secret: Callable[[], str | None] | None = None,  # tests and the replay tool
    ) -> None:
        self.channels = channels
        self.target = f"{host}:{port}"
        self.on_frame = on_frame
        self.on_status = on_status
        self._secret = secret
        self.status = OFF
        self.channel_name = ""  # LIVE, PTU: where the passphrase came from
        self.frame = None  # the newest TelemetryStreamResponse
        self.contract = None  # the tracked contract's details, kept across frames
        self.last_event: tuple[str, float] | None = None  # (what, when)
        self.respawns = 0  # times the player has come back from dying
        self.frames = 0
        self.connected_at = 0.0
        self.last_frame_at = 0.0
        self.actions: list = []  # TriggerableAction, once listed
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._chan = None
        self._stub = None
        self._call = None
        self._phrase: str | None = None

    # The thread

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="game-link", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        call = self._call
        if call is not None:
            call.cancel()
        if self._thread:
            self._thread.join(timeout=2)
        self._close()
        self._set(OFF)

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def _set(self, status: str) -> None:
        if status != self.status:
            self.status = status
            if self.on_status:
                try:
                    self.on_status(status)
                except Exception:
                    log.exception("game link status callback")

    def _find_phrase(self) -> str | None:
        if self._secret is not None:
            return self._secret()
        found = passphrase.find(self.channels())
        if isinstance(found, passphrase.Found):
            self.channel_name = found.channel
            return found.passphrase
        self._set(NO_GAME if found == passphrase.NO_GAME else NO_PASSPHRASE)
        return None

    def _open(self, phrase: str) -> None:
        grpc, _api, api_grpc = _grpc()
        self._close()
        self._chan = grpc.insecure_channel(
            self.target,
            options=[("grpc.enable_retries", 0), ("grpc.max_receive_message_length", 8 << 20)],
        )
        self._stub = api_grpc.GameTelemetryServiceStub(self._chan)
        self._phrase = phrase

    def _close(self) -> None:
        with self._lock:
            if self._chan is not None:
                self._chan.close()
            self._chan = self._stub = None

    def _meta(self) -> list[tuple[str, str]]:
        return [("authorization", f"Bearer {self._phrase}")]

    def _run(self) -> None:
        grpc, api, _ = _grpc()
        tries = 0
        refused: str | None = None  # a passphrase the game turned down
        while not self._stop.is_set():
            phrase = self._find_phrase()
            if phrase is None or phrase == refused:
                if phrase is not None:
                    self._set(WRONG_PASSPHRASE)
                self._stop.wait(RETRY_S[-1])
                continue
            refused = None
            if self.status != CONNECTED:
                self._set(CONNECTING if tries == 0 else self.status)
            self._open(phrase)
            try:
                self._stream(api)
                tries = 0  # the game closed a working stream: try again straight away
                continue
            except grpc.RpcError as err:
                code = err.code() if hasattr(err, "code") else None
                if self._stop.is_set():
                    break
                if code == grpc.StatusCode.UNAUTHENTICATED:
                    refused = phrase
                    self._set(WRONG_PASSPHRASE)
                elif code == grpc.StatusCode.RESOURCE_EXHAUSTED:
                    self._set(WRONG_PASSPHRASE)  # too many wrong tries; it locks out for 1 s
                else:
                    self._set(WAITING)
            except _Stale:
                self._set(WAITING)
            except Exception:
                log.exception("game link")
                self._set(WAITING)
            finally:
                self._call = None
            self._stop.wait(RETRY_S[min(tries, len(RETRY_S) - 1)])
            tries += 1
        self._close()

    def _stream(self, api) -> None:
        self._call = call = self._stub.TelemetryStream(
            api.TelemetryStreamRequest(), metadata=self._meta()
        )
        heard = [time.monotonic()]
        done = threading.Event()

        def watch() -> None:  # one thread for the whole stream: 20 reports come a second
            while not done.wait(STALE_S / 8):
                if time.monotonic() - heard[0] > STALE_S:
                    call.cancel()
                    return

        threading.Thread(target=watch, name="game-link-watch", daemon=True).start()
        try:
            for frame in call:
                if self._stop.is_set():
                    call.cancel()
                    return
                self._take(frame)
                if self.status != CONNECTED:
                    self.connected_at = time.monotonic()
                    self._set(CONNECTED)
                    self._list_actions(api)
                heard[0] = time.monotonic()
        finally:
            done.set()
        if not self._stop.is_set():
            raise _Stale

    def event_text(self) -> str:
        """The last thing that happened to the player: "Left a seat, 12 s ago", or ""."""
        if self.last_event is None:
            return ""
        what, at = self.last_event
        ago = max(0, round(time.monotonic() - at))
        return f"{what}, {ago} s ago" if ago < 60 else f"{what}, {ago // 60} min ago"

    def _take(self, frame) -> None:
        self.frame = frame
        self.frames += 1
        self.last_frame_at = time.monotonic()
        for e in frame.events.events:  # an event is in one frame only
            kind = e.GameEventType.Name(e.type) if e.type in e.GameEventType.values() else ""
            if kind in EVENTS:
                self.last_event = (EVENTS[kind], self.last_frame_at)
            if e.type == e.GAME_EVENT_TYPE_ACTOR_RESPAWN:
                self.respawns += 1
        if frame.HasField("actor") and frame.actor.state.HasField("tracked_contract"):
            tc = frame.actor.state.tracked_contract
            if tc.HasField("details"):
                self.contract = tc.details
        elif frame.HasField("actor"):
            self.contract = None  # tracking stopped
        if self.on_frame:
            try:
                self.on_frame(frame)
            except Exception:
                log.exception("game link frame callback")

    def _list_actions(self, api) -> None:
        try:
            r = self._stub.ListTriggerableActions(
                api.ListTriggerableActionsRequest(), metadata=self._meta(), timeout=2
            )
            self.actions = list(r.actions)
        except Exception:
            self.actions = []

    # Actions

    def can_trigger(self, action: str) -> bool:
        return self.status == CONNECTED and any(a.action_name == action for a in self.actions)

    def trigger(
        self, action: str, hold_ms: int | None = None, timeout: float = TRIGGER_TIMEOUT_S
    ) -> Result:
        """Perform one game action, now, because the player asked for it."""
        if self.status != CONNECTED or self._stub is None:
            return Result("NOT_CONNECTED")
        grpc, api, _ = _grpc()
        req = api.TriggerGameActionRequest(action_name=action)
        if hold_ms is not None:
            req.hold_ms = max(1, min(int(hold_ms), 10_000))
        t = time.perf_counter()
        try:
            r = self._stub.TriggerGameAction(req, metadata=self._meta(), timeout=timeout)
        except grpc.RpcError as err:
            ms = (time.perf_counter() - t) * 1000
            deadline = err.code() == grpc.StatusCode.DEADLINE_EXCEEDED
            return Result("TIMEOUT" if deadline else "ERROR", str(err.details() or ""), ms)
        ms = (time.perf_counter() - t) * 1000
        name = api.TriggerGameActionStatus.Name(r.status).removeprefix(
            "TRIGGER_GAME_ACTION_STATUS_"
        )
        return Result(name, r.message, ms)


class _Stale(Exception):
    """The stream ended or went quiet without an error."""
