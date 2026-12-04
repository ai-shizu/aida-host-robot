from __future__ import annotations

import pytest

from aida_server.facilitator import FacilitatorService
from aida_server.llm import MockLLMClient
from aida_server.models import ParticipantProfile, SessionCreateRequest


@pytest.fixture
def service() -> FacilitatorService:
    return FacilitatorService(llm_client=MockLLMClient(latency_ms=1.0))


@pytest.fixture
def participants() -> list[ParticipantProfile]:
    return [
        ParticipantProfile(
            participant_id="p1",
            display_name="Aさん",
            consent_to_memory=True,
            interests=["コーヒー", "旅行"],
        ),
        ParticipantProfile(
            participant_id="p2",
            display_name="Bさん",
            consent_to_memory=True,
            interests=["コーヒー", "写真"],
        ),
    ]


async def create_session(service: FacilitatorService, participants: list[ParticipantProfile]):
    return await service.create_session(SessionCreateRequest(participants=participants))
