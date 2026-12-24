#!/usr/bin/env python3
"""XIAO ESP32S3 Sense head PDM audio framing protocol and operator PC receiver (Sprint 8).

The production head is the LCD-less smooth cosmetic shell with a Seeed XIAO ESP32S3
Sense (camera and built-in PDM microphone). The head firmware does not transfer
microphone audio yet (`firmware/head/README.md`: マイク音声の無線転送は未実装). This
module defines a compact, deterministic binary frame that an ESP32-S3 can emit over
UDP (Wi-Fi), TCP, or serial, and an operator PC receiver that validates frames,
tracks sequence numbers, and writes a standard 16 kHz / mono / 16-bit PCM WAV that
`scripts/aida_audio_pipeline.py` (`WavReplaySource`) can read directly.

Frame layout (little endian, 24-byte header + payload + 4-byte CRC32 trailer):

    offset size field
    0      4    magic "AIDA" (41 49 44 41)
    4      1    version = 1
    5      1    flags (bit 0 = end of stream)
    6      4    sequence number (uint32, starts at 0, wraps)
    10     4    timestamp_ms (sender millis, uint32)
    14     4    sample_rate = 16000
    18     1    channels = 1
    19     1    bits_per_sample = 16
    20     2    payload_len (bytes, even)
    22     2    reserved = 0
    24     n    payload: signed 16-bit little-endian PCM samples
    24+n   4    CRC32 (IEEE, zlib.crc32) over bytes [0, 24+n)

Everything is offline and needs no hardware. See docs/head-audio-protocol.md.
"""

from __future__ import annotations

import argparse
import json
import socket
import struct
import sys
import tempfile
import time
import wave
import zlib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MAGIC = b"AIDA"
VERSION = 1
HEADER_LEN = 24
CRC_LEN = 4
MIN_FRAME_LEN = HEADER_LEN + CRC_LEN
SAMPLE_RATE = 16000
CHANNELS = 1
BITS_PER_SAMPLE = 16
BYTES_PER_SAMPLE = BITS_PER_SAMPLE // 8 * CHANNELS
FLAG_END_OF_STREAM = 0x01
SEQ_MOD = 1 << 32
SEQ_HALF = 1 << 31
DEFAULT_PORT = 47000
DEFAULT_FRAME_MS = 20
DEFAULT_MAX_GAP_FRAMES = 50  # 50 x 20 ms = 1 s of zero-fill per gap
DEFAULT_MAX_DURATION_S = 60.0  # same default as WavReplaySource --max-duration

_HEADER = struct.Struct("<4sBBIIIBBHH")
_CRC = struct.Struct("<I")


class FrameError(ValueError):
    """A received datagram is not a valid AIDA head audio frame."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class AudioFrame:
    seq: int
    timestamp_ms: int
    payload: bytes
    flags: int = 0
    sample_rate: int = SAMPLE_RATE
    channels: int = CHANNELS
    bits_per_sample: int = BITS_PER_SAMPLE

    @property
    def end_of_stream(self) -> bool:
        return bool(self.flags & FLAG_END_OF_STREAM)

    @property
    def sample_count(self) -> int:
        return len(self.payload) // BYTES_PER_SAMPLE


def encode_frame(
    seq: int,
    payload: bytes,
    *,
    timestamp_ms: int = 0,
    flags: int = 0,
    sample_rate: int = SAMPLE_RATE,
    channels: int = CHANNELS,
    bits_per_sample: int = BITS_PER_SAMPLE,
) -> bytes:
    """Build one frame. The encoder does not restrict the audio format so tests and
    firmware bring-up can build deliberately invalid frames; the decoder does."""
    payload = bytes(payload)
    if len(payload) > 0xFFFF:
        raise ValueError("payload too long for uint16 payload_len")
    header = _HEADER.pack(
        MAGIC,
        VERSION,
        flags & 0xFF,
        seq % SEQ_MOD,
        timestamp_ms % SEQ_MOD,
        sample_rate,
        channels,
        bits_per_sample,
        len(payload),
        0,
    )
    body = header + payload
    return body + _CRC.pack(zlib.crc32(body) & 0xFFFFFFFF)


def decode_frame(data: bytes) -> AudioFrame:
    """Parse and validate one frame. Raises FrameError with a short `reason`."""
    data = bytes(data)
    if len(data) < MIN_FRAME_LEN:
        raise FrameError("short", f"frame too short: {len(data)} < {MIN_FRAME_LEN}")
    magic, version, flags, seq, ts, rate, channels, bits, payload_len, _reserved = _HEADER.unpack_from(data, 0)
    if magic != MAGIC:
        raise FrameError("bad_magic", "bad magic")
    if version != VERSION:
        raise FrameError("bad_version", f"unsupported version {version}")
    expected_len = HEADER_LEN + payload_len + CRC_LEN
    if len(data) != expected_len:
        raise FrameError("length_mismatch", f"datagram length {len(data)} != expected {expected_len}")
    (crc,) = _CRC.unpack_from(data, HEADER_LEN + payload_len)
    if zlib.crc32(data[: HEADER_LEN + payload_len]) & 0xFFFFFFFF != crc:
        raise FrameError("crc_mismatch", "CRC32 mismatch")
    if payload_len % BYTES_PER_SAMPLE:
        raise FrameError("odd_payload", f"payload length {payload_len} is not a whole number of 16-bit samples")
    if rate != SAMPLE_RATE or channels != CHANNELS or bits != BITS_PER_SAMPLE:
        raise FrameError("format_mismatch", f"unsupported format {rate} Hz / {channels} ch / {bits}-bit")
    return AudioFrame(
        seq=seq,
        timestamp_ms=ts,
        payload=data[HEADER_LEN : HEADER_LEN + payload_len],
        flags=flags,
        sample_rate=rate,
        channels=channels,
        bits_per_sample=bits,
    )


def seq_distance(a: int, b: int) -> int:
    """Signed distance a - b on the uint32 sequence circle (positive means a is ahead of b)."""
    diff = (a - b) % SEQ_MOD
    return diff - SEQ_MOD if diff >= SEQ_HALF else diff


def pcm_from_samples(samples: Iterable[int]) -> bytes:
    values = [max(-32768, min(32767, int(s))) for s in samples]
    return struct.pack(f"<{len(values)}h", *values)


def frames_from_pcm(
    pcm: bytes,
    *,
    frame_samples: int = SAMPLE_RATE * DEFAULT_FRAME_MS // 1000,
    start_seq: int = 0,
    frame_ms: int = DEFAULT_FRAME_MS,
    end_flag: bool = True,
) -> list[bytes]:
    """Split raw PCM into encoded frames; the last frame carries the end-of-stream flag."""
    if len(pcm) % BYTES_PER_SAMPLE:
        raise ValueError("PCM byte length must be even for 16-bit mono")
    step = frame_samples * BYTES_PER_SAMPLE
    chunks = [pcm[i : i + step] for i in range(0, len(pcm), step)] or [b""]
    out = []
    for index, chunk in enumerate(chunks):
        last = index == len(chunks) - 1
        out.append(
            encode_frame(
                start_seq + index,
                chunk,
                timestamp_ms=index * frame_ms,
                flags=FLAG_END_OF_STREAM if (last and end_flag) else 0,
            )
        )
    return out


def read_wav_pcm(path: Path) -> bytes:
    try:
        with wave.open(str(path), "rb") as handle:
            if (
                handle.getnchannels() != CHANNELS
                or handle.getsampwidth() != 2
                or handle.getframerate() != SAMPLE_RATE
                or handle.getcomptype() != "NONE"
            ):
                raise ValueError(f"{path}: expected 16 kHz mono 16-bit PCM WAV")
            return handle.readframes(handle.getnframes())
    except (wave.Error, EOFError) as error:
        raise ValueError(f"{path}: not a readable PCM WAV ({error})") from None


def write_wav_pcm(path: Path, pcm: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(CHANNELS)
        handle.setsampwidth(2)
        handle.setframerate(SAMPLE_RATE)
        handle.writeframes(pcm)


# --------------------------------------------------------------------------- receiver


@dataclass
class ReceiverStats:
    datagrams_received: int = 0
    frames_received: int = 0  # valid audio frames accepted in order
    frames_dropped: int = 0  # missing sequence numbers (never received in order)
    frames_duplicate: int = 0
    frames_out_of_order: int = 0  # late frames that arrived after their slot was passed
    frames_after_limit: int = 0
    frames_zero_filled: int = 0
    gaps_not_filled: int = 0  # gaps larger than max_gap_frames (counted, not filled)
    crc_errors: int = 0
    bad_magic: int = 0
    bad_version: int = 0
    format_errors: int = 0
    malformed: int = 0  # short, length mismatch, odd payload
    samples_written: int = 0
    zero_filled_samples: int = 0
    end_of_stream: bool = False
    duration_limit_reached: bool = False


class HeadAudioReceiver:
    """Validates frames and assembles in-order PCM.

    Sequence handling (uint32 with wrap):
    - the first valid frame defines the starting sequence;
    - a frame equal to the expected sequence is appended;
    - a frame ahead of the expected sequence opens a gap: the missing frames are
      counted as dropped and, if the gap is at most `max_gap_frames`, replaced by
      silence of the same length (using the arriving frame's sample count). Larger
      gaps are counted but not filled, which bounds memory;
    - a frame behind the expected sequence is a duplicate if it was already
      accepted, otherwise out-of-order (late); it is not inserted;
    - total output is capped at `max_duration_s`.
    """

    def __init__(
        self,
        *,
        max_gap_frames: int = DEFAULT_MAX_GAP_FRAMES,
        max_duration_s: float = DEFAULT_MAX_DURATION_S,
        zero_fill: bool = True,
    ) -> None:
        if max_gap_frames < 0:
            raise ValueError("max_gap_frames must be >= 0")
        if max_duration_s <= 0:
            raise ValueError("max_duration_s must be > 0")
        self.max_gap_frames = max_gap_frames
        self.max_samples = int(max_duration_s * SAMPLE_RATE)
        self.zero_fill = zero_fill
        self.stats = ReceiverStats()
        self._pcm = bytearray()
        self._expected: int | None = None
        self._accepted: set[int] = set()
        self._last_frame_samples = SAMPLE_RATE * DEFAULT_FRAME_MS // 1000

    @property
    def finished(self) -> bool:
        return self.stats.end_of_stream or self.stats.duration_limit_reached

    def _append(self, payload: bytes) -> None:
        room = self.max_samples * BYTES_PER_SAMPLE - len(self._pcm)
        if len(payload) > room:
            payload = payload[: max(0, room) // BYTES_PER_SAMPLE * BYTES_PER_SAMPLE]
            self.stats.duration_limit_reached = True
        self._pcm += payload
        if len(self._pcm) >= self.max_samples * BYTES_PER_SAMPLE:
            self.stats.duration_limit_reached = True

    def handle_packet(self, data: bytes) -> str:
        """Process one datagram. Returns a short outcome label and never raises for bad input."""
        self.stats.datagrams_received += 1
        try:
            frame = decode_frame(data)
        except FrameError as error:
            if error.reason == "crc_mismatch":
                self.stats.crc_errors += 1
            elif error.reason == "bad_magic":
                self.stats.bad_magic += 1
            elif error.reason == "bad_version":
                self.stats.bad_version += 1
            elif error.reason == "format_mismatch":
                self.stats.format_errors += 1
            else:
                self.stats.malformed += 1
            return error.reason

        seq = frame.seq
        if self.stats.duration_limit_reached:
            self.stats.frames_after_limit += 1
            return "after_limit"
        if seq in self._accepted:
            self.stats.frames_duplicate += 1
            return "duplicate"

        if self._expected is None:
            outcome = "accepted"
        else:
            delta = seq_distance(seq, self._expected)
            if delta < 0:
                self.stats.frames_out_of_order += 1
                return "out_of_order"
            if delta > 0:
                self.stats.frames_dropped += delta
                if self.zero_fill and delta <= self.max_gap_frames:
                    fill_samples = delta * (frame.sample_count or self._last_frame_samples)
                    before = len(self._pcm)
                    self._append(bytes(fill_samples * BYTES_PER_SAMPLE))
                    filled = (len(self._pcm) - before) // BYTES_PER_SAMPLE
                    self.stats.zero_filled_samples += filled
                    self.stats.frames_zero_filled += delta
                else:
                    self.stats.gaps_not_filled += 1
                outcome = "accepted_after_gap"
            else:
                outcome = "accepted"

        self._append(frame.payload)
        self._accepted.add(seq)
        if frame.sample_count:
            self._last_frame_samples = frame.sample_count
        self.stats.frames_received += 1
        self._expected = (seq + 1) % SEQ_MOD
        if frame.end_of_stream:
            self.stats.end_of_stream = True
            if outcome == "accepted":
                outcome = "end_of_stream"
        return outcome

    def pcm_bytes(self) -> bytes:
        self.stats.samples_written = len(self._pcm) // BYTES_PER_SAMPLE
        return bytes(self._pcm)

    def write_wav(self, path: Path) -> Path:
        write_wav_pcm(Path(path), self.pcm_bytes())
        return Path(path)

    def summary(self, wav_path: Path | None = None) -> dict[str, Any]:
        pcm = self.pcm_bytes()
        samples = len(pcm) // BYTES_PER_SAMPLE
        s = self.stats
        return {
            "frames_received": s.frames_received,
            "frames_dropped": s.frames_dropped,
            "frames_duplicate": s.frames_duplicate,
            "frames_out_of_order": s.frames_out_of_order,
            "frames_zero_filled": s.frames_zero_filled,
            "gaps_not_filled": s.gaps_not_filled,
            "crc_errors": s.crc_errors,
            "bad_magic": s.bad_magic,
            "bad_version": s.bad_version,
            "format_errors": s.format_errors,
            "malformed": s.malformed,
            "datagrams_received": s.datagrams_received,
            "samples": samples,
            "zero_filled_samples": s.zero_filled_samples,
            "duration_sec": round(samples / SAMPLE_RATE, 4),
            "end_of_stream": s.end_of_stream,
            "duration_limit_reached": s.duration_limit_reached,
            "sample_rate": SAMPLE_RATE,
            "channels": CHANNELS,
            "bits_per_sample": BITS_PER_SAMPLE,
            "wav_path": str(wav_path) if wav_path is not None else None,
        }


@dataclass
class ListenResult:
    receiver: HeadAudioReceiver
    bound_port: int
    stop_reason: str
    sources: set[str] = field(default_factory=set)


def listen_udp(
    receiver: HeadAudioReceiver,
    *,
    host: str = "127.0.0.1",
    port: int = DEFAULT_PORT,
    idle_timeout_s: float = 2.0,
    overall_timeout_s: float | None = None,
    max_frames: int | None = None,
    on_bound: Any = None,
) -> ListenResult:
    """Receive UDP datagrams until end-of-stream, idle timeout, frame limit, or overall timeout."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
        except OSError:
            pass
        sock.bind((host, port))
        bound_port = sock.getsockname()[1]
        if on_bound is not None:
            on_bound(bound_port)
        started = time.monotonic()
        last_packet = started
        sources: set[str] = set()
        reason = "idle_timeout"
        while True:
            now = time.monotonic()
            if receiver.finished:
                reason = "end_of_stream" if receiver.stats.end_of_stream else "duration_limit"
                break
            if max_frames is not None and receiver.stats.frames_received >= max_frames:
                reason = "max_frames"
                break
            if overall_timeout_s is not None and now - started >= overall_timeout_s:
                reason = "overall_timeout"
                break
            idle_left = idle_timeout_s - (now - last_packet)
            if idle_left <= 0:
                reason = "idle_timeout"
                break
            sock.settimeout(max(0.001, min(idle_left, 0.2)))
            try:
                data, addr = sock.recvfrom(65535)
            except TimeoutError:
                continue
            last_packet = time.monotonic()
            sources.add(f"{addr[0]}:{addr[1]}")
            receiver.handle_packet(data)
        return ListenResult(receiver=receiver, bound_port=bound_port, stop_reason=reason, sources=sources)
    finally:
        sock.close()


def send_frames_udp(
    frames: Sequence[bytes],
    host: str,
    port: int,
    *,
    interval_s: float = 0.0,
) -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sent = 0
    try:
        for frame in frames:
            sock.sendto(frame, (host, port))
            sent += 1
            if interval_s > 0:
                time.sleep(interval_s)
    finally:
        sock.close()
    return sent


# --------------------------------------------------------------------------- self-test


def _synth_pcm(duration_s: float) -> bytes:
    import math

    count = int(duration_s * SAMPLE_RATE)
    silence = int(0.3 * SAMPLE_RATE)
    out = []
    for i in range(count):
        if silence <= i < count - silence:
            out.append(int(0.4 * 32767 * math.sin(2 * math.pi * 440.0 * (i - silence) / SAMPLE_RATE)))
        else:
            out.append(0)
    return pcm_from_samples(out)


def run_self_test(*, verbose: bool = True) -> tuple[int, dict[str, Any]]:
    """Deterministic loopback over 127.0.0.1 UDP with loss, duplicate, reorder, and corruption."""
    import threading

    pcm = _synth_pcm(2.0)
    frames = frames_from_pcm(pcm)
    # Drop seq 10 and 11 (small gap -> zero-filled), duplicate seq 20, swap 30/31, corrupt seq 40.
    plan: list[bytes] = []
    corrupt = bytearray(frames[40])
    corrupt[-1] ^= 0xFF
    for index, frame in enumerate(frames):
        if index in (10, 11):
            continue
        if index == 30:
            continue
        if index == 31:
            plan.append(frame)
            plan.append(frames[30])
            continue
        plan.append(frame)
        if index == 20:
            plan.append(frame)
        if index == 40:
            plan.append(bytes(corrupt))
        if index == 5:
            plan.append(b"NOPE" + bytes(MIN_FRAME_LEN))

    receiver = HeadAudioReceiver()
    ready = threading.Event()
    ports: list[int] = []

    def on_bound(port: int) -> None:
        ports.append(port)
        ready.set()

    holder: dict[str, ListenResult] = {}

    def run_listener() -> None:
        holder["result"] = listen_udp(receiver, port=0, idle_timeout_s=3.0, overall_timeout_s=15.0, on_bound=on_bound)

    thread = threading.Thread(target=run_listener, daemon=True)
    thread.start()
    if not ready.wait(5.0):
        return 1, {"self_test": "FAIL", "reason": "listener did not bind"}
    send_frames_udp(plan, "127.0.0.1", ports[0], interval_s=0.001)
    thread.join(20.0)

    checks: dict[str, bool] = {}
    with tempfile.TemporaryDirectory(prefix="aida-head-audio-selftest-") as tmp:
        wav_path = Path(tmp) / "selftest.wav"
        receiver.write_wav(wav_path)
        summary = receiver.summary(wav_path)
        with wave.open(str(wav_path), "rb") as handle:
            checks["wav_format_16k_mono_16bit"] = (
                handle.getframerate() == SAMPLE_RATE and handle.getnchannels() == 1 and handle.getsampwidth() == 2
            )
            written = handle.readframes(handle.getnframes())
        checks["wav_matches_assembled_pcm"] = written == receiver.pcm_bytes()
        # 2 lost frames (10, 11) plus frame 30, which arrived late after 31 and was not inserted.
        checks["frames_dropped_is_3"] = summary["frames_dropped"] == 3
        checks["duplicate_detected"] = summary["frames_duplicate"] == 1
        checks["out_of_order_detected"] = summary["frames_out_of_order"] == 1
        checks["crc_error_detected"] = summary["crc_errors"] == 1
        checks["bad_magic_detected"] = summary["bad_magic"] == 1
        checks["end_of_stream"] = summary["end_of_stream"] is True
        expected = bytearray(pcm)
        frame_bytes = (SAMPLE_RATE * DEFAULT_FRAME_MS // 1000) * BYTES_PER_SAMPLE
        for lost in (10, 11, 30):
            expected[lost * frame_bytes : (lost + 1) * frame_bytes] = bytes(frame_bytes)
        checks["lost_frames_replaced_by_silence"] = written == bytes(expected)
        stop_reason = holder["result"].stop_reason if "result" in holder else "not_finished"
        checks["stopped_on_end_of_stream"] = stop_reason == "end_of_stream"
        summary_public = dict(summary)
        summary_public["wav_path"] = "<temporary self-test file, removed>"
    checks["temp_files_removed"] = not Path(tmp).exists()
    ok = all(checks.values())
    report = {
        "self_test": "PASS" if ok else "FAIL",
        "checks": checks,
        "stop_reason": stop_reason,
        "summary": summary_public,
    }
    if verbose:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    return (0 if ok else 1), report


# --------------------------------------------------------------------------- CLI


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Receive XIAO ESP32S3 Sense head PDM audio frames and write a WAV.")
    parser.add_argument("--host", default="127.0.0.1", help="bind address (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="UDP port, 0 = ephemeral (default 47000)")
    parser.add_argument("--output", type=Path, help="output WAV path (16 kHz mono 16-bit PCM)")
    parser.add_argument("--idle-timeout", type=float, default=2.0, help="stop after this many seconds without packets")
    parser.add_argument("--timeout", type=float, default=None, help="overall receive timeout in seconds")
    parser.add_argument("--max-frames", type=int, default=None, help="stop after this many accepted frames")
    parser.add_argument("--max-gap-frames", type=int, default=DEFAULT_MAX_GAP_FRAMES, help="largest gap to zero-fill")
    parser.add_argument("--max-duration", type=float, default=DEFAULT_MAX_DURATION_S, help="cap output length in seconds")
    parser.add_argument("--no-zero-fill", action="store_true", help="never insert silence for lost frames")
    parser.add_argument("--text", action="store_true", help="print a text summary instead of JSON")
    parser.add_argument("--print-port", action="store_true", help="print the bound UDP port to stderr once listening")
    parser.add_argument("--self-test", action="store_true", help="run a local mock UDP loopback and exit")
    parser.add_argument("--send-wav", type=Path, help="mock sender: send this 16 kHz mono 16-bit WAV as frames")
    parser.add_argument("--target-host", default="127.0.0.1", help="mock sender target host")
    parser.add_argument("--target-port", type=int, default=DEFAULT_PORT, help="mock sender target UDP port")
    parser.add_argument("--frame-ms", type=int, default=DEFAULT_FRAME_MS, help="mock sender frame length in ms")
    parser.add_argument("--realtime", action="store_true", help="mock sender: pace frames at --frame-ms intervals")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.self_test:
        code, _ = run_self_test()
        return code
    if args.send_wav is not None:
        try:
            pcm = read_wav_pcm(args.send_wav)
        except (ValueError, OSError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        if args.frame_ms <= 0:
            print("error: --frame-ms must be > 0", file=sys.stderr)
            return 2
        frames = frames_from_pcm(
            pcm, frame_samples=SAMPLE_RATE * args.frame_ms // 1000 or 1, frame_ms=args.frame_ms
        )
        sent = send_frames_udp(
            frames,
            args.target_host,
            args.target_port,
            interval_s=args.frame_ms / 1000.0 if args.realtime else 0.0,
        )
        print(json.dumps({"frames_sent": sent, "target": f"{args.target_host}:{args.target_port}"}))
        return 0
    if args.output is None:
        print("error: --output is required when receiving", file=sys.stderr)
        return 2
    if args.max_gap_frames < 0 or args.max_duration <= 0 or args.idle_timeout <= 0:
        print("error: invalid limit option", file=sys.stderr)
        return 2
    receiver = HeadAudioReceiver(
        max_gap_frames=args.max_gap_frames, max_duration_s=args.max_duration, zero_fill=not args.no_zero_fill
    )

    def announce(port: int) -> None:
        if args.print_port:
            print(f"listening udp {args.host}:{port}", file=sys.stderr, flush=True)

    try:
        result = listen_udp(
            receiver,
            host=args.host,
            port=args.port,
            idle_timeout_s=args.idle_timeout,
            overall_timeout_s=args.timeout,
            max_frames=args.max_frames,
            on_bound=announce,
        )
    except OSError as error:
        print(f"error: cannot bind UDP {args.host}:{args.port}: {error}", file=sys.stderr)
        return 2
    receiver.write_wav(args.output)
    summary = receiver.summary(args.output)
    summary["stop_reason"] = result.stop_reason
    if args.text:
        keys = ("frames_received", "frames_dropped", "crc_errors", "duration_sec", "wav_path", "stop_reason")
        print(" ".join(f"{key}={summary[key]}" for key in keys))
    else:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if receiver.stats.frames_received > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
