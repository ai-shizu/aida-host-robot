#!/usr/bin/env python3
"""Local mock of the AIDA decision-layer WebSocket for offline client tests.

Speaks the same message shapes as `src/aida_server/api.py` `/v1/ws/{session_id}`:
client `utterance` / `event` / `decision` messages, replies `utterance.accepted`,
`event.accepted`, then `decision.reaction` followed by `decision`, or `error`.
It binds 127.0.0.1 only and needs no credentials beyond an optional expected token.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class MockWsBehavior:
    expected_token: str | None = None
    # 1-based decision request index -> behaviour
    drop_on_decision: set[int] = field(default_factory=set)
    final_delay_s: dict[int, float] = field(default_factory=dict)
    malformed_on_decision: set[int] = field(default_factory=set)
    skip_reaction_on_decision: set[int] = field(default_factory=set)
    error_on_decision: set[int] = field(default_factory=set)
    push_after_reaction: dict[int, list[Any]] = field(default_factory=dict)


class MockDecisionServer:
    def __init__(self, decision_groups: list[list[dict[str, Any]]], behavior: MockWsBehavior | None = None) -> None:
        self.groups = decision_groups
        self.behavior = behavior or MockWsBehavior()
        self.connections = 0
        self.decision_requests = 0
        self.auth_headers: list[str | None] = []
        self.received: list[dict[str, Any]] = []
        self.paths: list[str] = []
        self._server: Any = None
        self.port = 0

    async def __aenter__(self) -> MockDecisionServer:
        from websockets.asyncio.server import serve

        self._server = await serve(self._handler, "127.0.0.1", 0)
        self.port = next(iter(self._server.sockets)).getsockname()[1]
        return self

    async def __aexit__(self, *_args: object) -> None:
        self._server.close()
        await self._server.wait_closed()

    @property
    def url(self) -> str:
        return f"ws://127.0.0.1:{self.port}"

    async def _handler(self, websocket: Any) -> None:
        from websockets.exceptions import ConnectionClosed

        self.connections += 1
        request = websocket.request
        self.paths.append(request.path)
        auth = request.headers.get("Authorization")
        self.auth_headers.append(auth)
        expected = self.behavior.expected_token
        if expected is not None and auth != f"Bearer {expected}":
            await websocket.close(code=4401)
            return
        try:
            async for raw in websocket:
                try:
                    message = json.loads(raw)
                except ValueError:
                    await websocket.send(json.dumps({"type": "error", "detail": "invalid json"}))
                    continue
                self.received.append(message)
                mtype = message.get("type") if isinstance(message, dict) else None
                if mtype == "utterance":
                    await websocket.send(json.dumps({"type": "utterance.accepted", "keywords": [], "state": {}}))
                elif mtype == "event":
                    await websocket.send(json.dumps({"type": "event.accepted", "state": {}}))
                elif mtype == "decision":
                    self.decision_requests += 1
                    index = self.decision_requests
                    if index in self.behavior.drop_on_decision:
                        await websocket.close()
                        return
                    if index in self.behavior.error_on_decision:
                        await websocket.send(json.dumps({"type": "error", "detail": "operator token required"}))
                        continue
                    if index in self.behavior.malformed_on_decision:
                        await websocket.send("{not json")
                        continue
                    group = self.groups[min(index - 1, len(self.groups) - 1)] if self.groups else []
                    delay = self.behavior.final_delay_s.get(index, 0.0)
                    for item in group:
                        if item.get("type") == "decision.reaction" and index in self.behavior.skip_reaction_on_decision:
                            continue
                        if item.get("type") == "decision" and delay > 0:
                            await asyncio.sleep(delay)
                        await websocket.send(json.dumps(item))
                        if item.get("type") == "decision.reaction":
                            for extra in self.behavior.push_after_reaction.get(index, []):
                                await asyncio.sleep(0.05)
                                await websocket.send(extra if isinstance(extra, str) else json.dumps(extra))
                else:
                    await websocket.send(json.dumps({"type": "error", "detail": "unknown message type"}))
        except ConnectionClosed:
            return


def load_groups(path: Path) -> list[list[dict[str, Any]]]:
    data = json.loads(path.read_text())
    if isinstance(data, dict):
        data = data.get("decisions", [])
    groups = []
    for item in data:
        groups.append(item if isinstance(item, list) else [item])
    return groups


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=Path, required=True, help="JSON list of recorded WS decision message groups")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--expect-token-env", help="require Authorization: Bearer <value of this env var>")
    parser.add_argument("--drop-on-decision", type=int, action="append", default=[])
    parser.add_argument("--final-delay", type=float, default=0.0, help="delay before every final decision, seconds")
    parser.add_argument("--malformed-on-decision", type=int, action="append", default=[])
    args = parser.parse_args(argv)

    import os

    behavior = MockWsBehavior(
        expected_token=os.environ.get(args.expect_token_env) if args.expect_token_env else None,
        drop_on_decision=set(args.drop_on_decision),
        malformed_on_decision=set(args.malformed_on_decision),
    )
    groups = load_groups(args.replay)
    if args.final_delay > 0:
        behavior.final_delay_s = {index: args.final_delay for index in range(1, len(groups) + 1)}

    async def run() -> None:
        from websockets.asyncio.server import serve

        server = MockDecisionServer(groups, behavior)
        async with serve(server._handler, "127.0.0.1", args.port) as srv:
            port = next(iter(srv.sockets)).getsockname()[1]
            print(f"mock ws server listening on ws://127.0.0.1:{port}", flush=True)
            await srv.serve_forever()

    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
