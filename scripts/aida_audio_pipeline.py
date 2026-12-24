#!/usr/bin/env python3
"""Operator PC audio pipeline foundation: WAV/utterance source -> ASR -> server utterance ingest
-> decision -> TTS playback, with preemption and safety-stop cancellation.

Audio contract follows the XIAO ESP32S3 Sense PDM microphone format used by AIDA:
16 kHz, mono, 16-bit PCM WAV. The server has no audio ingest endpoint; it accepts
transcribed utterances only (HTTP `POST /v1/sessions/{session_id}/utterances` and the
WebSocket `{"type": "utterance"}` message, both with the `Utterance` schema in
`src/aida_server/models.py`). Speech text comes from the final `Decision`'s `tts`
(`tts.speak`) or `speech` object.

Everything here is offline and needs no paid API key.
"""

from __future__ import annotations

import argparse
import array
import json
import math
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import wave
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

EXPECTED_SAMPLE_RATE = 16000
EXPECTED_CHANNELS = 1
EXPECTED_SAMPLE_WIDTH = 2
DEFAULT_TOKEN_ENV = "AIDA_API_TOKEN"
FULL_SCALE = 32768.0
# Japanese TTS at normal rate speaks roughly this many characters per second (estimate only).
CHARS_PER_SECOND = 6.0
MIN_SPEECH_S = 0.4


class AudioInputError(ValueError):
    """A WAV file, fixture, or command line argument is invalid."""


class AsrError(RuntimeError):
    """The ASR adapter could not produce a transcript."""


class UtteranceIngestError(RuntimeError):
    """The server rejected or could not receive an utterance."""


# --------------------------------------------------------------------------- audio data


@dataclass(frozen=True)
class AudioClip:
    key: str
    samples: tuple[int, ...]
    sample_rate: int = EXPECTED_SAMPLE_RATE

    @property
    def duration_s(self) -> float:
        return len(self.samples) / float(self.sample_rate) if self.sample_rate else 0.0


@dataclass(frozen=True)
class SpeechSegment:
    start_s: float
    end_s: float

    @property
    def duration_s(self) -> float:
        return max(0.0, self.end_s - self.start_s)


@dataclass(frozen=True)
class ClipAnalysis:
    duration_s: float
    rms: float
    peak: float
    frame_rms: tuple[float, ...]
    segments: tuple[SpeechSegment, ...]
    threshold: float

    @property
    def has_speech(self) -> bool:
        return bool(self.segments)

    @property
    def speech_s(self) -> float:
        return sum(segment.duration_s for segment in self.segments)


def rms_of(samples: Sequence[int]) -> float:
    if not samples:
        return 0.0
    return math.sqrt(sum(float(s) * float(s) for s in samples) / len(samples)) / FULL_SCALE


def frame_rms_values(samples: Sequence[int], sample_rate: int, frame_ms: float = 20.0) -> list[float]:
    frame_len = max(1, int(round(sample_rate * frame_ms / 1000.0)))
    return [rms_of(samples[start : start + frame_len]) for start in range(0, len(samples), frame_len)]


def detect_speech_segments(
    frame_rms: Sequence[float],
    frame_ms: float = 20.0,
    *,
    abs_threshold: float = 0.02,
    noise_multiplier: float = 3.0,
    min_speech_ms: float = 120.0,
    merge_gap_ms: float = 200.0,
) -> tuple[list[SpeechSegment], float]:
    """Simple energy VAD.

    The threshold is the larger of `abs_threshold` and `noise_multiplier` times the
    10th-percentile frame RMS (noise floor estimate). Short bursts are dropped and
    segments separated by a short gap are merged.
    """
    if not frame_rms:
        return [], abs_threshold
    ordered = sorted(frame_rms)
    noise_floor = ordered[int(0.1 * (len(ordered) - 1))]
    threshold = max(abs_threshold, noise_multiplier * noise_floor)
    voiced = [value >= threshold for value in frame_rms]
    raw: list[list[int]] = []
    for index, flag in enumerate(voiced):
        if not flag:
            continue
        if raw and raw[-1][1] == index:
            raw[-1][1] = index + 1
        else:
            raw.append([index, index + 1])
    merged: list[list[int]] = []
    gap_frames = merge_gap_ms / frame_ms
    for start, end in raw:
        if merged and start - merged[-1][1] <= gap_frames:
            merged[-1][1] = end
        else:
            merged.append([start, end])
    min_frames = min_speech_ms / frame_ms
    segments = [
        SpeechSegment(start * frame_ms / 1000.0, end * frame_ms / 1000.0)
        for start, end in merged
        if end - start >= min_frames
    ]
    return segments, threshold


def analyze_clip(clip: AudioClip, *, frame_ms: float = 20.0, abs_threshold: float = 0.02) -> ClipAnalysis:
    frames = frame_rms_values(clip.samples, clip.sample_rate, frame_ms)
    segments, threshold = detect_speech_segments(frames, frame_ms, abs_threshold=abs_threshold)
    peak = max((abs(s) for s in clip.samples), default=0) / FULL_SCALE
    return ClipAnalysis(
        duration_s=clip.duration_s,
        rms=rms_of(clip.samples),
        peak=peak,
        frame_rms=tuple(frames),
        segments=tuple(segments),
        threshold=threshold,
    )


def read_wav_clip(
    path: Path,
    *,
    expected_rate: int = EXPECTED_SAMPLE_RATE,
    max_duration_s: float | None = 60.0,
    min_duration_s: float = 0.0,
) -> AudioClip:
    """Read a PCM WAV file and validate the XIAO PDM format (16 kHz, mono, 16-bit)."""
    try:
        with wave.open(str(path), "rb") as handle:
            channels = handle.getnchannels()
            width = handle.getsampwidth()
            rate = handle.getframerate()
            frames = handle.getnframes()
            comptype = handle.getcomptype()
            raw = handle.readframes(frames)
    except (wave.Error, EOFError) as error:
        raise AudioInputError(f"{path}: not a readable PCM WAV file ({error})") from None
    except OSError as error:
        raise AudioInputError(f"cannot read WAV {path}: {error.strerror or error}") from None
    if comptype != "NONE":
        raise AudioInputError(f"{path}: compressed WAV ({comptype}) is not supported; use PCM")
    if channels != EXPECTED_CHANNELS:
        raise AudioInputError(f"{path}: expected mono ({EXPECTED_CHANNELS} channel), got {channels}")
    if width != EXPECTED_SAMPLE_WIDTH:
        raise AudioInputError(f"{path}: expected 16-bit samples, got {width * 8}-bit")
    if rate != expected_rate:
        raise AudioInputError(f"{path}: expected {expected_rate} Hz sample rate, got {rate}")
    if len(raw) < frames * width * channels:
        raise AudioInputError(f"{path}: truncated WAV data")
    values = array.array("h")
    values.frombytes(raw[: frames * width])
    if sys.byteorder != "little":
        values.byteswap()
    clip = AudioClip(key=path.name, samples=tuple(values), sample_rate=rate)
    if clip.duration_s <= min_duration_s:
        raise AudioInputError(f"{path}: duration {clip.duration_s:.3f}s is not above {min_duration_s:.3f}s")
    if max_duration_s is not None and clip.duration_s > max_duration_s:
        raise AudioInputError(f"{path}: duration {clip.duration_s:.3f}s exceeds {max_duration_s:.3f}s")
    return clip


def synth_samples(
    duration_s: float,
    *,
    kind: str = "tone",
    amplitude: float = 0.3,
    frequency_hz: float = 220.0,
    sample_rate: int = EXPECTED_SAMPLE_RATE,
) -> tuple[int, ...]:
    count = int(round(duration_s * sample_rate))
    if kind == "silence":
        return tuple(0 for _ in range(count))
    return tuple(
        int(max(-1.0, min(1.0, amplitude * math.sin(2 * math.pi * frequency_hz * i / sample_rate))) * 32767)
        for i in range(count)
    )


def write_wav(path: Path, samples: Sequence[int], sample_rate: int = EXPECTED_SAMPLE_RATE, channels: int = 1) -> None:
    values = array.array("h", samples)
    if sys.byteorder != "little":
        values.byteswap()
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(values.tobytes())


# --------------------------------------------------------------------------- sources


@dataclass(frozen=True)
class SourceItem:
    """One utterance candidate: an audio clip and/or a scripted transcript."""

    key: str
    clip: AudioClip | None = None
    speaker_id: str | None = None
    text: str | None = None


class AudioSource(Protocol):
    def items(self) -> list[SourceItem]: ...


class WavReplaySource:
    """Replays PCM WAV files in order (validated as 16 kHz mono 16-bit)."""

    def __init__(self, paths: Iterable[Path], *, max_duration_s: float | None = 60.0) -> None:
        self.paths = [Path(p) for p in paths]
        self.max_duration_s = max_duration_s

    def items(self) -> list[SourceItem]:
        return [
            SourceItem(key=path.name, clip=read_wav_clip(path, max_duration_s=self.max_duration_s))
            for path in self.paths
        ]


class ScriptedTurnSource:
    """Deterministic turns with known speaker/text (for example a demo scenario)."""

    def __init__(self, turns: Iterable[tuple[str, str]]) -> None:
        self.turns = [(str(speaker), str(text)) for speaker, text in turns]

    def items(self) -> list[SourceItem]:
        return [
            SourceItem(key=f"turn-{index}", speaker_id=speaker, text=text)
            for index, (speaker, text) in enumerate(self.turns, start=1)
        ]


class MockAudioSource:
    """Synthesized clips (silence or tone) for deterministic offline tests."""

    def __init__(self, specs: Iterable[tuple[str, str, float]]) -> None:
        # (key, kind, duration_s)
        self.specs = list(specs)

    def items(self) -> list[SourceItem]:
        return [
            SourceItem(key=key, clip=AudioClip(key=key, samples=synth_samples(duration, kind=kind)))
            for key, kind, duration in self.specs
        ]


# --------------------------------------------------------------------------- ASR


@dataclass(frozen=True)
class Transcript:
    speaker_id: str
    text: str
    confidence: float = 1.0
    is_final: bool = True

    def to_utterance_payload(self) -> dict[str, Any]:
        """Payload matching `Utterance` in src/aida_server/models.py."""
        return {
            "speaker_id": self.speaker_id,
            "text": self.text,
            "confidence": self.confidence,
            "is_final": self.is_final,
        }


def load_fixture(path: Path) -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(Path(path).read_text())
    except OSError as error:
        raise AudioInputError(f"cannot read fixture {path}: {error.strerror or error}") from None
    except json.JSONDecodeError as error:
        raise AudioInputError(f"invalid fixture JSON {path}: {error.msg}") from None
    if isinstance(data, dict) and isinstance(data.get("transcripts"), dict):
        data = data["transcripts"]
    if not isinstance(data, dict):
        raise AudioInputError("fixture must be an object mapping clip key to {speaker_id, text}")
    fixture: dict[str, dict[str, Any]] = {}
    for key, value in data.items():
        if not isinstance(value, dict) or not isinstance(value.get("text"), str):
            raise AudioInputError(f"fixture entry {key!r} must be an object with a text string")
        fixture[str(key)] = dict(value)
    return fixture


class MockAsrAdapter:
    """Deterministic ASR: scripted text on the item, else fixture lookup by key / stem."""

    def __init__(self, fixture: Mapping[str, Mapping[str, Any]] | None = None, *, default_speaker: str = "a") -> None:
        self.fixture = dict(fixture or {})
        self.default_speaker = default_speaker

    def _lookup(self, key: str) -> Mapping[str, Any] | None:
        for candidate in (key, Path(key).stem):
            if candidate in self.fixture:
                return self.fixture[candidate]
        return None

    def transcribe(self, item: SourceItem) -> Transcript:
        entry = self._lookup(item.key)
        if item.text is not None:
            speaker = item.speaker_id or (str(entry.get("speaker_id")) if entry and entry.get("speaker_id") else None)
            return Transcript(speaker or self.default_speaker, item.text)
        if entry is None:
            raise AsrError(f"no transcript for {item.key!r} in the ASR fixture")
        speaker = item.speaker_id or str(entry.get("speaker_id") or self.default_speaker)
        confidence = entry.get("confidence", 1.0)
        return Transcript(speaker, str(entry["text"]), float(confidence))


# --------------------------------------------------------------------------- utterance ingest


class UtteranceIngest(Protocol):
    def ingest(self, transcript: Transcript) -> dict[str, Any]: ...


class NullUtteranceIngest:
    def __init__(self) -> None:
        self.received: list[dict[str, Any]] = []

    def ingest(self, transcript: Transcript) -> dict[str, Any]:
        payload = transcript.to_utterance_payload()
        self.received.append(payload)
        return {"keywords": []}


class HttpUtteranceIngest:
    """POST /v1/sessions/{session_id}/utterances with the operator bearer token from an env var."""

    def __init__(
        self,
        base_url: str,
        session_id: str,
        *,
        token_env: str = DEFAULT_TOKEN_ENV,
        timeout_s: float = 10.0,
    ) -> None:
        self.url = f"{base_url.rstrip('/')}/v1/sessions/{session_id}/utterances"
        self.token_env = token_env
        self.timeout_s = timeout_s

    def ingest(self, transcript: Transcript) -> dict[str, Any]:
        token = os.environ.get(self.token_env, "").strip()
        if not token:
            raise UtteranceIngestError(f"operator token environment variable {self.token_env} is not set")
        request = urllib.request.Request(
            self.url,
            data=json.dumps(transcript.to_utterance_payload(), ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_s) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            raise UtteranceIngestError(f"utterance ingest failed with HTTP {error.code}") from None
        except (urllib.error.URLError, OSError, ValueError) as error:
            raise UtteranceIngestError(f"utterance ingest failed: {type(error).__name__}") from None


class InProcessUtteranceIngest:
    """Utterance ingest into the in-process AIDA decision API (fastapi TestClient)."""

    def __init__(self, client: Any, session_id: str, headers: Mapping[str, str]) -> None:
        self.client = client
        self.session_id = session_id
        self.headers = dict(headers)

    def ingest(self, transcript: Transcript) -> dict[str, Any]:
        response = self.client.post(
            f"/v1/sessions/{self.session_id}/utterances",
            json=transcript.to_utterance_payload(),
            headers=self.headers,
        )
        if response.status_code >= 400:
            raise UtteranceIngestError(f"utterance ingest failed with HTTP {response.status_code}")
        return response.json()


# --------------------------------------------------------------------------- decision speech


def _decision_body(item: object) -> dict[str, Any] | None:
    if isinstance(item, list):
        for message in reversed(item):
            body = _decision_body(message)
            if body is not None:
                return body
        return None
    if not isinstance(item, dict):
        return None
    if isinstance(item.get("messages"), list):
        return _decision_body(item["messages"])
    if item.get("type") == "decision.reaction":
        return None
    if item.get("type") == "decision" and isinstance(item.get("decision"), dict):
        return dict(item["decision"])
    if item.get("type") is None and ("mode" in item or "tts" in item or "speech" in item):
        return dict(item)
    return None


def extract_tts_command(item: object) -> dict[str, Any] | None:
    """Return the `tts.speak` command (or a speech-derived equivalent) of a final decision."""
    decision = _decision_body(item)
    if decision is None:
        return None
    tts = decision.get("tts")
    if isinstance(tts, dict) and isinstance(tts.get("text"), str) and tts["text"].strip():
        return dict(tts)
    speech = decision.get("speech")
    if isinstance(speech, dict) and isinstance(speech.get("text"), str) and speech["text"].strip():
        return {
            "type": "tts.speak",
            "text": speech["text"],
            "voice": {"volume": "normal", "rate": float(speech.get("rate", 1.0) or 1.0)},
            "target_participant_id": speech.get("target_participant_id"),
        }
    return None


def decision_id_of(item: object) -> str | None:
    if isinstance(item, list):
        for message in item:
            found = decision_id_of(message)
            if found:
                return found
        return None
    if not isinstance(item, dict):
        return None
    for key in ("decision", "reaction"):
        body = item.get(key)
        if isinstance(body, dict) and isinstance(body.get("decision_id"), str):
            return body["decision_id"]
    value = item.get("decision_id")
    return value if isinstance(value, str) else None


def estimate_speech_duration_s(text: str, rate: float = 1.0) -> float:
    rate = rate if rate and rate > 0 else 1.0
    return max(MIN_SPEECH_S, len(text.strip()) / (CHARS_PER_SECOND * rate))


# --------------------------------------------------------------------------- TTS sinks


@dataclass
class TtsPlayback:
    text: str
    language: str
    duration_s: float
    decision_id: str | None
    started_at: float


class TtsSink(Protocol):
    name: str

    def speak(self, text: str, *, language: str, duration_s: float, decision_id: str | None) -> None: ...
    def is_active(self) -> bool: ...
    def cancel(self, reason: str) -> bool: ...
    def poll(self) -> bool: ...
    def close(self) -> None: ...


class NullTtsSink:
    name = "none"

    def speak(self, text: str, *, language: str, duration_s: float, decision_id: str | None) -> None:
        return None

    def is_active(self) -> bool:
        return False

    def cancel(self, reason: str) -> bool:
        return False

    def poll(self) -> bool:
        return False

    def close(self) -> None:
        return None


@dataclass
class TtsEvent:
    kind: str  # speak | complete | cancel
    text: str
    language: str
    duration_s: float
    decision_id: str | None
    reason: str = ""


class MockTtsSink:
    """Records spoken text and completion/cancel events on an injectable clock."""

    name = "mock"

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self.events: list[TtsEvent] = []
        self.current: TtsPlayback | None = None

    def speak(self, text: str, *, language: str, duration_s: float, decision_id: str | None) -> None:
        self.poll()
        if self.current is not None:
            self.cancel("replaced by new speech")
        self.current = TtsPlayback(text, language, duration_s, decision_id, self.clock())
        self.events.append(TtsEvent("speak", text, language, duration_s, decision_id))

    def poll(self) -> bool:
        """Mark playback complete when its estimated duration has elapsed. Returns True if completed."""
        if self.current is None:
            return False
        if self.clock() - self.current.started_at + 1e-9 >= self.current.duration_s:
            current = self.current
            self.current = None
            self.events.append(
                TtsEvent("complete", current.text, current.language, current.duration_s, current.decision_id)
            )
            return True
        return False

    def is_active(self) -> bool:
        self.poll()
        return self.current is not None

    def cancel(self, reason: str) -> bool:
        self.poll()
        if self.current is None:
            return False
        current = self.current
        self.current = None
        self.events.append(
            TtsEvent("cancel", current.text, current.language, current.duration_s, current.decision_id, reason)
        )
        return True

    def close(self) -> None:
        self.cancel("pipeline closed")

    @property
    def spoken(self) -> list[str]:
        return [event.text for event in self.events if event.kind == "speak"]


class CommandTtsSink:
    """Runs a local TTS command (e.g. `espeak-ng -v ja`) with the text as the last argument.

    Arguments are passed as a list (never `shell=True`). `cancel` terminates the process.
    """

    name = "command"

    def __init__(self, command: Sequence[str]) -> None:
        if not command:
            raise AudioInputError("TTS command must not be empty")
        self.command = list(command)
        self.process: subprocess.Popen[bytes] | None = None
        self.cancelled = 0

    def speak(self, text: str, *, language: str, duration_s: float, decision_id: str | None) -> None:
        self.cancel("replaced by new speech")
        executable = shutil.which(self.command[0])
        if executable is None:
            raise AudioInputError(f"TTS command {self.command[0]!r} not found")
        self.process = subprocess.Popen(  # noqa: S603 - argument list, no shell
            [executable, *self.command[1:], text],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def poll(self) -> bool:
        if self.process is not None and self.process.poll() is not None:
            self.process = None
            return True
        return False

    def is_active(self) -> bool:
        self.poll()
        return self.process is not None

    def cancel(self, reason: str) -> bool:
        if self.process is None:
            return False
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=1.0)
            self.cancelled += 1
            self.process = None
            return True
        self.process = None
        return False

    def close(self) -> None:
        self.cancel("pipeline closed")


def _import_script_module(name: str) -> Any:
    try:
        return __import__(f"scripts.{name}", fromlist=[name])
    except ImportError:  # run directly as `python scripts/aida_audio_pipeline.py`
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        return __import__(name)


def make_tts_sink(
    mode: str,
    *,
    command: Sequence[str] | None = None,
    clock: Callable[[], float] = time.monotonic,
    body_tts: Mapping[str, Any] | None = None,
    synthesizer: Any | None = None,
):
    if mode == "none":
        return NullTtsSink()
    if mode == "mock":
        return MockTtsSink(clock)
    if mode == "command":
        return CommandTtsSink(command or ["espeak-ng", "-v", "ja"])
    if mode == "body-udp":
        # Imported lazily so mock/command modes do not depend on the body sink module.
        BodySpeakerTtsSink = _import_script_module("aida_body_speaker_sink").BodySpeakerTtsSink

        options = dict(body_tts or {})
        if synthesizer is not None:
            options["synthesizer"] = synthesizer
        return BodySpeakerTtsSink(clock=clock, **options)
    raise AudioInputError(f"unknown TTS mode {mode!r}")


# --------------------------------------------------------------------------- controller


class TtsController:
    """Dispatches decision speech to a sink and cancels it on preemption or safety events.

    Rules:
    - A `decision.reaction` cancels speech that belongs to a different decision (preemption).
    - A final decision speaks its `tts`/`speech` text unless the robot is bound-latched.
    - A safety STOP cancels active speech.
    - A `bound=1` latch cancels active speech and blocks new speech until `bound=0` is observed.
    """

    def __init__(
        self,
        sink: Any,
        log: Callable[..., None] | None = None,
        *,
        language: str = "ja",
    ) -> None:
        self.sink = sink
        self.log = log or (lambda *args, **kwargs: None)
        self.language = language
        self.speaking_decision_id: str | None = None
        self.bound_latched = False
        self.spoken = 0
        self.cancelled = 0
        self.suppressed = 0

    def _cancel_active(self, reason: str) -> bool:
        if not self.sink.is_active():
            return False
        if self.sink.cancel(reason):
            self.cancelled += 1
            self.log("tts", f"tts cancel: {reason}", reason=reason, decision_id=self.speaking_decision_id)
            return True
        return False

    def on_reaction(self, decision_id: str | None) -> None:
        if self.sink.is_active() and self.speaking_decision_id != decision_id:
            self._cancel_active(f"preempted by decision.reaction {decision_id}")

    def on_decision(self, item: object) -> bool:
        command = extract_tts_command(item)
        decision_id = decision_id_of(item)
        if command is None:
            return False
        if self.bound_latched:
            self.suppressed += 1
            self.log("tts", "tts suppressed: bound=1 latch is active", decision_id=decision_id)
            return False
        if self.sink.is_active() and self.speaking_decision_id != decision_id:
            self._cancel_active(f"preempted by decision {decision_id}")
        voice = command.get("voice") if isinstance(command.get("voice"), dict) else {}
        rate = float(voice.get("rate", 1.0) or 1.0)
        text = str(command["text"])
        duration = estimate_speech_duration_s(text, rate)
        language = str(command.get("language") or self.language)
        self.sink.speak(text, language=language, duration_s=duration, decision_id=decision_id)
        self.speaking_decision_id = decision_id
        self.spoken += 1
        self.log(
            "tts",
            f"tts speak [{self.sink.name}] lang={language} est={duration:.2f}s decision_id={decision_id}: {text}",
            text=text,
            language=language,
            duration_s=round(duration, 3),
            decision_id=decision_id,
            sink=self.sink.name,
        )
        return True

    def on_safety_stop(self, reason: str) -> None:
        self._cancel_active(f"safety stop: {reason}")

    def on_bound(self, latched: bool | None) -> None:
        if latched is True:
            if not self.bound_latched:
                self.bound_latched = True
                self._cancel_active("bound=1 latch")
        elif latched is False:
            self.bound_latched = False

    def finish(self) -> None:
        self.sink.close()

    def summary(self) -> str:
        return (
            f"tts summary: sink={self.sink.name} spoken={self.spoken} cancelled={self.cancelled} "
            f"suppressed={self.suppressed} bound_latched={1 if self.bound_latched else 0}"
        )


# --------------------------------------------------------------------------- pipeline


@dataclass
class PipelineResult:
    transcripts: list[Transcript] = field(default_factory=list)
    analyses: list[tuple[str, ClipAnalysis]] = field(default_factory=list)
    decisions: list[Any] = field(default_factory=list)
    skipped_silence: list[str] = field(default_factory=list)


def run_pipeline(
    source: AudioSource,
    asr: Any,
    ingest: Any,
    *,
    decide: Callable[[], Any] | None = None,
    tts: TtsController | None = None,
    log: Callable[..., None] | None = None,
    skip_silence: bool = True,
) -> PipelineResult:
    """source -> (VAD) -> ASR -> utterance ingest -> optional decision -> optional TTS."""
    log = log or (lambda *args, **kwargs: None)
    result = PipelineResult()
    for item in source.items():
        if item.clip is not None:
            analysis = analyze_clip(item.clip)
            result.analyses.append((item.key, analysis))
            log(
                "audio",
                f"audio {item.key}: duration={analysis.duration_s:.2f}s rms={analysis.rms:.4f} "
                f"speech_segments={len(analysis.segments)} speech={analysis.speech_s:.2f}s",
            )
            if skip_silence and not analysis.has_speech and item.text is None:
                result.skipped_silence.append(item.key)
                log("audio", f"audio {item.key}: no speech detected; skipped")
                continue
        transcript = asr.transcribe(item)
        result.transcripts.append(transcript)
        response = ingest.ingest(transcript)
        keywords = response.get("keywords", []) if isinstance(response, dict) else []
        log("utterance", f"utterance {transcript.speaker_id}: {transcript.text} keywords={keywords}")
        if decide is not None:
            decision = decide()
            result.decisions.append(decision)
            if tts is not None:
                tts.on_decision(decision)
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--wav", type=Path, action="append", default=[], help="PCM WAV (16 kHz mono 16-bit), repeatable")
    parser.add_argument("--fixture", type=Path, help="JSON mapping WAV file name/stem to {speaker_id, text}")
    parser.add_argument("--turn", action="append", default=[], help="scripted 'speaker_id:text', repeatable")
    parser.add_argument("--tts-mode", choices=("none", "mock", "command", "body-udp"), default="mock")
    parser.add_argument("--tts-command", nargs="+", help="local TTS command for --tts-mode command (text appended)")
    parser.add_argument("--body-tts-host", default="127.0.0.1", help="--tts-mode body-udp: body speaker host")
    parser.add_argument("--body-tts-port", type=int, default=47010, help="--tts-mode body-udp: body speaker UDP port")
    parser.add_argument(
        "--body-tts-wav-dir",
        type=Path,
        help="--tts-mode body-udp: directory of synthesized 16 kHz mono 16-bit WAV files (<decision_id>.wav or <n>.wav)",
    )
    parser.add_argument(
        "--body-tts-synth-command",
        nargs="+",
        help="--tts-mode body-udp: local synthesis command (text appended) writing a 16 kHz mono WAV to {output}",
    )
    parser.add_argument("--server-url", help="AIDA server base URL, e.g. http://127.0.0.1:8000")
    parser.add_argument("--session-id", help="session id for --server-url")
    parser.add_argument("--token-env", default=DEFAULT_TOKEN_ENV)
    parser.add_argument("--decide", action="store_true", help="request a decision (trigger manual, force) per utterance")
    parser.add_argument("--keep-silence", action="store_true", help="do not skip WAV clips without detected speech")
    parser.add_argument("--max-duration", type=float, default=60.0)
    # Sprint 12: pluggable ASR / TTS engines (defaults keep the Sprint 7/11 behaviour).
    parser.add_argument("--asr-mode", choices=("mock", "openai", "http"), default="mock")
    parser.add_argument(
        "--asr-url",
        help="ASR endpoint: --asr-mode http (required, e.g. http://127.0.0.1:8080/inference) or openai (override)",
    )
    parser.add_argument("--asr-model", help="ASR model (openai default gpt-4o-mini-transcribe; optional for http)")
    parser.add_argument("--asr-language", default="ja", help="ASR language hint (default ja; empty disables)")
    parser.add_argument("--asr-timeout-s", type=float, default=30.0)
    parser.add_argument(
        "--asr-http-upload", choices=("multipart", "raw"), default="multipart", help="--asr-mode http upload format"
    )
    parser.add_argument(
        "--body-tts-engine",
        choices=("fallback", "voicevox", "openai"),
        default="fallback",
        help="--tts-mode body-udp: synthesis engine after WAV dir / synth command (default fallback = tone)",
    )
    parser.add_argument("--voicevox-url", default="http://127.0.0.1:50021")
    parser.add_argument("--voicevox-speaker", type=int, default=3)
    parser.add_argument("--openai-tts-url", default="https://api.openai.com/v1/audio/speech")
    parser.add_argument("--openai-tts-model", default="gpt-4o-mini-tts")
    parser.add_argument("--openai-tts-voice", default="alloy")
    parser.add_argument("--openai-tts-format", choices=("wav", "pcm"), default="wav")
    parser.add_argument("--tts-timeout-s", type=float, default=30.0)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    def log(_kind: str, message: str, **_data: Any) -> None:
        print(message)

    try:
        items: list[SourceItem] = []
        if args.wav:
            items.extend(WavReplaySource(args.wav, max_duration_s=args.max_duration).items())
        for index, raw in enumerate(args.turn, start=1):
            speaker, sep, text = raw.partition(":")
            if not sep or not speaker.strip() or not text.strip():
                raise AudioInputError(f"--turn must be 'speaker_id:text', got {raw!r}")
            items.append(SourceItem(key=f"turn-{index}", speaker_id=speaker.strip(), text=text.strip()))
        if not items:
            raise AudioInputError("provide at least one --wav or --turn")
        fixture = load_fixture(args.fixture) if args.fixture else {}
        if args.asr_mode == "mock":
            if args.wav and not fixture:
                raise AudioInputError("--wav requires --fixture (MockAsrAdapter transcript mapping)")
            asr = MockAsrAdapter(fixture)
        else:
            asr_adapters = _import_script_module("aida_asr_adapters")
            asr = asr_adapters.make_asr_adapter(
                args.asr_mode,
                fixture=fixture,
                url=args.asr_url,
                model=args.asr_model,
                language=args.asr_language or None,
                timeout_s=args.asr_timeout_s,
                upload=args.asr_http_upload,
            )
        if args.asr_timeout_s <= 0 or args.tts_timeout_s <= 0:
            raise AudioInputError("--asr-timeout-s and --tts-timeout-s must be positive")
        synthesizer = None
        if args.body_tts_engine != "fallback":
            if args.tts_mode != "body-udp":
                raise AudioInputError("--body-tts-engine voicevox/openai requires --tts-mode body-udp")
            tts_synth = _import_script_module("aida_tts_synthesizers")
            try:
                synthesizer = tts_synth.make_tts_synthesizer(
                    args.body_tts_engine,
                    voicevox_url=args.voicevox_url,
                    voicevox_speaker=args.voicevox_speaker,
                    openai_url=args.openai_tts_url,
                    openai_model=args.openai_tts_model,
                    openai_voice=args.openai_tts_voice,
                    openai_response_format=args.openai_tts_format,
                    timeout_s=args.tts_timeout_s,
                )
            except tts_synth.TtsSynthesisError as error:
                raise AudioInputError(str(error)) from None

        class _Source:
            def items(self) -> list[SourceItem]:
                return items

        body_tts = None
        if args.tts_mode == "body-udp":
            body_tts = {
                "host": args.body_tts_host,
                "port": args.body_tts_port,
                "wav_dir": args.body_tts_wav_dir,
                "synth_command": args.body_tts_synth_command,
            }
        controller = TtsController(
            make_tts_sink(args.tts_mode, command=args.tts_command, body_tts=body_tts, synthesizer=synthesizer), log
        )
        if args.server_url:
            if not args.session_id:
                raise AudioInputError("--server-url requires --session-id")
            ingest: Any = HttpUtteranceIngest(args.server_url, args.session_id, token_env=args.token_env)
            result = run_pipeline(
                _Source(), asr, ingest, tts=controller, log=log, skip_silence=not args.keep_silence
            )
        elif args.decide:
            import secrets

            from fastapi.testclient import TestClient

            from aida_server.api import create_app

            token = secrets.token_urlsafe(24)
            headers = {"Authorization": f"Bearer {token}"}
            with TestClient(create_app(api_token=token)) as client:
                created = client.post(
                    "/v1/sessions",
                    json={"participants": [{"participant_id": "a", "display_name": "A"}, {"participant_id": "b", "display_name": "B"}]},
                    headers=headers,
                )
                session_id = created.json()["session_id"]
                ingest = InProcessUtteranceIngest(client, session_id, headers)

                def decide() -> Any:
                    return client.post(
                        f"/v1/sessions/{session_id}/decision",
                        json={"trigger": "manual", "force": True},
                        headers=headers,
                    ).json()

                result = run_pipeline(
                    _Source(),
                    asr,
                    ingest,
                    decide=decide,
                    tts=controller,
                    log=log,
                    skip_silence=not args.keep_silence,
                )
        else:
            result = run_pipeline(
                _Source(), asr, NullUtteranceIngest(), tts=None, log=log, skip_silence=not args.keep_silence
            )
        controller.finish()
        log(
            "summary",
            f"audio summary: items={len(items)} transcripts={len(result.transcripts)} "
            f"skipped_silence={len(result.skipped_silence)} decisions={len(result.decisions)}",
        )
        log("summary", controller.summary())
        return 0
    except (AudioInputError, AsrError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except UtteranceIngestError as error:
        print(f"error: {error}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
