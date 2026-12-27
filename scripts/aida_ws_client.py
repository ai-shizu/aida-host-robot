#!/usr/bin/env python3
"""Operator PC live WebSocket client: AIDA server decision stream -> body serial bridge.

Connects to the decision-layer WebSocket `/v1/ws/{session_id}` (see
`src/aida_server/api.py`), drives a demo scenario over that socket, and turns the
streamed `decision.reaction` / `decision` messages into body serial commands
through `scripts/body_serial_bridge.py`.

The server is request/response: it only sends a `decision.reaction` followed by a
final `decision` in reply to a client `{"type": "decision", "payload": ...}`.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.body_serial_bridge import (  # noqa: E402
    BodyStatusTracker,
    BridgeRuntimeError,
    MotionInputError,
    SerialLineBuffer,
    drain_serial,
    extract_motions,
    parse_gaze_map,
    plan_sequence,
)

DEFAULT_TOKEN_ENV = "AIDA_API_TOKEN"
TICK_S = 0.005
# Application close codes from src/aida_server/api.py: 4401 invalid token, 4404 unknown session.
AUTH_CLOSE_CODES = {4401, 4403, 4404}


class WsClientError(RuntimeError):
    """Connection, authentication, or protocol failure."""


class WsClientInputError(ValueError):
    """Invalid command line or scenario input."""


@dataclass
class WsClientConfig:
    ws_url: str
    session_id: str | None = None
    token_env: str = DEFAULT_TOKEN_ENV
    decision_timeout_s: float = 5.0
    reply_timeout_s: float = 5.0
    backoff_initial_s: float = 0.5
    backoff_max_s: float = 8.0
    backoff_factor: float = 2.0
    max_reconnects: int = 5
    open_timeout_s: float = 5.0
    auto_reset_bound: bool = False
    gaze_map: Mapping[str, float] | None = None
    status_settle_s: float = 0.08


@dataclass
class WsRunStats:
    turns: int = 0
    decisions: int = 0
    reactions: int = 0
    commands: int = 0
    safety_stops: int = 0
    reconnects: int = 0
    preempts: int = 0
    malformed: int = 0
    timeouts: int = 0
    bound_latches: int = 0
    resets: int = 0
    errors: int = 0
    decision_failures: int = 0
    safety_stop_reasons: list[str] = field(default_factory=list)


def split_ws_url(ws_url: str) -> tuple[str, str, str | None]:
    """Return (http_base, ws_base, session_id_in_path)."""
    parts = urlsplit(ws_url)
    if parts.scheme not in {"ws", "wss"} or not parts.netloc:
        raise WsClientInputError("--ws-url must start with ws:// or wss:// and include a host")
    http_scheme = "https" if parts.scheme == "wss" else "http"
    path = parts.path.rstrip("/")
    session_in_path = None
    marker = "/v1/ws/"
    if marker in path + "/":
        prefix, _, tail = (path + "/").partition(marker)
        session_in_path = tail.strip("/") or None
        path = prefix
    http_base = urlunsplit((http_scheme, parts.netloc, path, "", ""))
    ws_base = urlunsplit((parts.scheme, parts.netloc, path, "", ""))
    return http_base, ws_base, session_in_path


def read_token(token_env: str) -> str:
    token = os.environ.get(token_env, "").strip()
    if not token:
        raise WsClientInputError(f"operator token environment variable {token_env} is not set")
    return token


def create_session_http(http_base: str, participants: list[dict[str, Any]], token: str, timeout_s: float = 10.0) -> str:
    request = urllib.request.Request(
        f"{http_base}/v1/sessions",
        data=json.dumps({"participants": participants}).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout_s) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        raise WsClientError(f"create session failed with HTTP {error.code}") from None
    except (urllib.error.URLError, OSError, ValueError) as error:
        raise WsClientError(f"create session failed: {type(error).__name__}") from None
    session_id = payload.get("session_id") if isinstance(payload, dict) else None
    if not isinstance(session_id, str) or not session_id:
        raise WsClientError("create session response has no session_id")
    return session_id


def _message_decision_id(message: Mapping[str, Any], key: str) -> str | None:
    body = message.get(key)
    if isinstance(body, dict) and isinstance(body.get("decision_id"), str):
        return body["decision_id"]
    return None


def _motion_list_or_raise(value: object, name: str) -> list[dict[str, object]]:
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise MotionInputError(f"{name} must be a list of objects")
    return [dict(item) for item in value]  # type: ignore[arg-type]


class BodyLink:
    """Serial side: timed plan execution plus safety STOP and bound latch tracking."""

    def __init__(
        self,
        transport: object,
        log: Callable[..., None],
        *,
        gaze_map: Mapping[str, float] | None,
        auto_reset_bound: bool,
        stats: WsRunStats,
        clock: Callable[[], float] = time.monotonic,
        tts: Any = None,
        rl_session: Any = None,
    ) -> None:
        self.tts = tts
        self.rl_session = rl_session
        self.transport = transport
        self.log = log
        self.gaze_map = gaze_map
        self.auto_reset_bound = auto_reset_bound
        self.stats = stats
        self.clock = clock
        self.tracker = BodyStatusTracker()
        self.buffer = SerialLineBuffer()
        self.events: list[tuple[float, int, str]] = []
        self.order = 0
        self.segment_end: float | None = None
        self.segment_label = ""
        self.segment_decision_id: str | None = None
        self.reaction_executed_for: set[str] = set()
        self.idle = asyncio.Event()
        self.idle.set()

    def write_line(self, line: str, note: str = "") -> None:
        self.transport.write(line.encode("ascii") + b"\n")  # type: ignore[attr-defined]
        self.stats.commands += 1
        if line == "RESET":
            self.stats.resets += 1
        suffix = f" ({note})" if note else ""
        self.log("serial", f"> {line}{suffix}")
        self.drain()

    def drain(self) -> None:
        received: list[str] = []
        observations = drain_serial(
            self.transport, self.buffer, lambda message: self.log("serial", message), received, self.tracker
        )
        for observation in observations:
            if observation.error is not None:
                self.stats.errors += 1
                self.log("error", f"body error: {observation.error}", error=observation.error)
            if observation.bound_latch_started:
                self.stats.bound_latches += 1
                if self.tts is not None:
                    self.tts.on_bound(True)
                if self.auto_reset_bound:
                    self.log("latch", "bound latch detected; sending RESET recovery")
                    self.transport.write(b"RESET\n")  # type: ignore[attr-defined]
                    self.stats.commands += 1
                    self.stats.resets += 1
                    self.log("serial", "> RESET (auto-reset after bound latch)")
                else:
                    self.log(
                        "latch",
                        "bound latch detected; recovery command is RESET (not sent; use --auto-reset-bound)",
                    )
            elif observation.status is not None and self.tts is not None:
                self.tts.on_bound(observation.status.bound_latched)

    def safety_stop(self, reason: str) -> None:
        if self.tts is not None:
            self.tts.on_safety_stop(reason)
        if self.rl_session is not None:
            self.events.clear()
            self.segment_end = None
            self.stats.safety_stops += 1
            self.stats.safety_stop_reasons.append(reason)
            self.log("rl", f"rl safety stop: {reason}")
            self.rl_session.safety_stop(reason)
            self.idle.set()
            return
        self.events.clear()
        self.segment_end = None
        self.stats.safety_stops += 1
        self.stats.safety_stop_reasons.append(reason)
        self.write_line("STOP", f"safety stop: {reason}")
        self.idle.set()

    @property
    def is_busy(self) -> bool:
        return bool(self.events) or self.segment_end is not None

    def _plan_events(self, motions: list[dict[str, object]]) -> tuple[list[tuple[int, str]], int]:
        steps = plan_sequence(motions, gaze_map=self.gaze_map)
        timeline: list[tuple[int, int, str]] = []
        order = 0
        for step in steps:
            for event in step["events"]:  # type: ignore[index]
                timeline.append((int(event["start_ms"]), order, str(event["line"])))
                order += 1
        timeline.sort(key=lambda item: (item[0], item[1]))
        end_ms = max(
            (int(s["start_ms"]) + int(s["duration_ms"]) for s in steps),  # type: ignore[index]
            default=0,
        )
        return [(start, line) for start, _, line in timeline], end_ms

    def _schedule(self, motions: list[dict[str, object]], start_at: float, label: str) -> None:
        timeline, end_ms = self._plan_events(motions)
        for start_ms, line in timeline:
            self.events.append((start_at + start_ms / 1000.0, self.order, line))
            self.order += 1
        self.events.sort(key=lambda item: (item[0], item[1]))
        self.segment_end = start_at + end_ms / 1000.0
        self.segment_label = label
        self.segment_decision_id = label.split(" ", 1)[1] if " " in label else None
        self.idle.clear()

    def _preempt_if_busy(self, why: str) -> None:
        if self.rl_session is not None:
            return
        if self.is_busy:
            self.stats.preempts += 1
            self.log("preempt", f"{why} preempts {self.segment_label or 'active'} motion")
            self.events.clear()
            self.segment_end = None
            self.write_line("STOP", "preempted by new decision")

    def _apply_rl(self, motions: list[dict[str, object]], label: str) -> None:
        self.log("plan", f"{label} motions={len(motions)} -> rl")
        self.rl_session.apply_motions(motions)

    def start_reaction(self, decision_id: str | None, motions: list[dict[str, object]]) -> None:
        if self.rl_session is not None:
            if decision_id is not None:
                self.reaction_executed_for.add(decision_id)
            self._apply_rl(motions, f"reaction {decision_id}")
            return
        self._preempt_if_busy("new decision.reaction")
        if decision_id is not None:
            self.reaction_executed_for.add(decision_id)
        self.log("plan", f"reaction motions={len(motions)} decision_id={decision_id}")
        self._schedule(motions, self.clock(), f"reaction {decision_id}")

    def continue_with_remaining(self, decision_id: str | None, motions: list[dict[str, object]]) -> None:
        if self.rl_session is not None:
            self._apply_rl(motions, f"remaining {decision_id}")
            return
        now = self.clock()
        start_at = now
        if self.segment_end is not None and self.segment_end > now:
            start_at = self.segment_end
        previous_events = list(self.events)
        self.events = []
        self.log("plan", f"remaining_motions={len(motions)} decision_id={decision_id}")
        self._schedule(motions, start_at, f"remaining {decision_id}")
        self.events.extend(previous_events)
        self.events.sort(key=lambda item: (item[0], item[1]))

    def start_final_without_reaction(self, decision_id: str | None, motions: list[dict[str, object]]) -> None:
        if self.rl_session is not None:
            self._apply_rl(motions, f"final {decision_id}")
            return
        self._preempt_if_busy("final decision without matching reaction")
        self.log("plan", f"motions={len(motions)} decision_id={decision_id} (no matching reaction)")
        self._schedule(motions, self.clock(), f"final {decision_id}")

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            now = self.clock()
            while self.events and self.events[0][0] <= now:
                _, _, line = self.events.pop(0)
                self.write_line(line)
                now = self.clock()
            if not self.events and self.segment_end is not None and now >= self.segment_end:
                self.segment_end = None
                self.write_line("STOP")
                self.idle.set()
            self.drain()
            await asyncio.sleep(TICK_S)

    def query_status(self) -> None:
        self.write_line("STATUS")


class LiveDecisionClient:
    def __init__(
        self,
        config: WsClientConfig,
        scenario: Any,
        body: BodyLink,
        log: Callable[..., None],
        stats: WsRunStats,
        token: str,
    ) -> None:
        self.config = config
        self.scenario = scenario
        self.body = body
        self.log = log
        self.stats = stats
        self._token = token
        self.http_base, self.ws_base, session_in_path = split_ws_url(config.ws_url)
        self.session_id = config.session_id or session_in_path
        self.inbox: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
        self.ws: Any = None
        self.awaiting_decision = False
        self.reaction_id: str | None = None
        self.reaction_deadline: float | None = None
        self.superseded_ids: set[str] = set()

    async def ensure_session(self) -> None:
        if self.session_id:
            return
        participants = [dict(p) for p in self.scenario.participants]
        self.session_id = await asyncio.to_thread(create_session_http, self.http_base, participants, self._token)
        self.log("session", f"created session {self.session_id}")

    async def connect(self) -> None:
        try:
            from websockets.asyncio.client import connect
        except ImportError as error:
            raise BridgeRuntimeError("websockets is required for --ws-url; install the dev dependencies") from error
        uri = f"{self.ws_base}/v1/ws/{self.session_id}"
        delay = self.config.backoff_initial_s
        attempts = 0
        while True:
            try:
                self.ws = await connect(
                    uri,
                    additional_headers={"Authorization": f"Bearer {self._token}"},
                    open_timeout=self.config.open_timeout_s,
                    proxy=None,
                )
                self.log("ws", f"connected to {uri}")
                return
            except asyncio.CancelledError:
                raise
            except Exception as error:  # noqa: BLE001 - connection errors vary by library version
                status = getattr(getattr(error, "response", None), "status_code", None)
                attempts += 1
                if status in {401, 403, 404}:
                    raise WsClientError(f"websocket rejected with HTTP {status} (check token/session)") from None
                if attempts > self.config.max_reconnects:
                    raise WsClientError(
                        f"websocket connection failed after {attempts} attempt(s): {type(error).__name__}"
                    ) from None
                self.stats.reconnects += 1
                self.log("ws", f"connect failed ({type(error).__name__}); retry in {delay:.2f}s")
                await asyncio.sleep(delay)
                delay = min(self.config.backoff_max_s, delay * self.config.backoff_factor)

    @staticmethod
    def close_code(error: BaseException) -> int | None:
        raw_code = getattr(getattr(error, "rcvd", None), "code", None)
        return int(raw_code) if raw_code is not None else None

    def raise_if_auth_closed(self, error: BaseException) -> None:
        code = self.close_code(error)
        if code in AUTH_CLOSE_CODES:
            raise WsClientError(f"websocket closed by server with code {code} (check token/session)") from None

    async def reconnect_after_disconnect(self, reason: str) -> None:
        self.body.safety_stop(f"websocket disconnected: {reason}")
        self.awaiting_decision = False
        self.reaction_id = None
        self.reaction_deadline = None
        self.stats.reconnects += 1
        old = self.ws
        self.ws = None
        if old is not None:
            try:
                await old.close()
            except Exception:  # noqa: BLE001
                pass
        await self.connect()
        while not self.inbox.empty():
            self.inbox.get_nowait()

    async def reader(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            ws = self.ws
            if ws is None:
                await asyncio.sleep(TICK_S)
                continue
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=0.1)
            except (TimeoutError, asyncio.TimeoutError):
                continue
            except asyncio.CancelledError:
                raise
            except Exception as error:  # noqa: BLE001 - ConnectionClosed and friends
                if self.ws is ws:
                    self.ws = None
                    raw_code = getattr(getattr(error, "rcvd", None), "code", None)
                    code = int(raw_code) if raw_code is not None else None
                    if code in AUTH_CLOSE_CODES:
                        await self.inbox.put(("auth_closed", code))
                    else:
                        await self.inbox.put(("disconnect", type(error).__name__))
                continue
            if self.ws is ws:
                await self.inbox.put(("message", raw))

    async def send(self, message: dict[str, Any]) -> None:
        if self.ws is None:
            raise ConnectionError("websocket is not connected")
        await self.ws.send(json.dumps(message))
        payload = message.get("payload")
        detail = ""
        if message["type"] == "utterance" and isinstance(payload, dict):
            detail = f" speaker={payload.get('speaker_id')}"
        elif message["type"] == "decision" and isinstance(payload, dict):
            detail = f" trigger={payload.get('trigger', 'manual')}"
        self.log("ws", f">> {message['type']}{detail}")

    def handle_decision_message(self, message: dict[str, Any]) -> str | None:
        """Returns 'final' when a final decision was executed, None otherwise."""
        message_type = message.get("type")
        if message_type == "decision.reaction":
            motions = extract_motions(message)
            decision_id = _message_decision_id(message, "reaction")
            self.stats.reactions += 1
            if self.reaction_id is not None and self.reaction_id != decision_id:
                self.superseded_ids.add(self.reaction_id)
            if self.body.is_busy and self.body.segment_decision_id not in {None, decision_id}:
                self.superseded_ids.add(self.body.segment_decision_id)
            if self.body.tts is not None:
                self.body.tts.on_reaction(decision_id)
            self.reaction_id = decision_id
            self.reaction_deadline = time.monotonic() + self.config.decision_timeout_s
            self.body.start_reaction(decision_id, motions)
            return None
        if message_type == "decision":
            decision = message.get("decision")
            if not isinstance(decision, dict):
                raise MotionInputError("decision message must contain a decision object")
            decision_id = _message_decision_id(message, "decision")
            if (
                decision_id is not None
                and decision_id in self.superseded_ids
                and decision_id != self.reaction_id
            ):
                self.log("warning", f"ignored stale final decision {decision_id} superseded by a newer decision")
                return None
            self.stats.decisions += 1
            speech = decision.get("speech") if isinstance(decision.get("speech"), dict) else {}
            self.log(
                "decision",
                f"decision mode={decision.get('mode', '?')} speech={(speech or {}).get('text') or '-'}",
                mode=decision.get("mode"),
            )
            reacted = (
                self.reaction_id is not None
                and decision_id is not None
                and decision_id == self.reaction_id
                and decision_id in self.body.reaction_executed_for
            )
            if reacted:
                motions = extract_motions(message)
                self.body.continue_with_remaining(decision_id, motions)
            else:
                if self.reaction_id is not None and decision_id != self.reaction_id:
                    self.log(
                        "warning",
                        f"decision_id mismatch: reaction {self.reaction_id} vs decision {decision_id}; "
                        "using full decision.motions",
                    )
                motions = _motion_list_or_raise(decision.get("motions", []), "decision.motions")
                self.body.start_final_without_reaction(decision_id, motions)
            if self.body.tts is not None:
                self.body.tts.sink.poll()
                self.body.tts.on_decision(message)
            self.reaction_id = None
            self.reaction_deadline = None
            self.awaiting_decision = False
            return "final"
        return None

    def handle_malformed(self, reason: str) -> None:
        self.stats.malformed += 1
        self.stats.decision_failures += 1
        self.awaiting_decision = False
        self.reaction_id = None
        self.reaction_deadline = None
        self.body.safety_stop(f"malformed decision: {reason}")

    def parse(self, raw: Any) -> dict[str, Any] | None:
        waiting = self.awaiting_decision or self.reaction_id is not None
        try:
            message = json.loads(raw)
        except (TypeError, ValueError):
            if waiting:
                self.handle_malformed("invalid JSON")
            else:
                self.stats.malformed += 1
                self.log("warning", "ignored non-JSON websocket frame")
            return None
        if not isinstance(message, dict):
            if waiting:
                self.handle_malformed("message is not an object")
            else:
                self.stats.malformed += 1
                self.log("warning", "ignored websocket frame that is not an object")
            return None
        return message

    async def next_event(self, timeout_s: float | None) -> tuple[str, Any] | None:
        """Wait for an inbox event. Returns ('decision_timeout', None) on reaction->final timeout."""
        loop = asyncio.get_running_loop()
        deadline = None if timeout_s is None else loop.time() + timeout_s
        while True:
            waits = []
            if deadline is not None:
                waits.append(max(0.0, deadline - loop.time()))
            if self.reaction_deadline is not None:
                waits.append(max(0.0, self.reaction_deadline - time.monotonic()))
            try:
                if waits:
                    return await asyncio.wait_for(self.inbox.get(), timeout=min(waits))
                return await self.inbox.get()
            except (TimeoutError, asyncio.TimeoutError):
                if self.reaction_deadline is not None and time.monotonic() >= self.reaction_deadline - 1e-3:
                    self.stats.timeouts += 1
                    self.stats.decision_failures += 1
                    self.awaiting_decision = False
                    self.reaction_id = None
                    self.reaction_deadline = None
                    self.body.safety_stop("decision timeout: final decision not received after reaction")
                    return ("decision_timeout", None)
                return None

    async def wait_reply(self, expected: str) -> bool:
        """Wait for an ack. Returns False if interrupted by a disconnect (caller retries)."""
        while True:
            event = await self.next_event(self.config.reply_timeout_s)
            if event is None:
                raise WsClientError(f"timed out waiting for {expected}")
            kind, value = event
            if kind == "auth_closed":
                raise WsClientError(f"websocket closed by server with code {value} (check token/session)")
            if kind == "disconnect":
                await self.reconnect_after_disconnect(str(value))
                return False
            if kind != "message":
                continue
            message = self.parse(value)
            if message is None:
                continue
            mtype = message.get("type")
            if mtype == expected:
                self.log("ws", f"<< {mtype}")
                return True
            if mtype == "error":
                self.stats.errors += 1
                self.log("error", f"server error: {str(message.get('detail'))[:200]}")
                return True
            if mtype in {"decision.reaction", "decision"}:
                try:
                    self.handle_decision_message(message)
                except MotionInputError as error:
                    self.handle_malformed(str(error))
                continue
            self.log("warning", f"unexpected message type {mtype!r}")

    async def wait_until_idle(self) -> bool:
        """Wait for body motions to finish, handling decisions that arrive meanwhile (preemption)."""
        while not self.body.idle.is_set():
            if self.reaction_deadline is not None and time.monotonic() >= self.reaction_deadline:
                self.stats.timeouts += 1
                self.stats.decision_failures += 1
                self.reaction_id = None
                self.reaction_deadline = None
                self.body.safety_stop("decision timeout: final decision not received after reaction")
                return False
            try:
                kind, value = await asyncio.wait_for(self.inbox.get(), timeout=TICK_S)
            except (TimeoutError, asyncio.TimeoutError):
                continue
            if kind == "auth_closed":
                raise WsClientError(f"websocket closed by server with code {value} (check token/session)")
            if kind == "disconnect":
                await self.reconnect_after_disconnect(str(value))
                return False
            message = self.parse(value)
            if message is None:
                continue
            if message.get("type") in {"decision.reaction", "decision"}:
                self.log("ws", f"<< {message.get('type')} (arrived during motion)")
                try:
                    self.handle_decision_message(message)
                except MotionInputError as error:
                    self.handle_malformed(str(error))
                    return False
            elif message.get("type") == "error":
                self.stats.errors += 1
                self.log("error", f"server error: {str(message.get('detail'))[:200]}")
        return True

    async def run_decision(self, request: Mapping[str, Any]) -> None:
        payload = {key: value for key, value in request.items() if value is not None}
        for attempt in (1, 2):
            if self.ws is None:
                await self.connect()
            try:
                await self.send({"type": "decision", "payload": payload})
            except Exception as error:  # noqa: BLE001
                self.raise_if_auth_closed(error)
                await self.reconnect_after_disconnect(type(error).__name__)
                continue
            self.awaiting_decision = True
            retry = False
            while True:
                wait_s = None if self.reaction_id is not None else self.config.decision_timeout_s
                event = await self.next_event(wait_s)
                if event is None:
                    self.stats.timeouts += 1
                    self.stats.decision_failures += 1
                    self.awaiting_decision = False
                    self.body.safety_stop("decision timeout: no decision.reaction received")
                    return
                kind, value = event
                if kind == "decision_timeout":
                    return
                if kind == "auth_closed":
                    raise WsClientError(f"websocket closed by server with code {value} (check token/session)")
                if kind == "disconnect":
                    had_reaction = self.reaction_id is not None
                    await self.reconnect_after_disconnect(str(value))
                    if had_reaction or attempt == 2:
                        self.stats.decision_failures += 1
                        self.log("warning", "decision interrupted by disconnect; not retried")
                        return
                    retry = True
                    break
                message = self.parse(value)
                if message is None:
                    if not self.awaiting_decision:
                        return
                    continue
                mtype = message.get("type")
                if mtype == "error":
                    self.stats.errors += 1
                    self.stats.decision_failures += 1
                    self.awaiting_decision = False
                    self.log("error", f"server error: {str(message.get('detail'))[:200]}")
                    self.body.safety_stop("server error reply to decision request")
                    return
                if mtype in {"decision.reaction", "decision"}:
                    self.log("ws", f"<< {mtype}")
                    try:
                        result = self.handle_decision_message(message)
                    except MotionInputError as error:
                        self.handle_malformed(str(error))
                        return
                    if result == "final":
                        if not await self.wait_until_idle():
                            return
                        self.body.query_status()
                        await asyncio.sleep(self.config.status_settle_s)
                        self.body.drain()
                        return
                    continue
                self.log("ws", f"<< {mtype}")
            if retry:
                continue
        self.stats.decision_failures += 1

    async def run_scenario(self) -> None:
        await self.ensure_session()
        await self.connect()
        stop = asyncio.Event()
        reader_task = asyncio.create_task(self.reader(stop))
        try:
            for index, turn in enumerate(self.scenario.turns, start=1):
                self.stats.turns += 1
                self.log("turn", f"turn {index}: {turn.speaker_id}: {turn.text}", turn_index=index)
                outgoing = [
                    # One id per turn, reused on the retry after a reconnect, so the
                    # server can drop a copy it already stored before the ack was lost.
                    ({"type": "utterance",
                      "utterance_id": uuid.uuid4().hex,
                      "payload": {"speaker_id": turn.speaker_id, "text": turn.text}},
                     "utterance.accepted")
                ]
                outgoing += [({"type": "event", "payload": dict(event)}, "event.accepted") for event in turn.events]
                for message, expected in outgoing:
                    for _ in (1, 2):
                        if self.ws is None:
                            await self.connect()
                        try:
                            await self.send(message)
                        except Exception as error:  # noqa: BLE001
                            self.raise_if_auth_closed(error)
                            await self.reconnect_after_disconnect(type(error).__name__)
                            continue
                        if await self.wait_reply(expected):
                            break
                if turn.decision is not None:
                    await self.run_decision(turn.decision)
        finally:
            stop.set()
            reader_task.cancel()
            try:
                await reader_task
            except asyncio.CancelledError:
                pass
            except Exception:  # noqa: BLE001
                pass
            if self.ws is not None:
                try:
                    await self.ws.close()
                except Exception:  # noqa: BLE001
                    pass
                self.ws = None
            if self.body.is_busy:
                self.body.events.clear()
                self.body.segment_end = None
            if self.body.rl_session is not None:
                self.body.rl_session.close()
                self.body.log("rl", "rl off + STOP (end of scenario)")
            else:
                self.body.write_line("STOP", "end of scenario")
            if self.body.tts is not None:
                self.body.tts.on_safety_stop("end of scenario")


async def run_live_ws(
    config: WsClientConfig,
    scenario: Any,
    transport: object,
    log: Callable[..., None],
    *,
    tts: Any = None,
    rl_session: Any = None,
) -> tuple[int, WsRunStats]:
    stats = WsRunStats()
    token = read_token(config.token_env)
    body = BodyLink(
        transport,
        log,
        gaze_map=config.gaze_map,
        auto_reset_bound=config.auto_reset_bound,
        stats=stats,
        tts=tts,
        rl_session=rl_session,
    )
    client = LiveDecisionClient(config, scenario, body, log, stats, token)
    stop = asyncio.Event()
    scheduler = asyncio.create_task(body.run(stop))
    exit_code = 0
    try:
        await client.run_scenario()
    except WsClientError as error:
        log("error", f"websocket client error: {error}")
        body.safety_stop("websocket client error")
        exit_code = 3
    finally:
        stop.set()
        await scheduler
    if exit_code == 0 and stats.decision_failures:
        exit_code = 2
    return exit_code, stats


def log_ws_summary(logger: Any, stats: WsRunStats) -> None:
    logger.log(
        "summary",
        "summary: "
        f"turns={stats.turns} decisions={stats.decisions} reactions={stats.reactions} commands={stats.commands} "
        f"safety_stops={stats.safety_stops} reconnects={stats.reconnects} preempts={stats.preempts} "
        f"malformed={stats.malformed} timeouts={stats.timeouts} decision_failures={stats.decision_failures} "
        f"errors={stats.errors} bound_latches={stats.bound_latches} resets={stats.resets}",
        **{k: v for k, v in stats.__dict__.items() if k != "safety_stop_reasons"},
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ws-url", required=True, help="ws://host:port or ws://host:port/v1/ws/<session_id>")
    parser.add_argument("--session-id")
    parser.add_argument("--ws-token-env", default=DEFAULT_TOKEN_ENV)
    parser.add_argument("--scenario", type=Path)
    parser.add_argument("--mode", choices=("dry-run", "mock", "live"), default="dry-run", help="body transport")
    parser.add_argument("--port", help="serial port for --mode live")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--gaze-map")
    parser.add_argument("--decision-timeout", type=float, default=5.0)
    parser.add_argument("--backoff-initial", type=float, default=0.5)
    parser.add_argument("--backoff-max", type=float, default=8.0)
    parser.add_argument("--max-reconnects", type=int, default=5)
    parser.add_argument("--auto-reset-bound", action="store_true")
    parser.add_argument("--mock-latch-after", type=int)
    parser.add_argument("--log-json", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    from scripts import aida_demo_runner as runner

    args = build_parser().parse_args(argv)
    try:
        scenario = runner.load_scenario(args.scenario or runner.DEFAULT_SCENARIO)
        if args.mode == "live" and not args.port:
            raise WsClientInputError("--port is required with --mode live")
        gaze_map = parse_gaze_map(args.gaze_map) if args.gaze_map else scenario.gaze_map
        config = WsClientConfig(
            ws_url=args.ws_url,
            session_id=args.session_id,
            token_env=args.ws_token_env,
            decision_timeout_s=args.decision_timeout,
            backoff_initial_s=args.backoff_initial,
            backoff_max_s=args.backoff_max,
            max_reconnects=args.max_reconnects,
            auto_reset_bound=args.auto_reset_bound,
            gaze_map=gaze_map,
        )
        split_ws_url(args.ws_url)
        read_token(args.ws_token_env)
        clock = runner.DemoClock(real_time=True)
        logger = runner.DemoLogger(clock, args.log_json)
        transport_args = argparse.Namespace(mock_latch_after=args.mock_latch_after, port=args.port, baud=args.baud)
        transport = runner.create_transport(args.mode, clock, scenario, transport_args)
    except (WsClientInputError, runner.DemoInputError, MotionInputError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except (BridgeRuntimeError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 3
    logger.log("mode", f"mode=ws: body transport {args.mode}; decision source {args.ws_url}")
    try:
        code, stats = asyncio.run(run_live_ws(config, scenario, transport, logger.log))
    finally:
        close = getattr(transport, "close", None)
        if close is not None:
            close()
    log_ws_summary(logger, stats)
    logger.close()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
