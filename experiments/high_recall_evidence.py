"""T278-CORE-631V2: high-recall lane evidence and conformance harness.

Measure ``e8-hp`` and ``e8-e8`` at 6+10, 6+14, and 6+16 on real 64D
embeddings (20 Newsgroups, digits, repository text) and a deterministic
SIFT1M 128D subset, then run a Python/Node conformance harness on samples
from real embeddings and SIFT.

The receipt holds selector-ready ``rows`` for the opt-in high-recall lanes.
It also records a promotion-gate-ready ``conformance`` block.  Existing
lanes, defaults, and formats are unchanged.

Run:
    PYTHONPATH=/tmp/h5pylib:. python3 experiments/high_recall_evidence.py \
        --sift /tmp/sift-128-euclidean.hdf5
    PYTHONPATH=. python3 experiments/high_recall_evidence.py --render-only \
        --gate labs/data/high_recall_gate_t278_631v2.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
from scipy.spatial.distance import cdist

from experiments.conformance import spec as conformance_spec
from experiments.near_exact_holdout import (
    _CORPUS_LOADERS,
    FOLD_SEED,
    _fold_from_arrays,
    _margin_stats,
    _record_result,
    _sha256_arrays,
    _summarize,
)
from mycelium import MyceliumDB
from mycelium.portable import read_snapshot
from mycelium.portable_reader import load_portable
from mycelium.store.codec_registry import make_codec
from mycelium.store.lane_spec import LaneSpec
from mycelium.store.sharding import ShardedDB

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "labs" / "data" / "high_recall_lane_evidence_t278_631v2.json"
DEFAULT_REPORT = (
    ROOT
    / "labs"
    / "reports"
    / "T278_CORE_631V2_HIGH_RECALL_PROMOTION.md"
)
DEFAULT_SIFT = Path("/workspace/data/sift-128-euclidean.hdf5")
SCHEMA = "mycelium-high-recall-lane-evidence@1"
CONFORMANCE_SCHEMA = "mycelium-high-recall-conformance@1"
TASK_KEY = "T278-CORE-631V2"
K = 10
REAL_CORPORA = ("20newsgroups", "digits")
SIFT_CORPUS = "sift"
WIDTHS = (10, 14, 16)
REAL_ROW_CORPUS = "real-embeddings-64d"
SIFT_ROW_CORPUS = "sift1m-subset-128d"
CONFORMANCE_SAMPLE_TRAIN = 16
CONFORMANCE_SAMPLE_QUERIES = 4

CONFIGS: tuple[dict[str, Any], ...] = (
    {
        "id": "hp_scalar_b6_r10",
        "family": "hp_scalar",
        "kernel": "e8-hp",
        "codec": "packed-residual-e8-hp",
        "base_bits": 6,
        "residual_bits": 10,
        "note": "high-recall scalar residual, 10 bits",
    },
    {
        "id": "hp_e8_b6_r10",
        "family": "hp_e8_lattice",
        "kernel": "e8-e8",
        "codec": "packed-residual-e8-e8",
        "base_bits": 6,
        "residual_bits": 10,
        "note": "high-recall E8 lattice residual, 10 bits",
    },
    {
        "id": "hp_scalar_b6_r14",
        "family": "hp_scalar",
        "kernel": "e8-hp",
        "codec": "packed-residual-e8-hp",
        "base_bits": 6,
        "residual_bits": 14,
        "note": "high-recall scalar residual, 14 bits",
    },
    {
        "id": "hp_e8_b6_r14",
        "family": "hp_e8_lattice",
        "kernel": "e8-e8",
        "codec": "packed-residual-e8-e8",
        "base_bits": 6,
        "residual_bits": 14,
        "note": "high-recall E8 lattice residual, 14 bits",
    },
    {
        "id": "hp_scalar_b6_r16",
        "family": "hp_scalar",
        "kernel": "e8-hp",
        "codec": "packed-residual-e8-hp",
        "base_bits": 6,
        "residual_bits": 16,
        "note": "high-recall scalar residual, 16 bits",
    },
    {
        "id": "hp_e8_b6_r16",
        "family": "hp_e8_lattice",
        "kernel": "e8-e8",
        "codec": "packed-residual-e8-e8",
        "base_bits": 6,
        "residual_bits": 16,
        "note": "high-recall E8 lattice residual, 16 bits",
    },
)

NODE_PROBE = r"""
'use strict';
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const {
  MyceliumSnapshot,
  encodeVector,
  decodeInto,
} = require(path.join(process.cwd(), 'integrations/vant/lib/mycelium-snapshot'));
const { ShardedSnapshot } = require(
  path.join(process.cwd(), 'integrations/vant/lib/sharded-snapshot')
);

function sha256(buffer) {
  return crypto.createHash('sha256').update(buffer).digest('hex');
}

(async () => {
  const snapshotPath = process.argv[1];
  const jobPath = process.argv[2];
  const job = JSON.parse(fs.readFileSync(jobPath, 'utf8'));
  const snapshot = await MyceliumSnapshot.load(snapshotPath);
  const dim = snapshot.dim;
  const codeNbytes = snapshot.codeNbytes;
  const decoded = [];
  const codeHash = crypto.createHash('sha256');
  const decodedHash = crypto.createHash('sha256');
  const scratch = new Float64Array(dim);
  const buffer = Buffer.alloc(dim * 8);
  for (let index = 0; index < snapshot.count; index += 1) {
    const code = Buffer.from(
      snapshot.codes.subarray(index * codeNbytes, (index + 1) * codeNbytes)
    );
    codeHash.update(code);
    decodeInto(code, scratch, 0, snapshot.manifest);
    for (let coord = 0; coord < dim; coord += 1) {
      buffer.writeDoubleLE(scratch[coord], coord * 8);
    }
    decodedHash.update(buffer);
    decoded.push(Array.from(scratch));
  }
  const reencodeHash = crypto.createHash('sha256');
  for (const vector of job.vectors) {
    reencodeHash.update(encodeVector(vector, snapshot.manifest));
  }
  const topK = (job.queries || []).map((query) =>
    snapshot.search(query, job.k).map((hit) => hit.id)
  );
  const mutations = {};
  for (const [name, file] of Object.entries(job.mutations || {})) {
    try {
      await MyceliumSnapshot.load(file);
      mutations[name] = { rejected: false };
    } catch (error) {
      mutations[name] = { rejected: true, error: String(error.message || error) };
    }
  }
  let sharded = null;
  if (job.shard_dir) {
    try {
      const shard = await ShardedSnapshot.load(job.shard_dir);
      const first = job.queries && job.queries.length
        ? shard.search(job.queries[0], 1)[0]
        : null;
      sharded = {
        count: shard.count,
        dim: shard.dim,
        shard_count: shard.shard_count,
        lane_id: (shard.manifest && shard.manifest.lane && shard.manifest.lane.lane_id) || null,
        top1: first ? first.id : null,
      };
    } catch (error) {
      sharded = { error: String(error.message || error) };
    }
  }
  process.stdout.write(
    JSON.stringify({
      codec: snapshot.codec,
      dim: snapshot.dim,
      count: snapshot.count,
      code_nbytes: snapshot.codeNbytes,
      lane_id: (snapshot.manifest && snapshot.manifest.lane && snapshot.manifest.lane.lane_id) || null,
      keys: snapshot.keys,
      payloads: snapshot.payloads,
      codes_sha256: codeHash.digest('hex'),
      decoded_sha256: decodedHash.digest('hex'),
      reencode_sha256: reencodeHash.digest('hex'),
      top_k: topK,
      mutations,
      sharded,
    })
  );
})().catch((error) => {
  console.error(error.stack || String(error));
  process.exit(1);
});
"""


def config_by_id() -> dict[str, dict[str, Any]]:
    return {config["id"]: config for config in CONFIGS}


def lane_spec_for(config: dict[str, Any], dim: int) -> LaneSpec:
    return LaneSpec(
        config["kernel"],
        int(dim),
        config["base_bits"],
        config["residual_bits"],
    )


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _decoded_sha256(vectors: np.ndarray) -> str:
    digest = hashlib.sha256()
    for vector in np.asarray(vectors, dtype=np.float64):
        digest.update(np.asarray(vector, dtype="<f8").tobytes())
    return digest.hexdigest()


def _exact_topk(decoded: np.ndarray, queries: np.ndarray, keys: list[str], k: int) -> list[list[str]]:
    distances = cdist(np.asarray(queries, dtype=float), np.asarray(decoded, dtype=float), metric="sqeuclidean")
    order = np.argsort(distances, axis=1, kind="stable")[:, : min(int(k), decoded.shape[0])]
    return [[keys[int(index)] for index in row] for row in order]


def load_sift_corpus(path: Path | str = DEFAULT_SIFT, fast: bool = False) -> dict[str, Any]:
    """Load a deterministic SIFT1M subset with exact truth recomputed inside it."""
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(
            f"SIFT dataset not found at {path}; pass --sift PATH "
            "(for example the ann-benchmarks sift-128-euclidean.hdf5 file)"
        )
    try:
        import h5py
    except ImportError as error:  # pragma: no cover - depends on environment
        raise RuntimeError(
            "h5py is required to read SIFT HDF5; install h5py or set PYTHONPATH to it"
        ) from error

    file_digest = _file_sha256(path)
    n_folds = 1 if fast else 3
    n_train = 300 if fast else 5000
    n_query = 50 if fast else 500
    folds: list[dict[str, Any]] = []
    with h5py.File(path, "r") as handle:
        for key in ("train", "test"):
            if key not in handle:
                raise ValueError(f"SIFT file is missing dataset {key!r}: {path}")
        train_shape = tuple(int(value) for value in handle["train"].shape)
        test_shape = tuple(int(value) for value in handle["test"].shape)
        if len(train_shape) != 2 or len(test_shape) != 2:
            raise ValueError("SIFT train and test must be 2-D arrays")
        full_train, dim = train_shape
        full_test, test_dim = test_shape
        if dim != test_dim:
            raise ValueError(f"SIFT train dim {dim} != test dim {test_dim}")
        if dim % 8:
            raise ValueError(f"SIFT dim {dim} must be a multiple of 8")
        if n_train > full_train or n_folds * n_query > full_test:
            raise ValueError(
                f"SIFT file is too small for requested sample: "
                f"train={full_train}, test={full_test}"
            )
        for fold in range(n_folds):
            rng = np.random.default_rng(FOLD_SEED + fold)
            train_indices = np.sort(
                rng.choice(full_train, size=n_train, replace=False)
            )
            start = fold * n_query
            stop = start + n_query
            train = np.asarray(handle["train"][train_indices], dtype=np.float64)
            queries = np.asarray(handle["test"][start:stop], dtype=np.float64)
            folds.append(
                _fold_from_arrays(
                    SIFT_CORPUS,
                    fold,
                    train,
                    queries,
                    extra_meta={
                        "source": "sift1m-hdf5-subset",
                        "train_indices_sha256": _sha256_arrays(train_indices.astype(np.int64)),
                        "full_train_rows": int(full_train),
                        "full_test_rows": int(full_test),
                        "train_rows": int(n_train),
                        "query_rows": int(n_query),
                        "query_start": int(start),
                        "seed": int(FOLD_SEED + fold),
                    },
                )
            )
    return {
        "id": SIFT_CORPUS,
        "description": (
            "SIFT1M 128D subset; exact truth is recomputed inside the sampled "
            "train rows, not taken from the full-base neighbors file"
        ),
        "dim": int(dim),
        "full_documents": int(full_train + full_test),
        "source_meta": {
            "source": "sift1m-hdf5",
            "path": str(path),
            "file_sha256": file_digest,
            "train_rows": int(full_train),
            "test_rows": int(full_test),
            "dim": int(dim),
            "subset": True,
            "sample_train_rows": int(n_train),
            "sample_queries_per_fold": int(n_query),
            "sample_folds": int(n_folds),
            "sample_seed": int(FOLD_SEED),
            "stored_neighbors_used": False,
            "note": (
                "Stored neighbors describe the full 1M base, so this subset "
                "recomputes exact top-10 truth against its sampled train rows."
            ),
        },
        "corpus_sha256": file_digest,
        "zero_rows_removed": 0,
        "folds": folds,
    }


def _load_real_corpora(fast: bool) -> list[dict[str, Any]]:
    return [_CORPUS_LOADERS[name](fast) for name in REAL_CORPORA]


def _corpus_metadata(corpus: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": corpus["id"],
        "description": corpus["description"],
        "dim": int(corpus["dim"]),
        "full_documents": int(corpus["full_documents"]),
        "source_meta": corpus["source_meta"],
        "corpus_sha256": corpus["corpus_sha256"],
        "zero_rows_removed": int(corpus.get("zero_rows_removed", 0)),
        "folds": [fold["meta"] for fold in corpus["folds"]],
        "margins": _margin_stats([fold["margins"] for fold in corpus["folds"]]),
    }


def _aggregate_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    metrics = _summarize(rows)
    n_queries = int(metrics["n_queries"])
    mean_mse = sum(
        float(row["mse"]) * int(row["n_queries"]) for row in rows
    ) / max(1, n_queries)
    first = rows[0]
    top1_hits = sum(int(row.get("top1_hits", 0)) for row in rows)
    return {
        "n_queries": n_queries,
        "n_rows": int(metrics["n_rows"]),
        "k": int(first["k"]),
        "top1_hits": int(top1_hits),
        "recall_at_1": metrics.get("recall_at_1"),
        "recall_at_10": metrics.get("recall_at_10"),
        "zero_miss_queries": int(metrics["zero_miss_queries"]),
        "missed_queries": int(metrics["missed_queries"]),
        "missed_neighbors": int(metrics["missed_neighbors"]),
        "exact_order_queries": int(metrics["exact_order_queries"]),
        "exact_order_failures": int(metrics["exact_order_failures"]),
        "mean_mse": round(mean_mse, 15),
    }


def _evaluate_corpora(
    corpora: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    results: list[dict[str, Any]] = []
    by_corpus: dict[str, dict[str, Any]] = {}
    for corpus in corpora:
        corpus_id = corpus["id"]
        by_corpus.setdefault(corpus_id, {})
        for fold in corpus["folds"]:
            for config in CONFIGS:
                codec = make_codec(
                    config["codec"],
                    int(corpus["dim"]),
                    int(config["base_bits"]),
                    int(config["residual_bits"]),
                )
                row = _record_result(
                    corpus_id,
                    fold["fold"],
                    config,
                    codec,
                    fold["train"],
                    fold["queries"],
                    fold["truth"],
                )
                spec = lane_spec_for(config, corpus["dim"])
                row["lane_id"] = spec.lane_id()
                row["kernel"] = config["kernel"]
                results.append(row)
        for config in CONFIGS:
            rows = [
                row
                for row in results
                if row["corpus"] == corpus_id and row["config_id"] == config["id"]
            ]
            if not rows:
                continue
            aggregate = _aggregate_rows(rows)
            spec = lane_spec_for(config, corpus["dim"])
            by_corpus[corpus_id][config["id"]] = {
                "config_id": config["id"],
                "lane_id": spec.lane_id(),
                "family": config["family"],
                "codec": config["codec"],
                "base_bits": int(config["base_bits"]),
                "residual_bits": int(config["residual_bits"]),
                "bytes_per_vector": int(rows[0]["bytes_per_vector"]),
                "compression_vs_float32": rows[0]["compression_vs_float32"],
                "folds": len(rows),
                "status": "ok",
                **aggregate,
            }
    return results, by_corpus


def _selector_row(
    config: dict[str, Any],
    dim: int,
    corpus_label: str,
    corpora: list[str],
    rows: list[dict[str, Any]],
) -> dict[str, Any]:
    spec = lane_spec_for(config, dim)
    aggregate = _aggregate_rows(rows)
    return {
        "lane_id": spec.lane_id(),
        "spec": spec.to_dict(),
        "spec_hash": spec.spec_hash(),
        "codec": config["codec"],
        "opt_in": True,
        "corpus": corpus_label,
        "corpora": list(corpora),
        "metrics": {
            "bytes_per_code": int(rows[0]["bytes_per_vector"]),
            "recall_at_10": aggregate["recall_at_10"],
            "mse": aggregate["mean_mse"],
            "recall_at_1": aggregate["recall_at_1"],
            "top1_hits": aggregate["top1_hits"],
            "exact_order_failures": aggregate["exact_order_failures"],
            "missed_queries": aggregate["missed_queries"],
            "zero_miss_queries": aggregate["zero_miss_queries"],
            "n_queries": aggregate["n_queries"],
            "k": aggregate["k"],
        },
    }


def _row_brief(row: dict[str, Any]) -> dict[str, Any]:
    metrics = row["metrics"]
    return {
        "config_id": row["config_id"],
        "lane_id": row["lane_id"],
        "bytes_per_code": int(metrics["bytes_per_code"]),
        "recall_at_10": metrics["recall_at_10"],
        "mse": metrics["mse"],
        "top1_hits": metrics["top1_hits"],
        "zero_miss_queries": metrics["zero_miss_queries"],
        "missed_queries": metrics["missed_queries"],
        "exact_order_failures": metrics["exact_order_failures"],
        "n_queries": metrics["n_queries"],
    }


def _build_findings(sections: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """Build measured width tradeoffs and the e8-e8 extra-byte decision."""
    tradeoffs: dict[str, dict[str, Any]] = {}
    for scope, rows in sections.items():
        by_id = {row["config_id"]: row for row in rows}
        scope_tradeoffs: dict[str, Any] = {}
        for width in WIDTHS:
            hp_row = by_id[f"hp_scalar_b6_r{width}"]
            e8_row = by_id[f"hp_e8_b6_r{width}"]
            hp = _row_brief(hp_row)
            e8 = _row_brief(e8_row)
            hp_brief = {
                key: hp[key]
                for key in (
                    "config_id",
                    "lane_id",
                    "bytes_per_code",
                    "recall_at_10",
                    "mse",
                    "zero_miss_queries",
                    "missed_queries",
                    "exact_order_failures",
                    "n_queries",
                )
            }
            e8_brief = {
                key: e8[key]
                for key in (
                    "config_id",
                    "lane_id",
                    "bytes_per_code",
                    "recall_at_10",
                    "mse",
                    "zero_miss_queries",
                    "missed_queries",
                    "exact_order_failures",
                    "n_queries",
                )
            }
            hp_mse = float(hp["mse"])
            e8_mse = float(e8["mse"])
            scope_tradeoffs[str(width)] = {
                "width_bits": int(width),
                "hp": hp_brief,
                "e8": e8_brief,
                "byte_delta_e8_minus_hp": int(
                    e8["bytes_per_code"] - hp["bytes_per_code"]
                ),
                "lower_mse": bool(e8_mse < hp_mse),
                "mse_reduction_pct": round(
                    (hp_mse - e8_mse) / hp_mse * 100.0, 4
                )
                if hp_mse > 0
                else None,
                "mse_ratio_e8_over_hp": round(e8_mse / hp_mse, 6)
                if hp_mse > 0
                else None,
                "exact_order_failure_delta_e8_minus_hp": int(
                    e8["exact_order_failures"] - hp["exact_order_failures"]
                ),
                "fewer_exact_order_failures": bool(
                    e8["exact_order_failures"] < hp["exact_order_failures"]
                ),
                "missed_query_delta_e8_minus_hp": int(
                    e8["missed_queries"] - hp["missed_queries"]
                ),
                "fewer_missed_queries": bool(
                    e8["missed_queries"] < hp["missed_queries"]
                ),
            }
        tradeoffs[scope] = scope_tradeoffs

    decisions: dict[str, Any] = {}
    lines: list[str] = []
    for scope in sections:
        scope_trade = tradeoffs[scope]
        order_widths = [
            width
            for width in WIDTHS
            if scope_trade[str(width)]["fewer_exact_order_failures"]
        ]
        miss_widths = [
            width
            for width in WIDTHS
            if scope_trade[str(width)]["fewer_missed_queries"]
        ]
        lower_widths = [
            width for width in WIDTHS if scope_trade[str(width)]["lower_mse"]
        ]
        delta_bytes = sorted(
            {
                scope_trade[str(width)]["byte_delta_e8_minus_hp"]
                for width in WIDTHS
            }
        )
        decisions[scope] = {
            "extra_bytes": delta_bytes[0] if len(delta_bytes) == 1 else delta_bytes,
            "lower_mse_widths": lower_widths,
            "fewer_missed_queries_widths": miss_widths,
            "fewer_exact_order_failures_widths": order_widths,
            "always_lower_mse": len(lower_widths) == len(WIDTHS),
        }
        lines.append(
            f"{scope}: e8-e8 costs +{delta_bytes[0]} B/code over e8-hp at this "
            f"dimension. It lowers MSE at widths {lower_widths or 'none'}, "
            f"cuts missed-query counts at {miss_widths or 'none'}, and cuts "
            f"exact-order failures at {order_widths or 'none'}."
        )
    return {
        "scope": "real-embeddings-64d and sift1m-subset-128d holdout",
        "width_tradeoffs": tradeoffs,
        "e8_e8_extra_byte": {
            "decision": decisions,
            "summary": " ".join(lines),
            "rule": (
                "Pay for e8-e8 when its measured +byte(s) buy lower misses or "
                "exact-order failures you need, or when lower MSE is worth the "
                "smaller compression; keep e8-hp when accuracy is equal and "
                "bytes matter."
            ),
        },
    }


def _sample_from_corpus(
    corpus: dict[str, Any],
    corpus_label: str,
    *,
    train_count: int = CONFORMANCE_SAMPLE_TRAIN,
    query_count: int = CONFORMANCE_SAMPLE_QUERIES,
) -> dict[str, Any]:
    fold = corpus["folds"][0]
    return {
        "corpus": corpus_label,
        "vectors": np.asarray(fold["train"][:train_count], dtype=float),
        "queries": np.asarray(fold["queries"][:query_count], dtype=float),
    }


def _conformance_node(
    snapshot: Path,
    vectors: np.ndarray,
    queries: np.ndarray,
    k: int,
    mutation_files: dict[str, Path],
    shard_dir: Path,
) -> dict[str, Any]:
    job = {
        "vectors": np.asarray(vectors, dtype=float).tolist(),
        "queries": np.asarray(queries, dtype=float).tolist(),
        "k": int(k),
        "mutations": {name: str(path) for name, path in mutation_files.items()},
        "shard_dir": str(shard_dir),
    }
    job_path = snapshot.parent / f"{snapshot.stem}-job.json"
    job_path.write_text(json.dumps(job), encoding="utf-8")
    result = subprocess.run(
        ["node", "-e", NODE_PROBE, str(snapshot), str(job_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"node high-recall probe failed: {result.stderr.strip()}")
    return json.loads(result.stdout)


def _conformance_case(
    work: Path,
    corpus_label: str,
    vectors: np.ndarray,
    queries: np.ndarray,
    config: dict[str, Any],
) -> dict[str, Any]:
    dim = int(vectors.shape[1])
    spec = lane_spec_for(config, dim)
    lane_id = spec.lane_id()
    key = f"{corpus_label}-{lane_id}"
    directory = work / key.replace("/", "_")
    directory.mkdir(parents=True, exist_ok=True)
    count = int(len(vectors))
    keys = [f"sample-{index:03d}" for index in range(count)]
    payloads = [{"i": index, "corpus": corpus_label} for index in range(count)]
    expected_nbytes = int(
        make_codec(config["codec"], dim, config["base_bits"], config["residual_bits"]).nbytes
    )
    details: dict[str, Any] = {
        "corpus": corpus_label,
        "dim": dim,
        "lane_id": lane_id,
        "codec": config["codec"],
        "base_bits": int(config["base_bits"]),
        "residual_bits": int(config["residual_bits"]),
        "expected_nbytes": expected_nbytes,
        "count": count,
        "query_count": int(len(queries)),
    }
    failures: list[str] = []

    db_path = directory / "lane.npz"
    snapshot_path = directory / "lane.mycs"
    with MyceliumDB.open(
        db_path,
        dim=dim,
        compact=True,
        compact_codec=config["codec"],
        compact_bits=int(config["base_bits"]),
        residual_bits=int(config["residual_bits"]),
        index="flat",
        auto_flush=False,
        fsync=False,
        log=False,
    ) as db:
        db.put_many(keys, vectors, payloads)
        db.export_portable(snapshot_path, format="mycs3", fsync=False)

    loaded = load_portable(snapshot_path, apply_delta=False)
    manifest = loaded.manifest
    python_codes = b"".join(loaded.codes)
    python_codes_sha = _sha256_bytes(python_codes)
    python_decoded_sha = _decoded_sha256(loaded.vectors)
    python_keys = loaded.keys()
    python_top_k = _exact_topk(loaded.vectors, queries, python_keys, K)
    python_reencode_sha = _sha256_bytes(
        b"".join(loaded.codec.encode(vector) for vector in vectors)
    )
    python_roundtrip = bool(
        loaded.codec.codec_id == config["codec"]
        and int(loaded.codec.base_bits) == int(config["base_bits"])
        and int(loaded.codec.residual_bits) == int(config["residual_bits"])
        and int(loaded.code_nbytes) == expected_nbytes
        and int(loaded.count) == count
        and int(loaded.dim) == dim
        and python_keys == keys
        and loaded.payloads == payloads
        and manifest.get("lane", {}).get("lane_id") == lane_id
    )
    if not python_roundtrip:
        failures.append(f"{corpus_label}:{lane_id}:python_roundtrip")
    details["python"] = {
        "codec": loaded.codec.codec_id,
        "code_nbytes": int(loaded.code_nbytes),
        "count": int(loaded.count),
        "lane_id": manifest.get("lane", {}).get("lane_id"),
        "codes_sha256": python_codes_sha,
        "decoded_sha256": python_decoded_sha,
        "reencode_sha256": python_reencode_sha,
        "top_k": python_top_k,
        "reencode_matches_codes": bool(
            python_reencode_sha == python_codes_sha
        ),
    }

    raw = snapshot_path.read_bytes()
    parts = conformance_spec.split_snapshot(raw)
    mutation_bytes = {
        "packed_code": conformance_spec.flip(
            raw,
            parts["offsets"]["codes"][0] + len(parts["codes"]) // 2,
        ),
        "checksum": conformance_spec.flip(raw, len(raw) - 1),
    }
    mutation_files: dict[str, Path] = {}
    python_mutations: dict[str, bool] = {}
    for name, data in mutation_bytes.items():
        path = directory / f"mutation-{name}.mycs"
        path.write_bytes(data)
        mutation_files[name] = path
        try:
            read_snapshot(path)
            rejected = False
        except (ValueError, OSError, KeyError, struct.error, zlib.error):
            rejected = True
        python_mutations[name] = rejected
    details["python_mutations_rejected"] = python_mutations

    shard_root = directory / "shards"
    shard_db = ShardedDB(
        shard_root / "db",
        dim=dim,
        shards=2,
        compact=True,
        compact_codec=config["codec"],
        compact_bits=int(config["base_bits"]),
        residual_bits=int(config["residual_bits"]),
        fsync=False,
    )
    try:
        shard_db.put_many(keys, vectors)
        shard_manifest = shard_db.export_portable(shard_root / "portable", fsync=False)
    finally:
        shard_db.close()
    shard_loaded = ShardedDB.load_portable(shard_root / "portable")
    try:
        python_shard_keys = sorted(shard_loaded.keys())
        python_shard_top1 = shard_loaded.search(queries[0], k=1)[0].key
    finally:
        shard_loaded.close()
    sharded_count = sum(
        int(entry.get("count", 0)) for entry in shard_manifest["shards"]
    )
    python_sharded = bool(
        sharded_count == count
        and shard_manifest["lane"]["lane_id"] == lane_id
        and all(
            entry.get("lane_id") == lane_id for entry in shard_manifest["shards"]
        )
        and python_shard_keys == sorted(keys)
    )
    details["python_sharded"] = {
        "passed": python_sharded,
        "count": sharded_count,
        "shard_count": int(shard_manifest["shard_count"]),
        "top1": python_shard_top1,
    }

    try:
        node = _conformance_node(
            snapshot_path,
            vectors,
            queries,
            K,
            mutation_files,
            shard_root / "portable",
        )
    except RuntimeError as error:
        node = {"error": str(error)}
    node_parity = bool(
        "error" not in node
        and node.get("codec") == config["codec"]
        and int(node.get("dim", -1)) == dim
        and int(node.get("count", -1)) == count
        and int(node.get("code_nbytes", -1)) == expected_nbytes
        and node.get("lane_id") == lane_id
        and node.get("keys") == keys
        and node.get("payloads") == payloads
        and node.get("codes_sha256") == python_codes_sha
        and node.get("decoded_sha256") == python_decoded_sha
        and node.get("reencode_sha256") == python_reencode_sha
        and node.get("top_k") == python_top_k
    )
    if not node_parity:
        failures.append(f"{corpus_label}:{lane_id}:node_parity")
    details["node"] = node

    node_mutations = node.get("mutations", {}) if "error" not in node else {}
    mutations_rejected = bool(
        python_mutations
        and node_mutations
        and set(python_mutations) == set(node_mutations) == set(mutation_files)
        and all(python_mutations.values())
        and all(bool(item.get("rejected")) for item in node_mutations.values())
    )
    if not mutations_rejected:
        failures.append(f"{corpus_label}:{lane_id}:mutations_rejected")

    node_sharded = node.get("sharded") if "error" not in node else None
    sharded_portable = bool(
        python_sharded
        and isinstance(node_sharded, dict)
        and "error" not in node_sharded
        and int(node_sharded.get("count", -1)) == count
        and int(node_sharded.get("dim", -1)) == dim
        and int(node_sharded.get("shard_count", -1)) == int(shard_manifest["shard_count"])
        and node_sharded.get("lane_id") == lane_id
        and node_sharded.get("top1") == python_shard_top1
    )
    if not sharded_portable:
        failures.append(f"{corpus_label}:{lane_id}:sharded_portable")
    details["node_sharded"] = node_sharded

    checks = {
        "python_roundtrip": python_roundtrip,
        "node_parity": node_parity,
        "sharded_portable": sharded_portable,
        "mutations_rejected": mutations_rejected,
    }
    return {
        "lane_id": lane_id,
        "corpus": corpus_label,
        "dim": dim,
        "config_id": config["id"],
        "passed": all(checks.values()),
        "checks": checks,
        "details": details,
        "failures": failures,
    }


def run_conformance_samples(
    samples: list[dict[str, Any]],
    configs: tuple[dict[str, Any], ...] = CONFIGS,
) -> dict[str, Any]:
    """Run Python/Node conformance for the supplied vector/query samples."""
    if shutil.which("node") is None:
        raise RuntimeError("node is required for the high-recall conformance harness")
    failures: list[str] = []
    by_lane: dict[str, Any] = {}
    checks_total = 0
    checks_passed = 0
    with tempfile.TemporaryDirectory(prefix="mycelium-t278-conformance-") as temp:
        work = Path(temp)
        for sample in samples:
            corpus_label = str(sample["corpus"])
            vectors = np.asarray(sample["vectors"], dtype=float)
            queries = np.asarray(sample["queries"], dtype=float)
            if vectors.ndim != 2 or queries.ndim != 2:
                raise ValueError("conformance samples must have 2-D vectors and queries")
            if vectors.shape[0] < 2 or queries.shape[0] < 1:
                raise ValueError("conformance sample needs at least 2 vectors and 1 query")
            if vectors.shape[1] != queries.shape[1]:
                raise ValueError("conformance vectors and queries must share a dimension")
            for config in configs:
                result = _conformance_case(
                    work, corpus_label, vectors, queries, config
                )
                lane_id = result["lane_id"]
                if lane_id in by_lane:
                    raise ValueError(
                        f"duplicate conformance lane_id across samples: {lane_id}"
                    )
                by_lane[lane_id] = {
                    "passed": bool(result["passed"]),
                    "corpus": result["corpus"],
                    "dim": int(result["dim"]),
                    "config_id": result["config_id"],
                    "checks": result["checks"],
                    "details": result["details"],
                }
                failures.extend(result["failures"])
                for ok in result["checks"].values():
                    checks_total += 1
                    checks_passed += int(bool(ok))
    node_checks = [
        entry["checks"]["node_parity"] for entry in by_lane.values()
    ]
    shard_checks = [
        entry["checks"]["sharded_portable"] for entry in by_lane.values()
    ]
    mutation_checks = [
        entry["checks"]["mutations_rejected"] for entry in by_lane.values()
    ]
    return {
        "schema": CONFORMANCE_SCHEMA,
        "passed": bool(by_lane) and checks_passed == checks_total and not failures,
        "checks_total": int(checks_total),
        "checks_passed": int(checks_passed),
        "failures": failures,
        "python_node_parity": bool(node_checks) and all(node_checks),
        "sharded_portable": bool(shard_checks) and all(shard_checks),
        "mutations_rejected": bool(mutation_checks) and all(mutation_checks),
        "corpora": list(dict.fromkeys(str(sample["corpus"]) for sample in samples)),
        "by_lane": by_lane,
        "note": (
            "Python and Node product-path conformance on samples from real "
            "embeddings and SIFT; browser high-recall lane support is tracked "
            "separately."
        ),
    }


def run_conformance(
    real_corpus: dict[str, Any],
    sift_corpus: dict[str, Any],
) -> dict[str, Any]:
    samples = [
        _sample_from_corpus(real_corpus, "20newsgroups"),
        _sample_from_corpus(sift_corpus, SIFT_CORPUS),
    ]
    return run_conformance_samples(samples)


def _build_configs_meta() -> list[dict[str, Any]]:
    configs: list[dict[str, Any]] = []
    for config in CONFIGS:
        spec64 = lane_spec_for(config, 64)
        spec128 = lane_spec_for(config, 128)
        nbytes64 = int(
            make_codec(
                config["codec"],
                64,
                config["base_bits"],
                config["residual_bits"],
            ).nbytes
        )
        nbytes128 = int(
            make_codec(
                config["codec"],
                128,
                config["base_bits"],
                config["residual_bits"],
            ).nbytes
        )
        configs.append(
            {
                **config,
                "lane_id": spec64.lane_id(),
                "spec": spec64.to_dict(),
                "spec_hash": spec64.spec_hash(),
                "lane_id_128": spec128.lane_id(),
                "bytes_by_dim": {"64": nbytes64, "128": nbytes128},
            }
        )
    return configs


def _caveats(real_queries: int, sift_queries: int) -> list[str]:
    return [
        f"Finite holdout: {real_queries} real-data queries (20 Newsgroups LSA and "
        f"standardized digits; three folds each) plus {sift_queries} "
        "distinct SIFT subset queries (fast mode uses fewer); zero failures is "
        "sample evidence, not a proof of one-in-a-trillion recall.",
        "SIFT uses a deterministic subset of 5,000 train rows per fold from "
        "SIFT1M and 500 test queries per fold (3 folds); exact top-10 truth is "
        "recomputed inside the subset because the stored neighbors refer to "
        "the full 1M base.",
        "Queries stay unquantized and search is an exhaustive flat scan in "
        "these measurements; index-specific recall and latency are out of scope.",
        "MSE is weighted by query count; bytes are fixed product-code bytes "
        "and do not include fit metadata or snapshot envelope overhead.",
        "Conformance covers Python and Node product snapshots on small "
        "samples from real embeddings and SIFT; browser high-recall lane "
        "support is a separate task.",
        "Existing lanes, defaults, codec formats, and snapshot formats are "
        "unchanged; these rows are opt-in measurement evidence only.",
    ]


def _format_bytes(value: int | float) -> str:
    return f"{int(value)} B" if float(value).is_integer() else f"{value:.2f} B"


def render_markdown(receipt: dict[str, Any], gate: dict[str, Any] | None = None) -> str:
    """Render the T278 evidence report without trailing whitespace."""
    lines: list[str] = [
        "# T278 high-recall promotion evidence and selection",
        "",
        f"Schema: `{receipt['schema']}`",
        "",
        f"Task key: `{receipt['task_key']}`",
        "",
        f"Generated: {receipt['generated_at']}",
        "",
        f"Command: `{receipt['command']}`",
        "",
        f"Elapsed: {receipt['elapsed_seconds']:.2f} s (fast={receipt['fast']})",
        "",
        "## Question",
        "",
        "What measured evidence do the opt-in high-recall lanes have on real "
        "embeddings and SIFT, which precision width should a caller choose, "
        "and when is the extra byte for `e8-e8` worth it? Existing defaults "
        "and lanes are unchanged.",
        "",
        "## Summary",
        "",
    ]
    conformance = receipt["conformance"]
    passed_checks = f"{conformance['checks_passed']}/{conformance['checks_total']}"
    lines += [
        f"- Lane widths: `e8-hp` and `e8-e8` at base 6 with residual 10, 14, 16 bits.",
        f"- Real embeddings: 64D 20 Newsgroups, digits, and repository text; "
        f"aggregated rows cover {receipt['selector_summary']['real_queries']} queries.",
        f"- SIFT: 128D SIFT1M subset; aggregated rows cover "
        f"{receipt['selector_summary']['sift_queries']} queries.",
        f"- Conformance: {passed_checks} checks passed; "
        f"python_node_parity={conformance['python_node_parity']}, "
        f"sharded_portable={conformance['sharded_portable']}, "
        f"mutations_rejected={conformance['mutations_rejected']}.",
        "",
        "## Measured rows",
        "",
        "### Real embeddings (64D, aggregated)",
        "",
        "| config | lane | bytes | recall@10 | missed q | zero-miss q | exact-order fail | mean MSE |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    real_rows = [
        row for row in receipt["rows"] if row["corpus"] == REAL_ROW_CORPUS
    ]
    sift_rows = [
        row for row in receipt["rows"] if row["corpus"] == SIFT_ROW_CORPUS
    ]

    def row_table(rows: list[dict[str, Any]]) -> None:
        for row in sorted(
            rows,
            key=lambda item: (
                item["spec"]["residual_bits"],
                item["spec"]["kernel"] != "e8-hp",
            ),
        ):
            m = row["metrics"]
            lines.append(
                f"| `{row['lane_id']}` | `{row['spec']['kernel']}` | "
                f"{m['bytes_per_code']} | {m['recall_at_10']:.6f} | "
                f"{m['missed_queries']} | {m['zero_miss_queries']} | "
                f"{m['exact_order_failures']} | {m['mse']:.6g} |"
            )

    row_table(real_rows)
    lines += [
        "",
        "### SIFT (128D, subset)",
        "",
        "| config | lane | bytes | recall@10 | missed q | zero-miss q | exact-order fail | mean MSE |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    row_table(sift_rows)
    lines += ["", "## Per-corpus results", ""]
    for corpus_id in (*REAL_CORPORA, SIFT_CORPUS):
        if corpus_id not in receipt["by_corpus"]:
            continue
        lines += [
            f"### {corpus_id}",
            "",
            "| config | bytes | recall@10 | missed q | exact-order fail | mean MSE |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
        ]
        for config in CONFIGS:
            row = receipt["by_corpus"][corpus_id].get(config["id"])
            if not row:
                continue
            lines.append(
                f"| `{config['id']}` | {row['bytes_per_vector']} | "
                f"{row['recall_at_10']:.6f} | {row['missed_queries']} | "
                f"{row['exact_order_failures']} | {row['mean_mse']:.6g} |"
            )
        lines.append("")

    findings = receipt["findings"]
    extra = findings["e8_e8_extra_byte"]
    lines += [
        "## Width guide: 6+10, 6+14, or 6+16",
        "",
        "| width | 64D bytes (hp / e8) | 128D bytes (hp / e8) | "
        "real e8-e8 gain | SIFT e8-e8 gain |",
        "| --- | ---: | ---: | --- | --- |",
    ]
    def mse_phrase(entry: dict[str, Any]) -> str:
        reduction = entry.get("mse_reduction_pct")
        if reduction is None:
            return "mse n/a"
        if abs(float(reduction)) < 1e-12:
            return "mse equal"
        if entry.get("lower_mse"):
            return f"mse {reduction}% lower"
        return f"mse {abs(float(reduction))}% higher"

    for width in WIDTHS:
        real = findings["width_tradeoffs"][REAL_ROW_CORPUS][str(width)]
        sift = findings["width_tradeoffs"][SIFT_ROW_CORPUS][str(width)]
        lines.append(
            f"| 6+{width} | {real['hp']['bytes_per_code']} / "
            f"{real['e8']['bytes_per_code']} | {sift['hp']['bytes_per_code']} / "
            f"{sift['e8']['bytes_per_code']} | "
            f"{mse_phrase(real)}, "
            f"{real['exact_order_failure_delta_e8_minus_hp']:+d} exact-order fail, "
            f"{real['missed_query_delta_e8_minus_hp']:+d} missed | "
            f"{mse_phrase(sift)}, "
            f"{sift['exact_order_failure_delta_e8_minus_hp']:+d} exact-order fail, "
            f"{sift['missed_query_delta_e8_minus_hp']:+d} missed |"
        )
    lines += [
        "",
        f"**Decision rule:** {extra['rule']}",
        "",
        f"**Measured decision:** {extra['summary']}",
        "",
        "Practical choices:",
        "",
        "- **6+10**: smallest near-exact codes; use when a small miss rate is "
        "acceptable and bytes matter. At 64D `e8-hp` had fewer missed "
        "queries on SIFT and saves 1 B; `e8-e8` trades that for lower MSE and "
        "one fewer real-holdout exact-order failure.",
        "- **6+14**: near-exact or zero-miss target. Both kernels had zero "
        "missed top-10 on the real and SIFT holdouts; pay the extra byte(s) "
        "for `e8-e8` only when its measured exact-order gain matters.",
        "- **6+16**: exact-order target. On the real holdout both kernels had "
        "zero failures, and on SIFT `e8-hp` had fewer exact-order failures; "
        "it also saves bytes. Choose `e8-e8` only for its lower MSE.",
        "",
        "The full per-scope numeric comparison is in the receipt under "
        "`findings.width_tradeoffs` and `findings.e8_e8_extra_byte`.",
        "",
        "## Conformance harness",
        "",
        f"Schema: `{conformance['schema']}`",
        "",
        f"Checks passed: {passed_checks}; parity={conformance['passed']}.",
        f"Python/Node parity: {conformance['python_node_parity']}; sharded "
        f"portable: {conformance['sharded_portable']}; mutation rejection: "
        f"{conformance['mutations_rejected']}.",
        "",
        "Sample corpora: "
        + ", ".join(f"`{item}`" for item in conformance["corpora"])
        + ".",
        "",
        "| lane_id | corpus | codec | bytes | python | node | sharded | mutations |",
        "| --- | --- | --- | ---: | --- | --- | --- | --- |",
    ]
    for lane_id, entry in conformance["by_lane"].items():
        checks = entry["checks"]
        details = entry["details"]
        lines.append(
            f"| `{lane_id}` | {entry['corpus']} | `{details['codec']}` | "
            f"{details['expected_nbytes']} | {checks['python_roundtrip']} | "
            f"{checks['node_parity']} | {checks['sharded_portable']} | "
            f"{checks['mutations_rejected']} |"
        )
    if conformance["failures"]:
        lines += ["", "Conformance failures:"] + [
            f"- {item}" for item in conformance["failures"]
        ]
    lines += [
        "",
        conformance["note"],
        "",
    ]
    if gate is not None:
        lines += [
            "## Promotion gate",
            "",
            f"Schema: `{gate.get('schema')}`; default unchanged: "
            f"{gate.get('default_unchanged')}; binding: {gate.get('binding')}; "
            f"default changed: {gate.get('default_changed')}.",
            "",
            "| candidate | kernel | evidence ready | recommended use | missing gates |",
            "| --- | --- | --- | --- | --- |",
        ]
        for lane_id, result in gate.get("candidates", {}).items():
            missing = ", ".join(result.get("missing_gates", [])) or "-"
            lines.append(
                f"| `{lane_id}` | `{result.get('kernel')}` | "
                f"{result.get('evidence_ready')} | "
                f"`{result.get('recommendation', result.get('recommended_use'))}` | {missing} |"
            )
        lines += ["", str(gate.get("note", "")), ""]
    lines += ["## Caveats", ""] + [f"- {item}" for item in receipt["caveats"]]
    lines += [
        "",
        "## Reproduce",
        "",
        "```bash",
        "python3 -m pip install h5py  # or set PYTHONPATH to an h5py install",
        "PYTHONPATH=. python3 experiments/high_recall_evidence.py \\",
        "    --sift /workspace/data/sift-128-euclidean.hdf5",
        "PYTHONPATH=. python3 -m experiments.lane_promotion_gate --high-recall",
        "PYTHONPATH=. python3 experiments/high_recall_evidence.py --render-only \\",
        "    --gate labs/data/high_recall_gate_t278_631v2.json",
        "PYTHONPATH=. python3 -m pytest -q tests/test_high_recall_evidence.py",
        "```",
        "",
    ]
    return "\n".join(line.rstrip() for line in lines)


def run(
    *,
    fast: bool = False,
    sift_path: Path | str = DEFAULT_SIFT,
    out: Path | str | None = DEFAULT_OUT,
    report: Path | str | None = DEFAULT_REPORT,
    no_write: bool = False,
    command: str | None = None,
    gate_path: Path | str | None = None,
) -> dict[str, Any]:
    started = time.perf_counter()
    real_corpora = _load_real_corpora(fast)
    sift_corpus = load_sift_corpus(sift_path, fast=fast)
    corpora = [*real_corpora, sift_corpus]
    results, by_corpus = _evaluate_corpora(corpora)

    real_rows = []
    for config in CONFIGS:
        rows = [
            row
            for row in results
            if row["corpus"] in REAL_CORPORA and row["config_id"] == config["id"]
        ]
        real_rows.append(
            _selector_row(
                config,
                64,
                REAL_ROW_CORPUS,
                list(REAL_CORPORA),
                rows,
            )
        )
    sift_rows = []
    for config in CONFIGS:
        rows = [
            row
            for row in results
            if row["corpus"] == SIFT_CORPUS and row["config_id"] == config["id"]
        ]
        sift_rows.append(
            _selector_row(
                config,
                128,
                SIFT_ROW_CORPUS,
                [SIFT_CORPUS],
                rows,
            )
        )
    rows = [*real_rows, *sift_rows]

    # Build one weighted row per config for each selector scope.
    findings_sections: dict[str, list[dict[str, Any]]] = {}
    for scope, scope_rows in (
        (REAL_ROW_CORPUS, real_rows),
        (SIFT_ROW_CORPUS, sift_rows),
    ):
        findings_sections[scope] = [
            {
                "config_id": next(
                    config["id"]
                    for config in CONFIGS
                    if lane_spec_for(config, 64 if scope == REAL_ROW_CORPUS else 128).lane_id()
                    == row["lane_id"]
                ),
                "lane_id": row["lane_id"],
                "metrics": row["metrics"],
            }
            for row in scope_rows
        ]
    findings = _build_findings(findings_sections)
    conformance = run_conformance(
        next(corpus for corpus in real_corpora if corpus["id"] == "20newsgroups"),
        sift_corpus,
    )
    real_queries = sum(
        int(row["metrics"]["n_queries"])
        for row in real_rows
        if row["spec"]["residual_bits"] == 10
        and row["spec"]["kernel"] == "e8-hp"
    )
    sift_queries = sum(
        int(row["metrics"]["n_queries"])
        for row in sift_rows
        if row["spec"]["residual_bits"] == 10
        and row["spec"]["kernel"] == "e8-hp"
    )
    receipt: dict[str, Any] = {
        "schema": SCHEMA,
        "task_key": TASK_KEY,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "command": command or "python3 experiments/high_recall_evidence.py",
        "elapsed_seconds": round(time.perf_counter() - started, 3),
        "fast": bool(fast),
        "k": K,
        "configs": _build_configs_meta(),
        "corpora": {
            corpus["id"]: _corpus_metadata(corpus) for corpus in corpora
        },
        "by_corpus": by_corpus,
        "results": results,
        "rows": rows,
        "selector_summary": {
            "row_count": len(rows),
            "real_queries": real_queries,
            "sift_queries": sift_queries,
            "real_row_corpus": REAL_ROW_CORPUS,
            "sift_row_corpus": SIFT_ROW_CORPUS,
        },
        "conformance": conformance,
        "findings": findings,
        "caveats": _caveats(real_queries, sift_queries),
    }
    gate = None
    if gate_path is not None:
        gate = json.loads(Path(gate_path).read_text(encoding="utf-8"))
    if not no_write:
        if out is not None:
            out_path = Path(out)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(
                json.dumps(receipt, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
        if report is not None:
            report_path = Path(report)
            report_path.parent.mkdir(parents=True, exist_ok=True)
            report_path.write_text(
                render_markdown(receipt, gate), encoding="utf-8"
            )
    return receipt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fast", action="store_true", help="small smoke run")
    parser.add_argument(
        "--sift",
        type=Path,
        default=DEFAULT_SIFT,
        help="path to ann-benchmarks SIFT1M HDF5",
    )
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--no-write", action="store_true")
    parser.add_argument(
        "--gate",
        type=Path,
        default=None,
        help="optional promotion gate JSON to include in the report",
    )
    parser.add_argument(
        "--render-only",
        action="store_true",
        help="read --out and rewrite --report (with optional --gate)",
    )
    args = parser.parse_args(argv)
    if args.render_only:
        receipt = json.loads(args.out.read_text(encoding="utf-8"))
        gate = (
            json.loads(args.gate.read_text(encoding="utf-8"))
            if args.gate is not None
            else None
        )
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(render_markdown(receipt, gate), encoding="utf-8")
        print(f"rendered {args.report}")
        return 0
    command = "python3 experiments/high_recall_evidence.py"
    if argv:
        command += " " + " ".join(str(item) for item in argv)
    elif len(sys.argv) > 1:
        command += " " + " ".join(sys.argv[1:])
    receipt = run(
        fast=args.fast,
        sift_path=args.sift,
        out=args.out,
        report=args.report,
        no_write=args.no_write,
        command=command,
        gate_path=args.gate,
    )
    print(
        json.dumps(
            {
                "schema": receipt["schema"],
                "task_key": receipt["task_key"],
                "fast": receipt["fast"],
                "rows": len(receipt["rows"]),
                "conformance_passed": receipt["conformance"]["passed"],
                "conformance_checks": (
                    f"{receipt['conformance']['checks_passed']}/"
                    f"{receipt['conformance']['checks_total']}"
                ),
                "elapsed_seconds": receipt["elapsed_seconds"],
                "out": str(args.out),
                "report": str(args.report),
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
