"""Explicit query budgets and the explain record for one search.

The budget is a request, not a guarantee. A search reports what it actually
did: candidates, probes, bytes touched, latency, and whether an explicit
latency or byte budget was met. Recall is reported only when the path is exact
or a calibration exists; an approximate index returns ``None`` rather than a
made-up estimate.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .store.kv import Match


@dataclass(frozen=True)
class SearchBudget:
    recall_target: float | None = None
    latency_budget_ms: float | None = None
    bytes_budget: int | None = None
    max_candidates: int | None = None
    nprobe: int | None = None
    source: str | None = None

    def __post_init__(self) -> None:
        if self.recall_target is not None:
            try:
                target = float(self.recall_target)
            except (TypeError, ValueError, OverflowError) as error:
                raise ValueError("recall_target must be between 0 and 1") from error
            if not 0.0 <= target <= 1.0:
                raise ValueError("recall_target must be between 0 and 1")
            object.__setattr__(self, "recall_target", target)
        if self.latency_budget_ms is not None:
            try:
                latency = float(self.latency_budget_ms)
            except (TypeError, ValueError, OverflowError) as error:
                raise ValueError(
                    "latency_budget_ms must be finite and non-negative"
                ) from error
            if not math.isfinite(latency) or latency < 0:
                raise ValueError("latency_budget_ms must be finite and non-negative")
            object.__setattr__(self, "latency_budget_ms", latency)
        if self.bytes_budget is not None:
            if isinstance(self.bytes_budget, bool):
                raise ValueError("bytes_budget must be an integer")
            try:
                budget = int(self.bytes_budget)
            except (TypeError, ValueError, OverflowError) as error:
                raise ValueError("bytes_budget must be an integer") from error
            if budget < 0:
                raise ValueError("bytes_budget must not be negative")
            object.__setattr__(self, "bytes_budget", budget)
        if self.max_candidates is not None:
            if isinstance(self.max_candidates, bool):
                raise ValueError("max_candidates must be an integer")
            try:
                candidates = int(self.max_candidates)
            except (TypeError, ValueError, OverflowError) as error:
                raise ValueError("max_candidates must be an integer") from error
            if candidates <= 0:
                raise ValueError("max_candidates must be positive")
            object.__setattr__(self, "max_candidates", candidates)
        if self.nprobe is not None:
            if isinstance(self.nprobe, bool):
                raise ValueError("nprobe must be an integer")
            try:
                probes = int(self.nprobe)
            except (TypeError, ValueError, OverflowError) as error:
                raise ValueError("nprobe must be an integer") from error
            if probes <= 0:
                raise ValueError("nprobe must be positive")
            object.__setattr__(self, "nprobe", probes)
        if self.source not in (None, "vectors", "codes"):
            raise ValueError("source must be 'vectors', 'codes', or None")

    @classmethod
    def from_dict(cls, data) -> "SearchBudget":
        if isinstance(data, cls):
            return data
        if not isinstance(data, dict):
            raise TypeError("search budget must be an object")
        known = {
            "recall_target",
            "latency_budget_ms",
            "bytes_budget",
            "max_candidates",
            "nprobe",
            "source",
        }
        unknown = sorted(set(data) - known)
        if unknown:
            raise ValueError(f"unknown search budget fields: {', '.join(unknown)}")
        return cls(**data)

    def to_dict(self) -> dict:
        return {
            "recall_target": self.recall_target,
            "latency_budget_ms": self.latency_budget_ms,
            "bytes_budget": self.bytes_budget,
            "max_candidates": self.max_candidates,
            "nprobe": self.nprobe,
            "source": self.source,
        }


@dataclass(frozen=True)
class SearchExplain:
    lane: str | None
    index: str
    source: str
    candidates: int
    nprobe: int | None
    shards: int
    bytes_read: int
    bytes_estimated: bool
    latency_ms: float
    recall_target: float | None
    estimated_recall: float | None
    recall_target_met: bool | None
    budget_met: bool
    fallback: str | None

    def to_dict(self) -> dict:
        return {
            "lane": self.lane,
            "index": self.index,
            "source": self.source,
            "candidates": self.candidates,
            "nprobe": self.nprobe,
            "shards": self.shards,
            "bytes_read": self.bytes_read,
            "bytes_estimated": self.bytes_estimated,
            "latency_ms": round(self.latency_ms, 3),
            "recall_target": self.recall_target,
            "estimated_recall": self.estimated_recall,
            "recall_target_met": self.recall_target_met,
            "budget_met": self.budget_met,
            "fallback": self.fallback,
        }


@dataclass(frozen=True)
class BudgetedSearch:
    matches: tuple[Match, ...]
    explain: SearchExplain

    def __iter__(self):
        return iter(self.matches)

    def __len__(self) -> int:
        return len(self.matches)
