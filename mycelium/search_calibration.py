"""Measured search plans and a calibration-backed budget chooser.

A calibration is the receipt written by ``experiments.search_perf``. It is
corpus-specific evidence: the rows were measured against one index, dimension,
and query set. The chooser only returns a fixed-plan row; adaptive plans stay
in the receipt for analysis because they mutate index state.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

SCHEMA = "mycelium-search-perf@1"


def _positive_int(name: str, value) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a positive integer")
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError(f"{name} must be a positive integer") from error
    if number <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return number


def _non_negative_int(name: str, value) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a non-negative integer")
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError(f"{name} must be a non-negative integer") from error
    if number < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return number


def _non_negative_float(name: str, value) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError(f"{name} must be finite and non-negative") from error
    if number < 0 or number != number or number == float("inf"):
        raise ValueError(f"{name} must be finite and non-negative")
    return number


@dataclass(frozen=True)
class SearchPlan:
    nprobe: int
    candidates: int
    recall_at_10: float
    p50_ms: float
    p99_ms: float
    qps: float
    kind: str = "fixed"
    adaptive_nprobe: float | None = None
    adaptive_extra: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, "nprobe", _positive_int("nprobe", self.nprobe))
        object.__setattr__(
            self, "candidates", _positive_int("candidates", self.candidates)
        )
        recall = float(self.recall_at_10)
        if not 0.0 <= recall <= 1.0:
            raise ValueError("recall_at_10 must be between 0 and 1")
        object.__setattr__(self, "recall_at_10", recall)
        object.__setattr__(self, "p50_ms", _non_negative_float("p50_ms", self.p50_ms))
        object.__setattr__(self, "p99_ms", _non_negative_float("p99_ms", self.p99_ms))
        object.__setattr__(self, "qps", _non_negative_float("qps", self.qps))
        if self.kind not in {"fixed", "adaptive"}:
            raise ValueError("kind must be 'fixed' or 'adaptive'")
        if self.adaptive_nprobe is not None:
            threshold = float(self.adaptive_nprobe)
            if threshold <= 0 or threshold != threshold or threshold == float("inf"):
                raise ValueError("adaptive_nprobe must be finite and positive")
            object.__setattr__(self, "adaptive_nprobe", threshold)
        object.__setattr__(
            self,
            "adaptive_extra",
            _non_negative_int("adaptive_extra", self.adaptive_extra),
        )

    @classmethod
    def from_row(cls, row: Mapping) -> "SearchPlan":
        if not isinstance(row, Mapping):
            raise TypeError("calibration row must be an object")
        plan = row.get("plan", {})
        if not isinstance(plan, Mapping):
            raise ValueError("calibration row plan must be an object")
        return cls(
            nprobe=plan.get("nprobe"),
            candidates=plan.get("candidates"),
            recall_at_10=row.get("recall_at_10"),
            p50_ms=row.get("p50_ms"),
            p99_ms=row.get("p99_ms"),
            qps=row.get("qps"),
            kind=plan.get("kind", "fixed"),
            adaptive_nprobe=plan.get("adaptive_nprobe"),
            adaptive_extra=plan.get("adaptive_extra", 1),
        )

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "nprobe": self.nprobe,
            "candidates": self.candidates,
            "adaptive_nprobe": self.adaptive_nprobe,
            "adaptive_extra": self.adaptive_extra,
            "recall_at_10": self.recall_at_10,
            "p50_ms": self.p50_ms,
            "p99_ms": self.p99_ms,
            "qps": self.qps,
        }


@dataclass(frozen=True)
class SearchCalibration:
    rows: tuple[SearchPlan, ...]
    index: str | None = None
    dim: int | None = None
    lane: str | None = None
    corpus: Mapping | None = None
    schema: str = SCHEMA

    def __post_init__(self) -> None:
        if self.schema != SCHEMA:
            raise ValueError(f"unsupported calibration schema: {self.schema!r}")
        if not self.rows:
            raise ValueError("calibration needs at least one row")
        if self.dim is not None:
            object.__setattr__(self, "dim", _positive_int("dim", self.dim))
        if self.corpus is not None and not isinstance(self.corpus, Mapping):
            raise TypeError("calibration corpus must be an object")

    @classmethod
    def from_receipt(cls, source) -> "SearchCalibration":
        if isinstance(source, (str, Path)):
            data = json.loads(Path(source).read_text(encoding="utf-8"))
        elif isinstance(source, Mapping):
            data = source
        else:
            raise TypeError("calibration must be a receipt path or object")
        if not isinstance(data, Mapping):
            raise ValueError("calibration receipt must be an object")
        schema = data.get("schema")
        if schema != SCHEMA:
            raise ValueError(f"unsupported calibration schema: {schema!r}")
        raw_rows = data.get("rows")
        if not isinstance(raw_rows, list):
            raise ValueError("calibration receipt has no rows")
        rows = tuple(SearchPlan.from_row(row) for row in raw_rows)
        corpus = data.get("corpus")
        dim = corpus.get("dim") if isinstance(corpus, Mapping) else None
        return cls(
            rows=rows,
            index=data.get("index"),
            dim=dim,
            lane=data.get("lane"),
            corpus=corpus,
            schema=schema,
        )

    def validate_for(self, index: str, dim: int) -> None:
        if self.index is not None and self.index != index:
            raise ValueError(
                f"calibration index {self.index!r} does not match {index!r}"
            )
        if self.dim is not None and self.dim != dim:
            raise ValueError(
                f"calibration dimension {self.dim} does not match {dim}"
            )

    def choose(
        self,
        *,
        recall_target: float | None = None,
        p99_budget_ms: float | None = None,
        max_candidates: int | None = None,
    ) -> SearchPlan | None:
        if recall_target is not None:
            recall_target = float(recall_target)
            if not math.isfinite(recall_target) or not 0.0 <= recall_target <= 1.0:
                raise ValueError("recall_target must be between 0 and 1")
        if p99_budget_ms is not None:
            p99_budget_ms = float(p99_budget_ms)
            if not math.isfinite(p99_budget_ms) or p99_budget_ms < 0:
                raise ValueError("p99_budget_ms must be finite and non-negative")
        if max_candidates is not None:
            max_candidates = _positive_int("max_candidates", max_candidates)
        eligible = []
        for row in self.rows:
            if row.kind != "fixed":
                continue
            if recall_target is not None and row.recall_at_10 < recall_target:
                continue
            if p99_budget_ms is not None and row.p99_ms > p99_budget_ms:
                continue
            if max_candidates is not None and row.candidates > max_candidates:
                continue
            eligible.append(row)
        if not eligible:
            return None
        return min(
            eligible,
            key=lambda row: (
                row.p99_ms,
                row.p50_ms,
                row.candidates,
                row.nprobe,
            ),
        )
