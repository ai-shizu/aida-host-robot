#!/usr/bin/env python3
"""UDP transport for the AIDA body Wi-Fi control bridge.

The transport deliberately exposes the small pyserial-shaped interface used by
``body_serial_bridge.py``: write(bytes), read(n), in_waiting, and close().
Each command line is one UDP datagram. Replies are buffered as serial-like text.
"""

from __future__ import annotations

import argparse
import hmac
import os
import re
import socket
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass

DEFAULT_BODY_PORT = 47030
DEFAULT_TOKEN_ENV = "AIDA_BODY_CONTROL_TOKEN"
DEFAULT_KEEPALIVE_INTERVAL_S = 0.300
DEFAULT_LINK_TIMEOUT_S = 1.500
MAX_DATAGRAM_BYTES = 192
_SEQUENCE_RE = re.compile(r"^#([0-9]{1,10}) (.*)$")


class UdpTransportError(OSError):
    """The UDP body transport could not send or receive a command."""


@dataclass(frozen=True)
class UdpCommandReply:
    sequence: int
    lines: tuple[str, ...]


@dataclass(frozen=True)
class ParsedRequestDatagram:
    status: str  # accepted / malformed / unauthorized / oversize
    sequence: int | None
    command: str
    token_present: bool = False


def _valid_token(token: str) -> bool:
    return all(0x21 <= ord(character) <= 0x7E for character in token)


def format_request(command: str, sequence: int, token: str = "") -> bytes:
    """Format one command datagram using ``#<seq> [@<token> ]<command>``."""
    if not command or any(character in command for character in "\r\n\t"):
        raise ValueError("command must be one non-empty line without control whitespace")
    if not 0 <= sequence <= 0xFFFFFFFF:
        raise ValueError("sequence must fit in uint32")
    if token and not _valid_token(token):
        raise ValueError("control token must be printable ASCII without whitespace")
    prefix = f"#{sequence} "
    if token:
        prefix += f"@{token} "
    data = (prefix + command).encode("ascii")
    if len(data) > MAX_DATAGRAM_BYTES:
        raise ValueError(f"command datagram exceeds {MAX_DATAGRAM_BYTES} bytes")
    return data


def parse_request_datagram(
    data: bytes,
    *,
    expected_token: str = "",
    max_bytes: int = MAX_DATAGRAM_BYTES,
) -> ParsedRequestDatagram:
    """Parse the bridge request format for the Python mock body and tests."""
    if len(data) > max_bytes:
        return ParsedRequestDatagram("oversize", None, "")
    try:
        text = data.decode("ascii")
    except UnicodeDecodeError:
        return ParsedRequestDatagram("malformed", None, "")
    if not text or any((ord(character) < 0x20 and character != "\t") or ord(character) > 0x7E for character in text):
        return ParsedRequestDatagram("malformed", None, "")
    text = text.rstrip(" \t")
    position = 0

    def skip_spaces() -> None:
        nonlocal position
        while position < len(text) and text[position] in " \t":
            position += 1

    sequence: int | None = None
    token = ""
    token_present = False
    skip_spaces()
    while position < len(text):
        if text[position] == "#" and sequence is None:
            position += 1
            start = position
            while position < len(text) and text[position].isdigit():
                position += 1
            if start == position or position - start > 10 or position >= len(text) or text[position] not in " \t":
                return ParsedRequestDatagram("malformed", None, "")
            try:
                value = int(text[start:position])
            except ValueError:
                return ParsedRequestDatagram("malformed", None, "")
            if value > 0xFFFFFFFF:
                return ParsedRequestDatagram("malformed", None, "")
            sequence = value
            skip_spaces()
            continue
        if text[position] == "@" and not token_present:
            position += 1
            start = position
            while position < len(text) and text[position] not in " \t":
                position += 1
            token = text[start:position]
            if not token or position >= len(text):
                return ParsedRequestDatagram("malformed", sequence, "")
            token_present = True
            skip_spaces()
            continue
        break
    command = text[position:]
    if not command:
        return ParsedRequestDatagram("malformed", sequence, "")
    if expected_token and (not token_present or not hmac.compare_digest(token, expected_token)):
        return ParsedRequestDatagram("unauthorized", sequence, command, token_present)
    return ParsedRequestDatagram("accepted", sequence, command, token_present)


def reply_lines(sequence: int | None, lines: list[str] | tuple[str, ...]) -> bytes:
    output = []
    for line in lines:
        output.append(f"#{sequence} {line}" if sequence is not None else line)
    return ("\n".join(output) + "\n").encode("ascii")


class UdpBodyTransport:
    """Serial-like UDP transport with sequence matching and a STATUS keepalive."""

    def __init__(
        self,
        body_host: str,
        body_port: int = DEFAULT_BODY_PORT,
        *,
        token: str | None = None,
        token_env: str | None = DEFAULT_TOKEN_ENV,
        keepalive_interval_s: float | None = DEFAULT_KEEPALIVE_INTERVAL_S,
        link_timeout_s: float = DEFAULT_LINK_TIMEOUT_S,
    ) -> None:
        if not body_host:
            raise ValueError("body_host must not be empty")
        if not 1 <= body_port <= 65535:
            raise ValueError("body_port must be in 1..65535")
        if token is None and token_env:
            token = os.environ.get(token_env, "")
        self._token = token or ""
        if self._token and not _valid_token(self._token):
            raise ValueError("control token must be printable ASCII without whitespace")
        if keepalive_interval_s is not None and keepalive_interval_s <= 0:
            keepalive_interval_s = None
        if link_timeout_s <= 0:
            raise ValueError("link_timeout_s must be positive")
        self.address = (body_host, body_port)
        self.keepalive_interval_s = keepalive_interval_s
        self.link_timeout_s = link_timeout_s
        self.datagrams_sent = 0
        self.datagrams_received = 0
        self.malformed_replies = 0
        self.unmatched_replies = 0
        self.send_failures = 0
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self._socket.connect(self.address)
        except OSError:
            self._socket.close()
            raise
        self._socket.setblocking(False)
        self._sequence = 0
        self._buffer = bytearray()
        self._seq_lines: dict[int, list[str]] = {}
        self._seq_order: deque[int] = deque()
        self._condition = threading.Condition()
        self._closed = False
        self._last_tx = 0.0
        self._last_reply: float | None = None
        self._started_at = time.monotonic()
        self._thread = threading.Thread(target=self._receive_loop, name="aida-body-udp-rx", daemon=True)
        self._thread.start()

    @property
    def in_waiting(self) -> int:
        with self._condition:
            return len(self._buffer)

    @property
    def link_state(self) -> str:
        if self._last_reply is None:
            return "starting" if time.monotonic() - self._started_at < self.link_timeout_s else "lost"
        return "active" if time.monotonic() - self._last_reply < self.link_timeout_s else "lost"

    @property
    def last_reply_age_s(self) -> float | None:
        if self._last_reply is None:
            return None
        return time.monotonic() - self._last_reply

    def _next_sequence_locked(self) -> int:
        self._sequence = (self._sequence + 1) & 0xFFFFFFFF
        if self._sequence == 0:
            self._sequence = 1
        return self._sequence

    def _send_command(self, command: str) -> int:
        with self._condition:
            sequence = self._next_sequence_locked()
            datagram = format_request(command, sequence, self._token)
            try:
                sent = self._socket.send(datagram)
            except OSError as error:
                self.send_failures += 1
                raise UdpTransportError(f"UDP send to {self.address[0]}:{self.address[1]} failed: {error}") from error
            if sent != len(datagram):
                self.send_failures += 1
                raise UdpTransportError("UDP send was truncated")
            self.datagrams_sent += 1
            self._last_tx = time.monotonic()
            self._seq_lines.setdefault(sequence, [])
            self._seq_order.append(sequence)
            while len(self._seq_order) > 128:
                old_sequence = self._seq_order.popleft()
                if old_sequence != sequence:
                    self._seq_lines.pop(old_sequence, None)
            return sequence

    def write(self, data: bytes) -> int:
        """Send one command line, pyserial-style. Returns the original byte count."""
        try:
            text = data.decode("ascii")
        except UnicodeDecodeError as error:
            raise ValueError("body commands must be ASCII") from error
        command = text.rstrip("\r\n")
        if "\n" in command or "\r" in command:
            raise ValueError("one write() must contain one command line")
        if command:
            self._send_command(command)
        return len(data)

    def read(self, count: int) -> bytes:
        if count <= 0:
            return b""
        with self._condition:
            data = bytes(self._buffer[:count])
            del self._buffer[:count]
            return data

    def request(
        self,
        command: str,
        *,
        timeout_s: float = 0.5,
        retries: int = 2,
        idempotent: bool = True,
    ) -> UdpCommandReply:
        """Send a command and wait for lines carrying its sequence number.

        Retries are intended for idempotent queries such as STATUS. Non-idempotent
        motion commands should use write() and the normal serial-like stream.
        """
        if timeout_s <= 0:
            raise ValueError("timeout_s must be positive")
        if retries < 0:
            raise ValueError("retries must be non-negative")
        if not idempotent:
            retries = 0
        last_error: TimeoutError | None = None
        for _attempt in range(retries + 1):
            sequence = self._send_command(command)
            deadline = time.monotonic() + timeout_s
            with self._condition:
                while True:
                    lines = self._seq_lines.get(sequence, [])
                    if lines:
                        result = UdpCommandReply(sequence, tuple(lines))
                        self._seq_lines.pop(sequence, None)
                        return result
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        self._seq_lines.pop(sequence, None)
                        last_error = TimeoutError(f"timeout waiting for reply to {command}")
                        break
                    self._condition.wait(min(remaining, 0.05))
        raise last_error or TimeoutError(f"timeout waiting for reply to {command}")

    def close(self) -> None:
        with self._condition:
            if self._closed:
                return
            self._closed = True
            self._condition.notify_all()
        try:
            self._socket.close()
        finally:
            self._thread.join(timeout=0.3)

    def __enter__(self) -> UdpBodyTransport:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def _receive_loop(self) -> None:
        next_keepalive = time.monotonic()
        while True:
            with self._condition:
                closed = self._closed
            if closed:
                return
            now = time.monotonic()
            if self.keepalive_interval_s is not None and now >= next_keepalive:
                try:
                    self._send_command("STATUS")
                except (UdpTransportError, ValueError):
                    pass
                next_keepalive = now + self.keepalive_interval_s
            self._poll_replies()
            time.sleep(0.01)

    def _poll_replies(self) -> None:
        for _ in range(16):
            try:
                datagram = self._socket.recv(2048)
            except (BlockingIOError, InterruptedError):
                return
            except OSError:
                return
            self.datagrams_received += 1
            received_at = time.monotonic()
            try:
                text = datagram.decode("ascii")
            except UnicodeDecodeError:
                self.malformed_replies += 1
                continue
            with self._condition:
                self._last_reply = received_at
                for raw_line in text.splitlines():
                    line = raw_line.rstrip("\r")
                    if not line:
                        continue
                    match = _SEQUENCE_RE.match(line)
                    sequence: int | None = None
                    if match:
                        sequence = int(match.group(1))
                        line = match.group(2)
                        if sequence in self._seq_lines:
                            self._seq_lines[sequence].append(line)
                        else:
                            self.unmatched_replies += 1
                    self._buffer.extend(line.encode("ascii") + b"\n")
                self._condition.notify_all()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--body-host", required=True, help="body ESP32-S3 IPv4 address or host name")
    parser.add_argument("--body-port", type=int, default=DEFAULT_BODY_PORT)
    parser.add_argument("--token-env", default=DEFAULT_TOKEN_ENV, help="environment variable holding the control token")
    parser.add_argument("--timeout", type=float, default=0.5)
    parser.add_argument("--retries", type=int, default=2)
    parser.add_argument("--no-keepalive", action="store_true", help="disable the 300 ms STATUS keepalive")
    parser.add_argument("command", nargs="+", help="body command such as STATUS or VEL 0.1 0")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    command = " ".join(args.command).strip()
    try:
        with UdpBodyTransport(
            args.body_host,
            args.body_port,
            token_env=args.token_env,
            keepalive_interval_s=None if args.no_keepalive else DEFAULT_KEEPALIVE_INTERVAL_S,
        ) as transport:
            reply = transport.request(command, timeout_s=args.timeout, retries=args.retries, idempotent=True)
            for line in reply.lines:
                print(line)
            if any(line.startswith("error ") for line in reply.lines):
                return 1
            return 0
    except (ValueError, UdpTransportError, TimeoutError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
