from __future__ import annotations

from aida_server.benchmark import run_benchmark


async def test_benchmark_reports_latency_and_modes():
    report = await run_benchmark(iterations=2, mock_latency_ms=0.1, live_llm=False)

    assert report["iterations"] == 2
    assert report["total"]["count"] == 2
    assert report["total"]["under_target_ratio"] == 1.0
    assert report["mode_counts"]
