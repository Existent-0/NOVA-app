"""A stand-in for the game's telemetry service, for tests and for working without the game.

It serves frames (from a recording, or made up) on localhost, checks the passphrase the way
the game does, and answers TriggerGameAction from a list of actions, recording each call.
Used by the tests and by tools/replay_telemetry.py.
"""

from __future__ import annotations

import itertools
import threading
import time
from concurrent import futures

import grpc

from dudecmd.telemetry.schema import api_pb2, api_pb2_grpc, types_pb2

Status = api_pb2.TriggerGameActionStatus


def sample_frames(n: int = 40) -> list:
    """A short made-up flight: in the game, seated as pilot, lights on, then off."""
    frames = []
    for i in range(n):
        f = api_pb2.TelemetryStreamResponse()
        f.header.sequence = i + 1
        f.header.game_time_unix_ms = 1_798_000_000_000 + i * 50
        f.game.state = types_pb2.GAME_STATE_IN_GAME
        f.game.game_mode = "SC_Default"
        a = f.actor.state
        a.locomotion = types_pb2.ACTOR_LOCOMOTION_STATE_SEATED
        a.crew_role = types_pb2.ACTOR_CREW_ROLE_PILOT
        a.seat_name = "Pilot Seat"
        a.operator_mode = types_pb2.ACTOR_OPERATOR_MODE_FLIGHT
        a.player_name = "Sample_Pilot"
        a.uec_balance = 125_000
        for rid, name in (("Stanton", "Stanton"), ("Hurston", "Hurston"), ("Lorville", "Lorville")):
            a.location.hierarchy.add(id=rid, display_name=name)
        v = f.vehicle.state
        v.name, v.class_name = "Sample Ship", "SAMPLE_Ship"
        v.lights_enabled = i < n // 2
        v.flight.settings.ifcs_coupled.enabled = True
        v.flight.settings.ifcs_coupled.active = True
        v.flight.state.gear = types_pb2.VEHICLE_COMPONENT_DEPLOYMENT_STATE_DEPLOYED
        v.power.engines = True
        v.quantum_travel.state = types_pb2.QUANTUM_TRAVEL_STATE_IDLE
        frames.append(f)
    return frames


class _Service(api_pb2_grpc.GameTelemetryServiceServicer):
    def __init__(self, game: FakeGame) -> None:
        self.game = game

    def _auth(self, context) -> bool:
        meta = dict(context.invocation_metadata())
        if self.game.passphrase is None:
            context.abort(grpc.StatusCode.UNAVAILABLE, "no passphrase yet")
        if meta.get("authorization") != f"Bearer {self.game.passphrase}":
            context.abort(grpc.StatusCode.UNAUTHENTICATED, "wrong passphrase")
        return True

    def TelemetryStream(self, request, context):  # noqa: N802
        self._auth(context)
        g = self.game
        g.streams += 1
        source = itertools.cycle(g.frames) if g.loop else iter(g.frames)
        seq = 0
        for frame in source:
            if g.closed.is_set() or not context.is_active():
                return
            if g.kick.is_set():
                g.kick.clear()
                context.abort(grpc.StatusCode.UNAUTHENTICATED, "passphrase regenerated")
            seq += 1
            out = api_pb2.TelemetryStreamResponse()
            out.CopyFrom(frame)
            out.header.sequence = seq
            yield out
            time.sleep(g.interval)

    def ListTriggerableActions(self, request, context):  # noqa: N802
        self._auth(context)
        r = api_pb2.ListTriggerableActionsResponse()
        for name, holdable in self.game.actions.items():
            r.actions.add(action_name=name, category="sample", holdable=holdable)
        return r

    def TriggerGameAction(self, request, context):  # noqa: N802
        self._auth(context)
        g = self.game
        name = request.action_name
        hold = request.hold_ms if request.HasField("hold_ms") else None
        g.triggered.append((name, hold))
        if name not in g.actions:
            return api_pb2.TriggerGameActionResponse(
                status=Status.Value("TRIGGER_GAME_ACTION_STATUS_UNKNOWN_ACTION")
            )
        if hold is not None and not g.actions[name]:
            return api_pb2.TriggerGameActionResponse(
                status=Status.Value("TRIGGER_GAME_ACTION_STATUS_HOLD_NOT_ALLOWED")
            )
        now = time.monotonic()
        if now - g.last_trigger.get(name, -1.0) < 0.2:
            return api_pb2.TriggerGameActionResponse(
                status=Status.Value("TRIGGER_GAME_ACTION_STATUS_RATE_LIMITED")
            )
        g.last_trigger[name] = now
        if g.filtered:
            return api_pb2.TriggerGameActionResponse(
                status=Status.Value("TRIGGER_GAME_ACTION_STATUS_FILTERED")
            )
        return api_pb2.TriggerGameActionResponse(
            status=Status.Value("TRIGGER_GAME_ACTION_STATUS_OK")
        )


class FakeGame:
    """with FakeGame(frames, passphrase="x") as game: ... game.port, game.triggered"""

    def __init__(
        self,
        frames=None,
        *,
        passphrase: str | None = "sample-passphrase",
        port: int = 0,
        interval: float = 0.05,
        loop: bool = True,
        actions: dict[str, bool] | None = None,
    ) -> None:
        self.frames = frames if frames is not None else sample_frames()
        self.passphrase = passphrase
        self.interval = interval
        self.loop = loop
        self.actions = (
            actions
            if actions is not None
            else {
                "v_lights": False,
                "v_toggle_landing_system": False,
                "v_ifcs_toggle_vector_decoupling": False,
                "v_weapon_countermeasure_decoy_launch": True,
            }
        )
        self.filtered = False  # True: answer FILTERED, as during a cutscene or menu
        self.triggered: list[tuple[str, int | None]] = []
        self.last_trigger: dict[str, float] = {}
        self.streams = 0
        self.closed = threading.Event()
        self.kick = threading.Event()  # close open streams as UNAUTHENTICATED
        self._server = grpc.server(futures.ThreadPoolExecutor(max_workers=8))
        api_pb2_grpc.add_GameTelemetryServiceServicer_to_server(_Service(self), self._server)
        self.port = self._server.add_insecure_port(f"127.0.0.1:{port}")

    def start(self) -> FakeGame:
        self.closed.clear()
        self._server.start()
        return self

    def stop(self) -> None:
        self.closed.set()
        self._server.stop(grace=0).wait()

    def regenerate(self, passphrase: str) -> None:
        """Like the player clicking Regenerate: open streams close, the old one stops working."""
        self.passphrase = passphrase
        self.kick.set()

    def __enter__(self) -> FakeGame:
        return self.start()

    def __exit__(self, *exc) -> None:
        self.stop()
