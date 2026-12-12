"""pre-ASR音声chunk ingressのドメイン境界。

生PCMは検証とhash更新にだけ使い、stream状態には残さない。
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol

from pydantic import BaseModel

AUDIO_FORMAT = "pcm_s16le"
AUDIO_RATE = 16000
AUDIO_CHANNELS = 1
MIN_CHUNK_BYTES = 2
MAX_CHUNK_BYTES = 16384
UINT32_MAX = 2**32 - 1
STREAM_ID_MAX_CHARS = 64

_UINT32_DECIMAL = re.compile(r"[0-9]+")


class AudioValidationError(ValueError):
    pass


class AudioPayloadTooLarge(AudioValidationError):
    def __init__(self) -> None:
        super().__init__(f"audio chunk must be at most {MAX_CHUNK_BYTES} bytes")


class AudioSequenceConflict(RuntimeError):
    pass


class AudioStreamNotFoundError(KeyError):
    pass


class Digest(Protocol):
    def update(self, data: bytes) -> None: ...

    def hexdigest(self) -> str: ...


@dataclass(frozen=True)
class AudioChunk:
    stream_id: str
    sequence: int
    timestamp_ms: int
    payload: bytes
    final: bool = False


class AudioChunkAcceptedResponse(BaseModel):
    session_id: str
    stream_id: str
    sequence: int
    accepted_bytes: int
    stream_bytes: int
    stream_chunks: int
    gaps: int
    sha256: str
    final: bool


class AudioStreamSummaryResponse(BaseModel):
    session_id: str
    stream_id: str
    stream_bytes: int
    stream_chunks: int
    gaps: int
    sha256: str
    final: bool


def _required_header(headers: Mapping[str, str], name: str) -> str:
    value = headers.get(name)
    if value is None:
        raise AudioValidationError(f"missing {name}")
    return value


def _parse_uint32_header(headers: Mapping[str, str], name: str) -> int:
    value = _required_header(headers, name)
    if not _UINT32_DECIMAL.fullmatch(value):
        raise AudioValidationError(f"{name} must be a uint32 decimal")
    parsed = int(value)
    if parsed > UINT32_MAX:
        raise AudioValidationError(f"{name} must be a uint32 decimal")
    return parsed


def _validate_stream_id(headers: Mapping[str, str]) -> str:
    stream_id = _required_header(headers, "x-aida-audio-stream")
    if not 1 <= len(stream_id) <= STREAM_ID_MAX_CHARS or not stream_id.isascii():
        raise AudioValidationError("x-aida-audio-stream must be 1-64 ASCII characters")
    return stream_id


def _validate_fixed_header(headers: Mapping[str, str], name: str, expected: str) -> None:
    if _required_header(headers, name) != expected:
        raise AudioValidationError(f"{name} must be {expected}")


def parse_audio_chunk(headers: Mapping[str, str], payload: bytes) -> AudioChunk:
    stream_id = _validate_stream_id(headers)
    sequence = _parse_uint32_header(headers, "x-aida-audio-sequence")
    timestamp_ms = _parse_uint32_header(headers, "x-aida-audio-timestamp-ms")
    _validate_fixed_header(headers, "x-aida-audio-format", AUDIO_FORMAT)
    _validate_fixed_header(headers, "x-aida-audio-rate", str(AUDIO_RATE))
    _validate_fixed_header(headers, "x-aida-audio-channels", str(AUDIO_CHANNELS))

    final_header = headers.get("x-aida-audio-final")
    if final_header is not None and final_header != "1":
        raise AudioValidationError("x-aida-audio-final must be 1 when present")

    if len(payload) > MAX_CHUNK_BYTES:
        raise AudioPayloadTooLarge()
    if len(payload) < MIN_CHUNK_BYTES:
        raise AudioValidationError(f"audio chunk must be at least {MIN_CHUNK_BYTES} bytes")
    if len(payload) % 2:
        raise AudioValidationError("audio chunk byte count must be even")

    return AudioChunk(
        stream_id=stream_id,
        sequence=sequence,
        timestamp_ms=timestamp_ms,
        payload=payload,
        final=final_header == "1",
    )


@dataclass
class AudioStreamState:
    stream_id: str
    stream_bytes: int = 0
    stream_chunks: int = 0
    gaps: int = 0
    final: bool = False
    _digest: Digest | None = field(default_factory=hashlib.sha256, repr=False)
    _final_sha256: str | None = field(default=None, repr=False)
    _next_sequence: int | None = field(default=None, repr=False)

    def accept(self, chunk: AudioChunk) -> None:
        if self.final:
            raise AudioSequenceConflict("audio stream is already final")
        if self._next_sequence is not None and chunk.sequence < self._next_sequence:
            raise AudioSequenceConflict("duplicate or out-of-order audio sequence")

        if self._next_sequence is not None:
            self.gaps += chunk.sequence - self._next_sequence
        self._next_sequence = chunk.sequence + 1
        assert self._digest is not None
        self._digest.update(chunk.payload)
        self.stream_bytes += len(chunk.payload)
        self.stream_chunks += 1
        self.final = chunk.final
        if self.final:
            self._final_sha256 = self._digest.hexdigest()
            self._digest = None

    @property
    def sha256(self) -> str:
        if self._final_sha256 is not None:
            return self._final_sha256
        assert self._digest is not None
        return self._digest.hexdigest()

    def acknowledgement(self, session_id: str, chunk: AudioChunk) -> AudioChunkAcceptedResponse:
        return AudioChunkAcceptedResponse(
            session_id=session_id,
            stream_id=self.stream_id,
            sequence=chunk.sequence,
            accepted_bytes=len(chunk.payload),
            stream_bytes=self.stream_bytes,
            stream_chunks=self.stream_chunks,
            gaps=self.gaps,
            sha256=self.sha256,
            final=self.final,
        )

    def summary(self, session_id: str) -> AudioStreamSummaryResponse:
        return AudioStreamSummaryResponse(
            session_id=session_id,
            stream_id=self.stream_id,
            stream_bytes=self.stream_bytes,
            stream_chunks=self.stream_chunks,
            gaps=self.gaps,
            sha256=self.sha256,
            final=self.final,
        )
