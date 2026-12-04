"""話題コーパスの検索とスコアリング。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any

from .asr import normalize_term
from .models import ConversationState, TopicCandidate


@dataclass(frozen=True)
class TopicEntry:
    topic_id: str
    category: str
    prompt: str
    keywords: tuple[str, ...]
    interest_tags: tuple[str, ...]
    followups: tuple[str, ...]
    pressure: str
    contexts: tuple[str, ...]

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> TopicEntry:
        return cls(
            topic_id=str(value["id"]),
            category=str(value["category"]),
            prompt=str(value["prompt"]),
            keywords=tuple(str(v) for v in value.get("keywords", [])),
            interest_tags=tuple(str(v) for v in value.get("interest_tags", [])),
            followups=tuple(str(v) for v in value.get("followups", [])),
            pressure=str(value.get("pressure", "low")),
            contexts=tuple(str(v) for v in value.get("contexts", [])),
        )


class TopicEngine:
    def __init__(self, entries: list[TopicEntry]) -> None:
        if not entries:
            raise ValueError("topic corpus is empty")
        self.entries = entries

    @classmethod
    def from_json_path(cls, path: str | Path) -> TopicEngine:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls([TopicEntry.from_dict(item) for item in raw])

    @classmethod
    def default(cls) -> TopicEngine:
        resource = resources.files("aida_server.data").joinpath("topics.json")
        raw = json.loads(resource.read_text(encoding="utf-8"))
        return cls([TopicEntry.from_dict(item) for item in raw])

    def vocabulary(self) -> list[str]:
        terms: list[str] = []
        for entry in self.entries:
            for term in (*entry.keywords, *entry.interest_tags):
                if term not in terms:
                    terms.append(term)
        return terms

    def score(
        self,
        state: ConversationState,
        participant_interests: dict[str, list[str]] | None = None,
        context: str = "silence",
        limit: int = 5,
    ) -> list[TopicCandidate]:
        positive_terms: dict[str, str] = {}
        for terms in (participant_interests or {}).values():
            for term in terms:
                positive_terms.setdefault(normalize_term(term), term)
        for terms in state.observed_keywords.values():
            for term in terms:
                positive_terms.setdefault(normalize_term(term), term)
        for utterance in state.transcript[-30:]:
            for term in utterance.keywords:
                positive_terms.setdefault(normalize_term(term), term)

        used = set(state.used_topic_ids)
        candidates: list[TopicCandidate] = []
        for entry in self.entries:
            matched: list[str] = []
            for term in (*entry.keywords, *entry.interest_tags):
                normalized = normalize_term(term)
                if normalized in positive_terms:
                    matched.append(positive_terms[normalized])

            score = 0.22
            score += min(0.48, 0.16 * len(set(matched)))
            if context in entry.contexts:
                score += 0.16
            if entry.pressure == "low":
                score += 0.06
            if entry.topic_id in used:
                score -= 0.55
            if state.silence_seconds >= 20 and entry.pressure == "medium":
                score -= 0.06
            if state.meal_progress > 0.2 and "meal" in entry.contexts:
                score += 0.08
            if any(level < 0.35 for level in state.drink_levels.values()) and "drink" in entry.contexts:
                score += 0.08

            candidates.append(
                TopicCandidate(
                    topic_id=entry.topic_id,
                    category=entry.category,
                    prompt=entry.prompt,
                    score=round(max(0.0, min(1.0, score)), 3),
                    matched_terms=sorted(set(matched)),
                    pressure="medium" if entry.pressure == "medium" else "low",
                    followups=list(entry.followups),
                )
            )
        candidates.sort(key=lambda candidate: (-candidate.score, candidate.topic_id))
        return candidates[:limit]

    def entry(self, topic_id: str) -> TopicEntry | None:
        for item in self.entries:
            if item.topic_id == topic_id:
                return item
        return None
