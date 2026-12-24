#!/usr/bin/env python3
"""Run a scripted first-meeting demo from server decisions to body control commands."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import secrets
import sys
import time
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.aida_audio_pipeline import (  # noqa: E402
    AudioInputError,
    MockAsrAdapter,
    ScriptedTurnSource,
    SourceItem,
    TtsController,
    WavReplaySource,
    analyze_clip,
    load_fixture,
    make_tts_sink,
    run_pipeline,
)
from scripts.aida_ws_client import WsClientInputError  # noqa: E402
from scripts.body_serial_bridge import (  # noqa: E402
    BodyStatusTracker,
    BridgeRuntimeError,
    MotionInputError,
    SerialLineBuffer,
    drain_serial,
    extract_motions,
    load_input_objects,
    open_serial_port,
    parse_gaze_map,
    plan_sequence,
    send_plan,
    validate_gaze_map,
)
from scripts.body_udp_transport import UdpBodyTransport  # noqa: E402

DEFAULT_SCENARIO = Path(__file__).resolve().parent / "demo" / "first_meeting_scenario.json"
DECISION_TRIGGERS = {"silence", "laughter", "manual", "interval", "startup"}


class DemoInputError(ValueError):
    """The demo scenario, replay file, or command line is invalid."""


class DecisionSourceError(RuntimeError):
    """The selected decision source could not produce a decision."""


@dataclass(frozen=True)
class ScenarioTurn:
    speaker_id: str
    text: str
    events: tuple[dict[str, Any], ...]
    decision: dict[str, Any] | None


@dataclass(frozen=True)
class DemoScenario:
    participants: tuple[dict[str, Any], ...]
    turns: tuple[ScenarioTurn, ...]
    gaze_map: dict[str, float]
    mock_latch_after_motion_commands: int | None


class DemoClock:
    def __init__(self, *, real_time: bool) -> None:
        self.real_time = real_time
        self.virtual_now = 0.0
        self.started = time.monotonic()

    def monotonic(self) -> float:
        if self.real_time:
            return time.monotonic() - self.started
        return self.virtual_now

    def sleep(self, seconds: float) -> None:
        if self.real_time:
            time.sleep(seconds)
        else:
            self.virtual_now += max(0.0, seconds)


class DemoLogger:
    def __init__(self, clock: DemoClock, json_path: Path | None = None) -> None:
        self.clock = clock
        self.json_path = json_path
        self.entries: list[dict[str, Any]] = []

    def log(self, kind: str, message: str, **data: Any) -> None:
        time_ms = int(self.clock.monotonic() * 1000)
        print(f"[{time_ms:06d}ms] {message}")
        entry: dict[str, Any] = {"time_ms": time_ms, "kind": kind, "message": message}
        entry.update(data)
        self.entries.append(entry)

    def close(self) -> None:
        if self.json_path is None:
            return
        lines = [json.dumps(entry, ensure_ascii=False, sort_keys=True) for entry in self.entries]
        self.json_path.write_text("\n".join(lines) + "\n")


def _require_mapping(value: object, field: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise DemoInputError(f"{field} must be an object")
    return dict(value)


def _validate_decision(value: object, index: int) -> dict[str, Any] | None:
    if value is None:
        return None
    if isinstance(value, str):
        value = {"trigger": value}
    decision = _require_mapping(value, f"turns[{index}].decision")
    trigger = decision.get("trigger", "manual")
    if trigger not in DECISION_TRIGGERS:
        raise DemoInputError(f"turns[{index}].decision.trigger must be one of {sorted(DECISION_TRIGGERS)}")
    silence_seconds = decision.get("silence_seconds")
    if silence_seconds is not None:
        if isinstance(silence_seconds, bool) or not isinstance(silence_seconds, (int, float)):
            raise DemoInputError(f"turns[{index}].decision.silence_seconds must be a number")
        if not math.isfinite(float(silence_seconds)) or float(silence_seconds) < 0:
            raise DemoInputError(f"turns[{index}].decision.silence_seconds must be a non-negative finite number")
    force = decision.get("force", False)
    if not isinstance(force, bool):
        raise DemoInputError(f"turns[{index}].decision.force must be a boolean")
    return decision


def load_scenario(path: Path) -> DemoScenario:
    try:
        document = json.loads(path.read_text())
    except json.JSONDecodeError as error:
        raise DemoInputError(f"invalid scenario JSON: {error.msg}") from None
    except OSError as error:
        raise DemoInputError(f"cannot read scenario: {error}") from None
    root = _require_mapping(document, "scenario")

    raw_participants = root.get("participants")
    if not isinstance(raw_participants, list) or len(raw_participants) < 2:
        raise DemoInputError("scenario.participants must contain at least two participants")
    participants = []
    participant_ids = set()
    for index, item in enumerate(raw_participants):
        participant = _require_mapping(item, f"participants[{index}]")
        participant_id = participant.get("participant_id")
        if not isinstance(participant_id, str) or not participant_id:
            raise DemoInputError(f"participants[{index}].participant_id must be a non-empty string")
        if participant_id in participant_ids:
            raise DemoInputError(f"duplicate participant_id {participant_id!r}")
        participant_ids.add(participant_id)
        participants.append(participant)

    raw_turns = root.get("turns")
    if not isinstance(raw_turns, list) or not raw_turns:
        raise DemoInputError("scenario.turns must be a non-empty list")
    turns = []
    for index, item in enumerate(raw_turns):
        turn = _require_mapping(item, f"turns[{index}]")
        speaker_id = turn.get("speaker_id")
        text = turn.get("text")
        if speaker_id not in participant_ids:
            raise DemoInputError(f"turns[{index}].speaker_id must be a scenario participant")
        if not isinstance(text, str) or not text.strip():
            raise DemoInputError(f"turns[{index}].text must be a non-empty string")
        raw_events = turn.get("events", [])
        if not isinstance(raw_events, list):
            raise DemoInputError(f"turns[{index}].events must be a list")
        events = []
        for event_index, raw_event in enumerate(raw_events):
            event = _require_mapping(raw_event, f"turns[{index}].events[{event_index}]")
            if not isinstance(event.get("event_type"), str):
                raise DemoInputError(f"turns[{index}].events[{event_index}].event_type must be a string")
            events.append(event)
        turns.append(
            ScenarioTurn(
                speaker_id=str(speaker_id),
                text=text,
                events=tuple(events),
                decision=_validate_decision(turn.get("decision"), index),
            )
        )

    raw_gaze_map = root.get("gaze_map", {})
    gaze_map = validate_gaze_map(_require_mapping(raw_gaze_map, "scenario.gaze_map"))
    for participant_id in gaze_map:
        if participant_id not in participant_ids:
            raise DemoInputError(f"gaze map participant {participant_id!r} is not in scenario.participants")

    mock = _require_mapping(root.get("mock", {}), "scenario.mock")
    latch_after = mock.get("latch_after_motion_commands")
    if latch_after is not None:
        if isinstance(latch_after, bool) or not isinstance(latch_after, int) or latch_after < 1:
            raise DemoInputError("scenario.mock.latch_after_motion_commands must be a positive integer")
    return DemoScenario(
        participants=tuple(participants),
        turns=tuple(turns),
        gaze_map=gaze_map,
        mock_latch_after_motion_commands=latch_after,
    )


class DryRunBodySerial:
    """Small in-memory serial peer used when no body is attached."""

    def __init__(self, clock: DemoClock) -> None:
        self.clock = clock
        self.incoming = bytearray()
        self.in_waiting = 0
        self.writes: list[str] = []
        self.servo_target_deg = 0.0

    def write(self, data: bytes) -> int:
        line = data.decode("ascii", errors="replace").strip()
        self.writes.append(line)
        self._respond(line)
        return len(data)

    def read(self, count: int) -> bytes:
        if count <= 0 or not self.incoming:
            return b""
        data = bytes(self.incoming[:count])
        del self.incoming[:count]
        self.in_waiting = len(self.incoming)
        return data

    def close(self) -> None:
        return None

    def _queue(self, line: str) -> None:
        self.incoming.extend(line.encode("ascii") + b"\n")
        self.in_waiting = len(self.incoming)

    def status_line(self) -> str:
        return (
            f"time_ms={int(self.clock.monotonic() * 1000)} state=ready brake=0 tof_en=0 bound=0 "
            f"servo_ready=1 servo_deg={self.servo_target_deg:.2f},{self.servo_target_deg:.2f}"
        )

    def _respond(self, line: str) -> None:
        parts = line.lower().split()
        if not parts:
            return
        command = parts[0]
        if command == "servo":
            if len(parts) < 2:
                self._queue("error usage: SERVO <angle_deg>")
                return
            try:
                self.servo_target_deg = float(parts[1])
            except ValueError:
                self.servo_target_deg = 0.0
            self._queue("ok servo")
            return
        if command == "status":
            self._queue(self.status_line())
            return
        if command in {"vel", "action", "stop", "reset", "estop", "tone", "toneoff", "yawbench", "wheelbench"}:
            self._queue(f"ok {command}")
            return
        if command == "help":
            self._queue("commands: VEL <x> <y> | ACTION <name> | SERVO <angle_deg> | STOP | RESET | STATUS")
            return
        self._queue("error unknown command")


class MockBodySerial(DryRunBodySerial):
    """Sprint 2 no-ToF body model with a software travel-bound latch."""

    def __init__(self, clock: DemoClock, *, latch_after_motion_commands: int | None) -> None:
        super().__init__(clock)
        self.latch_after_motion_commands = latch_after_motion_commands
        self.motion_command_count = 0
        self.bound_latched = False

    def status_line(self) -> str:
        state = "fault" if self.bound_latched else "ready"
        brake = 1 if self.bound_latched else 0
        bound = 1 if self.bound_latched else 0
        return (
            f"time_ms={int(self.clock.monotonic() * 1000)} state={state} brake={brake} tof_en=0 bound={bound} "
            f"servo_ready=1 servo_deg={self.servo_target_deg:.2f},{self.servo_target_deg:.2f}"
        )

    def _respond(self, line: str) -> None:
        parts = line.lower().split()
        if not parts:
            return
        command = parts[0]
        if command in {"action", "vel"}:
            self.motion_command_count += 1
            if self.bound_latched:
                self._queue("error motion rejected")
                return
            super()._respond(line)
            if (
                self.latch_after_motion_commands is not None
                and self.motion_command_count >= self.latch_after_motion_commands
            ):
                self.bound_latched = True
            return
        if command == "reset":
            self.bound_latched = False
            self.motion_command_count = 0
            self._queue("ok reset")
            return
        super()._respond(line)


class ReplayDecisionSource:
    def __init__(self, decisions: list[object]) -> None:
        if not decisions:
            raise DemoInputError("decisions JSON is empty")
        self._decisions = deque(decisions)
        self.used_count = 0

    def __enter__(self) -> ReplayDecisionSource:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def start(self, _participants: tuple[dict[str, Any], ...]) -> None:
        return None

    def ingest_turn(self, _turn: ScenarioTurn) -> None:
        return None

    def decide(self, _request: Mapping[str, Any]) -> object:
        if not self._decisions:
            raise DecisionSourceError("recorded decisions are exhausted; provide one item per scenario decision")
        self.used_count += 1
        return self._decisions.popleft()

    @property
    def remaining_count(self) -> int:
        return len(self._decisions)


class InProcessDecisionSource:
    def __init__(self) -> None:
        try:
            from fastapi.testclient import TestClient

            from aida_server.api import create_app
        except ImportError as error:
            raise DecisionSourceError(
                "in-process decisions require fastapi and httpx; install project dependencies or use --decisions-json"
            ) from error
        operator_token = secrets.token_urlsafe(24)
        self._headers = {"Authorization": f"Bearer {operator_token}"}
        try:
            self._client = TestClient(create_app(api_token=operator_token))
        except Exception as error:
            raise DecisionSourceError(
                "could not start the in-process decision API; use --decisions-json to replay recorded decisions"
            ) from error
        self.session_id: str | None = None

    def __enter__(self) -> InProcessDecisionSource:
        self._client.__enter__()
        return self

    def __exit__(self, *args: object) -> None:
        self._client.__exit__(*args)

    @staticmethod
    def _check(response: object, action: str) -> None:
        status_code = int(getattr(response, "status_code", 0))
        if status_code < 400:
            return
        detail = str(getattr(response, "text", ""))[:240]
        raise DecisionSourceError(f"{action} failed with HTTP {status_code}: {detail}")

    def start(self, participants: tuple[dict[str, Any], ...]) -> None:
        response = self._client.post(
            "/v1/sessions", json={"participants": list(participants)}, headers=self._headers
        )
        self._check(response, "create session")
        self.session_id = str(response.json()["session_id"])

    def _session_path(self, suffix: str) -> str:
        if self.session_id is None:
            raise DecisionSourceError("decision session has not been created")
        return f"/v1/sessions/{self.session_id}/{suffix}"

    def ingest_turn(self, turn: ScenarioTurn) -> None:
        response = self._client.post(
            self._session_path("utterances"),
            json={"speaker_id": turn.speaker_id, "text": turn.text},
            headers=self._headers,
        )
        self._check(response, "ingest utterance")
        for event in turn.events:
            response = self._client.post(self._session_path("events"), json=event, headers=self._headers)
            self._check(response, "ingest event")

    def decide(self, request: Mapping[str, Any]) -> object:
        payload = {key: value for key, value in request.items() if value is not None}
        response = self._client.post(self._session_path("decision"), json=payload, headers=self._headers)
        self._check(response, "request decision")
        return response.json()

    @property
    def remaining_count(self) -> int:
        return 0


def decision_stream_objects(item: object) -> list[object]:
    if isinstance(item, list):
        return list(item)
    if isinstance(item, dict) and isinstance(item.get("messages"), list):
        return list(item["messages"])
    return [item]


def extract_decision_motions(item: object) -> list[dict[str, object]]:
    motions: list[dict[str, object]] = []
    for message in decision_stream_objects(item):
        motions.extend(extract_motions(message))
    return motions


def decision_metadata(item: object) -> dict[str, Any]:
    for message in reversed(decision_stream_objects(item)):
        if not isinstance(message, dict):
            continue
        if message.get("type") == "decision" and isinstance(message.get("decision"), dict):
            return dict(message["decision"])
        if message.get("type") is None and "mode" in message:
            return dict(message)
    return {}


def bool01_text(value: bool | None) -> str:
    if value is None:
        return "?"
    return "1" if value else "0"


def log_observations(observations: list[object], logger: DemoLogger) -> None:
    for observation in observations:
        status = getattr(observation, "status", None)
        if status is not None:
            logger.log(
                "status",
                "status "
                f"state={status.state} tof_en={bool01_text(status.tof_enabled)} "
                f"bound={bool01_text(status.bound_latched)} brake={bool01_text(status.brake)} "
                f"servo_target={status.servo_target_deg} servo_commanded={status.servo_commanded_deg}",
                state=status.state,
                tof_enabled=status.tof_enabled,
                bound_latched=status.bound_latched,
                brake=status.brake,
                servo_target_deg=status.servo_target_deg,
                servo_commanded_deg=status.servo_commanded_deg,
            )
        error = getattr(observation, "error", None)
        if error is not None:
            logger.log("error", f"body error: {error}", error=error)


def write_serial_line(serial: object, line: str, logger: DemoLogger) -> None:
    serial.write(line.encode("ascii") + b"\n")
    logger.log("serial", f"> {line}")


def drain_for(
    serial: object,
    clock: DemoClock,
    logger: DemoLogger,
    tracker: BodyStatusTracker,
    duration_ms: int,
) -> list[object]:
    buffer = SerialLineBuffer()
    received: list[str] = []
    observations: list[object] = []
    deadline = clock.monotonic() + duration_ms / 1000.0
    while clock.monotonic() < deadline:
        observations.extend(
            drain_serial(serial, buffer, lambda message: logger.log("serial", message), received, tracker)
        )
        clock.sleep(0.005)
    return observations


def query_status(
    serial: object,
    clock: DemoClock,
    logger: DemoLogger,
    tracker: BodyStatusTracker,
    *,
    auto_reset_bound: bool,
) -> None:
    write_serial_line(serial, "STATUS", logger)
    observations = drain_for(serial, clock, logger, tracker, 80)
    log_observations(observations, logger)
    recovery = next((item for item in observations if getattr(item, "recovery_command", None)), None)
    if recovery is None:
        return
    if not auto_reset_bound:
        logger.log("latch", "bound latch detected; recovery command is RESET (not sent; use --auto-reset-bound)")
        return

    logger.log("latch", "bound latch detected; sending RESET recovery")
    write_serial_line(serial, "RESET", logger)
    log_observations(drain_for(serial, clock, logger, tracker, 40), logger)
    write_serial_line(serial, "STATUS", logger)
    confirmation = drain_for(serial, clock, logger, tracker, 80)
    log_observations(confirmation, logger)
    if tracker.bound_latched:
        logger.log("recovery", "RESET was sent but bound is still latched")
    else:
        logger.log("recovery", "recovery confirmed: bound=0 after RESET")


def create_transport(
    mode: str,
    clock: DemoClock,
    scenario: DemoScenario,
    args: argparse.Namespace,
) -> object:
    if mode == "dry-run":
        return DryRunBodySerial(clock)
    if mode == "mock":
        latch_after = args.mock_latch_after
        if latch_after is None:
            latch_after = scenario.mock_latch_after_motion_commands
        if latch_after == 0:
            latch_after = None
        return MockBodySerial(clock, latch_after_motion_commands=latch_after)
    if getattr(args, "transport", "serial") == "udp":
        try:
            return UdpBodyTransport(args.body_host, args.body_port)
        except ValueError as error:
            raise DemoInputError(str(error)) from None
    return open_serial_port(args.port, args.baud)


def validate_body_transport_args(args: argparse.Namespace) -> None:
    if args.mode == "live" and getattr(args, "transport", "serial") == "serial" and not args.port:
        raise DemoInputError("--port is required in live mode")


def _ingest_event_only(source: object, event: dict[str, Any]) -> None:
    if isinstance(source, InProcessDecisionSource):
        response = source._client.post(source._session_path("events"), json=event, headers=source._headers)
        source._check(response, "ingest event")


class RunnerUtteranceIngest:
    """Adapts the runner's decision source (in-process server or replay) to utterance ingest."""

    def __init__(self, source: object, turn: ScenarioTurn) -> None:
        self.source = source
        self.turn = turn

    def ingest(self, transcript: Any) -> dict[str, Any]:
        # Events are ingested separately by the caller so replay and in-process sources behave alike.
        turn = ScenarioTurn(
            speaker_id=transcript.speaker_id,
            text=transcript.text,
            events=(),
            decision=self.turn.decision,
        )
        self.source.ingest_turn(turn)  # type: ignore[attr-defined]
        return {"keywords": []}


def build_audio_items(args: argparse.Namespace, scenario: DemoScenario) -> tuple[list[SourceItem], MockAsrAdapter]:
    fixture = load_fixture(args.audio_fixture) if args.audio_fixture else {}
    if args.wav_input:
        wav_items = WavReplaySource(args.wav_input).items()
        if len(wav_items) > len(scenario.turns):
            raise DemoInputError("--wav-input files exceed the number of scenario turns")
        items = []
        for index, turn in enumerate(scenario.turns):
            if index < len(wav_items):
                items.append(SourceItem(key=wav_items[index].key, clip=wav_items[index].clip))
            else:
                items.append(SourceItem(key=f"turn-{index + 1}", speaker_id=turn.speaker_id, text=turn.text))
        return items, MockAsrAdapter(fixture)
    return ScriptedTurnSource((turn.speaker_id, turn.text) for turn in scenario.turns).items(), MockAsrAdapter(fixture)


def audio_enabled(args: argparse.Namespace) -> bool:
    return args.tts_mode != "none" or bool(args.wav_input) or args.audio_fixture is not None


class ListSource:
    def __init__(self, items: list[SourceItem]) -> None:
        self._items = items

    def items(self) -> list[SourceItem]:
        return list(self._items)


def run_demo(args: argparse.Namespace) -> int:
    scenario = load_scenario(args.scenario)
    validate_body_transport_args(args)
    if args.mock_latch_after is not None and args.mock_latch_after < 0:
        raise DemoInputError("--mock-latch-after must be zero or a positive integer")

    if args.gaze_map:
        gaze_map = parse_gaze_map(args.gaze_map)
    else:
        gaze_map = scenario.gaze_map

    if args.decisions_json:
        try:
            decision_items = load_input_objects(args.decisions_json.read_text())
        except OSError as error:
            raise DemoInputError(f"cannot read decisions JSON: {error}") from None
        source: ReplayDecisionSource | InProcessDecisionSource = ReplayDecisionSource(decision_items)
    else:
        source = InProcessDecisionSource()

    clock = DemoClock(real_time=args.mode == "live")
    logger = DemoLogger(clock, args.log_json)
    tracker = BodyStatusTracker()
    transport = create_transport(args.mode, clock, scenario, args)
    tts = TtsController(make_tts_sink(args.tts_mode, clock=clock.monotonic), logger.log) if audio_enabled(args) else None
    decisions_count = 0
    status_queries = 0
    try:
        logger.log(
            "mode",
            f"mode={args.mode}: "
            + {
                "dry-run": "no serial port opened; body replies are simulated",
                "mock": "in-memory Sprint 2 no-ToF body",
                "live": (
                    f"udp body {args.body_host}:{args.body_port}"
                    if getattr(args, "transport", "serial") == "udp"
                    else f"serial port {args.port}"
                ),
            }[args.mode],
        )
        with source:
            source.start(scenario.participants)
            audio_items: list[SourceItem] = []
            audio_asr: MockAsrAdapter | None = None
            if audio_enabled(args):
                audio_items, audio_asr = build_audio_items(args, scenario)
            for turn_index, turn in enumerate(scenario.turns, start=1):
                logger.log(
                    "turn",
                    f"turn {turn_index}: {turn.speaker_id}: {turn.text}",
                    turn_index=turn_index,
                    speaker_id=turn.speaker_id,
                    text=turn.text,
                )
                if audio_enabled(args) and audio_asr is not None:
                    if tts is not None:
                        tts.sink.poll()
                    item = audio_items[turn_index - 1]
                    result = run_pipeline(
                        ListSource([item]),
                        audio_asr,
                        RunnerUtteranceIngest(source, turn),
                        log=logger.log,
                        skip_silence=False,
                    )
                    transcript = result.transcripts[0]
                    if (transcript.speaker_id, transcript.text) != (turn.speaker_id, turn.text):
                        logger.log(
                            "audio",
                            f"audio turn {turn_index}: ASR transcript differs from scenario text: "
                            f"{transcript.speaker_id}: {transcript.text}",
                        )
                    for event in turn.events:
                        _ingest_event_only(source, event)
                else:
                    source.ingest_turn(turn)
                if turn.decision is None:
                    continue

                if tts is not None:
                    tts.sink.poll()

                decision_item = source.decide(turn.decision)
                decisions_count += 1
                if tts is not None:
                    tts.on_decision(decision_item)
                metadata = decision_metadata(decision_item)
                speech = metadata.get("speech") if isinstance(metadata.get("speech"), dict) else {}
                speech_text = speech.get("text") or "-"
                logger.log(
                    "decision",
                    f"decision mode={metadata.get('mode', '?')} speech={speech_text}",
                    mode=metadata.get("mode"),
                    speech=speech_text,
                )
                motions = extract_decision_motions(decision_item)
                steps = plan_sequence(motions, gaze_map=gaze_map)
                logger.log("plan", f"plan motions={len(motions)} events={sum(len(step['events']) for step in steps)}")
                plan_observations: list[object] = []
                send_plan(
                    transport,
                    steps,
                    stop_at_end=True,
                    reply_listen_ms=args.reply_listen_ms,
                    emit=lambda message: logger.log("serial", message),
                    observation_sink=plan_observations,
                    clock=clock.monotonic,
                    sleep=clock.sleep,
                )
                for observation in plan_observations:
                    error = getattr(observation, "error", None)
                    if error is not None:
                        logger.log("error", f"body error: {error}", error=error)
                query_status(
                    transport,
                    clock,
                    logger,
                    tracker,
                    auto_reset_bound=args.auto_reset_bound,
                )
                if tts is not None:
                    tts.on_bound(tracker.bound_latched)
                status_queries += 1
            if source.remaining_count:
                logger.log("warning", f"ignored {source.remaining_count} extra recorded decision item(s)")
    finally:
        close = getattr(transport, "close", None)
        if close is not None:
            close()

    if tts is not None:
        tts.finish()
        logger.log("tts", tts.summary())
    serial_entries = [entry for entry in logger.entries if entry["kind"] == "serial"]
    command_count = sum(1 for entry in serial_entries if str(entry["message"]).startswith(">"))
    reset_count = sum(1 for entry in serial_entries if str(entry["message"]).startswith("> RESET"))
    latch_count = sum(1 for entry in logger.entries if entry["kind"] == "latch")
    error_count = sum(1 for entry in logger.entries if entry["kind"] == "error")
    logger.log(
        "summary",
        "summary: "
        f"turns={len(scenario.turns)} decisions={decisions_count} commands={command_count} "
        f"status_queries={status_queries} errors={error_count} bound_latches={latch_count} resets={reset_count}",
        turns=len(scenario.turns),
        decisions=decisions_count,
        commands=command_count,
        status_queries=status_queries,
        errors=error_count,
        bound_latches=latch_count,
        resets=reset_count,
    )
    logger.close()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", type=Path, default=DEFAULT_SCENARIO, help="scenario JSON path")
    parser.add_argument("--mode", choices=("dry-run", "mock", "live"), default="dry-run")
    parser.add_argument("--transport", choices=("serial", "udp"), default="serial", help="live body control transport")
    parser.add_argument("--port", help="serial port for live serial mode, such as /dev/ttyACM0")
    parser.add_argument("--body-host", default="127.0.0.1", help="body host for --transport udp")
    parser.add_argument("--body-port", type=int, default=47030, help="body UDP control port")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--decisions-json", type=Path, help="recorded decision JSON/JSONL to replay instead of the server")
    parser.add_argument("--gaze-map", help="participant-to-neck-angle map such as 'a=-35,b=35'")
    parser.add_argument("--log-json", type=Path, help="write the demo timeline as JSON Lines")
    parser.add_argument(
        "--auto-reset-bound",
        action="store_true",
        help="send RESET after a newly observed bound=1 latch (default: report only)",
    )
    parser.add_argument(
        "--mock-latch-after",
        type=int,
        help="mock mode: latch bound after N ACTION/VEL commands; 0 disables the scenario latch",
    )
    parser.add_argument("--reply-listen-ms", type=int, default=80)
    parser.add_argument(
        "--ws-url",
        help="live WebSocket decision source, e.g. ws://127.0.0.1:8000; --mode selects the body transport",
    )
    parser.add_argument("--session-id", help="existing session id for --ws-url (default: create via POST /v1/sessions)")
    parser.add_argument(
        "--ws-token-env",
        default="AIDA_API_TOKEN",
        help="environment variable holding the operator bearer token for --ws-url",
    )
    parser.add_argument("--decision-timeout", type=float, default=5.0, help="--ws-url: seconds to wait for a decision")
    parser.add_argument("--ws-backoff-initial", type=float, default=0.5)
    parser.add_argument("--ws-backoff-max", type=float, default=8.0)
    parser.add_argument("--ws-max-reconnects", type=int, default=5)
    parser.add_argument(
        "--tts-mode",
        choices=("none", "mock"),
        default="none",
        help="dispatch final decision tts.speak/speech text to a TTS sink (mock records and logs it)",
    )
    parser.add_argument(
        "--wav-input",
        type=Path,
        action="append",
        default=[],
        help="16 kHz mono 16-bit PCM WAV replayed as the utterance audio of successive turns (needs --audio-fixture)",
    )
    parser.add_argument("--audio-fixture", type=Path, help="MockAsrAdapter transcript map for --wav-input")
    return parser


def audio_scenario_for_ws(args: argparse.Namespace, scenario: DemoScenario, logger: DemoLogger) -> DemoScenario:
    """Replace turn text with the MockAsrAdapter transcript of each --wav-input clip."""
    items, asr = build_audio_items(args, scenario)
    turns = []
    for index, (turn, item) in enumerate(zip(scenario.turns, items, strict=True), start=1):
        if item.clip is not None:
            analysis = analyze_clip(item.clip)
            logger.log(
                "audio",
                f"audio {item.key}: duration={analysis.duration_s:.2f}s rms={analysis.rms:.4f} "
                f"speech_segments={len(analysis.segments)} speech={analysis.speech_s:.2f}s",
            )
        transcript = asr.transcribe(item)
        if item.clip is not None:
            logger.log("audio", f"audio turn {index}: ASR {transcript.speaker_id}: {transcript.text}")
        turns.append(ScenarioTurn(transcript.speaker_id, transcript.text, turn.events, turn.decision))
    return DemoScenario(scenario.participants, tuple(turns), scenario.gaze_map, scenario.mock_latch_after_motion_commands)


def validate_audio_args(args: argparse.Namespace) -> None:
    if args.wav_input and args.audio_fixture is None:
        raise DemoInputError("--wav-input requires --audio-fixture")
    if args.audio_fixture is not None and not args.wav_input:
        raise DemoInputError("--audio-fixture requires --wav-input")


def run_ws_demo(args: argparse.Namespace) -> int:
    from scripts.aida_ws_client import (
        WsClientConfig,
        log_ws_summary,
        read_token,
        run_live_ws,
        split_ws_url,
    )

    scenario = load_scenario(args.scenario)
    validate_body_transport_args(args)
    if args.decisions_json:
        raise DemoInputError("--decisions-json cannot be combined with --ws-url")
    if args.decision_timeout <= 0:
        raise DemoInputError("--decision-timeout must be positive")
    try:
        split_ws_url(args.ws_url)
        read_token(args.ws_token_env)
    except WsClientInputError as error:
        raise DemoInputError(str(error)) from None
    gaze_map = parse_gaze_map(args.gaze_map) if args.gaze_map else scenario.gaze_map
    config = WsClientConfig(
        ws_url=args.ws_url,
        session_id=args.session_id,
        token_env=args.ws_token_env,
        decision_timeout_s=args.decision_timeout,
        backoff_initial_s=args.ws_backoff_initial,
        backoff_max_s=args.ws_backoff_max,
        max_reconnects=args.ws_max_reconnects,
        auto_reset_bound=args.auto_reset_bound,
        gaze_map=gaze_map,
    )
    clock = DemoClock(real_time=True)
    logger = DemoLogger(clock, args.log_json)
    transport = create_transport(args.mode, clock, scenario, args)
    logger.log("mode", f"mode=ws: body transport {args.mode}; decision source {args.ws_url}")
    tts = TtsController(make_tts_sink(args.tts_mode, clock=clock.monotonic), logger.log) if audio_enabled(args) else None
    ws_scenario: Any = scenario
    try:
        if audio_enabled(args):
            ws_scenario = audio_scenario_for_ws(args, scenario, logger)
        code, stats = asyncio.run(run_live_ws(config, ws_scenario, transport, logger.log, tts=tts))
    finally:
        close = getattr(transport, "close", None)
        if close is not None:
            close()
    if tts is not None:
        tts.finish()
        logger.log("tts", tts.summary())
    log_ws_summary(logger, stats)
    logger.close()
    return code


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        validate_audio_args(args)
        if args.ws_url:
            return run_ws_demo(args)
        return run_demo(args)
    except (DemoInputError, MotionInputError, DecisionSourceError, WsClientInputError, AudioInputError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except (BridgeRuntimeError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
