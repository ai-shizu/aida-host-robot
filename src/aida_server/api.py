"""AIDA判断層HTTP/WebSocket API。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from . import __version__
from .facilitator import FacilitatorService
from .models import (
    ConversationEvent,
    Decision,
    DecisionRequest,
    HealthResponse,
    MemoryRecord,
    NonverbalReaction,
    SessionCreateRequest,
    Utterance,
    UtteranceIngestResponse,
)


def create_app(service: FacilitatorService | None = None) -> FastAPI:
    facilitator_service = service or FacilitatorService()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        await facilitator_service.aclose()

    app = FastAPI(title="AIDA decision layer", version=__version__, lifespan=lifespan)
    app.state.facilitator_service = facilitator_service

    def get_service() -> FacilitatorService:
        return facilitator_service

    def session_has_participant(session_id: str, participant_id: str) -> bool:
        facilitator = get_service().facilitator(session_id)
        return participant_id in facilitator.state.participants

    @app.get("/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        return HealthResponse(
            version=__version__,
            llm_configured=get_service().llm_configured,
            latency_target_ms=2000,
        )

    @app.post("/v1/sessions", status_code=201)
    async def create_session(request: SessionCreateRequest):
        if len(request.participants) < 2:
            raise HTTPException(status_code=422, detail="at least two participants are required")
        try:
            state = await get_service().create_session(request)
        except ValueError as exc:
            status_code = 409 if str(exc) == "session already exists" else 422
            raise HTTPException(status_code=status_code, detail=str(exc)) from None
        return state.model_dump(mode="json")

    @app.get("/v1/sessions/{session_id}")
    async def get_session(session_id: str):
        try:
            state = await get_service().state(session_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="session not found") from None
        return state.model_dump(mode="json")

    @app.post("/v1/sessions/{session_id}/utterances", response_model=UtteranceIngestResponse)
    async def ingest_utterance(session_id: str, utterance: Utterance) -> UtteranceIngestResponse:
        try:
            state, keywords = await get_service().ingest_utterance(session_id, utterance)
        except KeyError:
            raise HTTPException(status_code=404, detail="session not found") from None
        return UtteranceIngestResponse(session_id=session_id, keywords=keywords, state=state)

    @app.post("/v1/sessions/{session_id}/events")
    async def ingest_event(session_id: str, event: ConversationEvent):
        try:
            state = await get_service().ingest_event(session_id, event)
        except KeyError:
            raise HTTPException(status_code=404, detail="session not found") from None
        return {"session_id": session_id, "accepted": True, "state": state.model_dump(mode="json")}

    @app.post("/v1/sessions/{session_id}/decision", response_model=Decision)
    async def decide(session_id: str, request: DecisionRequest) -> Decision:
        try:
            return await get_service().decide(session_id, request)
        except KeyError:
            raise HTTPException(status_code=404, detail="session not found") from None

    @app.get("/v1/sessions/{session_id}/memory/{participant_id}", response_model=MemoryRecord)
    async def export_memory(session_id: str, participant_id: str) -> MemoryRecord:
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
    async def delete_memory(session_id: str, participant_id: str) -> None:
        service = get_service()
        try:
            participant_known = session_has_participant(session_id, participant_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="session not found") from None
        if not participant_known:
            raise HTTPException(status_code=404, detail="memory not found or participant not in session")
        service.forget_participant(session_id, participant_id)

    @app.get("/v1/metrics/latency")
    async def latency_metrics():
        return get_service().latency_tracker.snapshot()

    @app.websocket("/v1/ws/{session_id}")
    async def websocket_session(websocket: WebSocket, session_id: str) -> None:
        service = get_service()
        try:
            service.facilitator(session_id)
        except KeyError:
            await websocket.close(code=4404)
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
                        state = await service.ingest_event(session_id, event)
                        await websocket.send_json({"type": "event.accepted", "state": state.model_dump(mode="json")})
                    elif message_type == "decision":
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
