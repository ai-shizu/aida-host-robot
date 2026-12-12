"""AIDA判断層HTTP/WebSocket API。"""

from __future__ import annotations

import os
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from . import __version__
from .audio_ingest import (
    MAX_CHUNK_BYTES,
    AudioChunkAcceptedResponse,
    AudioPayloadTooLarge,
    AudioSequenceConflict,
    AudioStreamNotFoundError,
    AudioStreamSummaryResponse,
    AudioValidationError,
    parse_audio_chunk,
)
from .facilitator import FacilitatorService
from .models import (
    ConversationEvent,
    Decision,
    DecisionRequest,
    EventType,
    HealthResponse,
    MemoryRecord,
    NonverbalReaction,
    SessionCreateRequest,
    SessionCreateResponse,
    Utterance,
    UtteranceIngestResponse,
)

PARTICIPANT_EVENT_TYPES = {EventType.LAUGHTER, EventType.DRINK_LEVEL, EventType.FACE_DIRECTION}


@dataclass(frozen=True)
class Caller:
    participant_id: str | None = None

    @property
    def is_operator(self) -> bool:
        return self.participant_id is None


def create_app(service: FacilitatorService | None = None, api_token: str | None = None) -> FastAPI:
    facilitator_service = service or FacilitatorService()
    operator_token = api_token or os.getenv("AIDA_API_TOKEN") or secrets.token_urlsafe(24)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        await facilitator_service.aclose()

    app = FastAPI(title="AIDA decision layer", version=__version__, lifespan=lifespan)
    app.state.facilitator_service = facilitator_service

    def get_service() -> FacilitatorService:
        return facilitator_service

    def token_from_header(value: str | None) -> str | None:
        if not value:
            return None
        scheme, _, token = value.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            return None
        return token.strip()

    def authenticate_token(token: str | None, session_id: str | None = None) -> Caller | None:
        if not token:
            return None
        if secrets.compare_digest(token.encode("utf-8"), operator_token.encode("utf-8")):
            return Caller()
        if session_id is None:
            return None
        try:
            participant_id = get_service().participant_id_for_token(session_id, token)
        except KeyError:
            return None
        return Caller(participant_id) if participant_id else None

    def require_caller(request: Request, session_id: str | None = None) -> Caller:
        caller = authenticate_token(token_from_header(request.headers.get("authorization")), session_id)
        if caller is None:
            raise HTTPException(
                status_code=401,
                detail="missing or invalid bearer token",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return caller

    def require_operator(request: Request, session_id: str | None = None) -> Caller:
        caller = require_caller(request, session_id)
        if not caller.is_operator:
            raise HTTPException(status_code=403, detail="operator token required")
        return caller

    def participant_event_allowed(caller: Caller, event: ConversationEvent) -> bool:
        if caller.is_operator:
            return True
        if event.event_type not in PARTICIPANT_EVENT_TYPES:
            return False
        participant_id = event.speaker_id or str(event.payload.get("participant_id") or "")
        return participant_id == caller.participant_id

    def session_has_participant(session_id: str, participant_id: str) -> bool:
        facilitator = get_service().facilitator(session_id)
        return participant_id in facilitator.state.participants

    async def read_audio_payload(request: Request) -> bytes:
        content_length = request.headers.get("content-length")
        if content_length and content_length.isdigit() and int(content_length) > MAX_CHUNK_BYTES:
            raise AudioPayloadTooLarge(f"audio chunk must be at most {MAX_CHUNK_BYTES} bytes")

        parts: list[bytes] = []
        size = 0
        async for part in request.stream():
            size += len(part)
            if size > MAX_CHUNK_BYTES:
                raise AudioPayloadTooLarge(f"audio chunk must be at most {MAX_CHUNK_BYTES} bytes")
            parts.append(part)
        return b"".join(parts)

    @app.get("/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        return HealthResponse(
            version=__version__,
            llm_configured=get_service().llm_configured,
            latency_target_ms=2000,
        )

    @app.post("/v1/sessions", status_code=201, response_model=SessionCreateResponse)
    async def create_session(http_request: Request, request: SessionCreateRequest) -> SessionCreateResponse:
        require_operator(http_request)
        if len(request.participants) < 2:
            raise HTTPException(status_code=422, detail="at least two participants are required")
        try:
            state = await get_service().create_session(request)
        except ValueError as exc:
            status_code = 409 if str(exc) == "session already exists" else 422
            raise HTTPException(status_code=status_code, detail=str(exc)) from None
        return SessionCreateResponse(
            **state.model_dump(),
            participant_tokens=get_service().participant_tokens(state.session_id),
        )

    @app.get("/v1/sessions/{session_id}")
    async def get_session(http_request: Request, session_id: str):
        require_caller(http_request, session_id)
        try:
            state = await get_service().state(session_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="session not found") from None
        return state.model_dump(mode="json")

    @app.post("/v1/sessions/{session_id}/utterances", response_model=UtteranceIngestResponse)
    async def ingest_utterance(http_request: Request, session_id: str, utterance: Utterance) -> UtteranceIngestResponse:
        caller = require_caller(http_request, session_id)
        if not caller.is_operator and caller.participant_id != utterance.speaker_id:
            raise HTTPException(
                status_code=403,
                detail="participant token cannot submit utterances for another participant",
            )
        try:
            state, keywords = await get_service().ingest_utterance(session_id, utterance)
        except KeyError:
            raise HTTPException(status_code=404, detail="session not found") from None
        return UtteranceIngestResponse(session_id=session_id, keywords=keywords, state=state)

    @app.post("/v1/sessions/{session_id}/audio/chunks", response_model=AudioChunkAcceptedResponse)
    async def ingest_audio_chunk(http_request: Request, session_id: str) -> AudioChunkAcceptedResponse:
        require_operator(http_request, session_id)
        media_type = http_request.headers.get("content-type", "").partition(";")[0].strip().lower()
        if media_type != "application/octet-stream":
            raise HTTPException(status_code=415, detail="content-type must be application/octet-stream")
        try:
            payload = await read_audio_payload(http_request)
            chunk = parse_audio_chunk(http_request.headers, payload)
        except AudioPayloadTooLarge as exc:
            raise HTTPException(status_code=413, detail=str(exc)) from None
        except AudioValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        try:
            return await get_service().ingest_audio_chunk(session_id, chunk)
        except KeyError:
            raise HTTPException(status_code=404, detail="session not found") from None
        except AudioSequenceConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None

    @app.get("/v1/sessions/{session_id}/audio/streams/{stream_id}", response_model=AudioStreamSummaryResponse)
    async def get_audio_stream(http_request: Request, session_id: str, stream_id: str) -> AudioStreamSummaryResponse:
        require_operator(http_request, session_id)
        try:
            return await get_service().audio_stream_summary(session_id, stream_id)
        except AudioStreamNotFoundError:
            raise HTTPException(status_code=404, detail="audio stream not found") from None
        except KeyError:
            raise HTTPException(status_code=404, detail="session not found") from None

    @app.post("/v1/sessions/{session_id}/events")
    async def ingest_event(http_request: Request, session_id: str, event: ConversationEvent):
        caller = require_caller(http_request, session_id)
        if not participant_event_allowed(caller, event):
            raise HTTPException(status_code=403, detail="participant token cannot submit this event")
        try:
            state = await get_service().ingest_event(session_id, event)
        except KeyError:
            raise HTTPException(status_code=404, detail="session not found") from None
        return {"session_id": session_id, "accepted": True, "state": state.model_dump(mode="json")}

    @app.post("/v1/sessions/{session_id}/decision", response_model=Decision)
    async def decide(http_request: Request, session_id: str, request: DecisionRequest) -> Decision:
        require_operator(http_request, session_id)
        try:
            return await get_service().decide(session_id, request)
        except KeyError:
            raise HTTPException(status_code=404, detail="session not found") from None

    @app.get("/v1/sessions/{session_id}/memory/{participant_id}", response_model=MemoryRecord)
    async def export_memory(http_request: Request, session_id: str, participant_id: str) -> MemoryRecord:
        caller = require_caller(http_request, session_id)
        if not caller.is_operator and caller.participant_id != participant_id:
            raise HTTPException(
                status_code=403,
                detail="participant token cannot access another participant's memory",
            )
        service = get_service()
        try:
            participant_known = session_has_participant(session_id, participant_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="session not found") from None
        record = service.memory_store.get(participant_id) if participant_known else None
        if not record:
            raise HTTPException(status_code=404, detail="memory not found or consent not given")
        return record

    @app.delete("/v1/sessions/{session_id}/memory/{participant_id}", status_code=204)
    async def delete_memory(http_request: Request, session_id: str, participant_id: str) -> None:
        caller = require_caller(http_request, session_id)
        if not caller.is_operator and caller.participant_id != participant_id:
            raise HTTPException(
                status_code=403,
                detail="participant token cannot delete another participant's memory",
            )
        service = get_service()
        try:
            participant_known = session_has_participant(session_id, participant_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="session not found") from None
        if not participant_known:
            raise HTTPException(status_code=404, detail="memory not found or participant not in session")
        service.forget_participant(session_id, participant_id)

    @app.get("/v1/metrics/latency")
    async def latency_metrics(http_request: Request):
        require_operator(http_request)
        return get_service().latency_tracker.snapshot()

    @app.websocket("/v1/ws/{session_id}")
    async def websocket_session(websocket: WebSocket, session_id: str) -> None:
        service = get_service()
        try:
            service.facilitator(session_id)
        except KeyError:
            await websocket.close(code=4404)
            return
        token = token_from_header(websocket.headers.get("authorization"))
        caller = authenticate_token(token, session_id)
        if caller is None:
            await websocket.close(code=4401)
            return
        await websocket.accept()
        try:
            while True:
                message = await websocket.receive_json()
                try:
                    message_type = message.get("type")
                    payload = message.get("payload", {})
                    if message_type == "utterance":
                        utterance = Utterance.model_validate(payload)
                        if not caller.is_operator and caller.participant_id != utterance.speaker_id:
                            await websocket.send_json(
                                {
                                    "type": "error",
                                    "detail": "participant token cannot submit utterances for another participant",
                                }
                            )
                            continue
                        state, keywords = await service.ingest_utterance(session_id, utterance)
                        await websocket.send_json(
                            {
                                "type": "utterance.accepted",
                                "keywords": keywords,
                                "state": state.model_dump(mode="json"),
                            }
                        )
                    elif message_type == "event":
                        event = ConversationEvent.model_validate(payload)
                        if not participant_event_allowed(caller, event):
                            await websocket.send_json(
                                {"type": "error", "detail": "participant token cannot submit this event"}
                            )
                            continue
                        state = await service.ingest_event(session_id, event)
                        await websocket.send_json({"type": "event.accepted", "state": state.model_dump(mode="json")})
                    elif message_type == "decision":
                        if not caller.is_operator:
                            await websocket.send_json({"type": "error", "detail": "operator token required"})
                            continue
                        request = DecisionRequest.model_validate(payload)
                        async for item in service.stream_decision(session_id, request):
                            if isinstance(item, NonverbalReaction):
                                await websocket.send_json(
                                    {"type": "decision.reaction", "reaction": item.model_dump(mode="json")}
                                )
                            else:
                                await websocket.send_json({"type": "decision", "decision": item.model_dump(mode="json")})
                    else:
                        await websocket.send_json({"type": "error", "detail": "unknown message type"})
                except ValidationError as exc:
                    await websocket.send_json({"type": "error", "detail": exc.errors()})
        except WebSocketDisconnect:
            return

    return app


app = create_app()
