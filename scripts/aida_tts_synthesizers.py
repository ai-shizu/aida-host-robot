#!/usr/bin/env python3
"""Pluggable Japanese TTS synthesizers for the body speaker path (stdlib only).

Each synthesizer returns 16 kHz / mono / 16-bit little-endian PCM bytes, which is
the format of the body TTS protocol (docs/body-tts-audio-protocol.md).

- ``VoicevoxTtsSynthesizer``: local VOICEVOX engine,
  ``POST /audio_query?text=...&speaker=N`` then ``POST /synthesis?speaker=N``.
- ``OpenAiTtsSynthesizer``: OpenAI-compatible ``POST /v1/audio/speech``.
  The API key is read from ``OPENAI_API_KEY`` only; never logged or echoed.

Engines that return 24 kHz or stereo audio are converted with
``wav_to_pcm16_mono_16k`` (channel downmix + linear resampling).
"""

from __future__ import annotations

import array
import io
import json
import os
import sys
import urllib.parse
import wave
from pathlib import Path
from typing import Any, Protocol

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import aida_asr_adapters as asr_adapters  # noqa: E402

TARGET_SAMPLE_RATE = 16000
OPENAI_API_KEY_ENV = "OPENAI_API_KEY"
DEFAULT_VOICEVOX_URL = "http://127.0.0.1:50021"
DEFAULT_VOICEVOX_SPEAKER = 3
DEFAULT_OPENAI_TTS_URL = "https://api.openai.com/v1/audio/speech"
DEFAULT_OPENAI_TTS_MODEL = "gpt-4o-mini-tts"
DEFAULT_OPENAI_TTS_VOICE = "alloy"
DEFAULT_TTS_TIMEOUT_S = 30.0
OPENAI_PCM_SAMPLE_RATE = 24000  # OpenAI "pcm" responses are 24 kHz mono 16-bit LE
MAX_AUDIO_BYTES = 32 << 20


class TtsSynthesisError(RuntimeError):
    """A synthesizer could not produce audio."""


class TtsSynthesizer(Protocol):
    name: str

    def synthesize(self, text: str, *, language: str = "ja") -> bytes: ...


# --------------------------------------------------------------------------- audio conversion


def _to_int16(values: array.array) -> list[int]:
    if sys.byteorder != "little":
        values.byteswap()
    return list(values)


def downmix_to_mono(samples: list[int], channels: int) -> list[int]:
    if channels <= 1:
        return samples
    frames = len(samples) // channels
    return [int(round(sum(samples[i * channels : (i + 1) * channels]) / channels)) for i in range(frames)]


def resample_linear(samples: list[int], src_rate: int, dst_rate: int = TARGET_SAMPLE_RATE) -> list[int]:
    """Linear-interpolation resampling of mono int16 samples."""
    if src_rate <= 0 or dst_rate <= 0:
        raise TtsSynthesisError("sample rate must be positive")
    if src_rate == dst_rate or not samples:
        return list(samples)
    out_count = max(1, int(round(len(samples) * dst_rate / src_rate)))
    step = src_rate / dst_rate
    last = len(samples) - 1
    out: list[int] = []
    for i in range(out_count):
        pos = i * step
        left = int(pos)
        if left >= last:
            out.append(samples[last])
            continue
        frac = pos - left
        value = samples[left] + (samples[left + 1] - samples[left]) * frac
        out.append(int(round(value)))
    return out


def samples_to_pcm_bytes(samples: list[int]) -> bytes:
    values = array.array("h", (max(-32768, min(32767, int(s))) for s in samples))
    if sys.byteorder != "little":
        values.byteswap()
    return values.tobytes()


def pcm_bytes_to_samples(pcm: bytes) -> list[int]:
    pcm = pcm[: len(pcm) - (len(pcm) % 2)]
    return _to_int16(array.array("h", pcm))


def convert_pcm(pcm: bytes, sample_rate: int, channels: int) -> bytes:
    mono = downmix_to_mono(pcm_bytes_to_samples(pcm), channels)
    return samples_to_pcm_bytes(resample_linear(mono, sample_rate, TARGET_SAMPLE_RATE))


def wav_to_pcm16_mono_16k(data: bytes, what: str = "TTS") -> bytes:
    """Decode a PCM WAV of any sample rate / channel count to 16 kHz mono 16-bit PCM."""
    try:
        with wave.open(io.BytesIO(data), "rb") as handle:
            channels = handle.getnchannels()
            width = handle.getsampwidth()
            rate = handle.getframerate()
            comptype = handle.getcomptype()
            raw = handle.readframes(handle.getnframes())
    except (wave.Error, EOFError):
        raise TtsSynthesisError(f"{what} returned audio that is not a readable PCM WAV") from None
    if comptype != "NONE":
        raise TtsSynthesisError(f"{what} returned compressed WAV ({comptype})")
    if width != 2:
        raise TtsSynthesisError(f"{what} returned {width * 8}-bit WAV; expected 16-bit PCM")
    if channels < 1 or rate <= 0:
        raise TtsSynthesisError(f"{what} returned WAV with invalid format")
    frame_bytes = 2 * channels
    raw = raw[: len(raw) - (len(raw) % frame_bytes)]
    return convert_pcm(raw, rate, channels)


def _check_url(url: str, what: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise TtsSynthesisError(f"{what} must be an http(s) URL")
    return url


def _post(url: str, body: bytes, headers: dict[str, str], timeout_s: float, what: str) -> tuple[bytes, str]:
    return asr_adapters.http_post(
        url, body, headers, timeout_s=timeout_s, what=what, error_cls=TtsSynthesisError
    )


# --------------------------------------------------------------------------- synthesizers


class VoicevoxTtsSynthesizer:
    """Local VOICEVOX engine client."""

    name = "voicevox"

    def __init__(
        self,
        base_url: str = DEFAULT_VOICEVOX_URL,
        *,
        speaker: int = DEFAULT_VOICEVOX_SPEAKER,
        timeout_s: float = DEFAULT_TTS_TIMEOUT_S,
    ) -> None:
        self.base_url = _check_url(base_url, "VOICEVOX URL").rstrip("/")
        self.speaker = int(speaker)
        self.timeout_s = float(timeout_s)
        self.requests = 0

    def synthesize(self, text: str, *, language: str = "ja") -> bytes:
        text = text.strip()
        if not text:
            raise TtsSynthesisError("VOICEVOX TTS received empty text")
        query = urllib.parse.urlencode({"text": text, "speaker": self.speaker})
        self.requests += 1
        audio_query, _ = _post(
            f"{self.base_url}/audio_query?{query}", b"", {"Accept": "application/json"}, self.timeout_s, "VOICEVOX audio_query"
        )
        try:
            parsed = json.loads(audio_query.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise TtsSynthesisError("VOICEVOX audio_query returned a non-JSON response") from None
        if not isinstance(parsed, dict):
            raise TtsSynthesisError("VOICEVOX audio_query returned JSON that is not an object")
        # Ask the engine for the body speaker format directly; conversion below still
        # handles engines that ignore these fields.
        parsed["outputSamplingRate"] = TARGET_SAMPLE_RATE
        parsed["outputStereo"] = False
        self.requests += 1
        wav, _ = _post(
            f"{self.base_url}/synthesis?{urllib.parse.urlencode({'speaker': self.speaker})}",
            json.dumps(parsed, ensure_ascii=False).encode("utf-8"),
            {"Content-Type": "application/json", "Accept": "audio/wav"},
            self.timeout_s,
            "VOICEVOX synthesis",
        )
        pcm = wav_to_pcm16_mono_16k(wav, "VOICEVOX synthesis")
        if not pcm:
            raise TtsSynthesisError("VOICEVOX synthesis returned empty audio")
        return pcm


class OpenAiTtsSynthesizer:
    """OpenAI-compatible text-to-speech client."""

    name = "openai"

    def __init__(
        self,
        *,
        url: str = DEFAULT_OPENAI_TTS_URL,
        model: str = DEFAULT_OPENAI_TTS_MODEL,
        voice: str = DEFAULT_OPENAI_TTS_VOICE,
        response_format: str = "wav",
        timeout_s: float = DEFAULT_TTS_TIMEOUT_S,
        api_key_env: str = OPENAI_API_KEY_ENV,
    ) -> None:
        self.url = _check_url(url, "OpenAI TTS URL")
        if response_format not in ("wav", "pcm"):
            raise TtsSynthesisError(f"unsupported OpenAI TTS response format {response_format!r} (use wav or pcm)")
        self.model = model
        self.voice = voice
        self.response_format = response_format
        self.timeout_s = float(timeout_s)
        self.api_key_env = api_key_env
        self.requests = 0

    def _api_key(self) -> str:
        key = os.environ.get(self.api_key_env, "").strip()
        if not key:
            raise TtsSynthesisError(f"OpenAI TTS requires the {self.api_key_env} environment variable")
        return key

    def synthesize(self, text: str, *, language: str = "ja") -> bytes:
        key = self._api_key()
        text = text.strip()
        if not text:
            raise TtsSynthesisError("OpenAI TTS received empty text")
        payload: dict[str, Any] = {
            "model": self.model,
            "input": text,
            "voice": self.voice,
            "response_format": self.response_format,
        }
        self.requests += 1
        data, _ = _post(
            self.url,
            json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            {"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
            self.timeout_s,
            "OpenAI TTS",
        )
        if len(data) > MAX_AUDIO_BYTES:
            raise TtsSynthesisError("OpenAI TTS response is too large")
        if self.response_format == "pcm":
            pcm = convert_pcm(data, OPENAI_PCM_SAMPLE_RATE, 1)
        else:
            pcm = wav_to_pcm16_mono_16k(data, "OpenAI TTS")
        if not pcm:
            raise TtsSynthesisError("OpenAI TTS returned empty audio")
        return pcm


def make_tts_synthesizer(
    engine: str,
    *,
    voicevox_url: str = DEFAULT_VOICEVOX_URL,
    voicevox_speaker: int = DEFAULT_VOICEVOX_SPEAKER,
    openai_url: str = DEFAULT_OPENAI_TTS_URL,
    openai_model: str = DEFAULT_OPENAI_TTS_MODEL,
    openai_voice: str = DEFAULT_OPENAI_TTS_VOICE,
    openai_response_format: str = "wav",
    timeout_s: float = DEFAULT_TTS_TIMEOUT_S,
) -> Any | None:
    """Return a synthesizer, or None for "fallback" (existing WAV dir / command / tone path)."""
    if engine == "fallback":
        return None
    if engine == "voicevox":
        return VoicevoxTtsSynthesizer(voicevox_url, speaker=voicevox_speaker, timeout_s=timeout_s)
    if engine == "openai":
        return OpenAiTtsSynthesizer(
            url=openai_url,
            model=openai_model,
            voice=openai_voice,
            response_format=openai_response_format,
            timeout_s=timeout_s,
        )
    raise TtsSynthesisError(f"unknown TTS engine {engine!r}")
