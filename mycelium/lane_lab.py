"""Package-native fixed-corpus lane bench, validation, and reproduction.

The module keeps the historical 64D synthetic corpus and its metrics stable,
and adds deterministic fixed corpora at 128D, 384D, and 768D plus an optional
real sklearn-digits holdout.  Fixed synthetic corpora use a small SplitMix32
generator that the browser lab mirrors, so a browser export can be verified
locally without trusting any submitted code or command.

Submissions are data only.  The verifier rebuilds a registered LaneSpec from
the JSON, rebuilds a known corpus from the local generator, and compares the
recorded metrics.  It never executes ``command`` or imports anything named by
the submission.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from datetime import datetime, timezone

import numpy as np

from .store.algo_registry import FORBIDDEN_KEYS
from .store.lane_spec import LaneSpec

SCHEMA = "mycelium-lane-submission@1"
RECEIPT_SCHEMA = "mycelium-lane-receipt@1"
HARNESS_VERSION = "1"
SUPPORTED_SEARCH_POLICIES = ("flat", "exact")

LEGACY_PROFILE = "synthetic-64"
LEGACY_CORPUS_HASH = (
    "e2c290bab8c926e62540a9a5734882c9d851dbcf4b3d824d8e445c9852653a4a"
)

# Fixed cross-language profiles.  The generator and hashes are pinned by
# tests/test_lane_lab_core.py and tests/lane_builder.test.mjs.
FIXED_PROFILES = {
    "fixed-64": {
        "dim": 64,
        "train": 128,
        "queries": 32,
        "clusters": 8,
        "seed": 3301,
        "hash": "b21f3db7fd2472320221d8d6a4c3f23ad04452ea5767e421c598cdd526b582b1",
    },
    "fixed-128": {
        "dim": 128,
        "train": 96,
        "queries": 24,
        "clusters": 8,
        "seed": 3302,
        "hash": "c8b8ff35ec0178218c555d1cdac79a4fbf5b6acf589ff092a4ba1692d0595cb6",
    },
    "fixed-384": {
        "dim": 384,
        "train": 64,
        "queries": 16,
        "clusters": 8,
        "seed": 3303,
        "hash": "768ec92be6d2ed506946718e6e4a22f9bab6086cfd271c0a5532f03e77cc87d4",
    },
    "fixed-768": {
        "dim": 768,
        "train": 48,
        "queries": 12,
        "clusters": 8,
        "seed": 3304,
        "hash": "6767a7f2cc708485b6ee02892e4568261f6658ac953d7db9ff4ca43e269df8c1",
    },
}

LEGACY_META = {
    "name": LEGACY_PROFILE,
    "kind": "synthetic-legacy",
    "dim": 64,
    "train": 128,
    "queries": 32,
    "clusters": 8,
    "seed": 33,
    "hash": LEGACY_CORPUS_HASH,
    "source": "synthetic-legacy-pcg64",
    "self_queries": True,
    "train_count": 128,
    "query_count": 32,
}

FIXED_META = {
    name: {
        "name": name,
        "kind": "synthetic-fixed",
        "dim": spec["dim"],
        "train": spec["train"],
        "queries": spec["queries"],
        "clusters": spec["clusters"],
        "seed": spec["seed"],
        "hash": spec["hash"],
        "source": f"synthetic-fixed-splitmix32-seed-{spec['seed']}",
        "self_queries": False,
        "train_count": spec["train"],
        "query_count": spec["queries"],
    }
    for name, spec in FIXED_PROFILES.items()
}

# The digits dataset and split are pinned so validation never needs the optional
# scikit-learn package.  Only building or verifying the actual arrays imports it.
DIGITS_META = {
    "name": "digits-64",
    "kind": "real",
    "dim": 64,
    "train": 256,
    "queries": 64,
    "clusters": 0,
    "seed": 41,
    "hash": "d86da8d18c2adca62990317dec6d75b22d4c22165129b6833c21a74b8818889a",
    "source": "sklearn-digits",
    "self_queries": False,
    "train_count": 256,
    "query_count": 64,
}

PROFILE_NAMES = (LEGACY_PROFILE, *FIXED_PROFILES, "digits-64")

# JSON-safe static profile metadata for every named profile.
PROFILES = {
    LEGACY_PROFILE: dict(LEGACY_META),
    **{name: dict(meta) for name, meta in FIXED_META.items()},
    "digits-64": dict(DIGITS_META),
}


def profile_names() -> list[str]:
    """Return the known fixed profile names without loading optional data."""
    return list(PROFILE_NAMES)


def _digits_profile() -> dict:
    try:
        from sklearn.datasets import load_digits
    except ImportError as exc:  # pragma: no cover - depends on optional extra
        raise RuntimeError(
            "profile 'digits-64' requires scikit-learn; install .[experiments]"
        ) from exc
    digits = load_digits()
    raw = np.asarray(digits.data, dtype=np.float64)
    if raw.ndim != 2 or raw.shape[1] != 64 or len(raw) < 320:
        raise RuntimeError("sklearn digits dataset has an unexpected shape")
    order = np.random.default_rng(41).permutation(len(raw))
    train = raw[order[:256]].copy()
    queries = raw[order[256:320]].copy()
    digest = _profile_hash(train, queries)
    if digest != DIGITS_META["hash"]:
        raise RuntimeError("digits profile hash mismatch")
    return {**DIGITS_META, "train_data": train, "query_data": queries}


def profile_info(name: str) -> dict:
    """Return JSON-safe metadata for one fixed profile without loading data."""
    if name in PROFILES:
        return dict(PROFILES[name])
    raise ValueError(f"unknown corpus profile: {name}")


def build_corpus(
    dim: int = 64,
    samples: int = 128,
    clusters: int = 8,
    seed: int = 33,
    outlier_dims: int = 0,
    outlier_scale: float = 1.0,
):
    """Build the historical NumPy synthetic corpus used by the T33 sweep."""
    rng = np.random.default_rng(seed)
    centers = rng.normal(size=(clusters, dim))
    labels = rng.integers(0, clusters, size=samples)
    corpus = centers[labels] + 0.35 * rng.normal(size=(samples, dim))
    if outlier_dims:
        corpus[:, : min(int(outlier_dims), dim)] *= float(outlier_scale)
    return corpus


def corpus_hash(corpus: np.ndarray) -> str:
    """Hash a float32 corpus as little-endian bytes, matching older receipts."""
    return hashlib.sha256(np.asarray(corpus, dtype="<f4").tobytes()).hexdigest()


def _profile_hash(train: np.ndarray, queries: np.ndarray | None) -> str:
    digest = hashlib.sha256()
    digest.update(np.asarray(train, dtype="<f4").tobytes())
    if queries is not None:
        digest.update(np.asarray(queries, dtype="<f4").tobytes())
    return digest.hexdigest()


def _splitmix_fixed_profile(
    dim: int,
    train_count: int,
    query_count: int,
    clusters: int,
    seed: int,
) -> tuple[np.ndarray, np.ndarray, str]:
    mask = 0xFFFFFFFF
    state = int(seed) & mask

    def next_u32() -> int:
        nonlocal state
        state = (state + 0x9E3779B9) & mask
        z = state
        z = ((z ^ (z >> 16)) * 0x85EBCA6B) & mask
        z = ((z ^ (z >> 13)) * 0xC2B2AE35) & mask
        return (z ^ (z >> 16)) & mask

    def uniform() -> float:
        return next_u32() / 4294967296.0

    def normalish() -> float:
        total = 0.0
        for _ in range(4):
            total += uniform()
        return total - 2.0

    centers = [
        [normalish() * 0.85 for _ in range(dim)]
        for _ in range(clusters)
    ]

    def sample(count: int) -> list[list[float]]:
        rows = []
        for _ in range(count):
            label = min(clusters - 1, int(uniform() * clusters))
            center = centers[label]
            rows.append(
                [center[j] + normalish() * 0.25 for j in range(dim)]
            )
        return rows

    raw_train = sample(train_count)
    raw_queries = sample(query_count)
    # Round to float32 once, then keep float64 copies of the rounded values so
    # Python and JavaScript arithmetic see the exact same inputs.
    train = np.asarray(raw_train, dtype=np.float32).astype(np.float64)
    queries = np.asarray(raw_queries, dtype=np.float32).astype(np.float64)
    return train, queries, _profile_hash(train, queries)


def build_profile(name: str) -> dict:
    """Build one named fixed profile and return its arrays and metadata."""
    if name == LEGACY_PROFILE:
        train = build_corpus(64, 128, 8, 33)
        digest = corpus_hash(train)
        return {
            "name": name,
            "kind": "synthetic-legacy",
            "dim": 64,
            "train": train,
            "queries": None,
            "self_queries": True,
            "hash": digest,
            "clusters": 8,
            "seed": 33,
            "source": "synthetic-legacy-pcg64",
            "train_count": 128,
            "query_count": 32,
        }
    if name in FIXED_PROFILES:
        spec = FIXED_PROFILES[name]
        train, queries, digest = _splitmix_fixed_profile(
            spec["dim"],
            spec["train"],
            spec["queries"],
            spec["clusters"],
            spec["seed"],
        )
        if digest != spec["hash"]:
            raise RuntimeError(f"fixed profile hash mismatch for {name}")
        return {
            "name": name,
            "kind": "synthetic-fixed",
            "dim": spec["dim"],
            "train": train,
            "queries": queries,
            "self_queries": False,
            "hash": digest,
            "clusters": spec["clusters"],
            "seed": spec["seed"],
            "source": f"synthetic-fixed-splitmix32-seed-{spec['seed']}",
            "train_count": spec["train"],
            "query_count": spec["queries"],
        }
    if name == "digits-64":
        built = _digits_profile()
        return {
            **{key: built[key] for key in DIGITS_META},
            "train": built["train_data"],
            "queries": built["query_data"],
        }
    raise ValueError(f"unknown corpus profile: {name}")


def generate_specs(
    dim: int = 64,
    transform: str = "identity",
    transform_seed: int = 0,
) -> list[LaneSpec]:
    specs = [
        LaneSpec("d4", dim, bits, transform=transform, transform_seed=transform_seed)
        for bits in range(2, 9)
    ]
    specs.extend(
        LaneSpec(
            "e8",
            dim,
            base,
            residual,
            transform=transform,
            transform_seed=transform_seed,
        )
        for base in range(2, 9)
        for residual in range(2, 9)
    )
    unique = {spec.spec_hash(): spec for spec in specs}
    return [unique[key] for key in sorted(unique)]


def conformance(spec: LaneSpec, corpus: np.ndarray) -> None:
    transform = spec.make_transform()
    fitted = transform.forward(corpus)
    codec = spec.make_codec()
    codec.fit(fitted[: min(8, len(fitted))])
    code = codec.encode(fitted[0])
    if len(code) != codec.nbytes:
        raise ValueError("code length does not match nbytes")
    if codec.encode(fitted[0]) != code:
        raise ValueError("codec is not deterministic")
    decoded = codec.decode(code)
    if decoded.shape != (spec.dim,) or not np.all(np.isfinite(decoded)):
        raise ValueError("decode returned an invalid vector")


def _check_search_profile(spec: LaneSpec) -> str:
    search = spec.search
    policy = search.policy
    if policy not in SUPPORTED_SEARCH_POLICIES:
        raise ValueError(
            f"search policy {policy!r} is not supported by lane bench; "
            "bench supports flat and exact"
        )
    if search.candidate_budget or search.nprobe:
        raise ValueError(
            "flat and exact search profiles require candidate_budget=0 and nprobe=0"
        )
    if policy == "flat" and search.rerank not in ("none", "decoded"):
        raise ValueError("flat search profile requires rerank none or decoded")
    if policy == "exact" and search.rerank not in ("none", "exact"):
        raise ValueError("exact search profile requires rerank none or exact")
    return policy


def _topk(distances: np.ndarray, k: int) -> np.ndarray:
    order = np.argsort(np.asarray(distances, dtype=np.float64), axis=1, kind="stable")
    return order[:, :k]


def run_spec(spec: LaneSpec, corpus: np.ndarray) -> dict:
    """Run the historical fixed-corpus evaluation without changing its shape."""
    measured = evaluate_lane(
        spec, {"train": corpus, "queries": None, "self_queries": True}
    )
    keys = (
        "bytes_per_code",
        "compression_ratio",
        "mse",
        "self_hit",
        "fit_ms",
        "encode_ms",
        "decode_ms",
        "search_ms",
    )
    return {key: measured[key] for key in keys}


def evaluate_lane(spec: LaneSpec, profile_or_name) -> dict:
    """Evaluate one lane on a named profile or a built profile object.

    ``flat`` ranks decoded train codes against raw transformed queries.
    ``exact`` ranks raw transformed train vectors against raw transformed
    queries.  Other search policies are identity metadata only and fail
    closed here.
    """
    if isinstance(profile_or_name, str):
        data = build_profile(profile_or_name)
    elif isinstance(profile_or_name, dict):
        data = profile_or_name
    else:
        raise ValueError("profile must be a profile name or profile object")
    train = np.asarray(data["train"], dtype=np.float64)
    if train.ndim != 2 or int(train.shape[1]) != spec.dim:
        dim = int(train.shape[1]) if train.ndim == 2 else None
        raise ValueError(f"lane dim {spec.dim} does not match corpus dim {dim}")
    heldout = None
    if data.get("queries") is not None and not data.get("self_queries", False):
        heldout = np.asarray(data["queries"], dtype=np.float64)
        if heldout.ndim != 2 or int(heldout.shape[1]) != spec.dim:
            raise ValueError(f"queries dim does not match lane dim {spec.dim}")

    policy = _check_search_profile(spec)
    conformance(spec, train)
    transform = spec.make_transform()
    fitted = transform.forward(train)
    fitted_queries = None if heldout is None else transform.forward(heldout)
    codec = spec.make_codec()

    start = time.perf_counter()
    codec.fit(fitted)
    fit_ms = (time.perf_counter() - start) * 1000

    start = time.perf_counter()
    codes = [codec.encode(vector) for vector in fitted]
    encode_ms = (time.perf_counter() - start) * 1000

    start = time.perf_counter()
    decoded = np.asarray([codec.decode(code) for code in codes], dtype=float)
    decode_ms = (time.perf_counter() - start) * 1000

    distances_to_truth = np.sum((fitted - decoded) ** 2, axis=1)
    mse = float(np.mean(distances_to_truth))
    candidates = decoded if policy == "flat" else fitted

    # Historical self-hit smoke metric on fit vectors (first 32).
    train_queries = fitted[: min(32, len(fitted))]
    start = time.perf_counter()
    self_distances = np.sum(
        (candidates[None, :, :] - train_queries[:, None, :]) ** 2, axis=2
    )
    top = np.argmin(self_distances, axis=1)
    self_hit = float(np.mean(top == np.arange(len(train_queries))))

    metrics = {
        "bytes_per_code": int(codec.nbytes),
        "compression_ratio": float(codec.compression_ratio),
        "mse": round(mse, 8),
        "self_hit": round(self_hit, 6),
    }

    if heldout is not None:
        assert fitted_queries is not None
        k = min(10, len(fitted))
        truth = _topk(
            np.sum(
                (fitted[None, :, :] - fitted_queries[:, None, :]) ** 2,
                axis=2,
            ),
            k,
        )
        predicted = _topk(
            np.sum(
                (candidates[None, :, :] - fitted_queries[:, None, :]) ** 2,
                axis=2,
            ),
            k,
        )
        hits = 0
        for row in range(len(fitted_queries)):
            expected = set(truth[row].tolist())
            hits += sum(1 for index in predicted[row].tolist() if index in expected)
        recall_at_10 = float(hits / (len(fitted_queries) * k))
        metrics["recall_at_10"] = round(recall_at_10, 6)
        metrics["query_count"] = int(len(fitted_queries))
    search_ms = (time.perf_counter() - start) * 1000

    return {
        **metrics,
        "fit_ms": round(fit_ms, 2),
        "encode_ms": round(encode_ms, 2),
        "decode_ms": round(decode_ms, 2),
        "search_ms": round(search_ms, 2),
    }


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _code_version() -> str:
    from . import __version__

    return __version__


def _receipt(errors: list[str], checks: dict, status: str, **fields) -> dict:
    receipt = {
        "schema": RECEIPT_SCHEMA,
        "valid": not errors,
        "status": "invalid" if errors else status,
        "lane_id": checks.get("lane_id"),
        "spec_hash": checks.get("spec_hash"),
        "checks": checks,
        "errors": errors,
        "received_at": _now(),
    }
    receipt.update(fields)
    return receipt


def _finite_number(value) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(value)
    )


def _metric_errors(metrics: dict, *, heldout: bool = False) -> list[str]:
    errors: list[str] = []
    if not isinstance(metrics, dict):
        return ["metrics must be an object"]
    rules = {
        "bytes_per_code": (1, None),
        "compression_ratio": (0.0, None),
        "mse": (0.0, None),
        "self_hit": (0.0, 1.0),
        "fit_ms": (0.0, None),
        "encode_ms": (0.0, None),
        "decode_ms": (0.0, None),
        "search_ms": (0.0, None),
    }
    for name, (minimum, maximum) in rules.items():
        if name not in metrics:
            errors.append(f"missing metric: {name}")
            continue
        value = metrics[name]
        if not _finite_number(value):
            errors.append(f"metric {name} must be numeric and finite")
            continue
        if name == "bytes_per_code" and (
            isinstance(value, bool) or not isinstance(value, int)
        ):
            errors.append("metric bytes_per_code must be an integer")
            continue
        if value < minimum:
            errors.append(f"metric {name} is below {minimum}")
        if maximum is not None and value > maximum:
            errors.append(f"metric {name} is above {maximum}")
    if "recall_at_10" in metrics:
        value = metrics["recall_at_10"]
        if not _finite_number(value):
            errors.append("metric recall_at_10 must be numeric and finite")
        elif value < 0.0 or value > 1.0:
            errors.append("metric recall_at_10 is outside [0, 1]")
    elif heldout:
        errors.append("missing metric: recall_at_10")
    if "query_count" in metrics:
        value = metrics["query_count"]
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            errors.append("metric query_count must be a positive integer")
    elif heldout:
        errors.append("missing metric: query_count")
    if "search_profile" in metrics:
        value = metrics["search_profile"]
        if not isinstance(value, str) or not value.strip() or len(value) > 64:
            errors.append("metric search_profile must be a short string")
    return errors


def _allowed_command(command) -> bool:
    if not isinstance(command, str):
        return False
    text = command.strip()
    if not text or len(text) > 300:
        return False
    prefixes = (
        "python -m experiments.lane_worker",
        "python -m experiments.lane_sweep",
        "mycelium lane bench",
        "mycelium lane verify",
        "browser lab export",
    )
    return any(text.startswith(prefix) for prefix in prefixes)


def _infer_profile_from_hash(corpus_hash_value: str) -> str | None:
    for name, info in PROFILES.items():
        if info["hash"] == corpus_hash_value:
            return name
    return None


LANE_ALLOWED_FIELDS = frozenset(
    {
        "schema",
        "submitter",
        "spec",
        "spec_hash",
        "corpus_hash",
        "corpus_profile",
        "search_profile",
        "code_version",
        "harness_version",
        "metrics",
        "command",
        "notes",
    }
)


def _data_only_errors(data: dict) -> list[str]:
    errors: list[str] = []
    unknown = sorted(str(key) for key in data if key not in LANE_ALLOWED_FIELDS)
    if unknown:
        errors.append(f"submission has unknown fields: {', '.join(unknown)}")

    def walk(value, path: str, top: bool = False) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                lowered = key.lower() if isinstance(key, str) else ""
                if lowered in FORBIDDEN_KEYS and not (top and key == "command"):
                    errors.append(f"forbidden data-only field: {path}.{key}")
                    continue
                walk(child, f"{path}.{key}")
        elif isinstance(value, (list, tuple)):
            for index, child in enumerate(value):
                walk(child, f"{path}[{index}]")

    walk(data, "submission", True)
    return errors


def validate_submission_data(
    data: dict,
    *,
    report: dict | None = None,
    scores: dict | None = None,
    profile: str | None = None,
) -> dict:
    """Validate a data-only lane submission and return a JSON-safe receipt."""
    errors: list[str] = []
    checks: dict = {}
    if not isinstance(data, dict):
        return _receipt(["submission must be an object"], checks, "invalid")

    errors.extend(_data_only_errors(data))
    if data.get("schema") != SCHEMA:
        errors.append(f"schema must be {SCHEMA}")

    lane = None
    try:
        spec_data = data.get("spec")
        if not isinstance(spec_data, dict):
            raise ValueError("spec must be an object")
        lane = LaneSpec.from_dict(spec_data)
        checks["lane_id"] = lane.lane_id()
        checks["spec_hash"] = lane.spec_hash()
        checks["search_policy"] = lane.search.policy
    except Exception as error:
        errors.append(f"invalid spec: {error}")

    if lane is not None:
        if data.get("spec_hash") != lane.spec_hash():
            errors.append("spec_hash does not match the canonical spec")
        try:
            _check_search_profile(lane)
        except ValueError as error:
            errors.append(str(error))

    submitted_hash = data.get("corpus_hash")
    profile_name = profile if profile is not None else data.get("corpus_profile")
    chosen_profile = None
    heldout = False
    if profile_name is not None:
        if not isinstance(profile_name, str) or profile_name not in PROFILE_NAMES:
            errors.append(f"unknown corpus_profile: {profile_name!r}")
        else:
            chosen_profile = profile_name
            try:
                info = profile_info(chosen_profile)
            except Exception as error:
                errors.append(f"cannot load corpus profile {chosen_profile}: {error}")
                info = None
            if info is not None:
                heldout = not bool(info["self_queries"])
                if submitted_hash != info["hash"]:
                    errors.append("corpus_hash does not match the fixed corpus")
    else:
        if report is not None:
            report_hash = (report.get("corpus") or {}).get("hash")
            if submitted_hash != report_hash:
                errors.append("corpus_hash does not match the fixed corpus")
            chosen_profile = LEGACY_PROFILE
            heldout = False
        else:
            if isinstance(submitted_hash, str):
                chosen_profile = _infer_profile_from_hash(submitted_hash)
            if chosen_profile is None:
                errors.append("corpus_hash does not match a known fixed corpus profile")
            else:
                heldout = chosen_profile != LEGACY_PROFILE

    checks["corpus_profile"] = chosen_profile
    if report is not None:
        report_corpus = report.get("corpus") or {}
        if submitted_hash != report_corpus.get("hash"):
            if "corpus_hash does not match the fixed corpus" not in errors:
                errors.append("corpus_hash does not match the fixed corpus")
        if data.get("code_version") != report.get("code_version"):
            errors.append("code_version does not match the benchmark")
        if data.get("harness_version") != report.get("harness_version"):
            errors.append("harness_version does not match the benchmark")
    else:
        code_version = data.get("code_version")
        if not isinstance(code_version, str) or not code_version.strip() or len(code_version) > 64:
            errors.append("code_version must be a short non-empty string")
        if data.get("harness_version") != HARNESS_VERSION:
            errors.append(f"harness_version must be {HARNESS_VERSION}")

    errors.extend(_metric_errors(data.get("metrics"), heldout=heldout))

    if not _allowed_command(data.get("command")):
        errors.append(
            "command must name a supported lane bench, verify, browser export, "
            "lane_sweep, or lane_worker command"
        )
    if not isinstance(data.get("submitter", ""), str):
        errors.append("submitter must be a string")
    if "notes" in data and not isinstance(data.get("notes"), str):
        errors.append("notes must be a string")

    status = "invalid" if errors else "measured"
    metrics = data.get("metrics") or {}
    if lane is not None and not errors and report is not None:
        key = "|".join(
            [
                lane.spec_hash(),
                report["corpus"]["hash"],
                report["code_version"],
                report["harness_version"],
            ]
        )
        score = (scores or {}).get(key)
        checks["known_score"] = score is not None
        if score is not None:
            expected = score["metrics"]
            reproduced = (
                int(metrics["bytes_per_code"]) == int(expected["bytes_per_code"])
                and math.isclose(
                    metrics["mse"], expected["mse"], rel_tol=1e-6, abs_tol=1e-10
                )
                and math.isclose(metrics["self_hit"], expected["self_hit"], abs_tol=1e-9)
            )
            checks["reproduced_metrics"] = reproduced
            if reproduced:
                status = "reproduced"
    return _receipt(
        errors,
        checks,
        status,
        corpus_hash=submitted_hash,
        corpus_profile=chosen_profile,
    )


def _compare_metrics(submitted: dict, measured: dict, heldout: bool) -> list[str]:
    mismatches: list[str] = []
    submitted_bytes = submitted.get("bytes_per_code")
    if (
        isinstance(submitted_bytes, bool)
        or not isinstance(submitted_bytes, int)
        or submitted_bytes != measured["bytes_per_code"]
    ):
        mismatches.append("bytes_per_code")
    if not _finite_number(submitted.get("mse")) or not math.isclose(
        submitted["mse"], measured["mse"], rel_tol=1e-4, abs_tol=1e-8
    ):
        mismatches.append("mse")
    if not _finite_number(submitted.get("self_hit")) or not math.isclose(
        submitted["self_hit"], measured["self_hit"], abs_tol=1e-4
    ):
        mismatches.append("self_hit")
    if heldout or "recall_at_10" in submitted or "recall_at_10" in measured:
        if not _finite_number(submitted.get("recall_at_10")) or not math.isclose(
            submitted["recall_at_10"], measured.get("recall_at_10", float("nan")), abs_tol=1e-4
        ):
            mismatches.append("recall_at_10")
    if "query_count" in measured or "query_count" in submitted:
        if submitted.get("query_count") != measured.get("query_count"):
            mismatches.append("query_count")
    return mismatches


def verify_submission(data: dict) -> dict:
    """Re-run a validated submission locally without executing its command."""
    validation = validate_submission_data(data)
    if not validation.get("valid"):
        return validation
    checks = dict(validation.get("checks") or {})
    errors: list[str] = []
    profile_name = validation.get("corpus_profile") or data.get("corpus_profile")
    if profile_name not in PROFILE_NAMES:
        errors.append(f"unknown corpus_profile: {profile_name!r}")
        return _receipt(errors, checks, "invalid")
    try:
        profile = build_profile(profile_name)
        lane = LaneSpec.from_dict(data["spec"])
        measured = evaluate_lane(lane, profile)
    except Exception as error:
        errors.append(f"cannot verify submission: {error}")
        return _receipt(errors, checks, "invalid")

    heldout = not bool(profile["self_queries"])
    mismatches = _compare_metrics(data["metrics"], measured, heldout)
    checks["measured_metrics"] = measured
    checks["mismatched_metrics"] = mismatches
    checks["reproduced_metrics"] = not mismatches
    status = "reproduced" if not mismatches else "measured"
    return _receipt(
        errors,
        checks,
        status,
        corpus_hash=data.get("corpus_hash"),
        corpus_profile=profile_name,
    )


def lane_submission(
    spec: LaneSpec,
    profile: str = LEGACY_PROFILE,
    submitter: str = "community-worker",
    notes: str = "",
    command: str | None = None,
    code_version: str | None = None,
    harness_version: str = HARNESS_VERSION,
) -> tuple[dict, dict]:
    """Run one lane on one fixed profile and return a data-only submission."""
    info = profile_info(profile)
    if spec.dim != info["dim"]:
        raise ValueError(f"lane dim {spec.dim} does not match corpus dim {info['dim']}")
    corpus = build_profile(profile)
    metrics = evaluate_lane(spec, corpus)
    if command is None:
        if profile == LEGACY_PROFILE:
            command = f"python -m experiments.lane_worker --lane {spec.lane_id()}"
        else:
            command = f"mycelium lane bench {spec.lane_id()} --profile {profile}"
    submission = {
        "schema": SCHEMA,
        "submitter": submitter,
        "spec": spec.to_dict(),
        "spec_hash": spec.spec_hash(),
        "corpus_hash": corpus["hash"],
        "corpus_profile": profile,
        "code_version": _code_version() if code_version is None else code_version,
        "harness_version": harness_version,
        "metrics": metrics,
        "command": command,
        "notes": notes or "Generated by the local lane lab; no network access.",
    }
    receipt = validate_submission_data(submission)
    return submission, receipt


__all__ = [
    "FIXED_PROFILES",
    "HARNESS_VERSION",
    "LEGACY_CORPUS_HASH",
    "LEGACY_PROFILE",
    "PROFILES",
    "PROFILE_NAMES",
    "RECEIPT_SCHEMA",
    "SCHEMA",
    "SUPPORTED_SEARCH_POLICIES",
    "build_corpus",
    "build_profile",
    "conformance",
    "corpus_hash",
    "evaluate_lane",
    "generate_specs",
    "lane_submission",
    "profile_info",
    "profile_names",
    "run_spec",
    "validate_submission_data",
    "verify_submission",
]
