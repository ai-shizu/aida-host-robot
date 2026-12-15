"""本体スピーカーへの音声転送。"""

from __future__ import annotations

import asyncio
import time
import uuid
import zlib
from collections import OrderedDict
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Protocol

from .models import (
    AudioEndMessage,
    AudioIngestResponse,
    AudioStartMessage,
    AudioTransferStatusEntry,
    AudioTransferStatusResponse,
    BodyAudioStatusMessage,
)

AUDIO_SAMPLE_RATE_HZ = 16000
AUDIO_CHANNELS = 1
AUDIO_SAMPLE_FORMAT = "pcm_s16le"
AUDIO_BYTES_PER_FRAME = 2
AUDIO_CHUNK_FRAMES = 1024
AUDIO_CHUNK_BYTES = AUDIO_CHUNK_FRAMES * AUDIO_BYTES_PER_FRAME
AUDIO_MAX_SECONDS = 20
AUDIO_MAX_FRAMES = AUDIO_MAX_SECONDS * AUDIO_SAMPLE_RATE_HZ
AUDIO_MAX_BYTES = AUDIO_MAX_FRAMES * AUDIO_BYTES_PER_FRAME
AUDIO_STATUS_LIMIT = 20


class AudioValidationError(ValueError):
    pass


class NoBodyReceiverError(RuntimeError):
    pass


class AudioSendError(RuntimeError):
    pass


@dataclass(frozen=True)
class AudioTransfer:
    audio_id: str
    pcm: bytes
    gain: float
    frame_count: int
    byte_count: int
    chunk_count: int
    crc32: str

    def chunks(self) -> Iterator[bytes]:
        for offset in range(0, self.byte_count, AUDIO_CHUNK_BYTES):
            yield self.pcm[offset : offset + AUDIO_CHUNK_BYTES]

    def start_message(self) -> AudioStartMessage:
        return AudioStartMessage(
            audio_id=self.audio_id,
            sample_rate_hz=AUDIO_SAMPLE_RATE_HZ,
            channels=AUDIO_CHANNELS,
            sample_format=AUDIO_SAMPLE_FORMAT,
            frame_count=self.frame_count,
            chunk_count=self.chunk_count,
            chunk_frames=AUDIO_CHUNK_FRAMES,
            gain=self.gain,
            crc32=self.crc32,
        )

    def end_message(self) -> AudioEndMessage:
        return AudioEndMessage(
            audio_id=self.audio_id,
            frame_count=self.frame_count,
            chunk_count=self.chunk_count,
            crc32=self.crc32,
        )

    def receipt(self) -> AudioIngestResponse:
        return AudioIngestResponse(
            audio_id=self.audio_id,
            frame_count=self.frame_count,
            byte_count=self.byte_count,
            chunk_count=self.chunk_count,
            chunk_frames=AUDIO_CHUNK_FRAMES,
            crc32=self.crc32,
        )


def prepare_audio_transfer(pcm: bytes, gain: float, audio_id: str | None = None) -> AudioTransfer:
    if not pcm:
        raise AudioValidationError("pcm audio must contain at least one frame")
    if len(pcm) % AUDIO_BYTES_PER_FRAME:
        raise AudioValidationError("pcm byte count must be even")
    if len(pcm) > AUDIO_MAX_BYTES:
        raise AudioValidationError("pcm audio exceeds the 20 second maximum")
    if not 0.0 <= gain <= 1.0:
        raise AudioValidationError("gain must be between 0 and 1")

    byte_count = len(pcm)
    frame_count = byte_count // AUDIO_BYTES_PER_FRAME
    chunk_count = (byte_count + AUDIO_CHUNK_BYTES - 1) // AUDIO_CHUNK_BYTES
    crc32 = f"{zlib.crc32(pcm) & 0xFFFFFFFF:08x}"
    return AudioTransfer(
        audio_id=audio_id if audio_id is not None else f"audio-{uuid.uuid4().hex[:12]}",
        pcm=pcm,
        gain=gain,
        frame_count=frame_count,
        byte_count=byte_count,
        chunk_count=chunk_count,
        crc32=crc32,
    )


class AudioSender(Protocol):
    async def send_text(self, message: str) -> None:
        pass

    async def send_bytes(self, message: bytes) -> None:
        pass

    async def close(self, code: int = 1000) -> None:
        pass


@dataclass
class BodyAudioSession:
    sender: AudioSender | None = None
    stream_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    statuses: OrderedDict[str, AudioTransferStatusEntry] = field(default_factory=OrderedDict)


class BodyAudioTransferService:
    def __init__(self) -> None:
        self._sessions: dict[str, BodyAudioSession] = {}
        self._close_tasks: set[asyncio.Task] = set()

    def _session(self, session_id: str) -> BodyAudioSession:
        return self._sessions.setdefault(session_id, BodyAudioSession())

    def _close_in_background(self, sender: AudioSender, code: int) -> None:
        async def close() -> None:
            try:
                await sender.close(code=code)
            except Exception:
                pass

        task = asyncio.create_task(close())
        self._close_tasks.add(task)
        task.add_done_callback(self._close_tasks.discard)

    async def connect(self, session_id: str, sender: AudioSender) -> None:
        state = self._session(session_id)
        async with state.stream_lock:
            previous = state.sender
            state.sender = sender
        if previous is not None and previous is not sender:
            self._close_in_background(previous, code=1012)

    def disconnect(self, session_id: str, sender: AudioSender) -> None:
        state = self._sessions.get(session_id)
        if state is not None and state.sender is sender:
            state.sender = None

    async def stream(self, session_id: str, transfer: AudioTransfer) -> AudioIngestResponse:
        state = self._session(session_id)
        start_json = transfer.start_message().model_dump_json()
        end_json = transfer.end_message().model_dump_json()
        sender: AudioSender | None = None
        try:
            async with state.stream_lock:
                sender = state.sender
                if sender is None:
                    raise NoBodyReceiverError("body receiver is not connected")
                state.statuses.pop(transfer.audio_id, None)
                await sender.send_text(start_json)
                for chunk in transfer.chunks():
                    await sender.send_bytes(chunk)
                await sender.send_text(end_json)
        except AudioSendError as exc:
            if sender is not None and state.sender is sender:
                state.sender = None
                self._close_in_background(sender, code=1011)
            raise NoBodyReceiverError("body receiver is not connected") from exc
        return transfer.receipt()

    def record_status(self, session_id: str, status: BodyAudioStatusMessage) -> None:
        state = self._session(session_id)
        details = status.model_dump(mode="json", exclude={"type", "audio_id"})
        entry = AudioTransferStatusEntry(
            audio_id=status.audio_id,
            type=status.type,
            received_at=time.time(),
            details=details,
        )
        if entry.audio_id in state.statuses:
            del state.statuses[entry.audio_id]
        state.statuses[entry.audio_id] = entry
        while len(state.statuses) > AUDIO_STATUS_LIMIT:
            state.statuses.popitem(last=False)

    def status(self, session_id: str) -> AudioTransferStatusResponse:
        state = self._sessions.get(session_id)
        return AudioTransferStatusResponse(
            session_id=session_id,
            receiver_connected=state is not None and state.sender is not None,
            statuses=list(state.statuses.values()) if state is not None else [],
        )
