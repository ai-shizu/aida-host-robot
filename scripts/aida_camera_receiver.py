#!/usr/bin/env python3
"""Body -> operator PC camera frame bridge receiver (UDP, magic ``ACAM``).

The body ESP32-S3 reassembles JPEG frames sent by the XIAO head camera node over
ESP-NOW (Sprint 10) and forwards each completed frame to the operator PC as
self-describing UDP chunks. Wire format: docs/camera-bridge-protocol.md.

This module provides:

* ``encode_chunk`` / ``decode_chunk``: the ACAM wire format, byte-compatible with
  ``firmware/body/core/camera_bridge_packetizer.{h,cpp}``;
* ``CameraFrameReassembler``: reassembles chunks per frame id, tolerates loss,
  reordering and duplicates, verifies each datagram CRC16 and the frame CRC32;
* ``MockCameraBridgeSender``: a Python packetizer/sender matching the C++ one;
* a CLI to listen, to send mock frames, or to run a localhost self-test.

    python scripts/aida_camera_receiver.py --listen --port 47020 --dump-dir frames/
    python scripts/aida_camera_receiver.py --send-mock --host 127.0.0.1 --frames 5
    python scripts/aida_camera_receiver.py --self-test
"""

from __future__ import annotations

import argparse
import json
import socket
import struct
import sys
import threading
import time
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MAGIC = b"ACAM"
VERSION = 1
TYPE_FRAME_CHUNK = 1
FORMAT_JPEG = 1
HEADER_SIZE = 40
CRC_SIZE = 2
MIN_CHUNK_PAYLOAD = 64
DEFAULT_CHUNK_PAYLOAD = 1200
MAX_CHUNK_PAYLOAD = 1400
MAX_DATAGRAM_SIZE = HEADER_SIZE + MAX_CHUNK_PAYLOAD + CRC_SIZE
MAX_FRAME_BYTES = 96 * 1024
DEFAULT_PORT = 47020
FLAG_FIRST_CHUNK = 0x01
FLAG_LAST_CHUNK = 0x02
KNOWN_FLAGS_MASK = 0x03

_HEADER = struct.Struct("<4sBBBBHHHHIIIIHHI")
assert _HEADER.size == HEADER_SIZE


class CameraBridgeError(ValueError):
    """Raised when a datagram violates the ACAM wire format."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def crc16_ccitt_false(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def crc32_ieee(data: bytes) -> int:
    return zlib.crc32(data) & 0xFFFFFFFF


@dataclass(frozen=True)
class CameraChunk:
    flags: int
    format: int
    frame_id: int
    chunk_index: int
    chunk_count: int
    packet_seq: int
    chunk_offset: int
    frame_size: int
    frame_crc32: int
    capture_timestamp_ms: int
    width: int
    height: int
    payload: bytes


def encode_chunk(
    *,
    frame_id: int,
    chunk_index: int,
    chunk_count: int,
    packet_seq: int,
    chunk_offset: int,
    frame_size: int,
    frame_crc32: int,
    payload: bytes,
    capture_timestamp_ms: int = 0,
    width: int = 0,
    height: int = 0,
    frame_format: int = FORMAT_JPEG,
) -> bytes:
    if not payload or len(payload) > MAX_CHUNK_PAYLOAD:
        raise CameraBridgeError("bad_payload_length")
    if chunk_count < 1 or not 0 <= chunk_index < chunk_count:
        raise CameraBridgeError("bad_geometry")
    if frame_size < 1 or frame_size > MAX_FRAME_BYTES or chunk_offset + len(payload) > frame_size:
        raise CameraBridgeError("bad_geometry")
    if frame_format != FORMAT_JPEG:
        raise CameraBridgeError("bad_format")
    flags = 0
    if chunk_index == 0:
        flags |= FLAG_FIRST_CHUNK
    if chunk_index + 1 == chunk_count:
        flags |= FLAG_LAST_CHUNK
    header = _HEADER.pack(
        MAGIC,
        VERSION,
        TYPE_FRAME_CHUNK,
        flags,
        frame_format,
        frame_id & 0xFFFF,
        chunk_index,
        chunk_count,
        len(payload),
        chunk_offset,
        frame_size,
        frame_crc32 & 0xFFFFFFFF,
        capture_timestamp_ms & 0xFFFFFFFF,
        width & 0xFFFF,
        height & 0xFFFF,
        packet_seq & 0xFFFFFFFF,
    )
    body = header + payload
    return body + struct.pack("<H", crc16_ccitt_false(body))


def decode_chunk(data: bytes) -> CameraChunk:
    """Validate one datagram. Raises CameraBridgeError with the C++ status name."""
    if len(data) < HEADER_SIZE + CRC_SIZE:
        raise CameraBridgeError("too_short")
    (
        magic,
        version,
        chunk_type,
        flags,
        frame_format,
        frame_id,
        chunk_index,
        chunk_count,
        payload_len,
        chunk_offset,
        frame_size,
        frame_crc32,
        timestamp,
        width,
        height,
        packet_seq,
    ) = _HEADER.unpack_from(data, 0)
    if magic != MAGIC:
        raise CameraBridgeError("bad_magic")
    if version != VERSION:
        raise CameraBridgeError("bad_version")
    if chunk_type != TYPE_FRAME_CHUNK:
        raise CameraBridgeError("bad_type")
    if flags & ~KNOWN_FLAGS_MASK:
        raise CameraBridgeError("reserved_bits")
    if payload_len == 0 or payload_len > MAX_CHUNK_PAYLOAD or len(data) != HEADER_SIZE + payload_len + CRC_SIZE:
        raise CameraBridgeError("length_mismatch")
    (received_crc,) = struct.unpack_from("<H", data, HEADER_SIZE + payload_len)
    if crc16_ccitt_false(data[: HEADER_SIZE + payload_len]) != received_crc:
        raise CameraBridgeError("crc_mismatch")
    if frame_format != FORMAT_JPEG:
        raise CameraBridgeError("bad_format")
    bad = (
        chunk_count == 0
        or chunk_index >= chunk_count
        or frame_size == 0
        or frame_size > MAX_FRAME_BYTES
        or chunk_offset > frame_size
        or payload_len > frame_size - chunk_offset
        or chunk_count > frame_size
    )
    if not bad:
        first = chunk_index == 0
        last = chunk_index + 1 == chunk_count
        bad = (
            bool(flags & FLAG_FIRST_CHUNK) != first
            or bool(flags & FLAG_LAST_CHUNK) != last
            or (first and chunk_offset != 0)
            or (last and chunk_offset + payload_len != frame_size)
            or (not first and chunk_offset == 0)
        )
    if bad:
        raise CameraBridgeError("bad_geometry")
    return CameraChunk(
        flags=flags,
        format=frame_format,
        frame_id=frame_id,
        chunk_index=chunk_index,
        chunk_count=chunk_count,
        packet_seq=packet_seq,
        chunk_offset=chunk_offset,
        frame_size=frame_size,
        frame_crc32=frame_crc32,
        capture_timestamp_ms=timestamp,
        width=width,
        height=height,
        payload=bytes(data[HEADER_SIZE : HEADER_SIZE + payload_len]),
    )


def packetize_frame(
    frame: bytes,
    *,
    frame_id: int,
    start_packet_seq: int = 0,
    chunk_payload: int = DEFAULT_CHUNK_PAYLOAD,
    capture_timestamp_ms: int = 0,
    width: int = 0,
    height: int = 0,
) -> list[bytes]:
    """Split one frame exactly like CameraBridgePacketizer::packetize."""
    if not frame:
        raise CameraBridgeError("empty_frame")
    if len(frame) > MAX_FRAME_BYTES:
        raise CameraBridgeError("too_large")
    if not MIN_CHUNK_PAYLOAD <= chunk_payload <= MAX_CHUNK_PAYLOAD:
        raise CameraBridgeError("bad_chunk_size")
    crc = crc32_ieee(frame)
    count = (len(frame) + chunk_payload - 1) // chunk_payload
    out = []
    for index in range(count):
        offset = index * chunk_payload
        out.append(
            encode_chunk(
                frame_id=frame_id,
                chunk_index=index,
                chunk_count=count,
                packet_seq=(start_packet_seq + index) & 0xFFFFFFFF,
                chunk_offset=offset,
                frame_size=len(frame),
                frame_crc32=crc,
                payload=frame[offset : offset + chunk_payload],
                capture_timestamp_ms=capture_timestamp_ms,
                width=width,
                height=height,
            )
        )
    return out


def pattern_frame(frame_index: int, size: int) -> bytes:
    """Same deterministic byte pattern as firmware/body/tools/camera_bridge_emit.cpp."""
    x = ((frame_index + 1) * 2654435761 + 12345) & 0xFFFFFFFF
    out = bytearray(size)
    for i in range(size):
        x = (x * 1664525 + 1013904223) & 0xFFFFFFFF
        out[i] = x >> 24
    return bytes(out)


# --------------------------------------------------------------------------- reassembly


@dataclass
class CompletedFrame:
    frame_id: int
    data: bytes
    crc32: int
    width: int
    height: int
    capture_timestamp_ms: int
    chunk_count: int
    completed_at: float
    path: Path | None = None


@dataclass
class ReceiverStats:
    datagrams_received: int = 0
    chunks_accepted: int = 0
    decode_errors: dict[str, int] = field(default_factory=dict)
    duplicate_chunks: int = 0
    conflicting_chunks: int = 0
    inconsistent_frames: int = 0
    packet_seq_lost: int = 0
    packet_seq_out_of_order: int = 0
    frames_completed: int = 0
    frames_incomplete: int = 0
    frames_crc_failed: int = 0
    frames_dropped_estimate: int = 0
    frame_bytes_completed: int = 0
    late_chunks_for_finished_frames: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "datagrams_received": self.datagrams_received,
            "chunks_accepted": self.chunks_accepted,
            "decode_errors": dict(self.decode_errors),
            "decode_errors_total": sum(self.decode_errors.values()),
            "duplicate_chunks": self.duplicate_chunks,
            "conflicting_chunks": self.conflicting_chunks,
            "inconsistent_frames": self.inconsistent_frames,
            "packet_seq_lost": self.packet_seq_lost,
            "packet_seq_out_of_order": self.packet_seq_out_of_order,
            "frames_completed": self.frames_completed,
            "frames_incomplete": self.frames_incomplete,
            "frames_crc_failed": self.frames_crc_failed,
            "frames_dropped_estimate": self.frames_dropped_estimate,
            "frame_bytes_completed": self.frame_bytes_completed,
            "late_chunks_for_finished_frames": self.late_chunks_for_finished_frames,
        }


@dataclass
class _PartialFrame:
    frame_id: int
    chunk_count: int
    frame_size: int
    frame_crc32: int
    width: int
    height: int
    capture_timestamp_ms: int
    first_seen: float
    last_seen: float
    chunks: dict[int, tuple[int, bytes]] = field(default_factory=dict)
    poisoned: bool = False


def _id_forward_delta(newer: int, older: int) -> int:
    return (newer - older) & 0xFFFF


class CameraFrameReassembler:
    """Reassembles ACAM chunks into complete, CRC32-verified frames.

    Frames are keyed by frame id and may be in flight concurrently (up to
    ``max_in_flight``). A frame completes when every chunk arrived; it is delivered
    only if the chunks tile the frame without gaps and the IEEE CRC32 of the joined
    bytes matches the frame CRC32 carried by the chunks. Partial frames expire
    ``timeout_s`` after their last chunk.
    """

    def __init__(
        self,
        *,
        timeout_s: float = 1.0,
        max_in_flight: int = 4,
        dump_dir: Path | str | None = None,
    ) -> None:
        self.timeout_s = timeout_s
        self.max_in_flight = max(1, max_in_flight)
        self.dump_dir = Path(dump_dir) if dump_dir is not None else None
        if self.dump_dir is not None:
            self.dump_dir.mkdir(parents=True, exist_ok=True)
        self.stats = ReceiverStats()
        self._partial: dict[int, _PartialFrame] = {}
        self._finished_ids: dict[int, float] = {}
        self._completed: list[CompletedFrame] = []
        self._last_packet_seq: int | None = None
        self._last_completed_frame_id: int | None = None
        self._dump_counter = 0

    def ingest(self, datagram: bytes, now: float | None = None) -> CompletedFrame | None:
        now = time.monotonic() if now is None else now
        self.stats.datagrams_received += 1
        try:
            chunk = decode_chunk(datagram)
        except CameraBridgeError as error:
            self.stats.decode_errors[error.reason] = self.stats.decode_errors.get(error.reason, 0) + 1
            return None
        self._track_packet_seq(chunk.packet_seq)
        if chunk.frame_id in self._finished_ids and chunk.frame_id not in self._partial:
            self.stats.late_chunks_for_finished_frames += 1
            self.stats.duplicate_chunks += 1
            return None
        partial = self._partial.get(chunk.frame_id)
        if partial is None:
            self._evict_if_full(now)
            partial = self._new_partial(chunk, now)
            self._partial[chunk.frame_id] = partial
        elif (
            partial.chunk_count != chunk.chunk_count
            or partial.frame_size != chunk.frame_size
            or partial.frame_crc32 != chunk.frame_crc32
        ):
            # Same frame id with different frame parameters: a new frame reusing the
            # id (e.g. after the previous one was lost) or corruption.
            self.stats.inconsistent_frames += 1
            self.stats.frames_incomplete += 1
            partial = self._new_partial(chunk, now)
            self._partial[chunk.frame_id] = partial
        partial.last_seen = now
        existing = partial.chunks.get(chunk.chunk_index)
        if existing is not None:
            if existing == (chunk.chunk_offset, chunk.payload):
                self.stats.duplicate_chunks += 1
            else:
                self.stats.conflicting_chunks += 1
                partial.poisoned = True
            return None
        partial.chunks[chunk.chunk_index] = (chunk.chunk_offset, chunk.payload)
        self.stats.chunks_accepted += 1
        if len(partial.chunks) < partial.chunk_count:
            return None
        return self._finish(partial, now)

    def expire(self, now: float | None = None) -> int:
        now = time.monotonic() if now is None else now
        expired = [fid for fid, p in self._partial.items() if now - p.last_seen >= self.timeout_s]
        for fid in expired:
            del self._partial[fid]
            self.stats.frames_incomplete += 1
            self._finished_ids[fid] = now
        stale = [fid for fid, t in self._finished_ids.items() if now - t > max(5.0, 5 * self.timeout_s)]
        for fid in stale:
            del self._finished_ids[fid]
        return len(expired)

    def flush(self) -> int:
        """Treat every still-partial frame as incomplete (end of stream)."""
        count = len(self._partial)
        self.stats.frames_incomplete += count
        self._partial.clear()
        return count

    def take_completed(self) -> list[CompletedFrame]:
        out = self._completed
        self._completed = []
        return out

    @property
    def in_flight(self) -> int:
        return len(self._partial)

    def summary(self) -> dict[str, Any]:
        return self.stats.to_dict()

    @staticmethod
    def _new_partial(chunk: CameraChunk, now: float) -> _PartialFrame:
        return _PartialFrame(
            frame_id=chunk.frame_id,
            chunk_count=chunk.chunk_count,
            frame_size=chunk.frame_size,
            frame_crc32=chunk.frame_crc32,
            width=chunk.width,
            height=chunk.height,
            capture_timestamp_ms=chunk.capture_timestamp_ms,
            first_seen=now,
            last_seen=now,
        )

    def _track_packet_seq(self, seq: int) -> None:
        last = self._last_packet_seq
        if last is None:
            self._last_packet_seq = seq
            return
        delta = (seq - last) & 0xFFFFFFFF
        if delta == 0:
            return  # duplicate datagram; counted as duplicate chunk
        if delta < 0x80000000:
            self.stats.packet_seq_lost += delta - 1
            self._last_packet_seq = seq
        else:
            self.stats.packet_seq_out_of_order += 1

    def _evict_if_full(self, now: float) -> None:
        if len(self._partial) < self.max_in_flight:
            return
        oldest = min(self._partial.values(), key=lambda p: p.first_seen)
        del self._partial[oldest.frame_id]
        self.stats.frames_incomplete += 1
        self._finished_ids[oldest.frame_id] = now

    def _finish(self, partial: _PartialFrame, now: float) -> CompletedFrame | None:
        del self._partial[partial.frame_id]
        self._finished_ids[partial.frame_id] = now
        if partial.poisoned:
            self.stats.frames_crc_failed += 1
            return None
        data = bytearray()
        for offset, payload in sorted(partial.chunks.values(), key=lambda item: item[0]):
            if offset != len(data):
                self.stats.frames_incomplete += 1
                return None
            data += payload
        if len(data) != partial.frame_size:
            self.stats.frames_incomplete += 1
            return None
        frame_bytes = bytes(data)
        if crc32_ieee(frame_bytes) != partial.frame_crc32:
            self.stats.frames_crc_failed += 1
            return None
        last = self._last_completed_frame_id
        if last is not None:
            gap = _id_forward_delta(partial.frame_id, last)
            if 1 < gap < 0x8000:
                self.stats.frames_dropped_estimate += gap - 1
        if last is None or _id_forward_delta(partial.frame_id, last) < 0x8000:
            self._last_completed_frame_id = partial.frame_id
        self.stats.frames_completed += 1
        self.stats.frame_bytes_completed += len(frame_bytes)
        completed = CompletedFrame(
            frame_id=partial.frame_id,
            data=frame_bytes,
            crc32=partial.frame_crc32,
            width=partial.width,
            height=partial.height,
            capture_timestamp_ms=partial.capture_timestamp_ms,
            chunk_count=partial.chunk_count,
            completed_at=now,
        )
        if self.dump_dir is not None:
            self._dump_counter += 1
            extension = "jpg" if frame_bytes[:2] == b"\xff\xd8" else "bin"
            path = self.dump_dir / f"frame_{self._dump_counter:05d}_id{partial.frame_id:05d}.{extension}"
            path.write_bytes(frame_bytes)
            completed.path = path
        self._completed.append(completed)
        return completed


# --------------------------------------------------------------------------- UDP


@dataclass
class ListenResult:
    reassembler: CameraFrameReassembler
    frames: list[CompletedFrame]
    stop_reason: str
    elapsed_s: float


def listen_udp(
    reassembler: CameraFrameReassembler,
    *,
    host: str = "0.0.0.0",
    port: int = DEFAULT_PORT,
    idle_timeout_s: float | None = 2.0,
    overall_timeout_s: float | None = None,
    max_frames: int | None = None,
    ready: threading.Event | None = None,
    bound_port: list[int] | None = None,
) -> ListenResult:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 << 20)
    sock.bind((host, port))
    if bound_port is not None:
        bound_port.append(sock.getsockname()[1])
    if ready is not None:
        ready.set()
    sock.settimeout(0.05)
    frames: list[CompletedFrame] = []
    began = time.monotonic()
    last_rx = began
    reason = "stopped"
    try:
        while True:
            now = time.monotonic()
            if overall_timeout_s is not None and now - began >= overall_timeout_s:
                reason = "overall_timeout"
                break
            if idle_timeout_s is not None and now - last_rx >= idle_timeout_s:
                reason = "idle_timeout"
                break
            try:
                data, _ = sock.recvfrom(65535)
            except TimeoutError:
                reassembler.expire(time.monotonic())
                continue
            last_rx = time.monotonic()
            frame = reassembler.ingest(data, last_rx)
            if frame is not None:
                frames.append(frame)
                if max_frames is not None and len(frames) >= max_frames:
                    reason = "max_frames"
                    break
    finally:
        sock.close()
    reassembler.flush()
    return ListenResult(reassembler, frames, reason, time.monotonic() - began)


class MockCameraBridgeSender:
    """Python implementation of the body-side packetizer, for tests and loopback."""

    def __init__(
        self, host: str = "127.0.0.1", port: int = DEFAULT_PORT, *, chunk_payload: int = DEFAULT_CHUNK_PAYLOAD
    ) -> None:
        self.address = (host, port)
        self.chunk_payload = chunk_payload
        self.next_packet_seq = 0
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.datagrams_sent = 0

    def build(
        self, frame: bytes, frame_id: int, *, timestamp_ms: int = 0, width: int = 320, height: int = 240
    ) -> list[bytes]:
        datagrams = packetize_frame(
            frame,
            frame_id=frame_id,
            start_packet_seq=self.next_packet_seq,
            chunk_payload=self.chunk_payload,
            capture_timestamp_ms=timestamp_ms,
            width=width,
            height=height,
        )
        self.next_packet_seq = (self.next_packet_seq + len(datagrams)) & 0xFFFFFFFF
        return datagrams

    def send_datagrams(self, datagrams: list[bytes]) -> int:
        for datagram in datagrams:
            self.sock.sendto(datagram, self.address)
            self.datagrams_sent += 1
        return len(datagrams)

    def close(self) -> None:
        self.sock.close()


def parse_records(blob: bytes) -> list[bytes]:
    """Parse the u32-length-prefixed record stream written by camera_bridge_emit."""
    out = []
    pos = 0
    while pos < len(blob):
        if pos + 4 > len(blob):
            raise CameraBridgeError("truncated_record")
        (length,) = struct.unpack_from("<I", blob, pos)
        pos += 4
        if pos + length > len(blob):
            raise CameraBridgeError("truncated_record")
        out.append(blob[pos : pos + length])
        pos += length
    return out


def self_test() -> dict[str, Any]:
    """Loopback on 127.0.0.1: mock sender -> receiver, with one dropped chunk."""
    reassembler = CameraFrameReassembler()
    ready = threading.Event()
    ports: list[int] = []
    holder: dict[str, ListenResult] = {}

    def run() -> None:
        holder["result"] = listen_udp(
            reassembler, host="127.0.0.1", port=0, idle_timeout_s=1.0, ready=ready, bound_port=ports
        )

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    ready.wait(5.0)
    sender = MockCameraBridgeSender("127.0.0.1", ports[0])
    expected = {}
    for index in range(4):
        frame = pattern_frame(index, 3000 + 777 * index)
        expected[index + 1] = frame
        datagrams = sender.build(frame, index + 1, timestamp_ms=1000 * (index + 1))
        if index == 2:
            del datagrams[1]  # lose one chunk of frame 3
        sender.send_datagrams(datagrams)
    sender.close()
    thread.join(10.0)
    result = holder["result"]
    ok = (
        len(result.frames) == 3
        and all(f.data == expected[f.frame_id] for f in result.frames)
        and result.reassembler.stats.frames_incomplete == 1
    )
    return {"ok": ok, "frames_completed": len(result.frames), "stats": result.reassembler.summary()}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--listen", action="store_true", help="receive ACAM datagrams over UDP")
    mode.add_argument("--send-mock", action="store_true", help="send mock frames over UDP")
    mode.add_argument("--self-test", action="store_true", help="localhost loopback self-test")
    parser.add_argument("--host", default=None, help="bind address (listen, default 0.0.0.0) or target (send)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--dump-dir", type=Path, default=None, help="write completed frames to this directory")
    parser.add_argument("--idle-timeout-s", type=float, default=2.0)
    parser.add_argument("--overall-timeout-s", type=float, default=None)
    parser.add_argument("--max-frames", type=int, default=None)
    parser.add_argument("--frames", type=int, default=5, help="mock frames to send")
    parser.add_argument("--size", type=int, default=5000, help="mock frame size in bytes")
    parser.add_argument("--interval-s", type=float, default=0.1)
    parser.add_argument("--chunk-payload", type=int, default=DEFAULT_CHUNK_PAYLOAD)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.self_test:
        result = self_test()
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result["ok"] else 1
    if args.send_mock:
        sender = MockCameraBridgeSender(args.host or "127.0.0.1", args.port, chunk_payload=args.chunk_payload)
        try:
            for index in range(args.frames):
                sender.send_datagrams(sender.build(pattern_frame(index, args.size), index + 1))
                time.sleep(args.interval_s)
        finally:
            sender.close()
        print(json.dumps({"frames_sent": args.frames, "datagrams_sent": sender.datagrams_sent}))
        return 0
    reassembler = CameraFrameReassembler(dump_dir=args.dump_dir)
    result = listen_udp(
        reassembler,
        host=args.host or "0.0.0.0",
        port=args.port,
        idle_timeout_s=args.idle_timeout_s,
        overall_timeout_s=args.overall_timeout_s,
        max_frames=args.max_frames,
    )
    summary = reassembler.summary()
    summary["stop_reason"] = result.stop_reason
    summary["frames"] = [
        {"frame_id": f.frame_id, "bytes": len(f.data), "crc32": f.crc32, "path": str(f.path) if f.path else None}
        for f in result.frames
    ]
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if summary["frames_completed"] > 0 else 1


if __name__ == "__main__":
    sys.exit(main())
