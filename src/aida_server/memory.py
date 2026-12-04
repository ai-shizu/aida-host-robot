"""参加者メモリ。

同意がある参加者について、生ログではなく興味語の集計だけを保存する。
削除要求は即時にファイルへ反映する。デフォルトはインメモリで、
`memory_path` を渡した場合だけローカルJSONに永続化する。
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Literal

from .models import MemoryObservation, MemoryRecord, ParticipantProfile


class ParticipantMemoryStore:
    def __init__(self, memory_path: str | Path | None = None) -> None:
        self.memory_path = Path(memory_path) if memory_path else None
        self._records: dict[str, MemoryRecord] = {}
        self._lock = threading.Lock()
        if self.memory_path:
            self._load()

    def _load(self) -> None:
        assert self.memory_path is not None
        if not self.memory_path.exists():
            return
        try:
            raw = json.loads(self.memory_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return
        for participant_id, value in raw.get("participants", {}).items():
            try:
                record = MemoryRecord.model_validate(value)
            except ValueError:
                continue
            if record.consent_to_memory:
                self._records[participant_id] = record

    def _flush_locked(self) -> None:
        if not self.memory_path:
            return
        self.memory_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "participants": {
                participant_id: record.model_dump(mode="json")
                for participant_id, record in sorted(self._records.items())
                if record.consent_to_memory
            },
        }
        tmp_path = self.memory_path.with_suffix(self.memory_path.suffix + ".tmp")
        fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(payload, file, ensure_ascii=False, indent=2)
        os.replace(tmp_path, self.memory_path)
        os.chmod(self.memory_path, 0o600)

    def upsert_profile(self, profile: ParticipantProfile) -> MemoryRecord | None:
        """プロフィールを反映する。同意がなければ既存メモリも消す。"""

        with self._lock:
            if not profile.consent_to_memory:
                self._records.pop(profile.participant_id, None)
                self._flush_locked()
                return None

            record = self._records.get(profile.participant_id) or MemoryRecord(
                participant_id=profile.participant_id,
                display_name=profile.display_name,
                consent_to_memory=True,
            )
            record.display_name = profile.display_name
            record.consent_to_memory = True
            record.drink_preferences = list(profile.drink_preferences)
            now = time.time()
            for term in profile.interests:
                observation = record.interests.get(term)
                if observation:
                    observation.count += 1
                    observation.last_seen_at = now
                else:
                    record.interests[term] = MemoryObservation(term=term, source="profile")
            record.updated_at = now
            self._records[profile.participant_id] = record
            self._flush_locked()
            return record

    def observe_terms(
        self,
        participant_id: str,
        terms: list[str],
        source: Literal["profile", "asr", "manual"] = "asr",
    ) -> bool:
        """同意済みの参加者にだけ観測語を追加する。保存したかを返す。"""

        if not terms:
            return False
        with self._lock:
            record = self._records.get(participant_id)
            if not record or not record.consent_to_memory:
                return False
            now = time.time()
            for term in terms:
                observation = record.interests.get(term)
                if observation:
                    observation.count += 1
                    observation.last_seen_at = now
                else:
                    record.interests[term] = MemoryObservation(term=term, source=source)
            record.updated_at = now
            self._flush_locked()
            return True

    def get(self, participant_id: str) -> MemoryRecord | None:
        with self._lock:
            record = self._records.get(participant_id)
            if record and record.consent_to_memory:
                return record.model_copy(deep=True)
            return None

    def interests(self, participant_id: str) -> list[str]:
        record = self.get(participant_id)
        if not record:
            return []
        return sorted(record.interests, key=lambda term: (-record.interests[term].count, term))

    def forget(self, participant_id: str) -> bool:
        with self._lock:
            existed = participant_id in self._records
            self._records.pop(participant_id, None)
            self._flush_locked()
            return existed

    def export(self, participant_id: str) -> dict[str, object] | None:
        record = self.get(participant_id)
        return record.model_dump(mode="json") if record else None

    def clear(self) -> None:
        with self._lock:
            self._records.clear()
            self._flush_locked()
