#!/usr/bin/env python3
"""Operator PC -> AIDA body speaker (MAX98357A) TTS streaming.

Wire format: docs/body-tts-audio-protocol.md (magic ATTS, version 1,
CRC16-CCITT-FALSE little endian, 16 kHz / mono / 16-bit signed LE PCM).
The body decoder is firmware/body/core/tts_audio_player.{h,cpp}.

BodySpeakerTtsSink implements the Sprint 7 TtsSink interface from
scripts/aida_audio_pipeline.py:

- speak() picks PCM for the text (a WAV from a wav directory, the WAV written
  by a local synthesis command, or a deterministic tone fallback), splits it
  into 20 ms frames and streams START / PCM... / END as paced UDP datagrams
  from a background thread.
- cancel() (barge-in) stops the stream immediately and sends STOP frames for
  the current utterance, so the body flushes its jitter buffer and ramps to zero.

Examples:

    python scripts/aida_body_speaker_sink.py --self-test
    python scripts/aida_body_speaker_sink.py --send-wav reply.wav --host 192.168.4.20
    python scripts/aida_audio_pipeline.py --turn "a:こんにちは" --decide \
        --tts-mode body-udp --body-tts-host 192.168.4.20
"""

from __future__ import annotations

import argparse
import array
import json
import math
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import wave
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

MAGIC = b"ATTS"
VERSION = 1
HEADER_SIZE = 24
CRC_SIZE = 2
SAMPLE_RATE_HZ = 16000
CHANNELS = 1
BITS_PER_SAMPLE = 16
FRAME_SAMPLES = 320  # 20 ms
FRAME_BYTES = FRAME_SAMPLES * 2
MAX_FRAME_BYTES = HEADER_SIZE + FRAME_BYTES + CRC_SIZE
DEFAULT_PORT = 47010

TYPE_START = 1
TYPE_PCM = 2
TYPE_END = 3
TYPE_STOP = 4
TYPE_NAMES = {TYPE_START: "START", TYPE_PCM: "PCM", TYPE_END: "END", TYPE_STOP: "STOP"}

FLAG_LAST_PCM = 0x01  # PCM: last PCM frame of the utterance
FLAG_BARGE_IN = 0x01  # STOP: interruption
KNOWN_FLAGS_MASK = 0x01

# magic, version, type, flags, reserved, utterance_id, seq, timestamp_ms,
# sample_rate, channels, bits, payload_len
_HEADER = struct.Struct("<4sBBBBHHIIBBH")
assert _HEADER.size == HEADER_SIZE


class BodyTtsProtocolError(ValueError):
    """A datagram is not a valid body TTS frame."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def crc16_ccitt_false(data: bytes, seed: int = 0xFFFF) -> int:
    """CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF). Check value for b"123456789" is 0x29B1."""
    crc = seed
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


@dataclass(frozen=True)
class BodyTtsFrame:
    type: int
    utterance_id: int
    seq: int = 0
    flags: int = 0
    timestamp_ms: int = 0
    payload: bytes = b""
    sample_rate_hz: int = SAMPLE_RATE_HZ

    @property
    def type_name(self) -> str:
        return TYPE_NAMES.get(self.type, "UNKNOWN")


def encode_frame(frame: BodyTtsFrame) -> bytes:
    """Encode one frame to one UDP datagram."""
    if frame.type not in TYPE_NAMES:
        raise BodyTtsProtocolError("bad_type")
    payload = bytes(frame.payload)
    if len(payload) > FRAME_BYTES:
        raise BodyTtsProtocolError("payload_too_large")
    if frame.type == TYPE_PCM:
        if not payload or len(payload) % 2:
            raise BodyTtsProtocolError("bad_payload")
    elif payload:
        raise BodyTtsProtocolError("bad_payload")
    if frame.flags & ~KNOWN_FLAGS_MASK:
        raise BodyTtsProtocolError("reserved_bits")
    if frame.type in (TYPE_START, TYPE_END) and frame.flags:
        raise BodyTtsProtocolError("reserved_bits")
    header = _HEADER.pack(
        MAGIC,
        VERSION,
        frame.type,
        frame.flags,
        0,
        frame.utterance_id & 0xFFFF,
        frame.seq & 0xFFFF,
        frame.timestamp_ms & 0xFFFFFFFF,
        frame.sample_rate_hz,
        CHANNELS,
        BITS_PER_SAMPLE,
        len(payload),
    )
    body = header + payload
    return body + struct.pack("<H", crc16_ccitt_false(body))


def decode_frame(data: bytes) -> BodyTtsFrame:
    """Decode and validate one datagram. Raises BodyTtsProtocolError with the same
    reason names as the C++ decode_status_name."""
    if len(data) < HEADER_SIZE + CRC_SIZE:
        raise BodyTtsProtocolError("too_short")
    (
        magic,
        version,
        ftype,
        flags,
        reserved,
        utterance_id,
        seq,
        timestamp_ms,
        rate,
        channels,
        bits,
        payload_len,
    ) = _HEADER.unpack_from(data, 0)
    if magic != MAGIC:
        raise BodyTtsProtocolError("bad_magic")
    if version != VERSION:
        raise BodyTtsProtocolError("bad_version")
    if ftype not in TYPE_NAMES:
        raise BodyTtsProtocolError("bad_type")
    if flags & ~KNOWN_FLAGS_MASK or reserved:
        raise BodyTtsProtocolError("reserved_bits")
    if ftype in (TYPE_START, TYPE_END) and flags:
        raise BodyTtsProtocolError("reserved_bits")
    if payload_len > FRAME_BYTES:
        raise BodyTtsProtocolError("length_mismatch")
    if len(data) != HEADER_SIZE + payload_len + CRC_SIZE:
        raise BodyTtsProtocolError("length_mismatch")
    (received_crc,) = struct.unpack_from("<H", data, HEADER_SIZE + payload_len)
    if crc16_ccitt_false(data[: HEADER_SIZE + payload_len]) != received_crc:
        raise BodyTtsProtocolError("crc_mismatch")
    if rate != SAMPLE_RATE_HZ or channels != CHANNELS or bits != BITS_PER_SAMPLE:
        raise BodyTtsProtocolError("bad_format")
    if ftype == TYPE_PCM:
        if payload_len == 0 or payload_len % 2:
            raise BodyTtsProtocolError("bad_payload")
    elif payload_len:
        raise BodyTtsProtocolError("bad_payload")
    return BodyTtsFrame(
        type=ftype,
        utterance_id=utterance_id,
        seq=seq,
        flags=flags,
        timestamp_ms=timestamp_ms,
        payload=bytes(data[HEADER_SIZE : HEADER_SIZE + payload_len]),
        sample_rate_hz=rate,
    )


# --------------------------------------------------------------------------- PCM helpers


def samples_to_pcm_bytes(samples: Sequence[int]) -> bytes:
    values = array.array("h", (max(-32768, min(32767, int(s))) for s in samples))
    if sys.byteorder != "little":
        values.byteswap()
    return values.tobytes()


def read_wav_pcm16_mono_16k(path: Path) -> bytes:
    """Read a 16 kHz mono 16-bit PCM WAV and return raw little-endian PCM bytes."""
    try:
        with wave.open(str(path), "rb") as handle:
            channels = handle.getnchannels()
            width = handle.getsampwidth()
            rate = handle.getframerate()
            comptype = handle.getcomptype()
            raw = handle.readframes(handle.getnframes())
    except (wave.Error, EOFError) as error:
        raise BodyTtsProtocolError(f"{path}: not a readable PCM WAV file ({error})") from None
    except OSError as error:
        raise BodyTtsProtocolError(f"cannot read WAV {path}: {error.strerror or error}") from None
    if comptype != "NONE" or channels != 1 or width != 2 or rate != SAMPLE_RATE_HZ:
        raise BodyTtsProtocolError(
            f"{path}: expected 16 kHz mono 16-bit PCM WAV, got {rate} Hz, {channels} ch, {width * 8}-bit, {comptype}"
        )
    return raw[: len(raw) - (len(raw) % 2)]


def tone_pcm(duration_s: float, *, frequency_hz: float = 440.0, amplitude: float = 0.25) -> bytes:
    """Deterministic fallback audio: a sine tone with 5 ms fade in/out."""
    count = max(1, int(round(duration_s * SAMPLE_RATE_HZ)))
    fade = min(count // 2, int(0.005 * SAMPLE_RATE_HZ))
    samples = []
    for i in range(count):
        envelope = 1.0
        if fade > 0:
            envelope = min(1.0, i / fade, (count - 1 - i) / fade)
        value = amplitude * envelope * math.sin(2 * math.pi * frequency_hz * i / SAMPLE_RATE_HZ)
        samples.append(int(max(-1.0, min(1.0, value)) * 32767))
    return samples_to_pcm_bytes(samples)


def split_pcm_frames(pcm: bytes, frame_bytes: int = FRAME_BYTES) -> list[bytes]:
    return [pcm[i : i + frame_bytes] for i in range(0, len(pcm), frame_bytes)]


def build_utterance_frames(utterance_id: int, pcm: bytes, *, start_timestamp_ms: int = 0) -> list[bytes]:
    """START, one PCM datagram per 20 ms (the last one flagged), END."""
    frames = [encode_frame(BodyTtsFrame(TYPE_START, utterance_id, 0, timestamp_ms=start_timestamp_ms))]
    chunks = split_pcm_frames(pcm)
    for index, chunk in enumerate(chunks):
        flags = FLAG_LAST_PCM if index == len(chunks) - 1 else 0
        frames.append(
            encode_frame(BodyTtsFrame(TYPE_PCM, utterance_id, index, flags, start_timestamp_ms + index * 20, chunk))
        )
    frames.append(
        encode_frame(BodyTtsFrame(TYPE_END, utterance_id, len(chunks), timestamp_ms=start_timestamp_ms + len(chunks) * 20))
    )
    return frames


def build_stop_frames(utterance_id: int, *, timestamp_ms: int = 0, repeats: int = 3) -> list[bytes]:
    """STOP (barge-in). Sent a few times because UDP does not guarantee delivery."""
    frame = encode_frame(BodyTtsFrame(TYPE_STOP, utterance_id, 0, FLAG_BARGE_IN, timestamp_ms))
    return [frame] * max(1, repeats)


# --------------------------------------------------------------------------- sink


@dataclass
class SinkStats:
    utterances_started: int = 0
    utterances_completed: int = 0
    utterances_cancelled: int = 0
    frames_sent: int = 0
    pcm_frames_sent: int = 0
    stop_frames_sent: int = 0
    send_errors: int = 0
    synthesis_fallbacks: int = 0
    synthesizer_errors: int = 0


@dataclass
class _ActiveUtterance:
    utterance_id: int
    text: str
    thread: threading.Thread
    cancel_event: threading.Event
    done_event: threading.Event = field(default_factory=threading.Event)
    cancelled: bool = False


class BodySpeakerTtsSink:
    """Sprint 7 TtsSink that streams speech to the body speaker over UDP.

    Audio source for each speak call, in order:
    1. wav_dir/<decision_id>.wav or wav_dir/<n>.wav (n = 1-based speak count), if present;
    2. synth_command: a local command run as an argument list (never through a shell)
       with the text appended; it must write a 16 kHz mono 16-bit WAV to the path given
       by the {output} placeholder or, if the placeholder is absent, to stdout;
    3. synthesizer (optional, Sprint 12): an object with
       ``synthesize(text, language=...) -> 16 kHz mono 16-bit PCM bytes`` such as
       VoicevoxTtsSynthesizer or OpenAiTtsSynthesizer;
    4. deterministic tone fallback with the estimated speech duration.

    With ``synthesizer=None`` (default) the behaviour is exactly the Sprint 11 one.
    """

    name = "body-udp"

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = DEFAULT_PORT,
        *,
        wav_dir: Path | None = None,
        synth_command: Sequence[str] | None = None,
        frame_ms: float = 20.0,
        pace: bool = True,
        lead_frames: int = 3,
        stop_repeats: int = 3,
        tone_frequency_hz: float = 440.0,
        clock: Callable[[], float] = time.monotonic,
        synthesizer: Any | None = None,
    ) -> None:
        if frame_ms <= 0:
            raise ValueError("frame_ms must be positive")
        self.host = host
        self.port = int(port)
        self.wav_dir = Path(wav_dir) if wav_dir is not None else None
        self.synth_command = list(synth_command) if synth_command else None
        self.frame_ms = float(frame_ms)
        self.pace = pace
        self.lead_frames = max(0, int(lead_frames))
        self.stop_repeats = max(1, int(stop_repeats))
        self.tone_frequency_hz = tone_frequency_hz
        self.clock = clock
        self.synthesizer = synthesizer
        self.stats = SinkStats()
        self.events: list[dict[str, Any]] = []
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._send_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._next_utterance_id = 1
        self._speak_count = 0
        self._active: _ActiveUtterance | None = None
        self._closed = False
        self._started_at = clock()

    # -- audio source -------------------------------------------------------

    def _wav_from_dir(self, decision_id: str | None, speak_index: int) -> Path | None:
        if self.wav_dir is None:
            return None
        candidates = []
        if decision_id:
            candidates.append(self.wav_dir / f"{decision_id}.wav")
        candidates.append(self.wav_dir / f"{speak_index}.wav")
        for candidate in candidates:
            if candidate.is_file():
                return candidate
        return None

    def _synth_with_command(self, text: str) -> bytes | None:
        if not self.synth_command:
            return None
        executable = shutil.which(self.synth_command[0])
        if executable is None:
            return None
        with tempfile.TemporaryDirectory(prefix="aida-body-tts-") as tmp:
            output = Path(tmp) / "tts.wav"
            uses_placeholder = any("{output}" in arg for arg in self.synth_command)
            args = [arg.replace("{output}", str(output)) for arg in self.synth_command]
            try:
                completed = subprocess.run(  # noqa: S603 - argument list, no shell
                    [executable, *args[1:], text],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL if uses_placeholder else subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    timeout=30.0,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired):
                return None
            if completed.returncode != 0:
                return None
            try:
                if uses_placeholder:
                    return read_wav_pcm16_mono_16k(output)
                stdout_wav = Path(tmp) / "stdout.wav"
                stdout_wav.write_bytes(completed.stdout or b"")
                return read_wav_pcm16_mono_16k(stdout_wav)
            except BodyTtsProtocolError:
                return None

    def resolve_pcm(self, text: str, duration_s: float, decision_id: str | None, speak_index: int) -> tuple[bytes, str]:
        wav = self._wav_from_dir(decision_id, speak_index)
        if wav is not None:
            return read_wav_pcm16_mono_16k(wav), f"wav:{wav.name}"
        synthesized = self._synth_with_command(text)
        if synthesized is not None:
            return synthesized, "synth-command"
        if self.synth_command:
            self.stats.synthesis_fallbacks += 1
        if self.synthesizer is not None:
            try:
                pcm = self.synthesizer.synthesize(text, language="ja")
            except Exception:  # noqa: BLE001 - any engine failure falls back to the tone
                pcm = b""
                self.stats.synthesizer_errors += 1
            if pcm:
                return bytes(pcm), f"synthesizer:{getattr(self.synthesizer, 'name', 'custom')}"
            self.stats.synthesis_fallbacks += 1
        return tone_pcm(max(0.02, duration_s), frequency_hz=self.tone_frequency_hz), "tone-fallback"

    # -- TtsSink interface --------------------------------------------------

    def _timestamp_ms(self) -> int:
        return int((self.clock() - self._started_at) * 1000) & 0xFFFFFFFF

    def _send(self, datagram: bytes) -> None:
        with self._send_lock:
            if self._closed:
                return
            try:
                self._sock.sendto(datagram, (self.host, self.port))
                self.stats.frames_sent += 1
            except OSError:
                self.stats.send_errors += 1

    def speak(self, text: str, *, language: str, duration_s: float, decision_id: str | None) -> None:
        if self._closed:
            raise RuntimeError("sink is closed")
        self.cancel("replaced by new speech")
        self._speak_count += 1
        pcm, source = self.resolve_pcm(text, duration_s, decision_id, self._speak_count)
        with self._state_lock:
            utterance_id = self._next_utterance_id
            self._next_utterance_id = (self._next_utterance_id + 1) & 0xFFFF or 1
        cancel_event = threading.Event()
        thread = threading.Thread(
            target=self._stream,
            args=(utterance_id, pcm, cancel_event),
            name=f"aida-body-tts-{utterance_id}",
            daemon=True,
        )
        self._active = _ActiveUtterance(utterance_id, text, thread, cancel_event)
        self.stats.utterances_started += 1
        self.events.append(
            {
                "kind": "speak",
                "utterance_id": utterance_id,
                "text": text,
                "language": language,
                "duration_s": round(len(pcm) / 2 / SAMPLE_RATE_HZ, 3),
                "decision_id": decision_id,
                "source": source,
            }
        )
        thread.start()

    def _stream(self, utterance_id: int, pcm: bytes, cancel_event: threading.Event) -> None:
        frame_interval = self.frame_ms / 1000.0
        start_ts = self._timestamp_ms()
        self._send(encode_frame(BodyTtsFrame(TYPE_START, utterance_id, 0, timestamp_ms=start_ts)))
        chunks = split_pcm_frames(pcm)
        began = self.clock()
        for index, chunk in enumerate(chunks):
            if self.pace:
                # Send up to lead_frames ahead of real time so the body jitter
                # buffer fills before playback starts, then pace at frame_ms.
                target = began + max(0, index - self.lead_frames) * frame_interval
                delay = target - self.clock()
                if delay > 0 and cancel_event.wait(delay):
                    return
            if cancel_event.is_set():
                return
            flags = FLAG_LAST_PCM if index == len(chunks) - 1 else 0
            timestamp = start_ts + int(round(index * self.frame_ms))
            self._send(encode_frame(BodyTtsFrame(TYPE_PCM, utterance_id, index, flags, timestamp, chunk)))
            self.stats.pcm_frames_sent += 1
        if cancel_event.is_set():
            return
        end_ts = start_ts + int(round(len(chunks) * self.frame_ms))
        self._send(encode_frame(BodyTtsFrame(TYPE_END, utterance_id, len(chunks), timestamp_ms=end_ts)))
        # Stay "active" until the body has had time to play the audio, so a
        # barge-in during playback still sends STOP.
        if self.pace:
            remaining = began + len(chunks) * frame_interval - self.clock()
            if remaining > 0 and cancel_event.wait(remaining):
                return
        active = self._active
        if active is not None and active.utterance_id == utterance_id and not cancel_event.is_set():
            active.done_event.set()

    def poll(self) -> bool:
        active = self._active
        if active is None or active.cancelled:
            return False
        if active.done_event.is_set():
            active.thread.join(timeout=1.0)
            self._active = None
            self.stats.utterances_completed += 1
            self.events.append({"kind": "complete", "utterance_id": active.utterance_id, "text": active.text})
            return True
        return False

    def is_active(self) -> bool:
        self.poll()
        return self._active is not None

    def _send_stop(self, utterance_id: int) -> None:
        for datagram in build_stop_frames(utterance_id, timestamp_ms=self._timestamp_ms(), repeats=self.stop_repeats):
            self._send(datagram)
            self.stats.stop_frames_sent += 1

    def cancel(self, reason: str) -> bool:
        active = self._active
        if active is None:
            return False
        if active.done_event.is_set():
            self.poll()
            return False
        active.cancelled = True
        active.cancel_event.set()
        self._send_stop(active.utterance_id)
        active.thread.join(timeout=1.0)
        self._active = None
        self.stats.utterances_cancelled += 1
        self.events.append({"kind": "cancel", "utterance_id": active.utterance_id, "text": active.text, "reason": reason})
        return True

    def stop(self, reason: str = "stop") -> bool:
        """Alias for barge-in cancel."""
        return self.cancel(reason)

    def wait(self, timeout_s: float | None = None) -> bool:
        """Block until the current utterance finishes streaming or is cancelled."""
        active = self._active
        if active is None:
            return True
        active.thread.join(timeout=timeout_s)
        self.poll()
        return self._active is None

    def close(self) -> None:
        if self._closed:
            return
        self.cancel("pipeline closed")
        with self._send_lock:
            self._closed = True
            self._sock.close()

    def summary(self) -> dict[str, Any]:
        return asdict(self.stats)


# --------------------------------------------------------------------------- self-test


def _loopback_receiver() -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
    sock.bind(("127.0.0.1", 0))
    sock.settimeout(0.05)
    return sock


def _collect(sock: socket.socket, *, idle_s: float = 0.3, max_s: float = 10.0) -> list[BodyTtsFrame]:
    frames: list[BodyTtsFrame] = []
    deadline = time.monotonic() + max_s
    last = time.monotonic()
    while time.monotonic() < deadline:
        try:
            data, _ = sock.recvfrom(2048)
        except TimeoutError:
            if frames and time.monotonic() - last >= idle_s:
                break
            continue
        last = time.monotonic()
        frames.append(decode_frame(data))
    return frames


def run_self_test() -> dict[str, Any]:
    receiver = _loopback_receiver()
    port = receiver.getsockname()[1]
    result: dict[str, Any] = {"port": port}
    sink = BodySpeakerTtsSink("127.0.0.1", port, frame_ms=2.0, lead_frames=3)
    try:
        sink.speak("こんにちは", language="ja", duration_s=0.4, decision_id="self-test-1")
        sink.wait(timeout_s=5.0)
        sink.poll()
        frames = _collect(receiver)
        types = [f.type for f in frames]
        pcm_seqs = [f.seq for f in frames if f.type == TYPE_PCM]
        result["complete"] = {
            "frames": len(frames),
            "start": types.count(TYPE_START),
            "pcm": types.count(TYPE_PCM),
            "end": types.count(TYPE_END),
            "stop": types.count(TYPE_STOP),
            "seq_in_order": pcm_seqs == list(range(len(pcm_seqs))),
        }
        ok_complete = (
            types[:1] == [TYPE_START]
            and types[-1:] == [TYPE_END]
            and len(pcm_seqs) == 20
            and result["complete"]["seq_in_order"]
        )

        sink.speak("途中で止める発話です", language="ja", duration_s=2.0, decision_id="self-test-2")
        time.sleep(0.03)
        cancelled = sink.cancel("self-test barge-in")
        frames2 = _collect(receiver)
        types2 = [f.type for f in frames2]
        result["barge_in"] = {
            "cancelled": cancelled,
            "pcm": types2.count(TYPE_PCM),
            "stop": types2.count(TYPE_STOP),
            "end": types2.count(TYPE_END),
        }
        ok_barge = cancelled and types2.count(TYPE_STOP) >= 1 and types2.count(TYPE_END) == 0
        result["stats"] = sink.summary()
    finally:
        sink.close()
        receiver.close()
    result["ok"] = bool(ok_complete and ok_barge)
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--self-test", action="store_true", help="loopback UDP self-test on 127.0.0.1")
    parser.add_argument("--send-wav", type=Path, help="stream this 16 kHz mono 16-bit WAV once")
    parser.add_argument("--host", default="127.0.0.1", help="body speaker host (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"body speaker UDP port (default {DEFAULT_PORT})")
    parser.add_argument("--utterance-id", type=int, default=1)
    parser.add_argument("--no-realtime", action="store_true", help="send as fast as possible")
    parser.add_argument("--dump-frames", action="store_true", help="print decoded frames of --send-wav instead of sending")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.self_test:
        result = run_self_test()
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result["ok"] else 1
    if args.send_wav is None:
        build_parser().print_help()
        return 2
    try:
        pcm = read_wav_pcm16_mono_16k(args.send_wav)
    except BodyTtsProtocolError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    frames = build_utterance_frames(args.utterance_id, pcm)
    if args.dump_frames:
        for datagram in frames:
            frame = decode_frame(datagram)
            print(
                f"{frame.type_name} utt={frame.utterance_id} seq={frame.seq} flags={frame.flags} bytes={len(datagram)}"
            )
        return 0
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        for datagram in frames:
            sock.sendto(datagram, (args.host, args.port))
            if not args.no_realtime and datagram[5] == TYPE_PCM:
                time.sleep(0.02)
    finally:
        sock.close()
    print(json.dumps({"sent_frames": len(frames), "samples": len(pcm) // 2, "host": args.host, "port": args.port}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
