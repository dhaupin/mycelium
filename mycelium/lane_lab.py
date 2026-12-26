"""Package-native fixed-corpus lane bench, validation, and reproduction.

The module keeps the historical 64D synthetic corpus and its metrics stable,
adds deterministic fixed corpora at 128D, 384D, and 768D, a manifest-driven
base-install UCI public holdout pack (``uci-iris-8``, ``uci-wine-16``,
``uci-cancer-32``), and an optional real sklearn-digits holdout.  Fixed
synthetic corpora use a small SplitMix32 generator that the browser lab mirrors,
so a browser export can be verified locally without trusting any submitted code
or command.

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
from functools import lru_cache
from pathlib import Path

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


class ProfileHashMismatch(RuntimeError):
    """A named corpus profile no longer builds to its pinned digest."""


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
    "fixed-128-lg": {
        "dim": 128,
        "train": 512,
        "queries": 128,
        "clusters": 8,
        "seed": 3305,
        "hash": "74acfcd3d9f76f0fa9e250b99260686a2ebcec70b91777c536033ad125ffa462",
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

HOLDOUT_DIR = Path(__file__).with_name("data") / "holdout"

# Public UCI holdouts, committed as package data under mycelium/data/holdout.
# The manifest is the single source for profile metadata, split hashes, and
# attribution; the fixtures stay pinned by SHA-256 at load time.
def _load_holdout_specs() -> dict[str, dict]:
    path = HOLDOUT_DIR / "manifest.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema") != "mycelium-public-holdout-manifest@1":
        raise RuntimeError("unexpected public holdout manifest schema")
    profiles = payload.get("profiles")
    if not isinstance(profiles, list) or not profiles:
        raise RuntimeError("public holdout manifest has no profiles")
    specs: dict[str, dict] = {}
    for entry in profiles:
        if not isinstance(entry, dict):
            raise RuntimeError("public holdout manifest entry is invalid")
        name = entry.get("profile")
        splits = entry.get("splits")
        if not isinstance(name, str) or not name or name in specs:
            raise RuntimeError("public holdout manifest profile names are invalid")
        if not isinstance(splits, list) or not splits:
            raise RuntimeError(f"public holdout manifest has no splits for {name}")
        try:
            specs[name] = {
                "dim": int(entry["dim"]),
                "train": int(entry["train_count"]),
                "queries": int(entry["query_count"]),
                "seed": int(splits[0]["seed"]),
                "hash": str(entry["hash"]),
                "title": str(entry["title"]),
                "dataset": str(entry["dataset"]),
                "source_url": str(entry["source_url"]),
                "doi": str(entry["doi"]),
                "citation": str(entry["citation"]),
                "license": str(entry["license"]),
                "fixture_file": str(entry["fixture_file"]),
                "fixture_sha256": str(entry["fixture_sha256"]),
                "splits": [dict(split) for split in splits],
            }
        except (KeyError, TypeError, ValueError) as error:
            raise RuntimeError(
                f"public holdout manifest entry for {name} is invalid"
            ) from error
    return specs


HOLDOUT_SPECS = _load_holdout_specs()


def _holdout_meta(name: str) -> dict:
    spec = HOLDOUT_SPECS[name]
    return {
        "name": name,
        "kind": "real-public-holdout",
        "dim": spec["dim"],
        "train": spec["train"],
        "queries": spec["queries"],
        "clusters": 0,
        "seed": spec["seed"],
        "hash": spec["hash"],
        "source": f"UCI {spec['title']} (public holdout, {spec['license']})",
        "self_queries": False,
        "train_count": spec["train"],
        "query_count": spec["queries"],
        "split_count": len(spec["splits"]),
        "splits": [dict(split) for split in spec["splits"]],
        "doi": spec["doi"],
        "citation": spec["citation"],
        "license": spec["license"],
        "source_url": spec["source_url"],
        "fixture_file": spec["fixture_file"],
        "fixture_sha256": spec["fixture_sha256"],
    }


HOLDOUT_META = {name: _holdout_meta(name) for name in HOLDOUT_SPECS}

PROFILE_NAMES = (LEGACY_PROFILE, *FIXED_PROFILES, *HOLDOUT_SPECS, "digits-64")

# JSON-safe static profile metadata for every named profile.
PROFILES = {
    LEGACY_PROFILE: dict(LEGACY_META),
    **{name: dict(meta) for name, meta in FIXED_META.items()},
    **{name: dict(meta) for name, meta in HOLDOUT_META.items()},
    "digits-64": dict(DIGITS_META),
}


def _assert_profile_hash(name: str, digest: str) -> None:
    expected = (PROFILES.get(name) or {}).get("hash")
    if expected and digest != expected:
        raise ProfileHashMismatch(
            f"corpus profile {name} hashes to {digest}, expected {expected}; "
            "the generator or data changed under a pinned name"
        )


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
    _assert_profile_hash("digits-64", digest)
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


def _splitmix_permutation(count: int, seed: int) -> list[int]:
    """Deterministic SplitMix32 Fisher-Yates permutation."""
    mask = 0xFFFFFFFF
    state = int(seed) & mask

    def next_u32() -> int:
        nonlocal state
        state = (state + 0x9E3779B9) & mask
        z = state
        z = ((z ^ (z >> 16)) * 0x85EBCA6B) & mask
        z = ((z ^ (z >> 13)) * 0xC2B2AE35) & mask
        return (z ^ (z >> 16)) & mask

    order = list(range(count))
    for i in range(count - 1, 0, -1):
        j = next_u32() % (i + 1)
        order[i], order[j] = order[j], order[i]
    return order


@lru_cache(maxsize=None)
def _load_holdout_rows(name: str):
    """Load one committed public holdout fixture and check its pinned hash."""
    spec = HOLDOUT_SPECS[name]
    path = HOLDOUT_DIR / spec["fixture_file"]
    with path.open("rb") as handle:
        raw = handle.read()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != spec["fixture_sha256"]:
        raise RuntimeError(f"public holdout fixture hash mismatch for {name}")
    payload = json.loads(raw.decode("utf-8"))
    if payload.get("schema") != "mycelium-public-holdout@1":
        raise RuntimeError(f"unexpected public holdout fixture schema for {name}")
    rows = np.asarray(payload.get("rows"), dtype=np.float64)
    if (
        rows.ndim != 2
        or int(rows.shape[1]) != int(spec["dim"])
        or len(rows) < int(spec["train"]) + int(spec["queries"])
        or not np.isfinite(rows).all()
    ):
        raise RuntimeError(f"unexpected public holdout fixture shape for {name}")
    return rows


def _holdout_profile(name: str) -> dict:
    spec = HOLDOUT_SPECS[name]
    rows = _load_holdout_rows(name)
    splits = []
    digest = hashlib.sha256()
    for split_spec in spec["splits"]:
        order = _splitmix_permutation(len(rows), int(split_spec["seed"]))
        train_indices = np.asarray(order[: spec["train"]], dtype=np.int64)
        query_indices = np.asarray(
            order[spec["train"] : spec["train"] + spec["queries"]], dtype=np.int64
        )
        train = rows[train_indices].astype(np.float32).astype(np.float64)
        queries = rows[query_indices].astype(np.float32).astype(np.float64)
        split_hash = _profile_hash(train, queries)
        if split_hash != split_spec["hash"]:
            raise ProfileHashMismatch(
                f"public holdout split hash mismatch for {name}: "
                f"{split_hash} != {split_spec['hash']}"
            )
        digest.update(np.asarray(train, dtype="<f4").tobytes())
        digest.update(np.asarray(queries, dtype="<f4").tobytes())
        splits.append(
            {
                "name": name,
                "dim": spec["dim"],
                "train": train,
                "queries": queries,
                "self_queries": False,
                "hash": split_hash,
                "seed": int(split_spec["seed"]),
                "index": int(split_spec["index"]),
                "train_count": int(spec["train"]),
                "query_count": int(spec["queries"]),
            }
        )
    if digest.hexdigest() != spec["hash"]:
        raise ProfileHashMismatch(f"public holdout dataset hash mismatch for {name}")
    first = splits[0]
    return {
        **HOLDOUT_META[name],
        "train": first["train"],
        "queries": first["queries"],
        "splits": splits,
    }


def build_profile(name: str) -> dict:
    """Build one named fixed profile and return its arrays and metadata."""
    if name == LEGACY_PROFILE:
        train = build_corpus(64, 128, 8, 33)
        digest = corpus_hash(train)
        _assert_profile_hash(name, digest)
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
        _assert_profile_hash(name, digest)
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
    if name in HOLDOUT_SPECS:
        return _holdout_profile(name)
    if name == "digits-64":
        built = _digits_profile()
        return {
            **{key: built[key] for key in DIGITS_META},
            "train": built["train_data"],
            "queries": built["query_data"],
        }
    raise ValueError(f"unknown corpus profile: {name}")


def check_profiles(names=None, skip_missing: bool = False) -> list[dict]:
    """Build each named profile and report whether it matches its pinned digest.

    ``skip_missing`` marks a profile that needs an optional dependency as
    ``ok=None`` instead of failing the audit.
    """
    rows = []
    for name in (PROFILE_NAMES if names is None else names):
        info = profile_info(name)
        try:
            built = build_profile(name)
        except ProfileHashMismatch as error:
            rows.append({"name": name, "ok": False, "error": str(error)})
        except RuntimeError as error:
            if skip_missing and "scikit-learn" in str(error):
                rows.append({"name": name, "ok": None, "skipped": str(error)})
            else:
                rows.append({"name": name, "ok": False, "error": str(error)})
        else:
            rows.append(
                {
                    "name": name,
                    "ok": built["hash"] == info["hash"],
                    "hash": built["hash"],
                    "pinned": info["hash"],
                }
            )
    return rows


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


def _check_backend(backend: str) -> str:
    if backend not in ("compute", "store"):
        raise ValueError("bench backend must be 'compute' or 'store'")
    return backend


def _check_search_profile(spec: LaneSpec, backend: str = "compute") -> str:
    _check_backend(backend)
    search = spec.search
    policy = search.policy
    if backend == "store":
        if policy not in ("flat", "exact", "ivf", "graph"):
            raise ValueError("store bench supports flat, exact, ivf, and graph search")
        if policy in ("flat", "exact"):
            if search.candidate_budget or search.nprobe:
                raise ValueError(
                    "flat and exact search profiles require candidate_budget=0 and nprobe=0"
                )
            if policy == "flat" and search.rerank not in ("none", "decoded"):
                raise ValueError("flat search profile requires rerank none or decoded")
            if policy == "exact" and search.rerank not in ("none", "exact"):
                raise ValueError("exact search profile requires rerank none or exact")
        elif policy == "ivf":
            if search.candidate_budget < 1 or search.nprobe < 1:
                raise ValueError(
                    "ivf search profile requires positive candidate_budget and nprobe"
                )
            if search.rerank != "exact":
                raise ValueError("ivf search profile requires exact rerank")
        elif policy == "graph":
            if search.candidate_budget < 1 or search.nprobe != 0:
                raise ValueError(
                    "graph search profile requires positive candidate_budget and nprobe=0"
                )
            if search.rerank != "exact":
                raise ValueError("graph search profile requires exact rerank")
        return policy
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


def _evaluate_single(spec: LaneSpec, data: dict, backend: str = "compute") -> dict:
    """Evaluate one lane on one split profile object."""
    backend = _check_backend(backend)
    train = np.asarray(data["train"], dtype=np.float64)
    if train.ndim != 2 or int(train.shape[1]) != spec.dim:
        dim = int(train.shape[1]) if train.ndim == 2 else None
        raise ValueError(f"lane dim {spec.dim} does not match corpus dim {dim}")
    heldout = None
    if data.get("queries") is not None and not data.get("self_queries", False):
        heldout = np.asarray(data["queries"], dtype=np.float64)
        if heldout.ndim != 2 or int(heldout.shape[1]) != spec.dim:
            raise ValueError(f"queries dim does not match lane dim {spec.dim}")

    policy = _check_search_profile(spec, backend=backend)
    if backend == "store":
        from .lane_store import evaluate_store_lane

        return evaluate_store_lane(spec, data)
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

    ranking_queries = 0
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
        ranking_queries = int(len(fitted_queries))
    search_ms = (time.perf_counter() - start) * 1000

    result = {
        **metrics,
        "fit_ms": round(fit_ms, 2),
        "encode_ms": round(encode_ms, 2),
        "decode_ms": round(decode_ms, 2),
        "search_ms": round(search_ms, 2),
    }
    if heldout is not None:
        candidates_scanned = int(ranking_queries * len(fitted))
        bytes_read = int(
            candidates_scanned
            * (int(codec.nbytes) if policy == "flat" else spec.dim * 4)
        )
        result["candidates_scanned"] = candidates_scanned
        result["bytes_read"] = bytes_read
    return result


_T95 = {
    1: 12.706204736432095,
    2: 4.302652729911275,
    3: 3.182446305284263,
    4: 2.7764451051977987,
    5: 2.5705818366147395,
    6: 2.4469118511449692,
    7: 2.3646242510102993,
    8: 2.3060041350333704,
    9: 2.2621571627409915,
    10: 2.2281388519649385,
}


def _mean_std_ci(values: list[float]) -> tuple[float, float, float, float]:
    count = len(values)
    if count == 0:
        raise ValueError("confidence interval needs at least one value")
    mean = sum(values) / count
    if count == 1:
        return mean, 0.0, mean, mean
    variance = sum((value - mean) ** 2 for value in values) / (count - 1)
    std = math.sqrt(max(0.0, variance))
    critical = _T95.get(count - 1, 1.959963984540054)
    margin = critical * std / math.sqrt(count)
    return mean, std, mean - margin, mean + margin


def _evaluate_splits(spec: LaneSpec, splits: list[dict], backend: str) -> dict:
    results = [
        _evaluate_single(spec, {**split, "self_queries": False}, backend=backend)
        for split in splits
    ]
    count = len(results)
    first = results[0]
    if any(
        result["bytes_per_code"] != first["bytes_per_code"]
        or result["compression_ratio"] != first["compression_ratio"]
        for result in results
    ):
        raise ValueError("split results disagree on codec width")
    aggregated = {
        "bytes_per_code": first["bytes_per_code"],
        "compression_ratio": first["compression_ratio"],
    }
    for field in ("mse", "self_hit", "recall_at_10"):
        if not all(field in result for result in results):
            continue
        values = [float(result[field]) for result in results]
        mean, std, low, high = _mean_std_ci(values)
        digits = 8 if field == "mse" else 6
        upper = 1.0 if field in ("self_hit", "recall_at_10") else None
        high = min(upper, high) if upper is not None else high
        aggregated[field] = round(mean, digits)
        aggregated[f"{field}_std"] = round(std, digits)
        aggregated[f"{field}_ci95_low"] = round(max(0.0, low), digits)
        aggregated[f"{field}_ci95_high"] = round(high, digits)
    if any("query_count" in result for result in results):
        aggregated["query_count"] = sum(
            int(result["query_count"]) for result in results if "query_count" in result
        )
    for field in ("candidates_scanned", "bytes_read"):
        if all(field in result for result in results):
            aggregated[field] = sum(int(result[field]) for result in results)
    aggregated["split_count"] = count
    for field in ("fit_ms", "encode_ms", "decode_ms", "search_ms"):
        if all(field in result for result in results):
            aggregated[field] = round(
                sum(float(result[field]) for result in results) / count, 2
            )
    return aggregated


def evaluate_lane(spec: LaneSpec, profile_or_name, *, backend: str = "compute") -> dict:
    """Evaluate one lane on a named profile or a built profile object.

    ``flat`` ranks decoded train codes against raw transformed queries.
    ``exact`` ranks raw transformed train vectors against raw transformed
    queries.  Other compute search policies fail closed.  ``backend='store'``
    delegates one split to :mod:`mycelium.lane_store`.  Profiles with several
    frozen splits (the public holdouts) aggregate mean, sample standard
    deviation, a 95% confidence interval, and deterministic work counters.
    """
    _check_backend(backend)
    if isinstance(profile_or_name, str):
        data = build_profile(profile_or_name)
    elif isinstance(profile_or_name, dict):
        data = profile_or_name
    else:
        raise ValueError("profile must be a profile name or profile object")
    splits = data.get("splits")
    if isinstance(splits, list) and len(splits) > 1:
        return _evaluate_splits(spec, splits, backend)
    return _evaluate_single(spec, data, backend=backend)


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
    for name in ("candidates_scanned", "bytes_read"):
        if name not in metrics:
            continue
        value = metrics[name]
        if isinstance(value, bool) or not isinstance(value, int):
            errors.append(f"metric {name} must be an integer")
        elif value < 0:
            errors.append(f"metric {name} is below 0")
    if "split_count" in metrics:
        value = metrics["split_count"]
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            errors.append("metric split_count must be a positive integer")
    for field in ("mse", "self_hit", "recall_at_10"):
        for suffix in ("std", "ci95_low", "ci95_high"):
            name = f"{field}_{suffix}"
            if name not in metrics:
                continue
            value = metrics[name]
            if not _finite_number(value):
                errors.append(f"metric {name} must be numeric and finite")
                continue
            if value < 0.0:
                errors.append(f"metric {name} is below 0")
            if field in ("self_hit", "recall_at_10") and suffix.startswith("ci95") and value > 1.0:
                errors.append(f"metric {name} is above 1")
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
        "bench_backend",
    }
)


def submission_schema() -> dict:
    """The data-only submission contract, for agents and ``--print-schema``."""
    return {"schema": SCHEMA, "allowed_fields": sorted(LANE_ALLOWED_FIELDS)}


def _data_only_errors(data: dict) -> list[str]:
    errors: list[str] = []
    unknown = sorted(str(key) for key in data if key not in LANE_ALLOWED_FIELDS)
    if unknown:
        errors.append(
            "submission has unknown fields: %s; allowed: %s"
            % (", ".join(unknown), ", ".join(sorted(LANE_ALLOWED_FIELDS)))
        )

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

    backend = data.get("bench_backend", "compute")
    if backend not in ("compute", "store"):
        errors.append("bench_backend must be 'compute' or 'store'")
        backend = "compute"
    checks["bench_backend"] = backend
    if lane is not None:
        if data.get("spec_hash") != lane.spec_hash():
            errors.append("spec_hash does not match the canonical spec")
        try:
            _check_search_profile(lane, backend=backend)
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
    for field in ("split_count", "candidates_scanned", "bytes_read"):
        if field not in measured and field not in submitted:
            continue
        submitted_value = submitted.get(field)
        measured_value = measured.get(field)
        if (
            isinstance(submitted_value, bool)
            or not isinstance(submitted_value, int)
            or submitted_value != measured_value
        ):
            mismatches.append(field)
    for field in ("mse", "self_hit", "recall_at_10"):
        for suffix in ("std", "ci95_low", "ci95_high"):
            name = f"{field}_{suffix}"
            if name not in measured and name not in submitted:
                continue
            submitted_value = submitted.get(name)
            measured_value = measured.get(name, float("nan"))
            if not _finite_number(submitted_value):
                mismatches.append(name)
                continue
            if field == "mse":
                matches = math.isclose(
                    submitted_value, measured_value, rel_tol=1e-4, abs_tol=1e-8
                )
            else:
                matches = math.isclose(submitted_value, measured_value, abs_tol=1e-4)
            if not matches:
                mismatches.append(name)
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
    backend = data.get("bench_backend", "compute")
    try:
        profile = build_profile(profile_name)
        lane = LaneSpec.from_dict(data["spec"])
        measured = evaluate_lane(lane, profile, backend=backend)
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
    backend: str = "compute",
) -> tuple[dict, dict]:
    """Run one lane on one profile and return a data-only submission."""
    backend = _check_backend(backend)
    info = profile_info(profile)
    if spec.dim != info["dim"]:
        raise ValueError(f"lane dim {spec.dim} does not match corpus dim {info['dim']}")
    corpus = build_profile(profile)
    metrics = evaluate_lane(spec, corpus, backend=backend)
    if command is None:
        if profile == LEGACY_PROFILE:
            command = f"python -m experiments.lane_worker --lane {spec.lane_id()}"
        else:
            command = f"mycelium lane bench {spec.lane_id()} --profile {profile}"
            if backend == "store":
                command += " --backend store"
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
    if backend == "store":
        submission["bench_backend"] = "store"
    receipt = validate_submission_data(submission)
    return submission, receipt


__all__ = [
    "FIXED_PROFILES",
    "HARNESS_VERSION",
    "HOLDOUT_META",
    "HOLDOUT_SPECS",
    "LEGACY_CORPUS_HASH",
    "LEGACY_PROFILE",
    "ProfileHashMismatch",
    "PROFILES",
    "PROFILE_NAMES",
    "RECEIPT_SCHEMA",
    "SCHEMA",
    "SUPPORTED_SEARCH_POLICIES",
    "build_corpus",
    "build_profile",
    "check_profiles",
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
