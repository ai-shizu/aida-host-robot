from __future__ import annotations

import stat

from aida_server.memory import ParticipantMemoryStore
from aida_server.models import ParticipantProfile


def test_memory_requires_consent_and_can_be_deleted(tmp_path):
    path = tmp_path / "memory.json"
    store = ParticipantMemoryStore(path)

    private = ParticipantProfile(
        participant_id="private", display_name="非同意", consent_to_memory=False, interests=["コーヒー"]
    )
    assert store.upsert_profile(private) is None
    assert store.get("private") is None
    assert not store.observe_terms("private", ["コーヒー"])

    public = ParticipantProfile(
        participant_id="public", display_name="同意", consent_to_memory=True, interests=["旅行"]
    )
    assert store.upsert_profile(public) is not None
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert store.observe_terms("public", ["コーヒー"])
    assert store.get("public") is not None
    assert set(store.interests("public")) == {"旅行", "コーヒー"}

    reloaded = ParticipantMemoryStore(path)
    assert set(reloaded.interests("public")) == {"旅行", "コーヒー"}
    assert reloaded.forget("public")
    assert reloaded.get("public") is None

    reloaded_again = ParticipantMemoryStore(path)
    assert reloaded_again.get("public") is None


def test_revoking_consent_deletes_existing_memory(tmp_path):
    store = ParticipantMemoryStore(tmp_path / "memory.json")
    participant_id = "p1"
    store.upsert_profile(
        ParticipantProfile(participant_id=participant_id, display_name="A", consent_to_memory=True, interests=["猫"])
    )
    assert store.get(participant_id) is not None

    store.upsert_profile(
        ParticipantProfile(participant_id=participant_id, display_name="A", consent_to_memory=False, interests=[])
    )

    assert store.get(participant_id) is None
