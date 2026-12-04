"""高速判断LLM Jev のオーケストレーション。

小さな判断(信号評価・介入モード分類・話題選択・発話生成)を段階的に
組み合わせる。LLMには短いJSONのモード判断と発話文生成を任せ、
安全ガードと deterministic fallback を常に持つ。
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from .common_ground import CommonGroundHunter
from .latency import LatencyBudget, StageTimer
from .llm import DisabledLLMClient, LLMClient, LLMError, LLMTimeout
from .memory import ParticipantMemoryStore
from .models import (
    CommonGround,
    ConversationState,
    Decision,
    InterventionMode,
    LatencyTrace,
    NonverbalReaction,
    SpeechPlan,
    TopicCandidate,
)
from .motion import MotionPlanner
from .topics import TopicEngine
from .tts import WhisperTTSPlanner


@dataclass(frozen=True)
class ModeJudgment:
    mode: InterventionMode
    confidence: float
    reason: str
    topic_id: str | None = None


class JevDecisionEngine:
    def __init__(
        self,
        llm_client: LLMClient,
        topic_engine: TopicEngine,
        common_ground_hunter: CommonGroundHunter,
        memory_store: ParticipantMemoryStore | None = None,
        motion_planner: MotionPlanner | None = None,
        tts_planner: WhisperTTSPlanner | None = None,
        latency_budget_ms: int = 1800,
    ) -> None:
        self.llm_client = llm_client
        self.topic_engine = topic_engine
        self.common_ground_hunter = common_ground_hunter
        self.memory_store = memory_store
        self.motion_planner = motion_planner or MotionPlanner()
        self.tts_planner = tts_planner or WhisperTTSPlanner()
        self.latency_budget_ms = latency_budget_ms

    async def stream_decide(
        self,
        state: ConversationState,
        trigger: str = "manual",
        silence_seconds: float | None = None,
        force: bool = False,
    ) -> AsyncIterator[NonverbalReaction | Decision]:
        timer = StageTimer()
        budget = LatencyBudget(total_ms=self.latency_budget_ms)
        decision_id = uuid.uuid4().hex
        working = state.model_copy(deep=True)
        if silence_seconds is not None:
            working.silence_seconds = silence_seconds

        with timer.stage("signals"):
            signals = self._assess_signals(working)
        with timer.stage("retrieve"):
            participant_interests = self._participant_interests(working)
            common_grounds = self.common_ground_hunter.find(working, limit=3)
            topic_candidates = self.topic_engine.score(
                working,
                participant_interests=participant_interests,
                context=self._topic_context(working, trigger),
                limit=5,
            )

        judgment_task = asyncio.create_task(
            self._judge_mode(
                working,
                signals,
                common_grounds,
                topic_candidates,
                trigger,
                force,
                budget,
            )
        )
        try:
            with timer.stage("mode"):
                heuristic_mode, heuristic_priority, reasons = self._select_mode(
                    working, signals, common_grounds, topic_candidates, trigger, force
                )

            target_participant_id = self._target_participant(working)
            with timer.stage("reaction"):
                immediate_motion = self.motion_planner.immediate_reaction(
                    heuristic_mode,
                    target_participant_id=target_participant_id,
                    priority=heuristic_priority,
                    shared_laughter=bool(signals["shared_laughter_recent"]),
                )
                ready_ms = round(timer.total_ms, 2)
                reaction = NonverbalReaction(
                    decision_id=decision_id,
                    session_id=working.session_id,
                    mode=heuristic_mode,
                    motions=[immediate_motion],
                    priority=round(heuristic_priority, 3),
                    ready_ms=ready_ms,
                )
            yield reaction

            judgment, judgment_ms, judgment_used, judgment_timed_out = await judgment_task
            timer.stage_ms["llm_judgment"] = judgment_ms
            mode = heuristic_mode
            priority = heuristic_priority
            if judgment is not None:
                with timer.stage("mode_adjust"):
                    mode, priority, reasons = self._apply_llm_judgment(
                        mode,
                        priority,
                        reasons,
                        judgment,
                        signals,
                        common_grounds,
                        trigger,
                        force,
                    )

            if mode not in {InterventionMode.OBSERVE, InterventionMode.RETREAT} and priority < 0.35:
                reasons.append("判断信頼度が低いため介入を保留")
                mode = InterventionMode.OBSERVE

            topic = topic_candidates[0] if topic_candidates else None
            if judgment and judgment.topic_id and mode in {InterventionMode.TOPIC_SUPPLY, InterventionMode.LOW_PRESSURE}:
                selected = next(
                    (candidate for candidate in topic_candidates if candidate.topic_id == judgment.topic_id), None
                )
                if selected is not None:
                    if topic is not None and selected.topic_id != topic.topic_id:
                        reasons.append(f"Jev LLMが話題を{selected.topic_id}へ選択")
                    topic = selected
            common_ground = common_grounds[0] if common_grounds else None
            should_intervene = mode not in {InterventionMode.OBSERVE, InterventionMode.RETREAT} and priority >= 0.35
            if mode == InterventionMode.RETREAT:
                should_intervene = True

            speech: SpeechPlan | None = None
            llm_ms = judgment_ms
            llm_used = judgment_used
            llm_timed_out = judgment_timed_out
            fallback_used = False
            if mode in {
                InterventionMode.TOPIC_SUPPLY,
                InterventionMode.COMMON_GROUND,
                InterventionMode.LOW_PRESSURE,
                InterventionMode.MESSAGE_RELAY,
            }:
                with timer.stage("speech"):
                    (
                        speech,
                        speech_llm_ms,
                        speech_llm_used,
                        speech_llm_timed_out,
                        fallback_used,
                    ) = await self._compose_speech(
                        working,
                        mode,
                        topic,
                        common_ground,
                        budget,
                    )
                    llm_ms += speech_llm_ms
                    llm_used = llm_used or speech_llm_used
                    llm_timed_out = llm_timed_out or speech_llm_timed_out

            with timer.stage("motion"):
                motions = self.motion_planner.plan(
                    mode,
                    target_participant_id=target_participant_id,
                    priority=priority,
                    shared_laughter=bool(signals["shared_laughter_recent"]),
                )
                remaining_motions = self.motion_planner.remaining_after_immediate(motions, immediate_motion)

            trace = LatencyTrace(
                stage_ms={name: round(value, 2) for name, value in timer.stage_ms.items()},
                llm_ms=round(llm_ms, 2),
                total_ms=round(timer.total_ms, 2),
                reaction_ready_ms=ready_ms,
                llm_used=llm_used,
                llm_timed_out=llm_timed_out,
                fallback_used=fallback_used,
            )
            yield Decision(
                decision_id=decision_id,
                session_id=working.session_id,
                mode=mode,
                should_intervene=should_intervene,
                priority=round(priority, 3),
                speech=speech,
                tts=self.tts_planner.to_command(speech) if speech else None,
                motions=motions,
                remaining_motions=remaining_motions,
                topic=topic if mode in {InterventionMode.TOPIC_SUPPLY, InterventionMode.LOW_PRESSURE} else None,
                common_ground=common_ground if mode == InterventionMode.COMMON_GROUND else None,
                reasons=reasons,
                trace=trace,
            )
        finally:
            if not judgment_task.done():
                judgment_task.cancel()
                await asyncio.gather(judgment_task, return_exceptions=True)

    async def decide(
        self,
        state: ConversationState,
        trigger: str = "manual",
        silence_seconds: float | None = None,
        force: bool = False,
    ) -> Decision:
        final_decision: Decision | None = None
        async for item in self.stream_decide(
            state,
            trigger=trigger,
            silence_seconds=silence_seconds,
            force=force,
        ):
            if isinstance(item, Decision):
                final_decision = item
        if final_decision is None:
            raise RuntimeError("decision stream ended without a final decision")
        return final_decision

    def _assess_signals(self, state: ConversationState) -> dict[str, float | bool]:
        now = time.time()
        silence = state.silence_seconds
        if state.last_utterance_at:
            silence = max(silence, now - state.last_utterance_at)
        recent_window = 30.0
        recent_utterances = [u for u in state.transcript if now - u.timestamp <= recent_window]
        counts = state.utterance_counts()
        total_turns = sum(counts.values())
        if total_turns:
            maximum = max(counts.values())
            minimum = min(counts.values()) if len(counts) > 1 else 0
            turn_balance = minimum / maximum if maximum else 1.0
        else:
            turn_balance = state.turn_balance

        shared_laughter_recent = False
        if state.shared_laughter_at and now - state.shared_laughter_at <= 8.0:
            shared_laughter_recent = True
        else:
            recent_speakers = {
                participant_id
                for participant_id, timestamps in state.laughter_by_participant.items()
                if any(now - timestamp <= 6.0 for timestamp in timestamps)
            }
            shared_laughter_recent = len(recent_speakers) >= 2

        engagement = 0.28
        engagement += min(0.34, len(recent_utterances) * 0.055)
        engagement += 0.16 if shared_laughter_recent else 0.0
        engagement -= min(0.34, silence / 75.0)
        engagement += (state.engagement_score - 0.5) * 0.25
        engagement = max(0.0, min(1.0, engagement))

        intervention_age = now - state.last_intervention_at if state.last_intervention_at else 9999.0
        return {
            "silence_seconds": silence,
            "recent_utterance_count": float(len(recent_utterances)),
            "turn_balance": turn_balance,
            "engagement": engagement,
            "shared_laughter_recent": shared_laughter_recent,
            "intervention_age_seconds": intervention_age,
            "already_retreated": state.retreated,
        }

    def _participant_interests(self, state: ConversationState) -> dict[str, list[str]]:
        interests: dict[str, list[str]] = {}
        for participant_id, profile in state.participants.items():
            values = list(profile.interests)
            if self.memory_store:
                for term in self.memory_store.interests(participant_id):
                    if term not in values:
                        values.append(term)
            interests[participant_id] = values
        return interests

    @staticmethod
    def _topic_context(state: ConversationState, trigger: str) -> str:
        if trigger == "startup":
            return "startup"
        if any(level < 0.35 for level in state.drink_levels.values()):
            return "drink"
        if state.meal_progress > 0.15:
            return "meal"
        return "silence"

    async def _judge_mode(
        self,
        state: ConversationState,
        signals: dict[str, float | bool],
        common_grounds: list[CommonGround],
        topics: list[TopicCandidate],
        trigger: str,
        force: bool,
        budget: LatencyBudget,
    ) -> tuple[ModeJudgment | None, float, bool, bool]:
        """LLMに介入モードの小さな分類判断をさせる。

        生成は後段で行うため、ここでは短いJSONだけを要求する。LLM出力は
        安全ガード付きで採用し、無効・遅延時は deterministic 判定に落とす。
        """

        if isinstance(self.llm_client, DisabledLLMClient) or trigger == "laughter":
            return None, 0.0, False, False
        obvious_retreat = float(signals["engagement"]) >= 0.72 and float(signals["silence_seconds"]) < 5.0
        obvious_cooldown = float(signals["intervention_age_seconds"]) < 12.0 and not force
        if obvious_retreat or obvious_cooldown:
            return None, 0.0, False, False
        timeout_seconds = min(0.7, budget.timeout_seconds(reserve_ms=850))
        if timeout_seconds < 0.12:
            return None, 0.0, False, True

        payload: dict[str, Any] = {
            "trigger": trigger,
            "force": force,
            "signals": signals,
            "silence_seconds": round(float(signals["silence_seconds"]), 2),
            "engagement": round(float(signals["engagement"]), 3),
            "intervention_age_seconds": round(float(signals["intervention_age_seconds"]), 2),
            "already_retreated": state.retreated,
            "common_terms": [item.term for item in common_grounds],
            "top_topics": [
                {"topic_id": item.topic_id, "category": item.category, "score": item.score, "pressure": item.pressure}
                for item in topics[:3]
            ],
            "allowed_modes": [mode.value for mode in InterventionMode],
            "constraints": ["ゲーム要素は禁止", "盛り上がっている二人は邪魔しない", "短い沈黙では圧をかけない"],
        }
        instructions = (
            "介入モードだけをJSONで返す。形式は "
            '{"mode":"observe|retreat|topic_supply|common_ground|low_pressure|acknowledge|message_relay",'
            '"confidence":0.0から1.0,"reason":"短い理由","topic_id":"top_topicsから選ぶか空文字"}。'
            "共通点がないのにcommon_groundを選ばない。二人が盛り上がっている時だけretreatを選ぶ。"
        )
        started = time.perf_counter()
        try:
            raw = await asyncio.wait_for(
                self.llm_client.complete_json(
                    "judge_intervention",
                    instructions,
                    payload,
                    timeout_seconds=timeout_seconds,
                    max_tokens=120,
                ),
                timeout=timeout_seconds,
            )
            mode = InterventionMode(str(raw["mode"]))
            confidence = max(0.0, min(1.0, float(raw.get("confidence", 0.0))))
            reason = str(raw.get("reason", "")).strip()[:120]
            topic_id = str(raw.get("topic_id", "")).strip() or None
            judgment = ModeJudgment(mode=mode, confidence=confidence, reason=reason, topic_id=topic_id)
            return judgment, (time.perf_counter() - started) * 1000, True, False
        except (asyncio.TimeoutError, TimeoutError, LLMTimeout):
            return None, (time.perf_counter() - started) * 1000, False, True
        except (LLMError, KeyError, TypeError, ValueError):
            return None, (time.perf_counter() - started) * 1000, False, False

    @staticmethod
    def _apply_llm_judgment(
        heuristic_mode: InterventionMode,
        heuristic_priority: float,
        reasons: list[str],
        judgment: ModeJudgment,
        signals: dict[str, float | bool],
        common_grounds: list[CommonGround],
        trigger: str,
        force: bool,
    ) -> tuple[InterventionMode, float, list[str]]:
        """LLM判断を安全ガード付きで deterministic 判定へ合成する。"""

        silence = float(signals["silence_seconds"])
        engagement = float(signals["engagement"])
        intervention_age = float(signals["intervention_age_seconds"])
        mode = heuristic_mode
        priority = heuristic_priority

        hard_safety = heuristic_mode in {InterventionMode.ACKNOWLEDGE, InterventionMode.RETREAT}
        cooldown = intervention_age < 12.0 and not force
        compatible = not hard_safety and not cooldown
        if judgment.mode == InterventionMode.COMMON_GROUND and not common_grounds:
            compatible = False
        if judgment.mode == InterventionMode.RETREAT and (engagement < 0.65 or bool(signals["already_retreated"])):
            compatible = False
        if judgment.mode in {InterventionMode.ACKNOWLEDGE, InterventionMode.MESSAGE_RELAY}:
            compatible = False
        if judgment.mode in {
            InterventionMode.TOPIC_SUPPLY,
            InterventionMode.COMMON_GROUND,
            InterventionMode.LOW_PRESSURE,
        }:
            compatible = compatible and (silence >= 3.0 or force or trigger in {"startup", "manual"})
        if judgment.mode == InterventionMode.OBSERVE:
            compatible = compatible and judgment.confidence >= 0.7 and silence < 7.0

        if compatible:
            mode = judgment.mode
            priority = min(1.0, heuristic_priority * 0.55 + judgment.confidence * 0.45)
            if judgment.reason:
                reasons.append(f"Jev LLM判断: {judgment.reason}")
            if mode != heuristic_mode:
                reasons.append(f"介入モードを{heuristic_mode.value}から{mode.value}へ調整")
        elif judgment.reason:
            reasons.append(f"Jev LLM判断は安全条件で不採用: {judgment.reason}")
        return mode, priority, reasons

    def _select_mode(
        self,
        state: ConversationState,
        signals: dict[str, float | bool],
        common_grounds: list[CommonGround],
        topics: list[TopicCandidate],
        trigger: str,
        force: bool,
    ) -> tuple[InterventionMode, float, list[str]]:
        silence = float(signals["silence_seconds"])
        engagement = float(signals["engagement"])
        intervention_age = float(signals["intervention_age_seconds"])
        shared_laughter = bool(signals["shared_laughter_recent"])
        reasons: list[str] = []

        if trigger == "laughter" and shared_laughter:
            reasons.append("二人の笑いが重なったため、体で笑いに同調する")
            return InterventionMode.ACKNOWLEDGE, 0.72, reasons

        if engagement >= 0.72 and silence < 5.0 and not state.retreated:
            reasons.append("二人の会話が自立して盛り上がっているため「引く」")
            return InterventionMode.RETREAT, 0.82, reasons

        if intervention_age < 12.0 and not force:
            reasons.append("直前に介入したため圧をかけない")
            return InterventionMode.OBSERVE, 0.15, reasons

        if trigger == "startup":
            reasons.append("開始直後の空気を整える")
            return InterventionMode.TOPIC_SUPPLY, 0.48, reasons

        if silence >= 7.0 or force:
            if common_grounds:
                reasons.append(f"共通点「{common_grounds[0].term}」を検出")
                return InterventionMode.COMMON_GROUND, min(0.95, 0.55 + silence / 40.0), reasons
            if topics:
                reasons.append(f"沈黙{silence:.0f}秒のため話題供給")
                return InterventionMode.TOPIC_SUPPLY, min(0.9, 0.48 + silence / 50.0), reasons

        if silence >= 3.5:
            reasons.append("短い沈黙のため低圧な間の支え方を選ぶ")
            return InterventionMode.LOW_PRESSURE, 0.4, reasons

        if float(signals["turn_balance"]) < 0.25 and len(state.transcript) >= 8:
            reasons.append("発話が片方に偏っているため、別の話題で入口を広げる")
            return InterventionMode.TOPIC_SUPPLY, 0.45, reasons

        reasons.append("介入条件を満たさないため観察")
        return InterventionMode.OBSERVE, 0.1, reasons

    @staticmethod
    def _target_participant(state: ConversationState) -> str | None:
        counts = state.utterance_counts()
        if not counts:
            return None
        quiet_id, _ = sorted(counts.items(), key=lambda item: (item[1], item[0]))[0]
        return quiet_id

    async def _compose_speech(
        self,
        state: ConversationState,
        mode: InterventionMode,
        topic: TopicCandidate | None,
        common_ground: CommonGround | None,
        budget: LatencyBudget,
    ) -> tuple[SpeechPlan | None, float, bool, bool, bool]:
        fallback_text = self._fallback_speech_text(mode, topic, common_ground)
        if not fallback_text:
            return None, 0.0, False, False, False

        fallback_used = True
        llm_used = False
        llm_timed_out = False
        llm_ms = 0.0
        text = fallback_text
        if not isinstance(self.llm_client, DisabledLLMClient):
            payload: dict[str, Any] = {
                "mode": mode.value,
                "topic_prompt": topic.prompt if topic else "",
                "topic_category": topic.category if topic else "",
                "common_term": common_ground.term if common_ground else "",
                "silence_seconds": round(state.silence_seconds, 1),
                "participant_names": [profile.display_name for profile in state.participants.values()],
                "recent_keywords": sorted({term for terms in state.observed_keywords.values() for term in terms})[-12:],
                "constraints": [
                    "90文字以内",
                    "小声で温かい",
                    "ゲームにしない",
                    "質問攻めにしない",
                    "二人の会話を助ける",
                ],
            }
            instructions = (
                "AIDAが小声で言う一文だけを作る。二人のどちらにも負担をかけず、"
                "共通点または話題をそっと置く。説明や前置きは不要。"
            )
            started = time.perf_counter()
            try:
                generated = await asyncio.wait_for(
                    self.llm_client.complete_text(
                        "compose_speech",
                        instructions,
                        payload,
                        timeout_seconds=budget.timeout_seconds(),
                        max_tokens=120,
                    ),
                    timeout=budget.timeout_seconds(),
                )
                llm_used = True
                if generated.strip():
                    text = generated.strip().splitlines()[0]
                    fallback_used = False
            except (asyncio.TimeoutError, TimeoutError, LLMTimeout):
                llm_timed_out = True
            except LLMError:
                pass
            finally:
                llm_ms = (time.perf_counter() - started) * 1000

        speech = SpeechPlan(
            text=text,
            target_participant_id=self._target_participant(state),
            volume="whisper",
            rate=0.88,
            tone="warm",
            reason="LLM生成" if llm_used and not fallback_used else "deterministic fallback",
        )
        speech = self.tts_planner.normalize(speech)
        return speech, llm_ms, llm_used, llm_timed_out, fallback_used

    @staticmethod
    def _fallback_speech_text(
        mode: InterventionMode,
        topic: TopicCandidate | None,
        common_ground: CommonGround | None,
    ) -> str:
        if mode == InterventionMode.COMMON_GROUND and common_ground:
            return f"ふたりとも{common_ground.term}が好きみたいです。いちばん好きなところは何ですか？"
        if mode in {InterventionMode.TOPIC_SUPPLY, InterventionMode.LOW_PRESSURE} and topic:
            return topic.prompt
        if mode == InterventionMode.MESSAGE_RELAY:
            return "よければ、いまの話をこちらにも聞かせてください。"
        return ""
