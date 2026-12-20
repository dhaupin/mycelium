"""T270-CORE-ZYMF3: rotation and 4D+ block-order sweep.

Measure whether orthogonal preprocessing transforms improve lattice codec
recall/MSE at the same compact code size on real and synthetic 64D corpora.

Run:
    PYTHONPATH=. python3 -m experiments.rotation_sweep
    PYTHONPATH=. python3 -m experiments.rotation_sweep --quick
"""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from experiments.d4_real import load_embeddings
from experiments.lane_second_corpus import load_digits_corpus
from experiments.lane_text_corpus import embed_text, load_text_corpus, split_text
from mycelium.store.packed import (
    PackedD4Codec,
    PackedE8Codec,
    PackedResidualE8Codec,
)
from mycelium.store.transforms import (
    HadamardTransform,
    IdentityTransform,
    block_fwht,
)

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "labs/data/rotation_sweep_t270_zymf3.json"
DEFAULT_REPORT = ROOT / "labs/reports/T270_ROTATION_SWEEP.md"
SCHEMA = "mycelium-rotation-sweep@1"


class DCTTransform:
    """Orthonormal DCT-II over the last axis (experiment-only)."""

    id = "dct"
    spec = 1

    def __init__(self, dim: int):
        self.dim = int(dim)
        from scipy.fft import dct, idct

        self._dct = dct
        self._idct = idct

    def forward(self, values):
        array = np.asarray(values, dtype=float)
        if array.shape[-1] != self.dim:
            raise ValueError(f"transform expects last dimension {self.dim}")
        return np.asarray(self._dct(array, type=2, axis=-1, norm="ortho"), dtype=float)

    def inverse(self, values):
        array = np.asarray(values, dtype=float)
        if array.shape[-1] != self.dim:
            raise ValueError(f"transform expects last dimension {self.dim}")
        return np.asarray(self._idct(array, type=2, axis=-1, norm="ortho"), dtype=float)


class OrthogonalTransform:
    """Deterministic dense orthonormal matrix from a seeded QR factorization."""

    id = "orthogonal"
    spec = 1

    def __init__(self, dim: int, seed: int):
        self.dim = int(dim)
        self.seed = int(seed)
        generator = np.random.default_rng(self.seed)
        matrix, triangular = np.linalg.qr(
            generator.standard_normal((self.dim, self.dim))
        )
        signs = np.sign(np.diag(triangular))
        signs[signs == 0] = 1.0
        self.matrix = np.asarray(matrix * signs[None, :], dtype=float)

    def forward(self, values):
        array = np.asarray(values, dtype=float)
        if array.shape[-1] != self.dim:
            raise ValueError(f"transform expects last dimension {self.dim}")
        return array @ self.matrix

    def inverse(self, values):
        array = np.asarray(values, dtype=float)
        if array.shape[-1] != self.dim:
            raise ValueError(f"transform expects last dimension {self.dim}")
        return array @ self.matrix.T


class PermutationTransform:
    """Fixed coordinate permutation: a pure orthogonal re-blocking."""

    id = "permutation"
    spec = 1

    def __init__(self, dim: int, order):
        self.dim = int(dim)
        self.order = np.asarray(order, dtype=np.int64)
        if self.order.shape != (self.dim,) or sorted(self.order.tolist()) != list(
            range(self.dim)
        ):
            raise ValueError("permutation order must cover every dimension once")
        self.inverse_order = np.argsort(self.order)

    def forward(self, values):
        array = np.asarray(values, dtype=float)
        if array.shape[-1] != self.dim:
            raise ValueError(f"transform expects last dimension {self.dim}")
        return array[..., self.order]

    def inverse(self, values):
        array = np.asarray(values, dtype=float)
        if array.shape[-1] != self.dim:
            raise ValueError(f"transform expects last dimension {self.dim}")
        return array[..., self.inverse_order]


def _transpose8_order(dim: int) -> np.ndarray:
    """Transpose an 8x8 block layout so E8 blocks mix the original blocks."""
    if dim != 64:
        return np.arange(dim, dtype=np.int64)
    return np.arange(dim, dtype=np.int64).reshape(8, 8).T.reshape(-1)


def _even_odd_order(dim: int) -> np.ndarray:
    """Pair adjacent coordinates into the same 8D codec block."""
    even = list(range(0, dim, 2))
    odd = list(range(1, dim, 2))
    order = []
    for left, right in zip(even, odd):
        order.extend((left, right))
    return np.asarray(order, dtype=np.int64)


def build_transforms(dim: int, quick: bool = False) -> list[tuple[str, object]]:
    if quick:
        hadamard_seeds = (1, 123)
        qr_seeds = (7,)
        include_permutations = False
    else:
        hadamard_seeds = (1, 7, 42, 123)
        qr_seeds = (7, 123)
        include_permutations = True
    transforms: list[tuple[str, object]] = [
        ("identity", IdentityTransform(dim)),
        ("dct", DCTTransform(dim)),
    ]
    transforms.extend(
        (f"hadamard-s{seed}", HadamardTransform(dim, seed))
        for seed in hadamard_seeds
    )
    transforms.extend(
        (f"orthogonal-s{seed}", OrthogonalTransform(dim, seed))
        for seed in qr_seeds
    )
    if include_permutations:
        transforms.extend(
            [
                ("perm-transpose8", PermutationTransform(dim, _transpose8_order(dim))),
                ("perm-even-odd", PermutationTransform(dim, _even_odd_order(dim))),
            ]
        )
    return transforms


CONFIGS = [
    ("d4-q6", "d4", 6, None),
    ("d4-q8", "d4", 8, None),
    ("e8-q6", "e8", 6, None),
    ("e8-q6r5", "residual", 6, 5),
    ("e8-q6r8", "residual", 6, 8),
    ("e8-q6r12-local", "residual-local", 6, 12),
    ("e8-q6r16-local", "residual-local", 6, 16),
]


def _digest(*arrays: np.ndarray) -> str:
    digest = hashlib.sha256()
    for array in arrays:
        digest.update(np.asarray(array, dtype=np.float32).tobytes())
    return digest.hexdigest()


def _topk(distances: np.ndarray, k: int) -> np.ndarray:
    """Stable full sort gives deterministic ties by row index."""
    return np.argsort(distances, axis=1, kind="stable")[:, :k]


def _distance_rows(queries: np.ndarray, matrix: np.ndarray) -> np.ndarray:
    # Exact same algebra used by the lane evaluator; query stays unquantized.
    return (
        np.sum(queries**2, axis=1)[:, None]
        + np.sum(matrix**2, axis=1)[None, :]
        - 2.0 * queries @ matrix.T
    )


def _evaluate_config(
    train: np.ndarray,
    queries: np.ndarray,
    truth: np.ndarray,
    config: tuple[str, str, int, int | None],
    k: int = 10,
) -> dict:
    name, family, base_bits, residual_bits = config
    dim = train.shape[1]
    start = time.perf_counter()
    if family == "d4":
        codec = PackedD4Codec(dim, bits=base_bits)
        codec.fit(train)
        nbytes = codec.nbytes
    elif family == "e8":
        codec = PackedE8Codec(dim, bits=base_bits)
        codec.fit(train)
        nbytes = codec.nbytes
    elif family == "residual":
        codec = PackedResidualE8Codec(dim, base_bits=base_bits, residual_bits=residual_bits)
        codec.fit(train)
        nbytes = codec.nbytes
    elif family == "residual-local":
        base = PackedE8Codec(dim, bits=base_bits)
        base.fit(train)
        limit = (1 << (residual_bits - 1)) - 1
        nbytes = base.nbytes + (dim * residual_bits + 7) // 8 + 4
    else:
        raise ValueError(f"unknown codec family: {family}")
    fit_ms = (time.perf_counter() - start) * 1000.0

    start = time.perf_counter()
    if family == "residual-local":
        base_codes = base.encode_batch(train)
        base_decoded = base.decode_batch(base_codes)
        residual = train - base_decoded
        scale = np.maximum(
            np.abs(residual).max(axis=1) / limit, 1e-12
        )
        quantized = np.clip(
            np.rint(residual / scale[:, None]), -limit, limit
        ).astype(np.int64)
        decoded = base_decoded + quantized * scale[:, None]
    else:
        codes = codec.encode_batch(train)
        decoded = np.asarray(codec.decode_batch(codes), dtype=float)
    encode_ms = (time.perf_counter() - start) * 1000.0
    if family != "residual-local":
        start = time.perf_counter()
        decoded = np.asarray(codec.decode_batch(codes), dtype=float)
        decode_ms = (time.perf_counter() - start) * 1000.0
    else:
        decode_ms = None

    mse = float(np.mean(np.sum((train - decoded) ** 2, axis=1)))
    start = time.perf_counter()
    distances = _distance_rows(queries, decoded)
    predicted = _topk(distances, k)
    search_ms = (time.perf_counter() - start) * 1000.0
    exact_top1 = float(np.mean(predicted[:, 0] == truth[:, 0]))
    hits = sum(
        len(set(predicted[row].tolist()) & set(truth[row].tolist()))
        for row in range(len(queries))
    )
    recall10 = hits / (len(queries) * k)
    exact_order = float(np.mean(np.all(predicted == truth, axis=1)))
    exact_sets = float(
        np.mean(
            [
                set(predicted[row].tolist()) == set(truth[row].tolist())
                for row in range(len(queries))
            ]
        )
    )
    result = {
        "config": name,
        "family": family,
        "base_bits": base_bits,
        "residual_bits": residual_bits,
        "bytes_per_code": int(nbytes),
        "compression_ratio": round((dim * 32) / (nbytes * 8), 6),
        "mse": round(mse, 12),
        "recall_at_1": round(exact_top1, 6),
        "recall_at_10": round(float(recall10), 6),
        "exact_query_rate": round(exact_order, 6),
        "exact_set_rate": round(float(exact_sets), 6),
        "fit_ms": round(fit_ms, 3),
        "encode_ms": round(encode_ms, 3),
        "decode_ms": None if decode_ms is None else round(decode_ms, 3),
        "search_ms": round(search_ms, 3),
    }
    return result


def _split(embeddings: np.ndarray, train_size: int, query_size: int, seed: int):
    order = np.random.default_rng(seed).permutation(len(embeddings))
    n_train = min(train_size, len(embeddings) - query_size)
    train = np.asarray(embeddings[order[:n_train]], dtype=float)
    queries = np.asarray(
        embeddings[order[n_train : n_train + query_size]], dtype=float
    )
    return train, queries


def _synthetic_clustered(seed: int = 7, clusters: int = 8):
    rng = np.random.default_rng(seed)
    dim = 64
    centers = rng.normal(scale=1.5, size=(clusters, dim))
    train_parts = [
        centers[index % clusters] + rng.normal(scale=0.55, size=dim)
        for index in range(1500)
    ]
    query_parts = [
        centers[index % clusters] + rng.normal(scale=0.55, size=dim)
        for index in range(400)
    ]
    return np.asarray(train_parts), np.asarray(query_parts)


def load_corpora(quick: bool = False) -> list[dict]:
    corpora: list[dict] = []

    embeddings, meta = load_embeddings(64, seed=7)
    train, queries = _split(
        embeddings,
        1200 if quick else 2000,
        300 if quick else 500,
        7,
    )
    corpora.append(
        {
            "name": "20newsgroups-lsa",
            "dataset": meta,
            "train": train,
            "queries": queries,
            "note": "64D LSA of 20 Newsgroups; held-out document queries",
        }
    )

    digits, digits_meta = load_digits_corpus()
    train, queries = _split(digits, 1197, 300 if quick else 600, 7)
    corpora.append(
        {
            "name": "sklearn-digits",
            "dataset": digits_meta,
            "train": train,
            "queries": queries,
            "note": "64D standardized pixel vectors; held-out images",
        }
    )

    if not quick:
        chunks, text_meta = load_text_corpus()
        train_text, query_text = split_text(chunks, 900, 300, seed=7)
        train, queries = embed_text(train_text, query_text, dim=64)
        corpora.append(
            {
                "name": "repository-text-lsa",
                "dataset": text_meta,
                "train": np.asarray(train, dtype=float),
                "queries": np.asarray(queries, dtype=float),
                "note": "64D LSA of repository markdown; held-out chunks",
            }
        )

    train, queries = _synthetic_clustered(seed=7)
    if quick:
        train, queries = train[:800], queries[:200]
    corpora.append(
        {
            "name": "synthetic-clustered",
            "dataset": {
                "source": "synthetic-clustered-8x64d",
                "dim": 64,
                "seed": 7,
                "clusters": 8,
            },
            "train": train,
            "queries": queries,
            "note": "8 isotropic Gaussian clusters; synthetic control",
        }
    )
    return corpora


def run_sweep(quick: bool = False, k: int = 10) -> dict:
    started = time.perf_counter()
    corpora = load_corpora(quick=quick)
    results = []
    transform_checks = []
    for corpus in corpora:
        train = np.asarray(corpus["train"], dtype=float)
        queries = np.asarray(corpus["queries"], dtype=float)
        truth = _topk(_distance_rows(queries, train), k)
        transforms = build_transforms(train.shape[1], quick=quick)
        for transform_name, transform in transforms:
            transformed_train = transform.forward(train)
            transformed_queries = transform.forward(queries)
            roundtrip = transform.inverse(transformed_queries)
            error = float(np.max(np.abs(roundtrip - queries)))
            transform_checks.append(
                {
                    "corpus": corpus["name"],
                    "transform": transform_name,
                    "inverse_max_abs_error": round(error, 12),
                }
            )
            for config in CONFIGS:
                row = _evaluate_config(
                    np.asarray(transformed_train, dtype=float),
                    np.asarray(transformed_queries, dtype=float),
                    truth,
                    config,
                    k=k,
                )
                row.update(
                    {
                        "corpus": corpus["name"],
                        "transform": transform_name,
                        "train": len(transformed_train),
                        "queries": len(transformed_queries),
                        "k": k,
                    }
                )
                results.append(row)

    # Summaries compare each transform against identity on the same corpus/config.
    by_key = {
        (row["corpus"], row["transform"], row["config"]): row for row in results
    }
    summary = {}
    for corpus in corpora:
        name = corpus["name"]
        entries = {}
        for config_name, *_ in CONFIGS:
            baseline = by_key.get((name, "identity", config_name))
            if baseline is None:
                continue
            deltas = {}
            for row in results:
                if row["corpus"] != name or row["config"] != config_name:
                    continue
                if row["transform"] == "identity":
                    continue
                deltas[row["transform"]] = {
                    "delta_mse": round(row["mse"] - baseline["mse"], 12),
                    "delta_recall_at_10": round(
                        row["recall_at_10"] - baseline["recall_at_10"], 6
                    ),
                    "delta_recall_at_1": round(
                        row["recall_at_1"] - baseline["recall_at_1"], 6
                    ),
                    "delta_exact_query_rate": round(
                        row["exact_query_rate"] - baseline["exact_query_rate"], 6
                    ),
                }
            entries[config_name] = {
                "identity": baseline,
                "transforms": deltas,
            }
        summary[name] = entries

    best_by_config = []
    for corpus in corpora:
        name = corpus["name"]
        for config_name, *_ in CONFIGS:
            rows = [
                row
                for row in results
                if row["corpus"] == name and row["config"] == config_name
            ]
            if rows:
                best = max(
                    rows,
                    key=lambda row: (
                        row["recall_at_10"],
                        row["recall_at_1"],
                        -row["mse"],
                    ),
                )
                best_by_config.append(
                    {
                        "corpus": name,
                        "config": config_name,
                        "best_transform": best["transform"],
                        "recall_at_10": best["recall_at_10"],
                        "recall_at_1": best["recall_at_1"],
                        "exact_query_rate": best["exact_query_rate"],
                        "mse": best["mse"],
                    }
                )

    receipt = {
        "schema": SCHEMA,
        "task_key": "T270-CORE-ZYMF3",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "quick": bool(quick),
        "k": k,
        "corpora": [
            {
                "name": corpus["name"],
                "train": len(corpus["train"]),
                "queries": len(corpus["queries"]),
                "dim": int(corpus["train"].shape[1]),
                "digest": _digest(corpus["train"], corpus["queries"]),
                "dataset": corpus["dataset"],
                "note": corpus["note"],
            }
            for corpus in corpora
        ],
        "configs": [
            {
                "name": name,
                "family": family,
                "base_bits": base_bits,
                "residual_bits": residual_bits,
            }
            for name, family, base_bits, residual_bits in CONFIGS
        ],
        "transform_checks": transform_checks,
        "results": results,
        "summary": summary,
        "best_by_config": best_by_config,
        "elapsed_seconds": round(time.perf_counter() - started, 3),
        "caveats": [
            "Single shared-VM run; timing values are comparative, not a universal benchmark.",
            "The e8-q6r12-local and e8-q6r16-local rows are experiment-only high-bit residual probes, not a supported codec.",
            "All transforms are orthogonal or permutations, so exact distances are preserved; only quantization changes.",
            "Stable full argsort defines tie order by corpus row index.",
        ],
    }
    return receipt


def _write_report(receipt: dict, receipt_path: Path, report_path: Path) -> None:
    lines = [
        "# T270-CORE-ZYMF3 - Rotation and 4D+ block-order sweep",
        "",
        "Date: 2026-12-19",
        f"Receipt: `{receipt_path.resolve().relative_to(ROOT.resolve()).as_posix()}`",
        "",
        "## Question",
        "",
        "Do orthogonal rotations or 64D block permutations improve E8/D4/residual",
        "quantization at identical bytes, especially near the high-recall shelf?",
        "Existing Hadamard was negative on low-bit text lanes (T83), so this pass",
        "rechecks real corpora across D4, E8, and residual configs, including",
        "experimental high-bit residual probes.",
        "",
        "## Method",
        "",
        f"- Corpora: {', '.join(c['name'] for c in receipt['corpora'])}.",
        f"- Fixed k={receipt['k']} stable top-k; transforms are applied to fit and query vectors.",
        "- Transforms: identity, DCT-II, seeded Hadamard, seeded dense orthogonal QR, and two 64D block permutations (8x8 transpose and even/odd pairing).",
        "- Exact distance truth is untransformed; orthogonal maps preserve distances up to float rounding.",
        "- Configs: D4 6/8 bit, packed E8 6 bit, residual E8 6+5 and 6+8, plus local 6+12 / 6+16 probes.",
        "",
        "## Best transform by corpus and config",
        "",
        "| corpus | config | best | recall@10 | recall@1 | exact query rate | MSE |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: |",
    ]
    for row in receipt["best_by_config"]:
        lines.append(
            f"| {row['corpus']} | {row['config']} | {row['best_transform']} | "
            f"{row['recall_at_10']:.4f} | {row['recall_at_1']:.4f} | "
            f"{row['exact_query_rate']:.4f} | {row['mse']:.3e} |"
        )
    lines.extend(
        [
            "",
            "## High-recall shelf highlights",
            "",
            "| corpus | config | identity recall@10 | best transform | best recall@10 | identity MSE | best MSE | MSE change |",
            "| --- | --- | ---: | --- | ---: | ---: | ---: | ---: |",
        ]
    )
    for corpus_name, configs in receipt["summary"].items():
        for config_name in ("d4-q8", "e8-q6", "e8-q6r5", "e8-q6r8", "e8-q6r12-local"):
            entry = configs.get(config_name)
            if not entry:
                continue
            base = entry["identity"]
            best_name = "identity"
            best = base
            for transform_name, delta in entry["transforms"].items():
                candidate = {
                    "recall_at_10": base["recall_at_10"] + delta["delta_recall_at_10"],
                    "recall_at_1": base["recall_at_1"] + delta["delta_recall_at_1"],
                    "mse": base["mse"] + delta["delta_mse"],
                    "transform": transform_name,
                }
                if (candidate["recall_at_10"], candidate["recall_at_1"], -candidate["mse"]) > (
                    best["recall_at_10"],
                    best["recall_at_1"],
                    -best["mse"],
                ):
                    best = candidate
                    best_name = transform_name
            mse_change = (best["mse"] - base["mse"]) / max(base["mse"], 1e-30) * 100.0
            lines.append(
                f"| {corpus_name} | {config_name} | {base['recall_at_10']:.4f} | "
                f"{best_name} | {best['recall_at_10']:.4f} | {base['mse']:.3e} | "
                f"{best['mse']:.3e} | {mse_change:+.1f}% |"
            )
    lines.extend(
        [
            "",
            "## Findings",
            "",
            "The gain comes from orthogonal mixing itself: DCT-II, seeded Hadamard,",
            "and dense seeded QR all reduce reconstruction MSE substantially at the",
            "same code bytes on the real corpora. DCT or dense QR sometimes edges",
            "out Hadamard on one corpus/config, but no one basis wins everywhere.",
            "Permutations are mixed: even/odd pairing mostly ties identity, while the",
            "8x8 transpose helps structured pixels (digits) and some other rows but",
            "loses on many configs. Re-blocking alone is not a universal win.",
            "",
            "Decision: keep existing opt-in Hadamard as the shipped transform and do",
            "not add a new transform in this task. Hadamard already captures the",
            "orthogonal-mixing gain without storing a matrix or adding a SciPy/QR",
            "dependency. DCT/QR would require matching Python/Node/Rust transform",
            "contracts for only inconsistent marginal difference. The default lane",
            "and existing identity/Hadamard hashes stay unchanged.",
            "",
            "## Transform win/loss counts",
            "",
        ]
    )
    # Summarize transforms that beat identity in recall@10 or MSE on at least
    # one real corpus/config, and report aggregate sign counts.
    real_corpora = {"20newsgroups-lsa", "sklearn-digits", "repository-text-lsa"}
    totals = {}
    for corpus_name, configs in receipt["summary"].items():
        for config_name, entry in configs.items():
            for transform_name, delta in entry["transforms"].items():
                key = transform_name
                totals.setdefault(key, {"wins": 0, "losses": 0, "ties": 0, "real_wins": 0})
                score = delta["delta_recall_at_10"]
                if score > 1e-9:
                    totals[key]["wins"] += 1
                    if corpus_name in real_corpora:
                        totals[key]["real_wins"] += 1
                elif score < -1e-9:
                    totals[key]["losses"] += 1
                else:
                    totals[key]["ties"] += 1
    lines.extend(
        [
            "| transform | recall@10 wins | losses | ties | real-corpus wins |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
    )
    for transform_name in sorted(totals):
        item = totals[transform_name]
        lines.append(
            f"| {transform_name} | {item['wins']} | {item['losses']} | "
            f"{item['ties']} | {item['real_wins']} |"
        )
    lines.extend(
        [
            "",
            "Read the per-corpus/config deltas in the receipt before promoting any",
            "transform. A transform is kept opt-in only when it clears the lane",
            "promotion gates on more than one real corpus; noise-scale single-run",
            "gains do not change the default lane. This sweep uses one deterministic",
            "split per corpus; a promotion vote still needs its multi-seed gate.",
            "",
            "## Reproduce",
            "",
            "```bash",
            "PYTHONPATH=. python3 -m experiments.rotation_sweep",
            "PYTHONPATH=. python3 -m pytest -q tests/test_0_5_transforms.py",
            "```",
            "",
            "## Notes",
            "",
            "- Timings are from a shared VM and are comparative only.",
            "- `e8-q6r12-local` and `e8-q6r16-local` are probe rows, not a shipped codec.",
            "- Existing identity and Hadamard transform IDs, seeds, and hashes are unchanged.",
            "",
        ]
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--k", type=int, default=10)
    args = parser.parse_args()
    if args.k <= 0:
        raise SystemExit("k must be positive")
    receipt = run_sweep(quick=args.quick, k=args.k)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    _write_report(receipt, args.out, args.report)
    print(json.dumps({
        "out": str(args.out),
        "report": str(args.report),
        "elapsed_seconds": receipt["elapsed_seconds"],
        "results": len(receipt["results"]),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
