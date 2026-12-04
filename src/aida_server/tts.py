"""小声TTSの出力計画。

音声合成そのものは頭部側が担う。サーバーは音量・速度・声色を明示した
発話コマンドを返し、合成失敗時にもテキストを確認できるようにする。
"""

from __future__ import annotations

import re

from .models import SpeechPlan

_WHITESPACE = re.compile(r"\s+")


class WhisperTTSPlanner:
    max_chars = 90

    def normalize(self, plan: SpeechPlan) -> SpeechPlan:
        text = _WHITESPACE.sub(" ", plan.text).strip()
        if len(text) > self.max_chars:
            text = text[: self.max_chars - 1].rstrip("、。 ") + "。"
        return plan.model_copy(update={"text": text, "volume": "whisper", "rate": min(plan.rate, 0.95)})

    def to_robot_payload(self, plan: SpeechPlan) -> dict[str, object]:
        normalized = self.normalize(plan)
        return {
            "type": "tts.speak",
            "text": normalized.text,
            "voice": {
                "volume": normalized.volume,
                "gain": 0.32,
                "rate": normalized.rate,
                "tone": normalized.tone,
            },
            "target_participant_id": normalized.target_participant_id,
            "reason": normalized.reason,
        }
