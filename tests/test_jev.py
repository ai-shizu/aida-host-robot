from __future__ import annotations

import asyncio
import time

from aida_server.facilitator import FacilitatorService
from aida_server.models import ConversationEvent, DecisionRequest, EventType, RobotAction, Utterance

from .conftest import create_session


class SlowLLM:
    async def complete_text(self, task, instructions, payload, timeout_seconds, max_tokens=220):
        await asyncio.sleep(5)
        return "遅い応答"

    async def complete_json(self, task, instructions, payload, timeout_seconds, max_tokens=220):
        await asyncio.sleep(5)
        return {}


async def test_common_ground_is_selected_for_silence(service, participants):
    state = await create_session(service, participants)
    await service.ingest_utterance(state.session_id, Utterance(speaker_id="p1", text="コーヒーをよく飲みます"))
    await service.ingest_utterance(state.session_id, Utterance(speaker_id="p2", text="私もコーヒーが好きです"))

    decision = await service.decide(state.session_id, DecisionRequest(trigger="silence", silence_seconds=9.0))

    assert decision.mode.value == "common_ground"
    assert decision.should_intervene
    assert decision.common_ground is not None
    assert decision.common_ground.term == "コーヒー"
    assert decision.speech is not None
    assert "コーヒー" in decision.speech.text
    assert any(command.action == RobotAction.APPROACH for command in decision.motions)
    assert decision.trace.total_ms < 2000


async def test_topic_supply_when_no_common_ground(service, participants):
    participants[0].interests = ["映画"]
    participants[1].interests = ["音楽"]
    state = await create_session(service, participants)

    decision = await service.decide(state.session_id, DecisionRequest(trigger="silence", silence_seconds=8.0))

    assert decision.mode.value == "topic_supply"
    assert decision.should_intervene
    assert decision.topic is not None
    assert decision.speech is not None
    assert decision.speech.volume == "whisper"
    assert any(command.action == RobotAction.NOD for command in decision.motions)


async def test_retreat_when_pair_is_engaged(service, participants):
    state = await create_session(service, participants)
    now = time.time()
    for index in range(8):
        speaker = "p1" if index % 2 == 0 else "p2"
        await service.ingest_utterance(
            state.session_id,
            Utterance(speaker_id=speaker, text=f"最近の旅行の話 {index}", timestamp=now + index * 0.1),
        )
    await service.ingest_event(
        state.session_id,
        ConversationEvent(event_type=EventType.LAUGHTER, speaker_id="p1", timestamp=now + 1.0),
    )
    decision = await service.decide(state.session_id, DecisionRequest(trigger="interval", silence_seconds=0.0))
    assert decision.mode.value in {"observe", "acknowledge"}

    await service.ingest_event(
        state.session_id,
        ConversationEvent(event_type=EventType.LAUGHTER, speaker_id="p2", timestamp=now + 2.0),
    )
    decision = await service.decide(
        state.session_id, DecisionRequest(trigger="interval", silence_seconds=0.0, force=True)
    )

    assert decision.mode.value == "retreat"
    assert decision.should_intervene
    assert any(command.action == RobotAction.RETREAT for command in decision.motions)
    assert any(command.action == RobotAction.DIM_FACE for command in decision.motions)


async def test_shared_laughter_uses_joy_without_game_elements(service, participants):
    state = await create_session(service, participants)
    now = time.time()
    await service.ingest_event(
        state.session_id,
        ConversationEvent(event_type=EventType.LAUGHTER, speaker_id="p1", timestamp=now),
    )
    await service.ingest_event(
        state.session_id,
        ConversationEvent(event_type=EventType.LAUGHTER, speaker_id="p2", timestamp=now + 0.5),
    )

    decision = await service.decide(state.session_id, DecisionRequest(trigger="laughter"))

    assert decision.mode.value == "acknowledge"
    assert any(command.action == RobotAction.JOY for command in decision.motions)
    assert decision.speech is None


async def test_intervention_cooldown_avoids_pressure(service, participants):
    state = await create_session(service, participants)
    first = await service.decide(state.session_id, DecisionRequest(trigger="silence", silence_seconds=8.0))
    assert first.should_intervene

    second = await service.decide(state.session_id, DecisionRequest(trigger="silence", silence_seconds=9.0))

    assert second.mode.value == "observe"
    assert not second.should_intervene
    assert "直前に介入" in second.reasons[0]


async def test_slow_llm_falls_back_inside_latency_budget(participants):
    service = FacilitatorService(llm_client=SlowLLM())
    state = await create_session(service, participants)

    decision = await service.decide(state.session_id, DecisionRequest(trigger="silence", silence_seconds=9.0))

    assert decision.should_intervene
    assert decision.speech is not None
    assert decision.trace.llm_timed_out
    assert decision.trace.fallback_used
    assert decision.trace.total_ms < 2000


async def test_disliked_shared_term_is_not_common_ground(service, participants):
    participants[0].interests = []
    participants[1].interests = []
    state = await create_session(service, participants)
    await service.ingest_utterance(state.session_id, Utterance(speaker_id="p1", text="コーヒーは苦手です"))
    await service.ingest_utterance(state.session_id, Utterance(speaker_id="p2", text="私もコーヒーは苦手です"))

    decision = await service.decide(state.session_id, DecisionRequest(trigger="silence", silence_seconds=9.0))

    assert decision.mode.value != "common_ground"
    assert decision.common_ground is None


async def test_interim_asr_keywords_are_not_persisted(service, participants):
    state = await create_session(service, participants)
    _, keywords = await service.ingest_utterance(
        state.session_id, Utterance(speaker_id="p1", text="猫が好き", is_final=False)
    )

    assert "猫" in keywords
    assert "猫" not in service.memory_store.interests("p1")
    assert "猫" not in service.facilitator(state.session_id).state.observed_keywords.get("p1", [])

    await service.ingest_utterance(state.session_id, Utterance(speaker_id="p1", text="猫は少し苦手です"))
    assert "猫" not in service.memory_store.interests("p1")


async def test_reapproach_clears_retreated_state(service, participants):
    state = await create_session(service, participants)
    facilitator = service.facilitator(state.session_id)
    facilitator.state.retreated = True

    decision = await service.decide(
        state.session_id, DecisionRequest(trigger="silence", silence_seconds=9.0, force=True)
    )

    assert any(command.action == RobotAction.APPROACH for command in decision.motions)
    assert facilitator.state.retreated is False
