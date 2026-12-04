from __future__ import annotations

from aida_server.benchmark import run_benchmark


async def test_benchmark_reports_latency_and_modes():
    report = await run_benchmark(iterations=2, mock_latency_ms=0.1, live_llm=False)

    assert report["iterations"] == 2
    assert report["total"]["count"] == 2
    assert report["total"]["under_target_ratio"] == 1.0
    assert report["reaction_ready"]["count"] == 2
    assert report["reaction_ready"]["under_target_ratio"] == 1.0
    assert report["mode_counts"]


async def test_benchmark_does_not_write_participant_memory(tmp_path, monkeypatch):
    memory_path = tmp_path / "participant-memory.json"
    monkeypatch.setenv("AIDA_MEMORY_PATH", str(memory_path))

    await run_benchmark(iterations=1, mock_latency_ms=0.1, live_llm=False)

    assert not memory_path.exists()
