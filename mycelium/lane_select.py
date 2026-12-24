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
import math
from dataclasses import dataclass
from pathlib import Path

from .store.lane_spec import HIGH_RECALL_KERNELS, LaneSpec

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REPORTS = (
    REPO_ROOT / "labs" / "data" / "lane_real_report.json",
    REPO_ROOT / "labs" / "data" / "lane_sweep_report.json",
)
HIGH_RECALL_REPORT = (
    REPO_ROOT / "labs" / "data" / "high_recall_lane_evidence_t278_631v2.json"
)
DEFAULT_CANDIDATES = REPO_ROOT / "labs" / "data" / "codec_candidates.json"
DEFAULT_VERIFIED_MIN_RECALL = 0.8
MAX_CANDIDATES_BYTES = 8 * 1024 * 1024
REAL_CORPUS_KINDS = frozenset({"real", "real-public-holdout", "public-holdout"})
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
    corpus_profile: str | None = None
    corpus_hash: str | None = None
    evidence: str | None = None
    candidate_count: int | None = None

    @property
    def lane_id(self) -> str:
        return self.spec.lane_id()

    @property
    def spec_hash(self) -> str:
        return self.spec.spec_hash()

    def to_dict(self) -> dict:
        payload = {
            "lane_id": self.lane_id,
            "spec_hash": self.spec_hash,
            "spec": self.spec.to_dict(),
            "index": self.index,
            "source": self.source,
            "metrics": self.metrics,
            "score": self.score,
            "reason": self.reason,
        }
        if self.corpus_profile is not None:
            payload["corpus_profile"] = self.corpus_profile
        if self.corpus_hash is not None:
            payload["corpus_hash"] = self.corpus_hash
        if self.evidence is not None:
            payload["evidence"] = self.evidence
        if self.candidate_count is not None:
            payload["candidate_count"] = self.candidate_count
        return payload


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
    def from_verified_candidates(
        cls,
        candidates_path=None,
        *,
        min_recall: float = DEFAULT_VERIFIED_MIN_RECALL,
        require_real: bool = True,
        dim: int | None = None,
    ) -> "LaneSelector":
        """Load only reproduced, real-evidence rows from a candidate ledger.

        The ledger is data only. Missing or malformed files produce an empty
        selector rather than an exception so callers can fall back safely.
        """
        rows = load_verified_candidate_rows(
            candidates_path,
            min_recall=min_recall,
            require_real=require_real,
            dim=dim,
        )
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

    def recommend_verified(
        self,
        dim: int,
        *,
        min_recall: float = DEFAULT_VERIFIED_MIN_RECALL,
        require_real: bool = True,
        compact_compatible: bool = False,
    ) -> dict:
        """Choose the deterministic best verified candidate row for a dim.

        Ranking is: lowest bytes_per_code, then highest recall_at_10, then
        lowest MSE, then lexicographic spec hash and lane id. A row's declared
        status is never read as a promotion; only ``verified_status ==
        'reproduced'`` and real public-holdout evidence are accepted. With
        ``compact_compatible=True``, only lanes the compact store can apply
        are considered.
        """
        threshold = _validated_min_recall(min_recall)
        dim = _validated_dim(dim)
        entries = []
        seen = set()
        for row in self.rows:
            entry = _normalize_verified_row(row, require_real=require_real)
            if entry is None or entry["spec"].dim != dim:
                continue
            if entry["recall_at_10"] < threshold:
                continue
            if (
                compact_compatible
                and compact_codec_for_lane(entry["spec"]) is None
            ):
                continue
            identity = (
                entry["spec_hash"],
                entry["corpus_profile"],
                entry["corpus_hash"],
                entry["bench_backend"],
                entry["search_profile"],
            )
            if identity in seen:
                continue
            seen.add(identity)
            entries.append(entry)
        entries.sort(key=_verified_sort_key)
        count = len(entries)
        if not entries:
            return {
                "found": False,
                "reason": "no_verified_candidate",
                "selected_lane": None,
                "spec": None,
                "spec_hash": None,
                "corpus_profile": None,
                "corpus_hash": None,
                "evidence": None,
                "metrics": None,
                "candidate_count": 0,
                "source": "default",
                "dim": dim,
                "min_recall": threshold,
                "index": None,
            }
        best = entries[0]
        spec = best["spec"]
        return {
            "found": True,
            "reason": "verified_candidate_selected",
            "selected_lane": spec.lane_id(),
            "spec": spec.to_dict(),
            "spec_hash": spec.spec_hash(),
            "corpus_profile": best["corpus_profile"],
            "corpus_hash": best["corpus_hash"],
            "evidence": best["evidence"],
            "metrics": best["metrics"],
            "candidate_count": count,
            "source": "verified-candidate-ledger",
            "dim": dim,
            "min_recall": threshold,
            "index": _recommend_index(spec, "bytes", None),
        }

    def select_verified(
        self,
        dim: int,
        *,
        min_recall: float = DEFAULT_VERIFIED_MIN_RECALL,
        require_real: bool = True,
    ) -> LaneChoice:
        """Return a LaneChoice from verified candidate rows, or fail closed."""
        recommendation = self.recommend_verified(
            dim, min_recall=min_recall, require_real=require_real
        )
        if not recommendation["found"]:
            raise ValueError(
                f"no verified lane satisfies the constraints for dim {dim}"
            )
        spec = LaneSpec.from_dict(recommendation["spec"])
        metrics = recommendation["metrics"]
        return LaneChoice(
            spec=spec,
            index=recommendation["index"],
            source="verified-candidate-ledger",
            metrics=metrics,
            score=round(float(metrics["bytes_per_code"]), 9),
            reason=(
                f"verified choice among {recommendation['candidate_count']} "
                f"candidates: profile={recommendation['corpus_profile']}, "
                f"bytes={metrics.get('bytes_per_code')}, "
                f"recall={metrics.get('recall_at_10')}, "
                f"mse={metrics.get('mse')}"
            ),
            corpus_profile=recommendation["corpus_profile"],
            corpus_hash=recommendation["corpus_hash"],
            evidence=recommendation["evidence"],
            candidate_count=recommendation["candidate_count"],
        )


def select_lane(dim: int, report=None, **kwargs) -> LaneChoice:
    selector = (
        LaneSelector.from_default()
        if report is None
        else LaneSelector.from_file(report)
    )
    return selector.select(dim, **kwargs)


def _validated_dim(dim) -> int:
    if isinstance(dim, bool) or not isinstance(dim, int) or dim <= 0:
        raise ValueError("dim must be a positive integer")
    return int(dim)


def _validated_min_recall(min_recall) -> float:
    if (
        isinstance(min_recall, bool)
        or not isinstance(min_recall, (int, float))
        or not math.isfinite(float(min_recall))
        or not 0.0 <= float(min_recall) <= 1.0
    ):
        raise ValueError("min_recall must be a finite number between 0 and 1")
    return float(min_recall)


def resolve_candidates_path(candidates_path=None) -> Path:
    """Resolve an explicit ledger path, then cwd, then the repo default."""
    if candidates_path is not None:
        return Path(candidates_path)
    cwd_path = Path.cwd() / "labs" / "data" / "codec_candidates.json"
    if cwd_path.is_file():
        return cwd_path
    if DEFAULT_CANDIDATES.is_file():
        return DEFAULT_CANDIDATES
    return DEFAULT_CANDIDATES


def _finite_metric(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    if not math.isfinite(value):
        return None
    return value


def _profile_kind(profile_name: str) -> str | None:
    try:
        from .lane_lab import profile_info

        info = profile_info(profile_name)
    except Exception:
        return None
    kind = info.get("kind") if isinstance(info, dict) else None
    return kind if isinstance(kind, str) and kind else None


def _normalize_verified_row(row, *, require_real: bool = True) -> dict | None:
    if not isinstance(row, dict):
        return None
    if row.get("verified_status") != "reproduced":
        return None
    try:
        if isinstance(row.get("spec"), dict):
            spec = LaneSpec.from_dict(row["spec"])
        elif isinstance(row.get("lane_id"), str):
            spec = LaneSpec.from_lane_id(row["lane_id"])
        else:
            return None
    except Exception:
        return None
    declared_lane = row.get("lane_id")
    if isinstance(declared_lane, str) and declared_lane:
        if declared_lane != spec.lane_id():
            return None
    declared_hash = row.get("spec_hash")
    if isinstance(declared_hash, str) and declared_hash:
        if declared_hash != spec.spec_hash():
            return None
    metrics = row.get("metrics")
    if not isinstance(metrics, dict):
        return None
    bytes_per_code = metrics.get("bytes_per_code")
    if (
        isinstance(bytes_per_code, bool)
        or not isinstance(bytes_per_code, int)
        or bytes_per_code <= 0
    ):
        return None
    mse = _finite_metric(metrics.get("mse"))
    if mse is None or mse < 0.0:
        return None
    recall = _finite_metric(metrics.get("recall_at_10"))
    if recall is None or not 0.0 <= recall <= 1.0:
        return None
    profile = row.get("corpus_profile")
    if not isinstance(profile, str) or not profile:
        return None
    info_kind = _profile_kind(profile)
    row_kind = row.get("corpus_kind")
    if info_kind is not None:
        kind = info_kind
    elif isinstance(row_kind, str) and row_kind:
        kind = row_kind
    else:
        kind = "unknown"
    if require_real and kind not in REAL_CORPUS_KINDS:
        return None
    corpus_hash = row.get("corpus_hash")
    if not isinstance(corpus_hash, str) or not corpus_hash:
        corpus_hash = None
    return {
        "row": row,
        "spec": spec,
        "lane_id": spec.lane_id(),
        "spec_hash": spec.spec_hash(),
        "metrics": metrics,
        "bytes_per_code": bytes_per_code,
        "recall_at_10": recall,
        "mse": mse,
        "corpus_profile": profile,
        "corpus_hash": corpus_hash,
        "evidence": kind,
        "bench_backend": str(row.get("bench_backend") or "compute"),
        "search_profile": str(row.get("search_profile") or ""),
    }


def _verified_sort_key(entry: dict) -> tuple:
    return (
        entry["bytes_per_code"],
        -entry["recall_at_10"],
        entry["mse"],
        entry["spec_hash"],
        entry["lane_id"],
        entry["corpus_profile"],
    )


def load_verified_candidate_rows(
    candidates_path=None,
    *,
    min_recall: float | None = None,
    require_real: bool = True,
    dim: int | None = None,
) -> list[dict]:
    """Read verified candidate rows from a ledger, failing safe to empty.

    Only JSON data is read. Files above the size cap, malformed JSON, missing
    files, non-object rows, unreproduced rows, non-real profiles, and rows with
    invalid specs or metrics are ignored.
    """
    path = resolve_candidates_path(candidates_path)
    try:
        if not path.is_file():
            return []
        if path.stat().st_size > MAX_CANDIDATES_BYTES:
            return []

        def _reject_constant(value: str):
            raise ValueError(f"non-finite number: {value}")

        payload = json.loads(
            path.read_text(encoding="utf-8"), parse_constant=_reject_constant
        )
    except (OSError, ValueError, TypeError):
        return []
    rows = payload.get("rows") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        return []
    threshold = None if min_recall is None else _validated_min_recall(min_recall)
    wanted_dim = None if dim is None else _validated_dim(dim)
    result = []
    for row in rows:
        entry = _normalize_verified_row(row, require_real=require_real)
        if entry is None:
            continue
        if threshold is not None and entry["recall_at_10"] < threshold:
            continue
        if wanted_dim is not None and entry["spec"].dim != wanted_dim:
            continue
        result.append(dict(row))
    return result


def recommend_verified_lane(
    dim: int,
    *,
    candidates_path=None,
    min_recall: float = DEFAULT_VERIFIED_MIN_RECALL,
    require_real: bool = True,
    compact_compatible: bool = False,
) -> dict:
    """Load the verified ledger and recommend one deterministic lane."""
    selector = LaneSelector.from_verified_candidates(
        candidates_path,
        min_recall=min_recall,
        require_real=require_real,
        dim=dim,
    )
    recommendation = selector.recommend_verified(
        dim,
        min_recall=min_recall,
        require_real=require_real,
        compact_compatible=compact_compatible,
    )
    path = resolve_candidates_path(candidates_path)
    recommendation["candidates_path"] = str(path) if path.is_file() else None
    return recommendation


def compact_codec_for_lane(spec: LaneSpec) -> dict | None:
    """Map a lane to compact store codec settings, or None if unsupported.

    The store applies the codec's own per-block affine fit and flat scan; it
    does not apply lane transforms or alternate search profiles. A lane with
    any of those is refused rather than silently stripped down.
    """
    if not isinstance(spec, LaneSpec):
        return None
    if spec.fit != "per-block-center-scale":
        return None
    if spec.transform != "identity":
        return None
    if spec.packing != "little-endian-contiguous":
        return None
    search = spec.search
    if (
        search.policy != "flat"
        or search.candidate_budget != 0
        or search.nprobe != 0
        or search.rerank not in ("none", "decoded")
    ):
        return None
    if spec.kernel == "d4":
        codec, residual = "packed-d4", 0
    elif spec.kernel == "e8":
        if spec.residual_bits > 0:
            codec, residual = "packed-residual-e8", int(spec.residual_bits)
        else:
            codec, residual = "packed-e8", 0
    else:
        return None
    try:
        from .store.codecs import make_codec

        make_codec(codec, spec.dim, int(spec.base_bits), residual)
    except Exception:
        return None
    return {
        "compact_codec": codec,
        "compact_bits": int(spec.base_bits),
        "residual_bits": int(residual),
    }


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
