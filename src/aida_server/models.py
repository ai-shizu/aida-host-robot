"""判断層でやり取りするデータモデル。

ハード側・音声側・LLM側の境界をここに集約し、生の会話ログではなく
判断に必要な最小限の状態を扱う。
"""

from __future__ import annotations

import time
import uuid
from enum import Enum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def utc_now() -> float:
    return time.time()


def new_session_id() -> str:
    return f"aida-{uuid.uuid4().hex[:12]}"


AudioId = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]


class EventType(str, Enum):
    UTTERANCE = "utterance"
    SILENCE = "silence"
    LAUGHTER = "laughter"
    DRINK_LEVEL = "drink_level"
    MEAL_PROGRESS = "meal_progress"
    FACE_DIRECTION = "face_direction"
    SYSTEM = "system"


class InterventionMode(str, Enum):
    OBSERVE = "observe"
    RETREAT = "retreat"
    TOPIC_SUPPLY = "topic_supply"
    COMMON_GROUND = "common_ground"
    LOW_PRESSURE = "low_pressure"
    ACKNOWLEDGE = "acknowledge"
    MESSAGE_RELAY = "message_relay"


class RobotAction(str, Enum):
    HOLD = "hold"
    APPROACH = "approach"
    TURN_TO = "turn_to"
    RETREAT = "retreat"
    NOD = "nod"
    DENY = "deny"
    JOY = "joy"
    PROMPT = "prompt"
    DIM_FACE = "dim_face"
    RESTORE_FACE = "restore_face"


class ParticipantProfile(BaseModel):
    participant_id: str
    display_name: str
    consent_to_memory: bool = False
    interests: list[str] = Field(default_factory=list)
    drink_preferences: list[str] = Field(default_factory=list)
    notes: str = ""

    @field_validator("interests", "drink_preferences")
    @classmethod
    def normalize_terms(cls, values: list[str]) -> list[str]:
        normalized: list[str] = []
        for value in values:
            term = value.strip()
            if term and term not in normalized:
                normalized.append(term)
        return normalized


class Utterance(BaseModel):
    speaker_id: str
    text: str
    timestamp: float = Field(default_factory=utc_now)
    confidence: float = 1.0
    keywords: list[str] = Field(default_factory=list)
    is_final: bool = True


class ConversationEvent(BaseModel):
    event_type: EventType
    timestamp: float = Field(default_factory=utc_now)
    speaker_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class ConversationState(BaseModel):
    session_id: str = Field(default_factory=new_session_id)
    participants: dict[str, ParticipantProfile] = Field(default_factory=dict)
    transcript: list[Utterance] = Field(default_factory=list)
    last_utterance_at: float | None = None
    last_speaker_id: str | None = None
    last_intervention_at: float | None = None
    silence_seconds: float = 0.0
    laughter_events: list[float] = Field(default_factory=list)
    laughter_by_participant: dict[str, list[float]] = Field(default_factory=dict)
    shared_laughter_at: float | None = None
    engagement_score: float = 0.5
    turn_balance: float = 0.5
    drink_levels: dict[str, float] = Field(default_factory=dict)
    meal_progress: float = 0.0
    face_directions: dict[str, float] = Field(default_factory=dict)
    used_topic_ids: list[str] = Field(default_factory=list)
    observed_keywords: dict[str, list[str]] = Field(default_factory=dict)
    retreated: bool = False
    intervention_count: int = 0

    def utterance_counts(self) -> dict[str, int]:
        counts = {participant_id: 0 for participant_id in self.participants}
        for utterance in self.transcript:
            counts[utterance.speaker_id] = counts.get(utterance.speaker_id, 0) + 1
        return counts


class TopicCandidate(BaseModel):
    topic_id: str
    category: str
    prompt: str
    score: float
    matched_terms: list[str] = Field(default_factory=list)
    pressure: Literal["low", "medium"] = "low"
    followups: list[str] = Field(default_factory=list)


class CommonGround(BaseModel):
    term: str
    participant_ids: list[str]
    score: float
    evidence: list[str] = Field(default_factory=list)


class SpeechPlan(BaseModel):
    text: str
    target_participant_id: str | None = None
    volume: Literal["normal"] = "normal"
    rate: float = 1.0
    tone: Literal["warm", "neutral", "playful"] = "warm"
    reason: str = ""


class TTSVoice(BaseModel):
    volume: Literal["normal"] = "normal"
    gain: float = Field(default=0.8, ge=0.0, le=1.0)
    rate: float = 1.0
    tone: Literal["warm", "neutral", "playful"] = "warm"


class TTSCommand(BaseModel):
    type: Literal["tts.speak"] = "tts.speak"
    text: str
    voice: TTSVoice
    target_participant_id: str | None = None
    reason: str = ""


class AudioIngestRequest(BaseModel):
    audio_id: AudioId | None = None
    sample_rate_hz: Literal[16000]
    channels: Literal[1]
    sample_format: Literal["pcm_s16le"]
    pcm_base64: str
    gain: float = Field(default=0.8, ge=0.0, le=1.0)

    @model_validator(mode="before")
    @classmethod
    def reject_null_audio_id(cls, data: Any) -> Any:
        if isinstance(data, dict) and "audio_id" in data and data["audio_id"] is None:
            raise ValueError("audio_id must be a string")
        return data


class AudioIngestResponse(BaseModel):
    audio_id: AudioId
    frame_count: int
    byte_count: int
    chunk_count: int
    chunk_frames: int
    crc32: str


class AudioStartMessage(BaseModel):
    type: Literal["audio.start"] = "audio.start"
    audio_id: AudioId
    sample_rate_hz: Literal[16000] = 16000
    channels: Literal[1] = 1
    sample_format: Literal["pcm_s16le"] = "pcm_s16le"
    frame_count: int
    chunk_count: int
    chunk_frames: int
    gain: float
    crc32: str


class AudioEndMessage(BaseModel):
    type: Literal["audio.end"] = "audio.end"
    audio_id: AudioId
    frame_count: int
    chunk_count: int
    crc32: str


class BodyAudioStatusMessage(BaseModel):
    model_config = ConfigDict(extra="allow")

    type: Literal["audio.accepted", "audio.completed", "audio.error"]
    audio_id: AudioId


class AudioTransferStatusEntry(BaseModel):
    audio_id: AudioId
    type: Literal["audio.accepted", "audio.completed", "audio.error"]
    received_at: float
    details: dict[str, Any] = Field(default_factory=dict)


class AudioTransferStatusResponse(BaseModel):
    session_id: str
    receiver_connected: bool
    statuses: list[AudioTransferStatusEntry] = Field(default_factory=list)


class MotionCommand(BaseModel):
    """BB-8式ボディへの高水準コマンド。

    `linear_*` はテーブル座標の正規化速度(-1..1)で、頭の向きとは独立。
    `head_yaw_rate_dps` はその場旋回による頭の舵取り速度。実機側では
    安全上限とToF縁検知がこれらより優先される。
    """

    action: RobotAction
    target_participant_id: str | None = None
    intensity: float = Field(default=0.5, ge=0.0, le=1.0)
    duration_ms: int = Field(default=700, ge=0, le=5000)
    linear_x: float | None = Field(default=None, ge=-1.0, le=1.0)
    linear_y: float | None = Field(default=None, ge=-1.0, le=1.0)
    head_yaw_rate_dps: float | None = Field(default=None, ge=-180.0, le=180.0)
    keep_face_direction: bool = True
    reason: str = ""


class LatencyTrace(BaseModel):
    stage_ms: dict[str, float] = Field(default_factory=dict)
    llm_ms: float = 0.0
    total_ms: float = 0.0
    reaction_ready_ms: float | None = None
    llm_used: bool = False
    llm_timed_out: bool = False
    fallback_used: bool = False


class NonverbalReaction(BaseModel):
    """発話生成を待たずに先へ出す低振幅の身体反応。"""

    decision_id: str
    session_id: str
    mode: InterventionMode
    motions: list[MotionCommand] = Field(default_factory=list)
    priority: float = Field(default=0.0, ge=0.0, le=1.0)
    ready_ms: float = 0.0
    provisional: bool = True
    created_at: float = Field(default_factory=utc_now)


class Decision(BaseModel):
    decision_id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    session_id: str
    mode: InterventionMode
    should_intervene: bool
    priority: float = Field(default=0.0, ge=0.0, le=1.0)
    speech: SpeechPlan | None = None
    tts: TTSCommand | None = None
    motions: list[MotionCommand] = Field(default_factory=list)
    remaining_motions: list[MotionCommand] = Field(default_factory=list)
    topic: TopicCandidate | None = None
    common_ground: CommonGround | None = None
    reasons: list[str] = Field(default_factory=list)
    trace: LatencyTrace = Field(default_factory=LatencyTrace)
    created_at: float = Field(default_factory=utc_now)


class DecisionRequest(BaseModel):
    trigger: Literal["silence", "laughter", "manual", "interval", "startup"] = "manual"
    silence_seconds: float | None = Field(default=None, ge=0.0)
    force: bool = False


class SessionCreateRequest(BaseModel):
    participants: list[ParticipantProfile]
    session_id: str | None = None


class SessionCreateResponse(ConversationState):
    participant_tokens: dict[str, str] = Field(default_factory=dict)


class UtteranceIngestResponse(BaseModel):
    session_id: str
    keywords: list[str]
    state: ConversationState


class MemoryObservation(BaseModel):
    term: str
    count: int = 1
    first_seen_at: float = Field(default_factory=utc_now)
    last_seen_at: float = Field(default_factory=utc_now)
    source: Literal["profile", "asr", "manual"] = "asr"


class MemoryRecord(BaseModel):
    participant_id: str
    display_name: str = ""
    consent_to_memory: bool = False
    interests: dict[str, MemoryObservation] = Field(default_factory=dict)
    drink_preferences: list[str] = Field(default_factory=list)
    created_at: float = Field(default_factory=utc_now)
    updated_at: float = Field(default_factory=utc_now)


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    version: str
    llm_configured: bool
    latency_target_ms: int
