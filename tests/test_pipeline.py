from __future__ import annotations

import asyncio
import time

from aida_server.facilitator import FacilitatorService
from aida_server.models import Decision, DecisionRequest, NonverbalReaction, Utterance

from .conftest import create_session


class ParallelPipelineLLM:
    async def complete_text(self, task, instructions, payload, timeout_seconds, max_tokens=220):
        await asyncio.sleep(0.4)
        return "コーヒーの話、少しだけ置いていきますね。"

    async def complete_json(self, task, instructions, payload, timeout_seconds, max_tokens=220):
        await asyncio.sleep(0.25)
        return {"mode": "topic_supply", "confidence": 0.8, "reason": "沈黙への介入", "topic_id": ""}


async def test_reaction_streams_before_speech_generation_finishes(service, participants):
    service = FacilitatorService(llm_client=ParallelPipelineLLM())
    state = await create_session(service, participants)

    stream = service.stream_decision(state.session_id, DecisionRequest(trigger="silence", silence_seconds=9.0))
    started = time.perf_counter()
    first = await stream.__anext__()
    first_seen_ms = (time.perf_counter() - started) * 1000
    rest = [item async for item in stream]

    assert isinstance(first, NonverbalReaction)
    assert first_seen_ms < 300
    assert first.ready_ms < 300
    assert first.provisional
    assert first.motions
    assert rest
    final = rest[-1]
    assert isinstance(final, Decision)
    assert final.decision_id == first.decision_id
    assert final.trace.reaction_ready_ms == first.ready_ms
    assert final.speech is not None
    assert final.tts is not None
    assert final.trace.total_ms < 2000
    assert final.motions
    assert final.remaining_motions
    if final.mode == first.mode:
        immediate = first.motions[0]
        full_first = next(command for command in final.motions if command.action == immediate.action)
        remaining_first = next(command for command in final.remaining_motions if command.action == immediate.action)
        assert immediate.duration_ms + remaining_first.duration_ms == full_first.duration_ms
    else:
        assert final.remaining_motions == final.motions


async def test_reaction_continuation_completes_first_motion_without_repeating_it(service, participants):
    state = await create_session(service, participants)
    await service.ingest_utterance(state.session_id, Utterance(speaker_id="p1", text="コーヒーが好きです"))
    await service.ingest_utterance(state.session_id, Utterance(speaker_id="p2", text="私もコーヒーが好きです"))

    stream = service.stream_decision(state.session_id, DecisionRequest(trigger="silence", silence_seconds=9.0))
    reaction = await stream.__anext__()
    final = [item async for item in stream][-1]

    assert isinstance(reaction, NonverbalReaction)
    assert isinstance(final, Decision)
    assert final.mode == reaction.mode
    immediate = reaction.motions[0]
    full_first = final.motions[0]
    remaining_first = final.remaining_motions[0]
    assert immediate.action == full_first.action == remaining_first.action
    assert immediate.duration_ms + remaining_first.duration_ms == full_first.duration_ms


async def test_decision_contains_normal_volume_tts_robot_command(service, participants):
    state = await create_session(service, participants)

    decision = await service.decide(state.session_id, DecisionRequest(trigger="silence", silence_seconds=9.0))

    assert decision.speech is not None
    assert decision.tts is not None
    assert decision.tts.type == "tts.speak"
    assert decision.tts.text == decision.speech.text
    assert decision.tts.voice.volume == "normal"
    assert decision.tts.voice.gain == 0.8
    assert decision.tts.voice.rate == 1.0
    assert decision.tts.voice.tone == "warm"


async def test_participant_keywords_do_not_leak_between_sessions(service, participants):
    custom_participants = [profile.model_copy(deep=True) for profile in participants]
    custom_participants[0].interests = [*custom_participants[0].interests, "紙飛行機"]
    first_state = await create_session(service, custom_participants)
    second_state = await create_session(service, participants)

    _, first_keywords = await service.ingest_utterance(
        first_state.session_id,
        Utterance(speaker_id="p1", text="紙飛行機を作るのが好きです"),
    )
    _, second_keywords = await service.ingest_utterance(
        second_state.session_id,
        Utterance(speaker_id="p1", text="紙飛行機を作るのが好きです"),
    )

    assert "紙飛行機" in first_keywords
    assert "紙飛行機" not in second_keywords
