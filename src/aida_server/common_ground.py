"""共通点ハンター。"""

from __future__ import annotations

from .asr import normalize_term
from .memory import ParticipantMemoryStore
from .models import CommonGround, ConversationState


class CommonGroundHunter:
    def __init__(self, memory_store: ParticipantMemoryStore | None = None) -> None:
        self.memory_store = memory_store

    def _terms_for(self, state: ConversationState, participant_id: str) -> dict[str, str]:
        terms: dict[str, str] = {}
        profile = state.participants.get(participant_id)
        if profile:
            for term in profile.interests:
                terms.setdefault(normalize_term(term), term)
        for term in state.observed_keywords.get(participant_id, []):
            terms.setdefault(normalize_term(term), term)
        if self.memory_store:
            for term in self.memory_store.interests(participant_id):
                terms.setdefault(normalize_term(term), term)
        return {key: value for key, value in terms.items() if key}

    def find(self, state: ConversationState, limit: int = 3) -> list[CommonGround]:
        participant_ids = list(state.participants)
        if len(participant_ids) < 2:
            return []
        by_participant = {participant_id: self._terms_for(state, participant_id) for participant_id in participant_ids}
        first_id, second_id = participant_ids[:2]
        first = by_participant[first_id]
        second = by_participant[second_id]
        shared = sorted(set(first) & set(second))
        results: list[CommonGround] = []
        for normalized in shared:
            evidence = [
                f"{state.participants[first_id].display_name}: {first[normalized]}",
                f"{state.participants[second_id].display_name}: {second[normalized]}",
            ]
            score = 0.62
            for participant_id, terms in ((first_id, first), (second_id, second)):
                observations = state.observed_keywords.get(participant_id, [])
                if terms[normalized] in observations:
                    score += 0.12
                if terms[normalized] in state.participants[participant_id].interests:
                    score += 0.08
            results.append(
                CommonGround(
                    term=first[normalized],
                    participant_ids=[first_id, second_id],
                    score=round(min(score, 1.0), 3),
                    evidence=evidence,
                )
            )
        results.sort(key=lambda item: (-item.score, item.term))
        return results[:limit]
