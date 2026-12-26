#!/usr/bin/env python3
"""Offline localhost end-to-end harness for the AIDA audio / conversation stack.

No external network and no hardware are used. The harness:

1. starts a mock HTTP ASR server and a mock VOICEVOX engine on 127.0.0.1 (ephemeral ports);
2. streams simulated head PDM audio (Sprint 8 frame format, magic ``AIDA``) over UDP
   into the Sprint 8 receiver;
3. runs energy VAD -> HttpJsonAsrEngine -> in-process host conversation server
   (utterance ingest + decision) -> TtsController -> VoicevoxTtsSynthesizer ->
   BodySpeakerTtsSink, which emits ``ATTS`` UDP frames;
4. captures the ATTS frames on localhost, checks framing in Python and replays them
   through the compiled C++ body decoder (firmware/body/build/tts_audio_decode);
5. runs a second turn where the participant barges in while the robot speaks, and
   checks STOP emission and cancellation of the interrupted utterance.

It prints one JSON summary and exits 0 on pass, 1 on failure.

    python scripts/aida_demo_e2e_harness.py
"""

from __future__ import annotations

import argparse
import array
import io
import json
import math
import os
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
import wave
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
for _path in (str(ROOT), str(SCRIPTS)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import aida_asr_adapters as asr_adapters  # noqa: E402
import aida_audio_pipeline as pipeline  # noqa: E402
import aida_body_speaker_sink as body_sink  # noqa: E402
import aida_head_audio_receiver as head_audio  # noqa: E402
import aida_tts_synthesizers as tts_synth  # noqa: E402

SAMPLE_RATE = 16000
MOCK_VOICEVOX_RATE = 24000  # exercise resampling in the synthesizer
CPP_TOOL = ROOT / "firmware" / "body" / "build" / "tts_audio_decode"


class HarnessError(RuntimeError):
    pass


def check(condition: Any, message: str) -> None:
    if not condition:
        raise HarnessError(message)


# --------------------------------------------------------------------------- mock servers


class _QuietHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - stdlib signature
        return

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length", "0") or 0)
        return self.rfile.read(length) if length > 0 else b""


def extract_multipart_file(body: bytes, content_type: str) -> bytes | None:
    """Return the bytes of the multipart part named ``file``."""
    marker = "boundary="
    if marker not in content_type:
        return None
    boundary = content_type.split(marker, 1)[1].strip().strip('"').encode()
    for part in body.split(b"--" + boundary):
        head, sep, data = part.partition(b"\r\n\r\n")
        if sep and b'name="file"' in head:
            return data[: -2] if data.endswith(b"\r\n") else data
    return None


def wav_duration_and_format(data: bytes) -> tuple[float, int, int, int]:
    with wave.open(io.BytesIO(data), "rb") as handle:
        frames = handle.getnframes()
        rate = handle.getframerate()
        return frames / float(rate or 1), rate, handle.getnchannels(), handle.getsampwidth()


@dataclass
class MockAsrState:
    transcripts: list[str]
    requests: list[dict[str, Any]] = field(default_factory=list)


def make_mock_asr_handler(state: MockAsrState) -> type[BaseHTTPRequestHandler]:
    class Handler(_QuietHandler):
        def do_POST(self) -> None:  # noqa: N802 - stdlib name
            body = self._read_body()
            content_type = self.headers.get("Content-Type", "")
            wav = extract_multipart_file(body, content_type) if "multipart" in content_type else body
            record: dict[str, Any] = {"path": self.path, "multipart": "multipart" in content_type}
            try:
                duration, rate, channels, width = wav_duration_and_format(wav or b"")
                record.update(duration_s=round(duration, 3), sample_rate=rate, channels=channels, sample_width=width)
            except (wave.Error, EOFError):
                self._send(400, b'{"error":"bad wav"}', "application/json")
                return
            index = len(state.requests)
            state.requests.append(record)
            text = state.transcripts[min(index, len(state.transcripts) - 1)]
            self._send(200, json.dumps({"text": text}, ensure_ascii=False).encode(), "application/json")

    return Handler


def tone_wav(duration_s: float, rate: int, *, frequency_hz: float = 330.0, amplitude: float = 0.3, channels: int = 1) -> bytes:
    count = max(1, int(round(duration_s * rate)))
    values = array.array("h")
    for i in range(count):
        sample = int(amplitude * 32767 * math.sin(2 * math.pi * frequency_hz * i / rate))
        values.extend([sample] * channels)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(values.tobytes())
    return buffer.getvalue()


@dataclass
class MockVoicevoxState:
    audio_queries: list[dict[str, Any]] = field(default_factory=list)
    syntheses: list[dict[str, Any]] = field(default_factory=list)
    seconds_per_char: float = 0.15


def make_mock_voicevox_handler(state: MockVoicevoxState) -> type[BaseHTTPRequestHandler]:
    class Handler(_QuietHandler):
        def do_POST(self) -> None:  # noqa: N802 - stdlib name
            parsed = urllib.parse.urlsplit(self.path)
            params = urllib.parse.parse_qs(parsed.query)
            body = self._read_body()
            if parsed.path == "/audio_query":
                text = params.get("text", [""])[0]
                speaker = int(params.get("speaker", ["0"])[0])
                state.audio_queries.append({"text": text, "speaker": speaker})
                query = {
                    "accent_phrases": [],
                    "speedScale": 1.0,
                    "outputSamplingRate": MOCK_VOICEVOX_RATE,
                    "outputStereo": False,
                    "_aida_mock_text": text,
                }
                self._send(200, json.dumps(query, ensure_ascii=False).encode(), "application/json")
                return
            if parsed.path == "/synthesis":
                try:
                    query = json.loads(body.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    self._send(400, b"bad query", "text/plain")
                    return
                text = str(query.get("_aida_mock_text", ""))
                rate = int(query.get("outputSamplingRate") or MOCK_VOICEVOX_RATE)
                duration = max(0.6, len(text) * state.seconds_per_char)
                # Ignore outputSamplingRate/outputStereo on purpose: return 24 kHz stereo so the
                # synthesizer's downmix + resampling path is exercised end to end.
                rate = MOCK_VOICEVOX_RATE
                state.syntheses.append(
                    {"text": text, "rate": rate, "channels": 2, "duration_s": round(duration, 3)}
                )
                self._send(200, tone_wav(duration, rate, channels=2), "audio/wav")
                return
            self._send(404, b"not found", "text/plain")

    return Handler


class LocalServer:
    def __init__(self, handler: type[BaseHTTPRequestHandler]) -> None:
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, name="aida-e2e-http", daemon=True)

    @property
    def base_url(self) -> str:
        host, port = self.server.server_address[:2]
        return f"http://{host}:{port}"

    def __enter__(self) -> LocalServer:
        self.thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5.0)


# --------------------------------------------------------------------------- UDP capture


class AttsCapture:
    """Receives ATTS datagrams on localhost and timestamps them."""

    def __init__(self) -> None:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(0.05)
        self.port = self.sock.getsockname()[1]
        self.datagrams: list[tuple[float, bytes]] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="aida-e2e-atts", daemon=True)
        self._lock = threading.Lock()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                data, _ = self.sock.recvfrom(4096)
            except TimeoutError:
                continue
            except OSError:
                break
            with self._lock:
                self.datagrams.append((time.monotonic(), data))

    def start(self) -> None:
        self._thread.start()

    def snapshot(self) -> list[tuple[float, bytes]]:
        with self._lock:
            return list(self.datagrams)

    def close(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2.0)
        self.sock.close()


def decode_all(datagrams: list[tuple[float, bytes]]) -> list[tuple[float, body_sink.BodyTtsFrame]]:
    return [(ts, body_sink.decode_frame(data)) for ts, data in datagrams]


# --------------------------------------------------------------------------- head audio


def speech_like_pcm(duration_s: float, *, frequency_hz: float = 220.0, pad_s: float = 0.3) -> bytes:
    """Silence - tone - silence, 16 kHz mono 16-bit, so the energy VAD finds one segment."""
    pad = int(pad_s * SAMPLE_RATE)
    count = int(duration_s * SAMPLE_RATE)
    samples = [0] * pad
    samples += [int(0.4 * 32767 * math.sin(2 * math.pi * frequency_hz * i / SAMPLE_RATE)) for i in range(count)]
    samples += [0] * pad
    return head_audio.pcm_from_samples(samples)


def stream_head_audio(pcm: bytes, start_seq: int = 0) -> tuple[bytes, dict[str, Any], float]:
    """Send head frames over localhost UDP into a HeadAudioReceiver. Returns (pcm, summary, elapsed_ms)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    frames = head_audio.frames_from_pcm(pcm, start_seq=start_seq)
    result: dict[str, Any] = {}

    def listen() -> None:
        result["listen"] = head_audio.listen_udp(
            head_audio.HeadAudioReceiver(), host="127.0.0.1", port=port, idle_timeout_s=2.0, overall_timeout_s=10.0
        )

    thread = threading.Thread(target=listen, daemon=True)
    began = time.monotonic()
    thread.start()
    time.sleep(0.05)  # let the receiver bind
    sent = head_audio.send_frames_udp(frames, "127.0.0.1", port)
    thread.join(timeout=12.0)
    elapsed_ms = (time.monotonic() - began) * 1000.0
    check("listen" in result, "head audio receiver did not finish")
    listen_result = result["listen"]
    receiver = listen_result.receiver
    summary = receiver.summary()
    summary["frames_sent"] = sent
    summary["stop_reason"] = listen_result.stop_reason
    return receiver.pcm_bytes(), summary, elapsed_ms


def pcm_to_clip(key: str, pcm: bytes) -> pipeline.AudioClip:
    values = array.array("h")
    values.frombytes(pcm[: len(pcm) - (len(pcm) % 2)])
    if sys.byteorder != "little":
        values.byteswap()
    return pipeline.AudioClip(key=key, samples=tuple(values), sample_rate=SAMPLE_RATE)


# --------------------------------------------------------------------------- C++ decoder


def ensure_cpp_tool() -> tuple[Path | None, str]:
    if CPP_TOOL.is_file() and os.access(CPP_TOOL, os.X_OK):
        return CPP_TOOL, "prebuilt"
    if shutil.which("make"):
        completed = subprocess.run(
            ["make", "-C", str(ROOT / "firmware" / "body"), "tts-tool"], capture_output=True, timeout=180, check=False
        )
        if completed.returncode == 0 and CPP_TOOL.is_file():
            return CPP_TOOL, "built"
    return None, "unavailable"


def run_cpp_decoder(tool: Path, datagrams: list[tuple[float, bytes]]) -> tuple[list[int], dict[str, Any]]:
    records = bytearray()
    if datagrams:
        t0 = datagrams[0][0]
        last_ms = 0
        for ts, data in datagrams:
            now_ms = max(last_ms, int(round((ts - t0) * 1000.0)))
            last_ms = now_ms
            records += struct.pack("<IH", now_ms, len(data)) + data
        # render the tail so buffered frames drain
        for step in range(1, 60):
            records += struct.pack("<IH", last_ms + step * 20, 0)
    completed = subprocess.run([str(tool)], input=bytes(records), capture_output=True, timeout=60, check=False)
    check(completed.returncode == 0, f"C++ decoder exited with {completed.returncode}")
    pcm = completed.stdout
    samples = list(struct.unpack(f"<{len(pcm) // 2}h", pcm[: len(pcm) // 2 * 2]))
    summary = json.loads(completed.stderr.decode().strip().splitlines()[-1])
    return samples, summary


def trim_silence(samples: list[int]) -> list[int]:
    start = 0
    while start < len(samples) and samples[start] == 0:
        start += 1
    end = len(samples)
    while end > start and samples[end - 1] == 0:
        end -= 1
    return samples[start:end]


def python_validate_utterance(frames: list[body_sink.BodyTtsFrame], utterance_id: int) -> dict[str, Any]:
    """Protocol framing + PCM integrity checks in Python (always run)."""
    own = [f for f in frames if f.utterance_id == utterance_id]
    types = [f.type for f in own]
    pcm_frames = [f for f in own if f.type == body_sink.TYPE_PCM]
    seqs = [f.seq for f in pcm_frames]
    return {
        "frames": len(own),
        "start": types.count(body_sink.TYPE_START),
        "pcm": len(pcm_frames),
        "end": types.count(body_sink.TYPE_END),
        "stop": types.count(body_sink.TYPE_STOP),
        "starts_with_start": bool(types) and types[0] == body_sink.TYPE_START,
        "seq_in_order": seqs == list(range(len(seqs))),
        "pcm_bytes": sum(len(f.payload) for f in pcm_frames),
    }


# --------------------------------------------------------------------------- host conversation


class HostConversation:
    """In-process AIDA decision server (host conversation controller)."""

    def __init__(self) -> None:
        import secrets

        from fastapi.testclient import TestClient

        from aida_server.api import create_app

        token = secrets.token_urlsafe(24)
        self.headers = {"Authorization": f"Bearer {token}"}
        self._client_cm = TestClient(create_app(api_token=token))
        self.client = self._client_cm.__enter__()
        created = self.client.post(
            "/v1/sessions",
            json={"participants": [{"participant_id": "a", "display_name": "A"}, {"participant_id": "b", "display_name": "B"}]},
            headers=self.headers,
        )
        check(created.status_code < 400, f"session create failed: HTTP {created.status_code}")
        self.session_id = created.json()["session_id"]
        self.ingest = pipeline.InProcessUtteranceIngest(self.client, self.session_id, self.headers)

    def decide(self) -> Any:
        response = self.client.post(
            f"/v1/sessions/{self.session_id}/decision",
            json={"trigger": "manual", "force": True},
            headers=self.headers,
        )
        check(response.status_code < 400, f"decision failed: HTTP {response.status_code}")
        return response.json()

    def close(self) -> None:
        self._client_cm.__exit__(None, None, None)


# --------------------------------------------------------------------------- turns


def recognize_turn(
    label: str,
    pcm_in: bytes,
    asr: Any,
    host: HostConversation,
    *,
    start_seq: int,
) -> dict[str, Any]:
    t_start = time.monotonic()
    pcm, head_summary, head_ms = stream_head_audio(pcm_in, start_seq=start_seq)
    check(head_summary["frames_received"] == head_summary["frames_sent"], f"{label}: head frames lost")
    check(head_summary["crc_errors"] == 0 and head_summary["end_of_stream"], f"{label}: head stream invalid")
    clip = pcm_to_clip(label, pcm)
    t_vad = time.monotonic()
    analysis = pipeline.analyze_clip(clip)
    vad_ms = (time.monotonic() - t_vad) * 1000.0
    check(analysis.has_speech, f"{label}: VAD found no speech")
    item = pipeline.SourceItem(key=label, clip=clip, speaker_id="a")
    t_asr = time.monotonic()
    transcript = asr.transcribe(item)
    asr_ms = (time.monotonic() - t_asr) * 1000.0
    check(transcript.text, f"{label}: empty transcript")
    host.ingest.ingest(transcript)
    t_decide = time.monotonic()
    decision = host.decide()
    decide_ms = (time.monotonic() - t_decide) * 1000.0
    command = pipeline.extract_tts_command(decision)
    check(command is not None, f"{label}: decision has no speech")
    return {
        "label": label,
        "head": {
            "frames_sent": head_summary["frames_sent"],
            "frames_received": head_summary["frames_received"],
            "duration_sec": head_summary["duration_sec"],
        },
        "vad_segments": len(analysis.segments),
        "transcript": transcript.text,
        "decision_id": pipeline.decision_id_of(decision),
        "reply_text": command["text"],
        "_decision": decision,
        "_t_start": t_start,
        "latency_ms": {
            "head_stream": round(head_ms, 1),
            "vad": round(vad_ms, 2),
            "asr": round(asr_ms, 1),
            "decision": round(decide_ms, 1),
        },
    }


def run_harness(*, keep_going_on_cpp_missing: bool = True) -> dict[str, Any]:
    summary: dict[str, Any] = {"ok": False, "offline": True, "turns": []}
    asr_state = MockAsrState(transcripts=["はじめまして、コーヒーが好きです。", "すみません、ちょっと待ってください。"])
    vv_state = MockVoicevoxState()
    capture = AttsCapture()
    host: HostConversation | None = None
    sink: Any = None
    try:
        tool, tool_origin = ensure_cpp_tool()
        summary["cpp_decoder"] = tool_origin
        if tool is None and not keep_going_on_cpp_missing:
            raise HarnessError("C++ tts_audio_decode tool unavailable")
        capture.start()
        with LocalServer(make_mock_asr_handler(asr_state)) as asr_server, LocalServer(
            make_mock_voicevox_handler(vv_state)
        ) as vv_server:
            summary["mock_servers"] = {"asr": asr_server.base_url, "voicevox": vv_server.base_url}
            asr = asr_adapters.HttpJsonAsrEngine(f"{asr_server.base_url}/inference", language="ja", timeout_s=10.0)
            synthesizer = tts_synth.VoicevoxTtsSynthesizer(vv_server.base_url, speaker=3, timeout_s=10.0)
            host = HostConversation()
            sink = body_sink.BodySpeakerTtsSink("127.0.0.1", capture.port, synthesizer=synthesizer)
            controller = pipeline.TtsController(sink)

            # ---- turn 1: normal turn -------------------------------------------
            turn1 = recognize_turn("turn-1", speech_like_pcm(1.2), asr, host, start_seq=0)
            before = len(capture.snapshot())
            t_speak = time.monotonic()
            check(controller.on_decision(turn1.pop("_decision")), "turn-1: speech not dispatched")
            sink.wait(timeout_s=20.0)
            controller.sink.poll()
            time.sleep(0.15)
            captured = capture.snapshot()
            turn1_packets = captured[before:]
            check(turn1_packets, "turn-1: no ATTS packets captured")
            decoded = decode_all(turn1_packets)
            frames = [f for _, f in decoded]
            utt1 = frames[0].utterance_id
            py1 = python_validate_utterance(frames, utt1)
            speak_event = next(e for e in sink.events if e["kind"] == "speak" and e["utterance_id"] == utt1)
            check(speak_event["source"] == "synthesizer:voicevox", f"turn-1: audio source {speak_event['source']}")
            check(py1["starts_with_start"] and py1["end"] == 1 and py1["stop"] == 0, f"turn-1: bad framing {py1}")
            check(py1["seq_in_order"], "turn-1: PCM seq not in order")
            sent_pcm = b"".join(f.payload for f in frames if f.type == body_sink.TYPE_PCM)
            check(len(sent_pcm) == py1["pcm_bytes"] and len(sent_pcm) > 0, "turn-1: empty PCM")
            expected_samples = int(round(speak_event["duration_s"] * SAMPLE_RATE))
            check(abs(len(sent_pcm) // 2 - expected_samples) <= 1, "turn-1: PCM length mismatch")
            synth1 = vv_state.syntheses[-1]
            check(
                abs(len(sent_pcm) / 2 / SAMPLE_RATE - synth1["duration_s"]) < 0.01,
                "turn-1: resampled duration does not match synthesized duration",
            )
            turn1["utterance_id"] = utt1
            turn1["audio_source"] = speak_event["source"]
            turn1["atts"] = py1
            turn1["latency_ms"]["tts_dispatch_to_first_packet"] = round((turn1_packets[0][0] - t_speak) * 1000.0, 1)
            turn1["latency_ms"]["input_to_first_packet"] = round(
                (turn1_packets[0][0] - turn1.pop("_t_start")) * 1000.0, 1
            )
            if tool is not None:
                rendered, cpp1 = run_cpp_decoder(tool, turn1_packets)
                expected = list(struct.unpack(f"<{len(sent_pcm) // 2}h", sent_pcm))
                check(cpp1["decode_errors"] == 0 and cpp1["crc_errors"] == 0, f"turn-1: C++ decode errors {cpp1}")
                check(cpp1["utterances_started"] == 1 and cpp1["utterances_completed"] == 1, "turn-1: C++ not completed")
                check(trim_silence(rendered) == trim_silence(expected), "turn-1: C++ rendered PCM differs")
                turn1["cpp"] = {
                    k: cpp1[k]
                    for k in ("frames_received", "decode_errors", "utterances_completed", "pcm_frames_played")
                }
                turn1["cpp"]["pcm_matches"] = True
            summary["turns"].append(turn1)

            # ---- turn 2: barge-in ------------------------------------------------
            turn2 = recognize_turn("turn-2", speech_like_pcm(1.0, frequency_hz=260.0), asr, host, start_seq=1000)
            before = len(capture.snapshot())
            check(controller.on_decision(turn2.pop("_decision")), "turn-2: speech not dispatched")
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                new = capture.snapshot()[before:]
                if sum(1 for _, d in new if body_sink.decode_frame(d).type == body_sink.TYPE_PCM) >= 5:
                    break
                time.sleep(0.01)
            # The participant starts talking while the robot is speaking.
            barge_pcm, barge_head, _ = stream_head_audio(speech_like_pcm(0.5, frequency_hz=300.0), start_seq=2000)
            barge_analysis = pipeline.analyze_clip(pcm_to_clip("barge-in", barge_pcm))
            check(barge_analysis.has_speech, "barge-in: VAD found no speech")
            check(sink.is_active(), "turn-2: reply finished before barge-in could interrupt")
            t_barge = time.monotonic()
            cancelled = controller._cancel_active("barge-in: participant started speaking")
            time.sleep(0.2)
            check(cancelled, "turn-2: cancel did not interrupt active speech")
            check(not sink.is_active(), "turn-2: sink still active after cancel")
            turn2_packets = capture.snapshot()[before:]
            decoded2 = decode_all(turn2_packets)
            frames2 = [f for _, f in decoded2]
            utt2 = frames2[0].utterance_id
            py2 = python_validate_utterance(frames2, utt2)
            stop_frames = [(ts, f) for ts, f in decoded2 if f.type == body_sink.TYPE_STOP and f.utterance_id == utt2]
            check(py2["stop"] >= 1, "turn-2: no STOP frame emitted")
            check(all(f.flags & body_sink.FLAG_BARGE_IN for _, f in stop_frames), "turn-2: STOP without barge-in flag")
            check(py2["end"] == 0, "turn-2: interrupted utterance still sent END")
            after_stop = [f for ts, f in decoded2 if ts > stop_frames[0][0] and f.type == body_sink.TYPE_PCM]
            check(not after_stop, "turn-2: PCM sent after STOP")
            kinds = [e["kind"] for e in sink.events if e["utterance_id"] == utt2]
            check("cancel" in kinds and "complete" not in kinds, f"turn-2: sink events {kinds}")
            full_frames = int(math.ceil(next(
                e for e in sink.events if e["kind"] == "speak" and e["utterance_id"] == utt2
            )["duration_s"] * 1000.0 / 20.0))
            check(py2["pcm"] < full_frames, "turn-2: utterance was not cut short")
            turn2["utterance_id"] = utt2
            turn2["atts"] = py2
            turn2["barge_in"] = {
                "head_frames_received": barge_head["frames_received"],
                "vad_segments": len(barge_analysis.segments),
                "cancelled": cancelled,
                "stop_frames": py2["stop"],
                "pcm_frames_before_stop": py2["pcm"],
                "pcm_frames_full_utterance": full_frames,
                "stop_latency_ms": round((stop_frames[0][0] - t_barge) * 1000.0, 1),
            }
            turn2.pop("_t_start")
            if tool is not None:
                _, cpp2 = run_cpp_decoder(tool, turn2_packets)
                check(cpp2["decode_errors"] == 0, "turn-2: C++ decode errors")
                check(cpp2["utterances_interrupted"] == 1, f"turn-2: C++ did not see interruption {cpp2}")
                check(cpp2["utterances_completed"] == 0, "turn-2: C++ completed interrupted utterance")
                turn2["cpp"] = {
                    k: cpp2[k] for k in ("frames_received", "decode_errors", "utterances_interrupted", "utterances_completed")
                }
            summary["turns"].append(turn2)

            controller.finish()
            sink = None
            summary["mock_asr_requests"] = len(asr_state.requests)
            summary["mock_voicevox_syntheses"] = len(vv_state.syntheses)
            check(
                all(r["sample_rate"] == SAMPLE_RATE and r["channels"] == 1 and r["sample_width"] == 2 for r in asr_state.requests),
                "ASR upload was not 16 kHz mono 16-bit WAV",
            )
        summary["barge_in_verified"] = True
        summary["ok"] = True
    except Exception as error:  # noqa: BLE001 - report any failure as JSON
        summary["ok"] = False
        summary["error"] = f"{type(error).__name__}: {error}"
    finally:
        if sink is not None:
            sink.close()
        if host is not None:
            host.close()
        capture.close()
    turns = summary["turns"]
    summary["frames"] = {
        "atts_total": sum(t.get("atts", {}).get("frames", 0) for t in turns),
        "pcm": sum(t.get("atts", {}).get("pcm", 0) for t in turns),
        "stop": sum(t.get("atts", {}).get("stop", 0) for t in turns),
    }
    summary["latency_ms"] = {t["label"]: t["latency_ms"] for t in turns}
    return summary


def _free_tcp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _sent_commands(output: str) -> list[str]:
    commands = []
    for line in output.splitlines():
        marker = "] > "
        if marker in line:
            commands.append(line.split(marker, 1)[1].split(" (", 1)[0].strip())
    return commands



def _ends_with_rl_off_then_stop(history: list[str]) -> bool:
    """True when shutdown sent RL off then STOP.

    The UDP transport may insert its periodic STATUS keepalive between those
    two commands, so STATUS is ignored when checking the shutdown order.
    """
    lowered = [c.lower() for c in history]
    if "rl off" not in lowered:
        return False
    start = len(lowered) - 1 - lowered[::-1].index("rl off")
    tail = [c for c in lowered[start + 1 :] if c != "status"]
    return tail == ["stop"]


def run_rl_loop(*, rl_speed: float = 0.15, timeout_s: float = 90.0) -> dict[str, Any]:
    """Offline WS decision -> demo runner (--rl-mode) -> mock UDP body RL loop."""
    from scripts.aida_mock_udp_body import MockUdpBody

    result: dict[str, Any] = {"ok": False, "rl_speed": rl_speed}
    ws_port = _free_tcp_port()
    replay = SCRIPTS / "demo" / "recorded_ws_decisions.json"
    server = subprocess.Popen(
        [sys.executable, str(SCRIPTS / "aida_mock_ws_server.py"), "--replay", str(replay), "--port", str(ws_port)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", ws_port), timeout=0.2):
                    break
            except OSError:
                if server.poll() is not None:
                    raise HarnessError("mock WS server exited before listening") from None
                time.sleep(0.05)
        else:
            raise HarnessError("mock WS server did not start")

        with MockUdpBody() as body:
            done = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS / "aida_demo_runner.py"),
                    "--ws-url",
                    f"ws://127.0.0.1:{ws_port}",
                    "--session-id",
                    "demo",
                    "--mode",
                    "live",
                    "--transport",
                    "udp",
                    "--body-host",
                    "127.0.0.1",
                    "--body-port",
                    str(body.port),
                    "--rl-mode",
                    "--rl-speed",
                    f"{rl_speed:g}",
                ],
                capture_output=True,
                text=True,
                timeout=timeout_s,
                check=False,
                env={**os.environ, "AIDA_API_TOKEN": os.environ.get("AIDA_API_TOKEN") or "offline-e2e"},
            )
            history = list(body.command_history)
            final = {
                "rl_mode": body.rl_mode,
                "safe_stop": body.rl_safe_stop,
                "emergency_stop": body.emergency_stop,
            }
        commands = _sent_commands(done.stdout)
        result.update(
            {
                "runner_exit": done.returncode,
                "runner_commands": commands,
                "body_commands": history,
                "body_final": final,
            }
        )
        checks = {
            "runner_exit_zero": done.returncode == 0,
            "rl_goal_sent": any(c.lower().startswith("rl goal") for c in history),
            "rl_on_sent": any(c.lower() == "rl on" for c in history),
            "no_manual_motion": not any(c.lower().split()[:1] and c.lower().split()[0] in {"vel", "action", "servo"} for c in history),
            "ends_rl_off_stop": _ends_with_rl_off_then_stop(history),
            "body_back_to_manual": final["rl_mode"] == "manual" and not final["emergency_stop"],
            "no_body_errors": "body error" not in done.stdout,
        }
        result["checks"] = checks
        result["ok"] = all(checks.values())
        if not result["ok"]:
            result["runner_tail"] = done.stdout.splitlines()[-25:]
            result["runner_stderr"] = done.stderr.splitlines()[-10:]
    except Exception as error:  # noqa: BLE001 - report as JSON
        result["ok"] = False
        result["error"] = f"{type(error).__name__}: {error}"
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--require-cpp", action="store_true", help="fail if the C++ decoder tool is unavailable")
    parser.add_argument("--pretty", action="store_true", help="pretty-print the JSON summary")
    parser.add_argument(
        "--rl-mode",
        action="store_true",
        help="also verify the WS decision -> demo runner --rl-mode -> mock UDP body RL loop",
    )
    parser.add_argument("--rl-speed", type=float, default=0.15, help="cruise speed for --rl-mode (0.15..0.20)")
    args = parser.parse_args(argv)
    summary = run_harness(keep_going_on_cpp_missing=not args.require_cpp)
    if args.rl_mode:
        if not 0.15 <= args.rl_speed <= 0.20:
            summary["rl_loop"] = {"ok": False, "error": "--rl-speed must be in 0.15..0.20"}
        else:
            summary["rl_loop"] = run_rl_loop(rl_speed=args.rl_speed)
        summary["ok"] = bool(summary["ok"]) and bool(summary["rl_loop"]["ok"])
    print(json.dumps(summary, ensure_ascii=False, indent=2 if args.pretty else None))
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
