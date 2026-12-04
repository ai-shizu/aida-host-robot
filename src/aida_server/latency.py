"""Jevのレイテンシ計測と集計。"""

from __future__ import annotations

import statistics
import threading
import time
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field


@dataclass
class LatencyBudget:
    """1回の判断に使える時間预算。

    2秒目標のうち、通信やロボット側処理の余裕を残して既定は1.8秒。
    """

    total_ms: int = 1800
    started_at: float = field(default_factory=time.perf_counter)

    @property
    def elapsed_ms(self) -> float:
        return (time.perf_counter() - self.started_at) * 1000

    @property
    def remaining_ms(self) -> float:
        return max(0.0, self.total_ms - self.elapsed_ms)

    def timeout_seconds(self, reserve_ms: int = 120) -> float:
        return max(0.05, (self.remaining_ms - reserve_ms) / 1000)


class StageTimer:
    def __init__(self) -> None:
        self.stage_ms: dict[str, float] = {}
        self.started_at = time.perf_counter()

    @contextmanager
    def stage(self, name: str) -> Iterator[None]:
        start = time.perf_counter()
        try:
            yield
        finally:
            self.stage_ms[name] = self.stage_ms.get(name, 0.0) + (time.perf_counter() - start) * 1000

    @property
    def total_ms(self) -> float:
        return (time.perf_counter() - self.started_at) * 1000


class LatencyTracker:
    """判断レイテンシの簡易集計。APIメモリ内に保持し、永続化はしない。"""

    def __init__(self, capacity: int = 512, target_ms: int = 2000, reaction_target_ms: int = 300) -> None:
        self._samples: deque[float] = deque(maxlen=capacity)
        self._stage_samples: dict[str, deque[float]] = {}
        self._reaction_samples: deque[float] = deque(maxlen=capacity)
        self._lock = threading.Lock()
        self.target_ms = target_ms
        self.reaction_target_ms = reaction_target_ms

    def record(
        self,
        total_ms: float,
        stage_ms: dict[str, float] | None = None,
        reaction_ready_ms: float | None = None,
    ) -> None:
        with self._lock:
            self._samples.append(total_ms)
            if reaction_ready_ms is not None:
                self._reaction_samples.append(reaction_ready_ms)
            for stage, value in (stage_ms or {}).items():
                self._stage_samples.setdefault(stage, deque(maxlen=self._samples.maxlen)).append(value)

    @staticmethod
    def _percentile(values: list[float], ratio: float) -> float:
        if not values:
            return 0.0
        ordered = sorted(values)
        index = min(len(ordered) - 1, max(0, round((len(ordered) - 1) * ratio)))
        return ordered[index]

    @classmethod
    def _summarize(cls, values: list[float], target_ms: int) -> dict[str, float | int]:
        if not values:
            return {"count": 0, "mean_ms": 0.0, "p50_ms": 0.0, "p95_ms": 0.0, "max_ms": 0.0, "under_target_ratio": 0.0}
        return {
            "count": len(values),
            "mean_ms": round(statistics.fmean(values), 2),
            "p50_ms": round(cls._percentile(values, 0.50), 2),
            "p95_ms": round(cls._percentile(values, 0.95), 2),
            "max_ms": round(max(values), 2),
            "under_target_ratio": round(sum(1 for value in values if value <= target_ms) / len(values), 3),
        }

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            totals = list(self._samples)
            reactions = list(self._reaction_samples)
            stages = {name: list(values) for name, values in self._stage_samples.items()}
        return {
            "target_ms": self.target_ms,
            "reaction_target_ms": self.reaction_target_ms,
            "total": self._summarize(totals, self.target_ms),
            "reaction_ready": self._summarize(reactions, self.reaction_target_ms),
            "stages": {name: self._summarize(values, self.target_ms) for name, values in sorted(stages.items())},
        }
