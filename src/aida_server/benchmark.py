"""Jevレイテンシベンチマーク。

`aida-jev-benchmark` で実行し、模擬会話に対する判断時間の分布を出す。
既定は外部通信しないMockLLM。`--live-llm` を付けた場合だけ環境変数の
LLM APIへ接続する。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from collections import Counter

from .facilitator import FacilitatorService
from .llm import DisabledLLMClient, MockLLMClient, client_from_env
from .models import (
    ConversationEvent,
    DecisionRequest,
    EventType,
    ParticipantProfile,
    SessionCreateRequest,
    Utterance,
)


async def run_benchmark(iterations: int, mock_latency_ms: float, live_llm: bool) -> dict[str, object]:
    llm_client = client_from_env() if live_llm else MockLLMClient(latency_ms=mock_latency_ms)
    service = FacilitatorService(llm_client=llm_client, memory_path="")
    modes: Counter[str] = Counter()
    fallback_count = 0
    started = time.perf_counter()

    for index in range(iterations):
        scenario = index % 3
        shared_interest = scenario == 0
        participants = [
            ParticipantProfile(
                participant_id=f"p1-{index}",
                display_name="Aさん",
                consent_to_memory=True,
                interests=["コーヒー", "旅行"] if shared_interest else ["映画"],
            ),
            ParticipantProfile(
                participant_id=f"p2-{index}",
                display_name="Bさん",
                consent_to_memory=True,
                interests=["コーヒー", "写真"] if shared_interest else ["音楽"],
            ),
        ]
        state = await service.create_session(SessionCreateRequest(participants=participants))
        session_id = state.session_id

        if scenario == 2:
            for turn in range(8):
                speaker = f"p1-{index}" if turn % 2 == 0 else f"p2-{index}"
                await service.ingest_utterance(
                    session_id,
                    Utterance(speaker_id=speaker, text=f"最近あった面白い話 {turn}"),
                )
            await service.ingest_event(
                session_id, ConversationEvent(event_type=EventType.LAUGHTER, speaker_id=f"p1-{index}")
            )
            await service.ingest_event(
                session_id, ConversationEvent(event_type=EventType.LAUGHTER, speaker_id=f"p2-{index}")
            )
            decision = await service.decide(session_id, DecisionRequest(trigger="interval", silence_seconds=0.0))
        else:
            if shared_interest:
                texts = [(f"p1-{index}", "コーヒーを飲むと落ち着きます"), (f"p2-{index}", "私もコーヒーが好きです")]
            else:
                texts = [(f"p1-{index}", "今日は少し早く来ました"), (f"p2-{index}", "そうですね")]
            for speaker, text in texts:
                await service.ingest_utterance(session_id, Utterance(speaker_id=speaker, text=text))
            decision = await service.decide(session_id, DecisionRequest(trigger="silence", silence_seconds=9.0))

        modes[decision.mode.value] += 1
        fallback_count += 1 if decision.trace.fallback_used else 0

    elapsed_ms = (time.perf_counter() - started) * 1000
    report = service.latency_tracker.snapshot()
    report.update(
        {
            "iterations": iterations,
            "wall_time_ms": round(elapsed_ms, 2),
            "mode_counts": dict(sorted(modes.items())),
            "fallback_count": fallback_count,
            "llm": "live" if live_llm and not isinstance(llm_client, DisabledLLMClient) else "mock-or-disabled",
        }
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark Jev decision latency")
    parser.add_argument("--iterations", type=int, default=30)
    parser.add_argument("--mock-llm-latency-ms", type=float, default=35.0)
    parser.add_argument("--live-llm", action="store_true", help="AIDA_LLM_API_KEY / OPENAI_API_KEY を使う")
    args = parser.parse_args()
    report = asyncio.run(run_benchmark(args.iterations, args.mock_llm_latency_ms, args.live_llm))
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
