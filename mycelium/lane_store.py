"""Store-backed lane bench evaluation.

This module measures one :class:`~mycelium.store.lane_spec.LaneSpec` through
the real compact store and search paths instead of the in-process compute loop
in :mod:`mycelium.lane_lab`.  It writes the transformed fit split into a
temporary compact store, flushes it, and searches through the configured store
index:

* ``flat`` ranks the decoded store codes against transformed queries (the
  compressed reader path, ``source="codes"``).
* ``exact`` scans the original transformed vectors in the flat index.
* ``ivf`` uses the real D4/E8 product-quantized IVF index with exact rerank
  over the original transformed vectors.
* ``graph`` uses the optional faiss HNSW graph index over the original
  transformed vectors.  It fails closed when ``faiss-cpu`` is not installed.

The lane transform is applied before the store call, and the lane codec is the
compact codec fitted during store flush.  Reconstruction error is measured
between the transformed fit vectors and the decoded store codes.

Work counters are deterministic integers, independent of timing:

* ``flat``: ``min(32, train_count)`` fit vectors when the profile has no
  heldout queries, otherwise the heldout query count, times ``train_count``
  candidates scanned; ``bytes_read = candidates_scanned * codec.nbytes``.
* ``exact``: the same candidate count as ``flat`` and
  ``bytes_read = candidates_scanned * dim * 4`` for raw coordinate reads.
* ``ivf``: the sum of the real IVF index's ``last_scanned`` counts over the
  ranking queries; ``bytes_read = candidates_scanned * dim * 4`` for exact
  rerank reads.
* ``graph``: the deterministic HNSW candidate bound ``min(train_count,
  max(k, candidate_budget))`` per ranking query; ``bytes_read =
  candidates_scanned * dim * 4`` for exact rerank reads.

The store fits the compact codec inside ``flush()``, so ``encode_ms`` includes
that fit/encode flush time and ``fit_ms`` is reported as ``0.0``.  Timing values
are for display only and are never compared during verification.
"""

from __future__ import annotations

import importlib.util
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np

from .store.kv import MyceliumKV
from .store.lane_spec import LaneSpec

STORE_SEARCH_POLICIES = ("flat", "exact", "ivf", "graph")
GRAPH_EXTRA_MESSAGE = (
    "store-backed graph search requires faiss-cpu; install mycelium-db[graph]"
)


def _validate_store_search(spec: LaneSpec) -> str:
    search = spec.search
    policy = search.policy
    if policy not in STORE_SEARCH_POLICIES:
        raise ValueError(
            "store bench supports flat, exact, ivf, and graph; "
            f"got search policy {policy!r}"
        )
    if policy == "flat":
        if search.candidate_budget or search.nprobe:
            raise ValueError(
                "flat store search requires candidate_budget=0 and nprobe=0"
            )
        if search.rerank not in ("none", "decoded"):
            raise ValueError(
                "flat store search requires rerank none or decoded"
            )
        return policy
    if policy == "exact":
        if search.candidate_budget or search.nprobe:
            raise ValueError(
                "exact store search requires candidate_budget=0 and nprobe=0"
            )
        if search.rerank not in ("none", "exact"):
            raise ValueError(
                "exact store search requires rerank none or exact"
            )
        return policy
    if policy == "ivf":
        if search.candidate_budget <= 0 or search.nprobe <= 0:
            raise ValueError(
                "ivf store search requires positive candidate_budget and nprobe"
            )
        if search.rerank != "exact":
            raise ValueError("ivf store search requires rerank exact")
        return policy
    if search.candidate_budget <= 0 or search.nprobe != 0:
        raise ValueError(
            "graph store search requires positive candidate_budget and nprobe=0"
        )
    if search.rerank != "exact":
        raise ValueError("graph store search requires rerank exact")
    return policy


def _require_graph_support() -> None:
    if importlib.util.find_spec("faiss") is None:
        raise RuntimeError(GRAPH_EXTRA_MESSAGE)


def _profile_arrays(profile_or_name) -> tuple[np.ndarray, np.ndarray | None]:
    if isinstance(profile_or_name, str):
        from .lane_lab import build_profile

        data = build_profile(profile_or_name)
    elif isinstance(profile_or_name, dict):
        data = profile_or_name
    else:
        raise ValueError("profile must be a profile name or profile object")
    if not isinstance(data, dict) or "train" not in data:
        raise ValueError("profile must include train vectors")
    try:
        train = np.asarray(data["train"], dtype=np.float64)
    except (TypeError, ValueError) as error:
        raise ValueError(f"profile train vectors are invalid: {error}") from error
    if train.ndim != 2 or train.shape[0] <= 0 or train.shape[1] <= 0:
        raise ValueError("profile train vectors must be a non-empty 2D array")
    if not np.all(np.isfinite(train)):
        raise ValueError("profile train vectors must contain finite values")
    heldout = None
    if data.get("queries") is not None and not data.get("self_queries", False):
        try:
            heldout = np.asarray(data["queries"], dtype=np.float64)
        except (TypeError, ValueError) as error:
            raise ValueError(f"profile query vectors are invalid: {error}") from error
        if heldout.ndim != 2 or heldout.shape[0] <= 0:
            raise ValueError("profile query vectors must be a non-empty 2D array")
        if heldout.shape[1] != train.shape[1]:
            raise ValueError("profile query vectors do not match train dimension")
        if not np.all(np.isfinite(heldout)):
            raise ValueError("profile query vectors must contain finite values")
    return train, heldout


def _index_configuration(
    spec: LaneSpec, policy: str, train_count: int, k: int
) -> tuple[str, dict[str, Any]]:
    if policy in ("flat", "exact"):
        return "flat", {}
    if policy == "ivf":
        index_name = "e8ivf" if spec.kernel_family == "e8" else "ivf"
        nlist = max(1, min(8, train_count // 8))
        return index_name, {
            "nlist": int(nlist),
            "nprobe": int(spec.search.nprobe),
            "candidates": int(spec.search.candidate_budget),
            "seed": 0,
        }
    ef_search = max(int(k), int(spec.search.candidate_budget))
    return "graph", {
        "ef_search": int(ef_search),
        "m": 16,
        "ef_construction": 200,
    }


def _key_index(key: str) -> int:
    try:
        return int(str(key)[1:])
    except (TypeError, ValueError):
        return -1


def evaluate_store_lane(spec: LaneSpec, profile_or_name, *, k: int = 10) -> dict:
    """Evaluate one lane through a compact store and return its metrics.

    ``spec`` is a :class:`LaneSpec`; ``profile_or_name`` is a profile name or
    a built profile dictionary with ``train``/``queries`` arrays.  The return
    value has the same base metric keys as
    :func:`mycelium.lane_lab.evaluate_lane` plus deterministic
    ``candidates_scanned`` and ``bytes_read`` counters.
    """
    if not isinstance(spec, LaneSpec):
        raise TypeError("spec must be a LaneSpec")
    if isinstance(k, bool) or not isinstance(k, int) or k <= 0:
        raise ValueError("k must be a positive integer")
    policy = _validate_store_search(spec)
    if policy == "graph":
        _require_graph_support()

    train, heldout = _profile_arrays(profile_or_name)
    if int(train.shape[1]) != spec.dim:
        raise ValueError(
            f"lane dim {spec.dim} does not match corpus dim {int(train.shape[1])}"
        )
    n = int(train.shape[0])
    k_eff = min(int(k), n)

    transform = spec.make_transform()
    fitted = np.asarray(transform.forward(train), dtype=np.float64)
    fitted_queries = (
        None
        if heldout is None
        else np.asarray(transform.forward(heldout), dtype=np.float64)
    )
    if not np.all(np.isfinite(fitted)):
        raise ValueError("transformed train vectors must contain finite values")
    if fitted_queries is not None and not np.all(np.isfinite(fitted_queries)):
        raise ValueError("transformed query vectors must contain finite values")

    keys = [f"r{index:08d}" for index in range(n)]
    index_name, index_kwargs = _index_configuration(spec, policy, n, k)

    try:
        from .db import MyceliumDB
    except ImportError as error:  # pragma: no cover - package import issue
        raise RuntimeError("store-backed lane bench needs MyceliumDB") from error

    with tempfile.TemporaryDirectory(prefix="mycelium-lane-store-") as directory:
        store_path = Path(directory) / "lane.mycelium"
        writer = None
        reader = None
        try:
            start = time.perf_counter()
            writer = MyceliumKV(
                spec.dim,
                index=index_name,
                path=store_path,
                compact=True,
                compact_codec=spec.codec_name,
                compact_bits=spec.base_bits,
                residual_bits=spec.residual_bits,
                auto_flush=False,
                log=False,
                fsync=False,
                **index_kwargs,
            )
            writer.put_many(keys, fitted)
            try:
                writer.flush()
            except ImportError as error:
                if policy == "graph":
                    raise RuntimeError(GRAPH_EXTRA_MESSAGE) from error
                raise
            encode_ms = (time.perf_counter() - start) * 1000.0
            fit_ms = 0.0

            try:
                reader = MyceliumDB.open(store_path, readonly=True)
            except ImportError as error:
                if policy == "graph":
                    raise RuntimeError(GRAPH_EXTRA_MESSAGE) from error
                raise

            codec = getattr(reader.store, "_codec", None)
            if codec is None:
                raise ValueError("store compact codec was not fitted")
            codes = list(getattr(reader.store, "_codes", None) or [])
            if len(codes) != n or any(code is None for code in codes):
                raise ValueError("store is missing one compact code per record")

            start = time.perf_counter()
            decoded = np.asarray(
                codec.decode_batch([bytes(code) for code in codes]), dtype=float
            )
            decode_ms = (time.perf_counter() - start) * 1000.0
            if decoded.shape != fitted.shape or not np.all(np.isfinite(decoded)):
                raise ValueError("store codec decode returned an invalid matrix")

            mse = float(np.mean(np.sum((fitted - decoded) ** 2, axis=1)))
            bytes_per_code = int(codec.nbytes)
            compression_ratio = float(
                getattr(
                    codec,
                    "compression_ratio",
                    (spec.dim * 4) / max(bytes_per_code, 1),
                )
            )

            def _search(query, size: int):
                if policy == "flat":
                    return reader.search(query, k=size, source="codes")
                try:
                    return writer.nearest(query, k=size)
                except ImportError as error:
                    if policy == "graph":
                        raise RuntimeError(GRAPH_EXTRA_MESSAGE) from error
                    raise

            def _last_scanned() -> int:
                index = getattr(writer, "_index", None)
                return int(getattr(index, "last_scanned", 0) or 0)

            self_queries = fitted[: min(32, n)]
            ivf_scanned = 0
            self_correct = 0
            hits_total = 0
            query_count = 0
            truth: np.ndarray | None = None

            if fitted_queries is not None:
                query_count = int(len(fitted_queries))
                truth_distances = np.sum(
                    (
                        fitted[None, :, :]
                        - fitted_queries[:, None, :]
                    )
                    ** 2,
                    axis=2,
                )
                truth = np.argsort(
                    truth_distances, axis=1, kind="stable"
                )[:, :k_eff]

            start = time.perf_counter()
            if fitted_queries is not None:
                assert truth is not None
                ranking_queries = query_count
                for row, query in enumerate(fitted_queries):
                    matches = _search(query, k_eff)
                    if policy == "ivf":
                        ivf_scanned += _last_scanned()
                    expected = set(truth[row].tolist())
                    hits_total += sum(
                        1
                        for match in matches
                        if _key_index(match.key) in expected
                    )
                for row, query in enumerate(self_queries):
                    matches = _search(query, 1)
                    if matches and matches[0].key == keys[row]:
                        self_correct += 1
            else:
                ranking_queries = len(self_queries)
                for row, query in enumerate(self_queries):
                    matches = _search(query, 1)
                    if policy == "ivf":
                        ivf_scanned += _last_scanned()
                    if matches and matches[0].key == keys[row]:
                        self_correct += 1
            search_ms = (time.perf_counter() - start) * 1000.0

            self_hit = (
                float(self_correct / len(self_queries))
                if len(self_queries)
                else 0.0
            )
            metrics: dict[str, Any] = {
                "bytes_per_code": bytes_per_code,
                "compression_ratio": compression_ratio,
                "mse": round(mse, 8),
                "self_hit": round(self_hit, 6),
            }
            if fitted_queries is not None:
                recall = float(hits_total / (query_count * k_eff))
                metrics["recall_at_10"] = round(recall, 6)
                metrics["query_count"] = query_count

            if policy in ("flat", "exact"):
                candidates_scanned = int(ranking_queries * n)
                bytes_read = int(
                    candidates_scanned
                    * (bytes_per_code if policy == "flat" else spec.dim * 4)
                )
            elif policy == "ivf":
                candidates_scanned = int(ivf_scanned)
                bytes_read = int(candidates_scanned * spec.dim * 4)
            else:
                ef_search = max(int(k), int(spec.search.candidate_budget))
                candidates_scanned = int(
                    ranking_queries * min(n, ef_search)
                )
                bytes_read = int(candidates_scanned * spec.dim * 4)

            metrics["candidates_scanned"] = candidates_scanned
            metrics["bytes_read"] = bytes_read
            return {
                **metrics,
                "fit_ms": round(fit_ms, 2),
                "encode_ms": round(encode_ms, 2),
                "decode_ms": round(decode_ms, 2),
                "search_ms": round(search_ms, 2),
            }
        except ImportError as error:
            if policy == "graph":
                raise RuntimeError(GRAPH_EXTRA_MESSAGE) from error
            raise
        finally:
            if reader is not None:
                close = getattr(reader, "close", None)
                if callable(close):
                    close()


__all__ = [
    "GRAPH_EXTRA_MESSAGE",
    "STORE_SEARCH_POLICIES",
    "evaluate_store_lane",
]
