"""Adaptive lane selection from measured Pareto data.

The selector is small and deterministic. It filters measured
``LaneSpec`` rows by dimension, bytes, recall, and reconstruction error, then
picks a row according to the caller's preference. It never trains or benchmarks
at selection time and never claims a metric the report does not contain.

The index recommendation is a heuristic over the lane kernel and the caller's
latency preference; the codec identity always comes from the measured row.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .store.lane_spec import LaneSpec

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REPORTS = (
    REPO_ROOT / "labs" / "data" / "lane_real_report.json",
    REPO_ROOT / "labs" / "data" / "lane_sweep_report.json",
)
HIGH_RECALL_REPORT = (
    REPO_ROOT / "labs" / "data" / "high_recall_lane_evidence_t278_631v2.json"
)
HIGH_RECALL_KERNELS = ("e8-hp", "e8-e8")
NEAR_EXACT_RECALL = 0.999
PREFERENCES = ("bytes", "recall", "mse", "balanced", "latency")
INDEXES = ("flat", "d4pq", "e8pq", "ivf", "e8ivf")


@dataclass(frozen=True)
class LaneChoice:
    spec: LaneSpec
    index: str
    source: str
    metrics: dict
    score: float
    reason: str

    @property
    def lane_id(self) -> str:
        return self.spec.lane_id()

    @property
    def spec_hash(self) -> str:
        return self.spec.spec_hash()

    def to_dict(self) -> dict:
        return {
            "lane_id": self.lane_id,
            "spec_hash": self.spec_hash,
            "spec": self.spec.to_dict(),
            "index": self.index,
            "source": self.source,
            "metrics": self.metrics,
            "score": self.score,
            "reason": self.reason,
        }


class LaneSelector:
    def __init__(self, rows):
        self.rows = list(rows)

    @classmethod
    def from_file(cls, path) -> "LaneSelector":
        report = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls.from_report(report)

    @classmethod
    def from_report(cls, report) -> "LaneSelector":
        if isinstance(report, dict):
            rows = report.get("pareto")
            if not isinstance(rows, list):
                rows = report.get("rows")
        else:
            rows = report
        if not isinstance(rows, list):
            raise ValueError("lane report needs a pareto or rows list")
        return cls(rows)

    @classmethod
    def from_default(cls) -> "LaneSelector":
        report = None
        for path in DEFAULT_REPORTS:
            if path.is_file():
                report = json.loads(path.read_text(encoding="utf-8"))
                break
        if report is None:
            raise FileNotFoundError(
                "no default lane report found; pass a report path or LaneSelector(rows)"
            )
        selector = cls.from_report(report)
        if HIGH_RECALL_REPORT.is_file():
            extra = json.loads(HIGH_RECALL_REPORT.read_text(encoding="utf-8"))
            if isinstance(extra, dict):
                rows = extra.get("rows")
                if not isinstance(rows, list):
                    rows = extra.get("pareto")
            else:
                rows = extra
            if not isinstance(rows, list):
                raise ValueError(
                    "high-recall lane report needs a rows or pareto list"
                )
            merged = []
            for row in rows:
                if isinstance(row, dict):
                    row = dict(row)
                    row["opt_in"] = True
                merged.append(row)
            selector.rows.extend(merged)
        return selector

    def candidates(
        self,
        dim: int,
        *,
        max_bytes: int | None = None,
        min_recall: float | None = None,
        max_mse: float | None = None,
        kernel: str | None = None,
        include_high_recall: bool = False,
        near_exact: bool = False,
    ) -> list[dict]:
        include_opt_in = (
            include_high_recall
            or near_exact
            or kernel in HIGH_RECALL_KERNELS
            or (
                min_recall is not None
                and min_recall >= NEAR_EXACT_RECALL
            )
        )
        effective_min_recall = (
            max(min_recall or 0.0, NEAR_EXACT_RECALL)
            if near_exact
            else min_recall
        )
        rows = []
        for row in self.rows:
            spec = _row_spec(row)
            if spec.dim != int(dim):
                continue
            if kernel is not None and spec.kernel != kernel:
                continue
            high_recall_row = (
                row.get("opt_in") is True
                or spec.kernel in HIGH_RECALL_KERNELS
            )
            # Explicit high-recall mode chooses only high-recall rows, so
            # include_high_recall=True alone never returns a d4/e8 row.
            if include_high_recall and not high_recall_row:
                continue
            if row.get("opt_in") is True and not include_opt_in:
                continue
            metrics = row.get("metrics") or {}
            size = metrics.get("bytes_per_code")
            recall = metrics.get("recall_at_10", metrics.get("self_hit"))
            mse = metrics.get("mse")
            if max_bytes is not None and (size is None or size > max_bytes):
                continue
            if effective_min_recall is not None and (
                recall is None or recall < effective_min_recall
            ):
                continue
            if max_mse is not None and (mse is None or mse > max_mse):
                continue
            rows.append({"row": row, "spec": spec, "metrics": metrics})
        return rows

    def select(
        self,
        dim: int,
        *,
        max_bytes: int | None = None,
        min_recall: float | None = None,
        max_mse: float | None = None,
        kernel: str | None = None,
        prefer: str = "balanced",
        index: str | None = None,
        include_high_recall: bool = False,
        near_exact: bool = False,
    ) -> LaneChoice:
        if prefer not in PREFERENCES:
            raise ValueError(f"prefer must be one of {PREFERENCES}")
        rows = self.candidates(
            dim,
            max_bytes=max_bytes,
            min_recall=min_recall,
            max_mse=max_mse,
            kernel=kernel,
            include_high_recall=include_high_recall,
            near_exact=near_exact,
        )
        if not rows:
            raise ValueError(f"no lane satisfies the constraints for dim {dim}")
        scored = [_score(item, prefer) for item in rows]
        scored.sort(key=lambda item: (item["score"], item["spec"].lane_id()))
        best = scored[0]
        chosen_index = _recommend_index(best["spec"], prefer, index)
        return LaneChoice(
            spec=best["spec"],
            index=chosen_index,
            source="vectors",
            metrics=best["metrics"],
            score=best["score"],
            reason=_reason(best, prefer, len(rows)),
        )


def select_lane(dim: int, report=None, **kwargs) -> LaneChoice:
    selector = (
        LaneSelector.from_default()
        if report is None
        else LaneSelector.from_file(report)
    )
    return selector.select(dim, **kwargs)


def _row_spec(row: dict) -> LaneSpec:
    if row.get("spec"):
        return LaneSpec.from_dict(row["spec"])
    return LaneSpec.from_lane_id(row["lane_id"])


def _score(item: dict, prefer: str) -> dict:
    metrics = item["metrics"]
    size = float(metrics.get("bytes_per_code") or 0)
    recall = float(metrics.get("recall_at_10", metrics.get("self_hit")) or 0)
    mse = float(metrics.get("mse") or 0)
    if prefer == "bytes":
        score = size
    elif prefer == "recall":
        score = -recall
    elif prefer == "mse":
        score = mse
    else:
        # Bounded, deterministic mix. A smaller score is better.
        score = size / 64.0 + (1.0 - recall) + mse
        if prefer == "latency":
            score += float(metrics.get("search_ms") or 0) / 1000.0
    return {**item, "score": round(score, 9)}


def _recommend_index(spec: LaneSpec, prefer: str, requested: str | None) -> str:
    if requested is not None:
        if requested not in INDEXES:
            raise ValueError(f"index must be one of {INDEXES}")
        return requested
    if spec.dim <= 16:
        return "flat"
    if prefer == "latency":
        return "e8ivf" if spec.kernel_family == "e8" else "ivf"
    return "e8pq" if spec.kernel_family == "e8" else "d4pq"


def _reason(item: dict, prefer: str, count: int) -> str:
    metrics = item["metrics"]
    size = metrics.get("bytes_per_code")
    recall = metrics.get("recall_at_10", metrics.get("self_hit"))
    return (
        f"{prefer} choice among {count} candidates: "
        f"bytes={size}, recall={recall}, mse={metrics.get('mse')}"
    )
