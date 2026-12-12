"""LLMファシリテーター。

会話状態を更新し、Jevの判断を発話・動作コマンドへ橋渡しする。
"""

from __future__ import annotations

import asyncio
import os
import secrets
import time
from collections.abc import AsyncIterator
from pathlib import Path

from .asr import DEFAULT_KEYWORD_ALIASES, KeywordSpotter
from .audio_ingest import (
    AudioChunk,
    AudioChunkAcceptedResponse,
    AudioStreamNotFoundError,
    AudioStreamState,
    AudioStreamSummaryResponse,
)
from .common_ground import CommonGroundHunter
from .jev import JevDecisionEngine
from .latency import LatencyTracker
from .llm import DisabledLLMClient, LLMClient, client_from_env, llm_is_configured
from .memory import ParticipantMemoryStore
from .models import (
    ConversationEvent,
    ConversationState,
    Decision,
    DecisionRequest,
    EventType,
    InterventionMode,
    NonverbalReaction,
    ParticipantProfile,
    RobotAction,
    SessionCreateRequest,
    Utterance,
    new_session_id,
)
from .topics import TopicEngine


def build_keyword_spotter(topic_engine: TopicEngine) -> KeywordSpotter:
    spotter = KeywordSpotter(aliases=DEFAULT_KEYWORD_ALIASES)
    spotter.add_terms(topic_engine.vocabulary())
    return spotter


class Facilitator:
    """1テーブル分の会話状態を持つファシリテーター。"""

    def __init__(
        self,
        state: ConversationState,
        jev: JevDecisionEngine,
        keyword_spotter: KeywordSpotter,
        memory_store: ParticipantMemoryStore,
    ) -> None:
        self.state = state
        self.jev = jev
        self.keyword_spotter = keyword_spotter
        self.memory_store = memory_store
        for profile in state.participants.values():
            self.register_participant(profile)

    def register_participant(self, profile: ParticipantProfile) -> None:
        self.state.participants[profile.participant_id] = profile
        self.keyword_spotter.add_terms(profile.interests)
        self.keyword_spotter.add_terms(profile.drink_preferences)
        self.memory_store.upsert_profile(profile)

    def ingest_utterance(self, utterance: Utterance) -> list[str]:
        keywords = self.keyword_spotter.extract(utterance.text)
        stored = utterance.model_copy(update={"keywords": keywords})
        self.state.last_utterance_at = stored.timestamp
        self.state.last_speaker_id = stored.speaker_id
        self.state.silence_seconds = 0.0
        if not stored.is_final:
            return keywords

        self.state.transcript.append(stored)
        if len(self.state.transcript) > 200:
            self.state.transcript = self.state.transcript[-200:]

        observed = self.state.observed_keywords.setdefault(stored.speaker_id, [])
        for keyword in keywords:
            if keyword not in observed:
                observed.append(keyword)
        if len(observed) > 80:
            del observed[:-80]
        self.memory_store.observe_terms(stored.speaker_id, keywords, source="asr")
        self._recalculate_turns()
        return keywords

    def ingest_event(self, event: ConversationEvent) -> None:
        if event.event_type == EventType.SILENCE:
            seconds = event.payload.get("seconds", event.payload.get("duration_seconds", 0.0))
            self.state.silence_seconds = max(0.0, float(seconds))
            return
        if event.event_type == EventType.LAUGHTER:
            speaker = event.speaker_id or str(event.payload.get("participant_id") or "")
            self.state.laughter_events.append(event.timestamp)
            if speaker:
                timestamps = self.state.laughter_by_participant.setdefault(speaker, [])
                timestamps.append(event.timestamp)
                del timestamps[:-20]
            laughing = {
                participant_id
                for participant_id, timestamps in self.state.laughter_by_participant.items()
                if any(event.timestamp - 6.0 <= timestamp <= event.timestamp + 0.1 for timestamp in timestamps)
            }
            if len(laughing) >= 2:
                self.state.shared_laughter_at = event.timestamp
            return
        if event.event_type == EventType.DRINK_LEVEL:
            participant_id = event.speaker_id or str(event.payload.get("participant_id") or "")
            if participant_id:
                self.state.drink_levels[participant_id] = min(1.0, max(0.0, float(event.payload.get("level", 0.0))))
            return
        if event.event_type == EventType.MEAL_PROGRESS:
            self.state.meal_progress = min(1.0, max(0.0, float(event.payload.get("progress", 0.0))))
            return
        if event.event_type == EventType.FACE_DIRECTION:
            participant_id = event.speaker_id or str(event.payload.get("participant_id") or "")
            if participant_id:
                self.state.face_directions[participant_id] = float(event.payload.get("angle_deg", 0.0))
            return

    async def stream_decide(self, request: DecisionRequest) -> AsyncIterator[NonverbalReaction | Decision]:
        async for item in self.jev.stream_decide(
            self.state,
            trigger=request.trigger,
            silence_seconds=request.silence_seconds,
            force=request.force,
        ):
            if isinstance(item, Decision):
                self._apply_decision(item)
            yield item

    async def decide(self, request: DecisionRequest) -> Decision:
        final_decision: Decision | None = None
        async for item in self.stream_decide(request):
            if isinstance(item, Decision):
                final_decision = item
        if final_decision is None:
            raise RuntimeError("decision stream ended without a final decision")
        return final_decision

    def _apply_decision(self, decision: Decision) -> None:
        if not decision.should_intervene:
            return
        now = time.time()
        self.state.last_intervention_at = now
        self.state.intervention_count += 1
        if decision.topic and decision.topic.topic_id not in self.state.used_topic_ids:
            self.state.used_topic_ids.append(decision.topic.topic_id)
        if decision.mode == InterventionMode.RETREAT:
            self.state.retreated = True
        elif any(command.action == RobotAction.APPROACH for command in decision.motions):
            self.state.retreated = False

        if decision.mode in {
            InterventionMode.TOPIC_SUPPLY,
            InterventionMode.COMMON_GROUND,
            InterventionMode.LOW_PRESSURE,
        }:
            self.state.silence_seconds = 0.0

    def _recalculate_turns(self) -> None:
        counts = self.state.utterance_counts()
        total = sum(counts.values())
        if not total or len(counts) < 2:
            self.state.turn_balance = 0.5
            return
        maximum = max(counts.values())
        minimum = min(counts.values())
        self.state.turn_balance = minimum / maximum if maximum else 1.0


class FacilitatorService:
    """複数セッションと共有リソースを管理するサービス層。"""

    def __init__(
        self,
        llm_client: LLMClient | None = None,
        memory_path: str | Path | None = None,
        latency_tracker: LatencyTracker | None = None,
    ) -> None:
        self.topic_engine = TopicEngine.default()
        effective_memory_path = memory_path if memory_path is not None else os.getenv("AIDA_MEMORY_PATH") or None
        self.memory_store = ParticipantMemoryStore(effective_memory_path)
        self.llm_client = llm_client or client_from_env()
        common_ground_hunter = CommonGroundHunter(self.memory_store)
        self.jev = JevDecisionEngine(
            llm_client=self.llm_client,
            topic_engine=self.topic_engine,
            common_ground_hunter=common_ground_hunter,
            memory_store=self.memory_store,
        )
        self.latency_tracker = latency_tracker or LatencyTracker()
        self._facilitators: dict[str, Facilitator] = {}
        self._participant_tokens: dict[str, dict[str, str]] = {}
        self._audio_streams: dict[str, dict[str, AudioStreamState]] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._sessions_lock = asyncio.Lock()

    @property
    def llm_configured(self) -> bool:
        return not isinstance(self.llm_client, DisabledLLMClient) or llm_is_configured()

    async def aclose(self) -> None:
        close = getattr(self.llm_client, "aclose", None)
        if close is not None:
            await close()

    async def create_session(self, request: SessionCreateRequest) -> ConversationState:
        participant_ids = [profile.participant_id for profile in request.participants]
        if len(participant_ids) != len(set(participant_ids)):
            raise ValueError("duplicate participant IDs")
        state = ConversationState(session_id=request.session_id or new_session_id())
        async with self._sessions_lock:
            if state.session_id in self._facilitators:
                raise ValueError("session already exists")
            for profile in request.participants:
                state.participants[profile.participant_id] = profile
            facilitator = Facilitator(state, self.jev, build_keyword_spotter(self.topic_engine), self.memory_store)
            self._facilitators[state.session_id] = facilitator
            self._participant_tokens[state.session_id] = {
                profile.participant_id: secrets.token_urlsafe(24) for profile in request.participants
            }
            self._locks[state.session_id] = asyncio.Lock()
        return state.model_copy(deep=True)

    def participant_tokens(self, session_id: str) -> dict[str, str]:
        self.facilitator(session_id)
        return dict(self._participant_tokens.get(session_id, {}))

    def participant_id_for_token(self, session_id: str, token: str) -> str | None:
        self.facilitator(session_id)
        for participant_id, expected in self._participant_tokens.get(session_id, {}).items():
            if secrets.compare_digest(expected.encode("utf-8"), token.encode("utf-8")):
                return participant_id
        return None

    def facilitator(self, session_id: str) -> Facilitator:
        try:
            return self._facilitators[session_id]
        except KeyError as exc:
            raise KeyError(f"unknown session: {session_id}") from exc

    def _session_lock(self, session_id: str) -> asyncio.Lock:
        self.facilitator(session_id)
        return self._locks[session_id]

    async def ingest_audio_chunk(self, session_id: str, chunk: AudioChunk) -> AudioChunkAcceptedResponse:
        async with self._session_lock(session_id):
            streams = self._audio_streams.setdefault(session_id, {})
            stream = streams.get(chunk.stream_id)
            if stream is None:
                stream = AudioStreamState(stream_id=chunk.stream_id)
                streams[chunk.stream_id] = stream
            stream.accept(chunk)
            return stream.acknowledgement(session_id, chunk)

    async def audio_stream_summary(self, session_id: str, stream_id: str) -> AudioStreamSummaryResponse:
        async with self._session_lock(session_id):
            try:
                stream = self._audio_streams.get(session_id, {})[stream_id]
            except KeyError as exc:
                raise AudioStreamNotFoundError(f"unknown audio stream: {stream_id}") from exc
            return stream.summary(session_id)

    async def ingest_utterance(self, session_id: str, utterance: Utterance) -> tuple[ConversationState, list[str]]:
        async with self._locks[session_id]:
            facilitator = self.facilitator(session_id)
            keywords = facilitator.ingest_utterance(utterance)
            return facilitator.state.model_copy(deep=True), keywords

    async def ingest_event(self, session_id: str, event: ConversationEvent) -> ConversationState:
        async with self._locks[session_id]:
            facilitator = self.facilitator(session_id)
            facilitator.ingest_event(event)
            return facilitator.state.model_copy(deep=True)

    async def stream_decision(
        self, session_id: str, request: DecisionRequest
    ) -> AsyncIterator[NonverbalReaction | Decision]:
        async with self._locks[session_id]:
            facilitator = self.facilitator(session_id)
            async for item in facilitator.stream_decide(request):
                if isinstance(item, Decision):
                    self.latency_tracker.record(
                        item.trace.total_ms,
                        item.trace.stage_ms,
                        reaction_ready_ms=item.trace.reaction_ready_ms,
                    )
                yield item

    async def decide(self, session_id: str, request: DecisionRequest) -> Decision:
        final_decision: Decision | None = None
        async for item in self.stream_decision(session_id, request):
            if isinstance(item, Decision):
                final_decision = item
        if final_decision is None:
            raise RuntimeError("decision stream ended without a final decision")
        return final_decision

    async def state(self, session_id: str) -> ConversationState:
        async with self._locks[session_id]:
            return self.facilitator(session_id).state.model_copy(deep=True)

    def forget_participant(self, session_id: str, participant_id: str) -> bool:
        facilitator = self.facilitator(session_id)
        if participant_id in facilitator.state.participants:
            facilitator.state.participants[participant_id].consent_to_memory = False
        return self.memory_store.forget(participant_id)
