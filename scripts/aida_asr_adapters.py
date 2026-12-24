#!/usr/bin/env python3
"""Pluggable ASR adapters for the operator PC audio pipeline (stdlib only).

Adapters implement the Sprint 7 ASR interface from scripts/aida_audio_pipeline.py:
``transcribe(item: SourceItem) -> Transcript``.

- ``OpenAiWhisperAsrEngine``: multipart upload of a 16 kHz mono 16-bit WAV to an
  OpenAI-compatible ``/v1/audio/transcriptions`` endpoint. The API key is read
  from the ``OPENAI_API_KEY`` environment variable only; it is never logged or
  included in error messages.
- ``HttpJsonAsrEngine``: posts the WAV (multipart ``file`` or raw body) to a local
  or custom HTTP ASR server (for example a faster-whisper / whisper.cpp server)
  and reads ``{"text": "..."}``.

Items without audio (scripted ``--turn`` items) pass their text through.
"""

from __future__ import annotations

import array
import io
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
import wave
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)
# Import by plain module name so the exception classes are the same objects the
# pipeline CLI (run as __main__ or as a module) catches, however it was imported.
import aida_audio_pipeline as pipeline  # noqa: E402

_main_module = sys.modules.get("__main__")
if (
    _main_module is not None
    and getattr(_main_module, "__file__", None)
    and Path(_main_module.__file__).resolve() == Path(pipeline.__file__).resolve()
):
    # `python scripts/aida_audio_pipeline.py` loads the pipeline as __main__.
    pipeline = _main_module

AsrError = pipeline.AsrError
TARGET_SAMPLE_RATE = 16000
OPENAI_API_KEY_ENV = "OPENAI_API_KEY"
DEFAULT_OPENAI_ASR_URL = "https://api.openai.com/v1/audio/transcriptions"
DEFAULT_OPENAI_ASR_MODEL = "gpt-4o-mini-transcribe"
DEFAULT_ASR_LANGUAGE = "ja"
DEFAULT_ASR_TIMEOUT_S = 30.0
MAX_RESPONSE_BYTES = 4 << 20


class AsrEngine(Protocol):
    name: str

    def transcribe_pcm(self, pcm: bytes, sample_rate: int = TARGET_SAMPLE_RATE) -> str: ...


# --------------------------------------------------------------------------- helpers


def pcm_to_wav_bytes(pcm: bytes, sample_rate: int = TARGET_SAMPLE_RATE, channels: int = 1) -> bytes:
    """Wrap little-endian 16-bit PCM in a RIFF/WAVE container."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(pcm[: len(pcm) - (len(pcm) % 2)])
    return buffer.getvalue()


def clip_to_pcm_bytes(clip: Any) -> bytes:
    values = array.array("h", (max(-32768, min(32767, int(s))) for s in clip.samples))
    if sys.byteorder != "little":
        values.byteswap()
    return values.tobytes()


def encode_multipart(
    fields: Mapping[str, str], files: Mapping[str, tuple[str, bytes, str]]
) -> tuple[bytes, str]:
    """Encode multipart/form-data. files maps name -> (filename, data, content_type)."""
    boundary = f"----aida{uuid.uuid4().hex}"
    parts: list[bytes] = []
    for name, value in fields.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        )
    for name, (filename, data, content_type) in files.items():
        parts.append(
            (
                f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
                f"Content-Type: {content_type}\r\n\r\n"
            ).encode()
            + data
            + b"\r\n"
        )
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def check_http_url(url: str, what: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise AsrError(f"{what} must be an http(s) URL")
    return url


def http_post(
    url: str,
    body: bytes,
    headers: Mapping[str, str],
    *,
    timeout_s: float,
    what: str,
    error_cls: type[Exception] = AsrError,
) -> tuple[bytes, str]:
    """POST and return (body, content_type). Errors never include headers or secrets."""
    request = urllib.request.Request(url, data=body, headers=dict(headers), method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout_s) as response:
            data = response.read(MAX_RESPONSE_BYTES + 1)
            content_type = response.headers.get("Content-Type", "") or ""
    except urllib.error.HTTPError as error:
        raise error_cls(f"{what} failed with HTTP {error.code}") from None
    except TimeoutError:
        raise error_cls(f"{what} timed out after {timeout_s:g}s") from None
    except urllib.error.URLError as error:
        reason = error.reason
        if isinstance(reason, TimeoutError):
            raise error_cls(f"{what} timed out after {timeout_s:g}s") from None
        raise error_cls(f"{what} connection failed ({type(reason).__name__})") from None
    except (OSError, ValueError) as error:
        raise error_cls(f"{what} failed ({type(error).__name__})") from None
    if len(data) > MAX_RESPONSE_BYTES:
        raise error_cls(f"{what} response is too large")
    return data, content_type


def parse_transcript_json(data: bytes, what: str) -> tuple[str, float]:
    """Read {"text": ...} (also accepts "transcript"); returns (text, confidence)."""
    try:
        payload = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise AsrError(f"{what} returned a non-JSON response") from None
    if not isinstance(payload, dict):
        raise AsrError(f"{what} returned JSON that is not an object")
    text = payload.get("text", payload.get("transcript"))
    if not isinstance(text, str):
        raise AsrError(f"{what} response has no text string")
    confidence = payload.get("confidence", 1.0)
    try:
        confidence = float(confidence)
    except (TypeError, ValueError):
        confidence = 1.0
    return text.strip(), max(0.0, min(1.0, confidence))


# --------------------------------------------------------------------------- engines


class _HttpAsrBase:
    name = "http-asr"

    def __init__(self, *, default_speaker: str = "a", language: str | None = DEFAULT_ASR_LANGUAGE) -> None:
        self.default_speaker = default_speaker
        self.language = language
        self.requests = 0

    def transcribe_pcm(self, pcm: bytes, sample_rate: int = TARGET_SAMPLE_RATE) -> str:  # pragma: no cover
        raise NotImplementedError

    def transcribe(self, item: Any) -> Any:
        if item.clip is None:
            if item.text is not None:
                return pipeline.Transcript(item.speaker_id or self.default_speaker, item.text)
            raise AsrError(f"{item.key!r}: {self.name} needs audio (the item has no clip)")
        text, confidence = self._recognize(clip_to_pcm_bytes(item.clip), item.clip.sample_rate)
        return pipeline.Transcript(item.speaker_id or self.default_speaker, text, confidence)

    def _recognize(self, pcm: bytes, sample_rate: int) -> tuple[str, float]:  # pragma: no cover
        raise NotImplementedError


class OpenAiWhisperAsrEngine(_HttpAsrBase):
    """OpenAI-compatible speech-to-text via multipart WAV upload."""

    name = "openai"

    def __init__(
        self,
        *,
        url: str = DEFAULT_OPENAI_ASR_URL,
        model: str = DEFAULT_OPENAI_ASR_MODEL,
        language: str | None = DEFAULT_ASR_LANGUAGE,
        timeout_s: float = DEFAULT_ASR_TIMEOUT_S,
        api_key_env: str = OPENAI_API_KEY_ENV,
        default_speaker: str = "a",
    ) -> None:
        super().__init__(default_speaker=default_speaker, language=language)
        self.url = check_http_url(url, "ASR URL")
        self.model = model
        self.timeout_s = float(timeout_s)
        self.api_key_env = api_key_env

    def _api_key(self) -> str:
        key = os.environ.get(self.api_key_env, "").strip()
        if not key:
            raise AsrError(f"OpenAI ASR requires the {self.api_key_env} environment variable")
        return key

    def _recognize(self, pcm: bytes, sample_rate: int) -> tuple[str, float]:
        key = self._api_key()
        if not pcm:
            raise AsrError("OpenAI ASR received empty audio")
        fields = {"model": self.model, "response_format": "json"}
        if self.language:
            fields["language"] = self.language
        body, content_type = encode_multipart(
            fields, {"file": ("audio.wav", pcm_to_wav_bytes(pcm, sample_rate), "audio/wav")}
        )
        self.requests += 1
        data, _ = http_post(
            self.url,
            body,
            {"Content-Type": content_type, "Authorization": f"Bearer {key}"},
            timeout_s=self.timeout_s,
            what="OpenAI ASR",
        )
        return parse_transcript_json(data, "OpenAI ASR")

    def transcribe_pcm(self, pcm: bytes, sample_rate: int = TARGET_SAMPLE_RATE) -> str:
        return self._recognize(pcm, sample_rate)[0]


class HttpJsonAsrEngine(_HttpAsrBase):
    """Local / custom HTTP ASR server returning {"text": "..."}."""

    name = "http"

    def __init__(
        self,
        url: str,
        *,
        language: str | None = DEFAULT_ASR_LANGUAGE,
        timeout_s: float = DEFAULT_ASR_TIMEOUT_S,
        upload: str = "multipart",
        model: str | None = None,
        default_speaker: str = "a",
    ) -> None:
        super().__init__(default_speaker=default_speaker, language=language)
        if not url:
            raise AsrError("--asr-mode http requires --asr-url")
        self.url = check_http_url(url, "ASR URL")
        if upload not in ("multipart", "raw"):
            raise AsrError(f"unknown ASR upload format {upload!r}")
        self.upload = upload
        self.timeout_s = float(timeout_s)
        self.model = model

    def _recognize(self, pcm: bytes, sample_rate: int) -> tuple[str, float]:
        if not pcm:
            raise AsrError("HTTP ASR received empty audio")
        wav = pcm_to_wav_bytes(pcm, sample_rate)
        if self.upload == "multipart":
            fields: dict[str, str] = {"response_format": "json"}
            if self.language:
                fields["language"] = self.language
            if self.model:
                fields["model"] = self.model
            body, content_type = encode_multipart(fields, {"file": ("audio.wav", wav, "audio/wav")})
            headers = {"Content-Type": content_type, "Accept": "application/json"}
        else:
            body, headers = wav, {"Content-Type": "audio/wav", "Accept": "application/json"}
        self.requests += 1
        data, _ = http_post(self.url, body, headers, timeout_s=self.timeout_s, what="HTTP ASR")
        return parse_transcript_json(data, "HTTP ASR")

    def transcribe_pcm(self, pcm: bytes, sample_rate: int = TARGET_SAMPLE_RATE) -> str:
        return self._recognize(pcm, sample_rate)[0]


def make_asr_adapter(
    mode: str,
    *,
    fixture: Mapping[str, Mapping[str, Any]] | None = None,
    url: str | None = None,
    model: str | None = None,
    language: str | None = DEFAULT_ASR_LANGUAGE,
    timeout_s: float = DEFAULT_ASR_TIMEOUT_S,
    upload: str = "multipart",
) -> Any:
    if mode == "mock":
        return pipeline.MockAsrAdapter(fixture)
    if mode == "openai":
        return OpenAiWhisperAsrEngine(
            url=url or DEFAULT_OPENAI_ASR_URL,
            model=model or DEFAULT_OPENAI_ASR_MODEL,
            language=language,
            timeout_s=timeout_s,
        )
    if mode == "http":
        return HttpJsonAsrEngine(url or "", language=language, timeout_s=timeout_s, upload=upload, model=model)
    raise pipeline.AudioInputError(f"unknown ASR mode {mode!r}")


__all__: Sequence[str] = (
    "AsrEngine",
    "HttpJsonAsrEngine",
    "OpenAiWhisperAsrEngine",
    "encode_multipart",
    "make_asr_adapter",
    "pcm_to_wav_bytes",
)
