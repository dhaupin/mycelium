"""T54: run the storage-succession transitions on real embeddings.

The synthetic proof (``experiments.succession_proof``) uses seeded Gaussian
vectors. This experiment repeats the same transitions on two real corpora:

* sklearn's bundled ``load_digits`` (no network), standardized per coordinate;
* 20 Newsgroups TF-IDF + LSA at 64 dimensions, when the dataset is cached.

It reuses ``mycelium.store.succession`` for generation writes, migration,
evidence, policy selection, and portable export. The report records key and
payload exactness, reconstruction error, search recall, bytes, rollback,
post-migration mutation, and truncation/tamper rejection.

Run: python -m experiments.succession_real
"""

from __future__ import annotations

import argparse
import json
import platform
import shutil
from pathlib import Path

import numpy as np

from mycelium.db import MyceliumDB
from mycelium.store.succession import (
    Evidence,
    Generation,
    SuccessionPolicy,
    choose_least_volatile,
    corpus_fingerprint,
    export_portable,
    migrate,
    recall_at_k,
    verify_generation,
    verify_portable,
    write_generation,
)

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = "mycelium-succession-real@1"

EXACT = Generation("exact-flat", compact=False)
D4 = Generation("d4-6", compact=True, codec="packed-d4", base_bits=6)
E8 = Generation("e8-6-5", compact=True, codec="packed-residual-e8", base_bits=6, residual_bits=5)
E8_CHAINED = Generation(
    "e8-6-5-chained", compact=True, codec="packed-residual-e8", base_bits=6, residual_bits=5
)
SHARDED = Generation(
    "e8-4-shard", compact=True, codec="packed-residual-e8", base_bits=6, residual_bits=5, shards=4
)
SHARDED_PORTABLE = Generation(
    "portable-e8-sharded",
    compact=True,
    codec="packed-residual-e8",
    base_bits=6,
    residual_bits=5,
    shards=4,
)

LIMITATIONS = [
    "one local writer, local readers; no multi-writer, distributed, or online migration claim",
    "the source generation is kept intact, so rollback is a pointer change, not an online migration",
    "D4 and E8 are fixed-width lossy codecs; only the exact generation claims byte equality",
    "preprocessing (standardization or LSA) is fitted on the corpus split, not on a production stream",
    "20 Newsgroups is an optional download; the committed report was produced from the local cache",
    "snapshot byte counts vary by a few bytes per run because each snapshot embeds a creation timestamp",
    "recall@10 is tie-sensitive on small or duplicate-heavy corpora; the reported runs use 1500 records",
]


def _split_indices(total: int, count: int, queries: int, extras: int, seed: int):
    need = count + queries + extras
    if need > total:
        raise ValueError(f"asked for {need} rows from a {total}-row dataset")
    order = np.random.default_rng(seed).permutation(total)
    return (
        order[:count],
        order[count : count + queries],
        order[count + queries : count + queries + extras],
    )


def _digits_payload(key: str, label: int, index: int) -> dict:
    return {"id": key, "label": int(label), "text": f"digit {int(label)} sample {int(index)}"}


def load_digits_corpus(
    count: int = 1500,
    queries: int | None = None,
    extras: int | None = None,
    seed: int = 7,
) -> dict:
    """Standardized 8x8 digit pixels; sklearn ships the data, so no network."""
    from sklearn.datasets import load_digits

    digits = load_digits()
    raw = digits.data.astype(np.float64)
    labels = digits.target.astype(int)
    queries = queries or min(100, max(8, count // 10))
    extras = extras or min(64, max(4, count // 20))
    corpus_idx, query_idx, extra_idx = _split_indices(len(raw), count, queries, extras, seed)

    mean = raw[corpus_idx].mean(axis=0)
    std = raw[corpus_idx].std(axis=0)

    def standardize(rows: np.ndarray) -> np.ndarray:
        return ((rows - mean) / np.maximum(std, 1e-9)).astype(np.float32)

    keys = [f"digit-{int(index):04d}" for index in corpus_idx]
    extra_keys = [f"digit-extra-{int(index):04d}" for index in extra_idx]
    return {
        "name": "digits",
        "source": "sklearn.datasets.load_digits (bundled; no network)",
        "seed": seed,
        "dim": int(raw.shape[1]),
        "keys": keys,
        "vectors": standardize(raw[corpus_idx]),
        "payloads": [
            _digits_payload(key, labels[index], index) for key, index in zip(keys, corpus_idx)
        ],
        "queries": standardize(raw[query_idx]),
        "extra_keys": extra_keys,
        "extra_vectors": standardize(raw[extra_idx]),
        "extra_payloads": [
            _digits_payload(key, labels[index], index)
            for key, index in zip(extra_keys, extra_idx)
        ],
        "meta": {
            "total_rows": int(len(raw)),
            "preprocessing": "per-coordinate standardization fitted on the corpus split",
            "label_counts": {
                str(label): int((labels[corpus_idx] == label).sum()) for label in sorted(set(labels))
            },
        },
    }


def _news_payload(key: str, label: str, text: str) -> dict:
    return {"id": key, "label": label, "text": " ".join(text.split())[:80]}


def load_news_corpus(
    count: int = 1500,
    queries: int | None = None,
    extras: int | None = None,
    seed: int = 7,
    dim: int = 64,
    fetch: bool = False,
) -> dict:
    """20 Newsgroups -> TF-IDF -> TruncatedSVD -> L2-normalized 64D vectors."""
    from sklearn.datasets import fetch_20newsgroups
    from sklearn.decomposition import TruncatedSVD
    from sklearn.feature_extraction.text import TfidfVectorizer

    data = fetch_20newsgroups(
        subset="train",
        download_if_missing=fetch,
        remove=("headers", "footers", "quotes"),
    )
    queries = queries or min(60, max(8, count // 10))
    extras = extras or min(40, max(4, count // 20))
    corpus_idx, query_idx, extra_idx = _split_indices(len(data.data), count, queries, extras, seed)

    vectorizer = TfidfVectorizer(max_features=20000, stop_words="english", min_df=2)
    matrix = vectorizer.fit_transform([data.data[index] for index in corpus_idx])
    svd = TruncatedSVD(n_components=dim, random_state=seed)
    fitted = svd.fit_transform(matrix)

    def embed(vectors) -> np.ndarray:
        array = np.asarray(vectors, dtype=np.float64)
        return (array / np.maximum(np.linalg.norm(array, axis=1, keepdims=True), 1e-12)).astype(
            np.float32
        )

    corpus_vectors = embed(fitted)
    query_vectors = embed(svd.transform(vectorizer.transform([data.data[i] for i in query_idx])))
    extra_vectors = embed(svd.transform(vectorizer.transform([data.data[i] for i in extra_idx])))

    keys = [f"news-{int(index):05d}" for index in corpus_idx]
    extra_keys = [f"news-extra-{int(index):05d}" for index in extra_idx]

    def payload(key: str, index: int) -> dict:
        return _news_payload(key, data.target_names[data.target[index]], data.data[index])

    return {
        "name": "20newsgroups-lsa",
        "source": "sklearn.datasets.fetch_20newsgroups + TF-IDF + TruncatedSVD",
        "seed": seed,
        "dim": int(dim),
        "keys": keys,
        "vectors": corpus_vectors,
        "payloads": [payload(key, index) for key, index in zip(keys, corpus_idx)],
        "queries": query_vectors,
        "extra_keys": extra_keys,
        "extra_vectors": extra_vectors,
        "extra_payloads": [payload(key, index) for key, index in zip(extra_keys, extra_idx)],
        "meta": {
            "total_rows": int(len(data.data)),
            "vocabulary": int(len(vectorizer.vocabulary_)),
            "explained_variance": round(float(svd.explained_variance_ratio_.sum()), 6),
            "preprocessing": "TF-IDF vocabulary and SVD basis fitted on the corpus split only",
        },
    }


def _check(name: str, ok: bool, detail) -> dict:
    return {"name": name, "ok": bool(ok), "detail": detail}


def _rejects(callable_) -> tuple[bool, str]:
    try:
        callable_()
    except Exception as error:  # noqa: BLE001 - any rejection is evidence
        return True, f"{type(error).__name__}: {error}"
    return False, "accepted corrupted input"


def _row(evidence: Evidence, reference: dict, energy: float, peak: float) -> dict:
    row = evidence.as_dict()
    row["keys_exact"] = evidence.keys_sha256 == reference["keys_sha256"]
    row["payloads_exact"] = evidence.payloads_sha256 == reference["payloads_sha256"]
    row["relative_mse"] = round(evidence.vector_mse / energy, 8) if energy else 0.0
    row["relative_max_error"] = round(evidence.max_abs_error / peak, 8) if peak else 0.0
    return row


def _policy_candidates(current: Generation, candidates, evidence, policy) -> list[dict]:
    rows = []
    for candidate in candidates:
        result = evidence[candidate.name]
        changes = current.changes(candidate)
        rejected = []
        if len(changes) > policy.max_changes:
            rejected.append("too many changed fields")
        if result.vector_mse > policy.max_mse:
            rejected.append("mse above budget")
        if result.recall_at_k < policy.min_recall:
            rejected.append("recall below floor")
        rows.append(
            {
                "generation": candidate.name,
                "changed_fields": list(changes),
                "vector_mse": round(result.vector_mse, 8),
                "recall_at_k": round(result.recall_at_k, 6),
                "eligible": not rejected,
                "rejected": rejected,
            }
        )
    return rows


def _sharded_portable_evidence(directory: Path, generation: Generation, keys, vectors, payloads, queries, k):
    files = sorted(Path(directory).glob("shard-*.mycs"))
    merged: dict[str, tuple] = {}
    for path in files:
        with MyceliumDB.open_portable(path) as db:
            for key in db.keys():
                merged[key] = db.get(key)
    if set(merged) != set(keys):
        raise AssertionError("portable shard key set changed")
    decoded = np.asarray([merged[key][0] for key in keys], dtype=float)
    if [merged[key][1] for key in keys] != list(payloads):
        raise AssertionError("portable shard payloads changed")
    array = np.asarray(vectors, dtype=np.float32)
    errors = decoded - array
    fingerprint = corpus_fingerprint(keys, decoded, payloads)
    total_bytes = sum(path.stat().st_size for path in files)
    manifest = Path(directory) / "manifest.json"
    if manifest.exists():
        total_bytes += manifest.stat().st_size
    evidence = Evidence(
        generation=generation,
        count=len(merged),
        keys_sha256=fingerprint["keys_sha256"],
        payloads_sha256=fingerprint["payloads_sha256"],
        vectors_sha256=fingerprint["vectors_sha256"],
        vector_mse=float(np.mean(np.sum(errors**2, axis=1))),
        max_abs_error=float(np.max(np.abs(errors))),
        recall_at_k=recall_at_k(merged, array, keys, queries, k),
        bytes=total_bytes,
    )
    return evidence, files


def run_dataset(
    corpus: dict,
    root,
    policy: SuccessionPolicy = SuccessionPolicy(),
    k: int = 10,
) -> dict:
    name = corpus["name"]
    work = Path(root) / name
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)

    keys = corpus["keys"]
    vectors = np.asarray(corpus["vectors"], dtype=np.float32)
    payloads = corpus["payloads"]
    queries = np.asarray(corpus["queries"], dtype=np.float32)
    dim = int(corpus["dim"])
    if vectors.shape[1] != dim:
        raise ValueError(f"{name} declares dim {dim} but vectors have {vectors.shape[1]}")
    original = corpus_fingerprint(keys, vectors, payloads)
    energy = float(np.mean(np.sum(np.asarray(vectors, dtype=float) ** 2, axis=1)))
    peak = float(np.max(np.abs(np.asarray(vectors, dtype=float))))

    exact_path = write_generation(work / "exact.myc", EXACT, keys, vectors, payloads)
    exact_evidence = verify_generation(exact_path, EXACT, keys, vectors, payloads, queries, k)

    d4_path = migrate(exact_path, EXACT, work / "d4.myc", D4, dim)
    d4_evidence = verify_generation(d4_path, D4, keys, vectors, payloads, queries, k)

    e8_path = migrate(exact_path, EXACT, work / "e8.myc", E8, dim)
    e8_evidence = verify_generation(e8_path, E8, keys, vectors, payloads, queries, k)

    chained_path = migrate(d4_path, D4, work / "e8-chained.myc", E8_CHAINED, dim)
    chained_evidence = verify_generation(
        chained_path, E8_CHAINED, keys, vectors, payloads, queries, k
    )

    shard_path = migrate(e8_path, E8, work / "e8-shards", SHARDED, dim)
    shard_evidence = verify_generation(shard_path, SHARDED, keys, vectors, payloads, queries, k)

    portable_path = work / "e8.mycs"
    portable_meta = export_portable(e8_path, E8, portable_path, dim)
    portable_evidence = verify_portable(portable_path, keys, vectors, payloads, queries, k)

    shard_portable_dir = work / "e8-shards-portable"
    shard_portable_meta = export_portable(shard_path, SHARDED, shard_portable_dir, dim)
    shard_portable_evidence, shard_files = _sharded_portable_evidence(
        shard_portable_dir, SHARDED_PORTABLE, keys, vectors, payloads, queries, k
    )
    shard_magic = all(path.read_bytes().startswith(b"MYCS3\n") for path in shard_files)

    rollback_evidence = verify_generation(exact_path, EXACT, keys, vectors, payloads, queries, k)
    rollback_exact = (
        rollback_evidence.keys_sha256 == original["keys_sha256"]
        and rollback_evidence.payloads_sha256 == original["payloads_sha256"]
        and rollback_evidence.vectors_sha256 == original["vectors_sha256"]
        and rollback_evidence.vector_mse == 0.0
    )

    dynamic_path = migrate(e8_path, E8, work / "e8-dynamic.myc", E8, dim)
    added_keys = list(corpus["extra_keys"][:16])
    added_vectors = np.asarray(corpus["extra_vectors"][: len(added_keys)], dtype=np.float32)
    added_payloads = list(corpus["extra_payloads"][: len(added_keys)])
    deleted_keys = set(keys[:8])
    with MyceliumDB.open(dynamic_path, dim=dim) as db:
        db.put_many(added_keys, added_vectors, added_payloads)
        for key in sorted(deleted_keys):
            db.delete(key)
    kept = [index for index, key in enumerate(keys) if key not in deleted_keys]
    dynamic_keys = [keys[index] for index in kept] + added_keys
    dynamic_vectors = np.concatenate([vectors[kept], added_vectors])
    dynamic_payloads = [payloads[index] for index in kept] + added_payloads
    dynamic_reference = corpus_fingerprint(dynamic_keys, dynamic_vectors, dynamic_payloads)
    dynamic_evidence = verify_generation(
        dynamic_path, E8, dynamic_keys, dynamic_vectors, dynamic_payloads, queries, k
    )

    truncated = work / "truncated.myc"
    truncated.write_bytes(exact_path.read_bytes()[:-100])
    truncated_ok, truncated_detail = _rejects(lambda: MyceliumDB.open(truncated, readonly=True))

    tampered = work / "tampered.mycs"
    body = bytearray(portable_path.read_bytes())
    body[-1] ^= 0x01
    tampered.write_bytes(bytes(body))
    tampered_ok, tampered_detail = _rejects(lambda: MyceliumDB.open_portable(tampered))

    generations = [
        _row(exact_evidence, original, energy, peak),
        _row(d4_evidence, original, energy, peak),
        _row(e8_evidence, original, energy, peak),
        _row(chained_evidence, original, energy, peak),
        _row(shard_evidence, original, energy, peak),
        _row(portable_evidence, original, energy, peak),
        _row(shard_portable_evidence, original, energy, peak),
    ]
    dynamic_row = _row(dynamic_evidence, dynamic_reference, energy, peak)

    evidence = {
        item.generation.name: item
        for item in (d4_evidence, e8_evidence, shard_evidence)
    }
    selected = choose_least_volatile(EXACT, [D4, E8, SHARDED], evidence, policy)
    candidates = _policy_candidates(EXACT, [D4, E8, SHARDED], evidence, policy)

    def row(name: str) -> dict:
        return next(item for item in generations if item["generation"] == name)

    checks = [
        _check(
            "exact generation is byte-exact",
            exact_evidence.vector_mse == 0.0
            and exact_evidence.vectors_sha256 == original["vectors_sha256"],
            row("exact-flat"),
        ),
        _check(
            "d4 keeps keys and payloads; loss is measured",
            row("d4-6")["keys_exact"]
            and row("d4-6")["payloads_exact"]
            and d4_evidence.vector_mse > 0.0
            and d4_evidence.recall_at_k >= 0.5,
            row("d4-6"),
        ),
        _check(
            "e8 keys and payloads exact, near-lossless",
            row("e8-6-5")["keys_exact"]
            and row("e8-6-5")["payloads_exact"]
            and row("e8-6-5")["relative_mse"] <= 1e-3
            and e8_evidence.recall_at_k >= 0.95,
            row("e8-6-5"),
        ),
        _check(
            "chained d4 -> e8 keeps the d4 loss without corruption",
            row("e8-6-5-chained")["keys_exact"]
            and row("e8-6-5-chained")["payloads_exact"]
            and 0.5 * d4_evidence.vector_mse
            <= chained_evidence.vector_mse
            <= 2.0 * d4_evidence.vector_mse
            and chained_evidence.recall_at_k >= 0.5,
            row("e8-6-5-chained"),
        ),
        _check(
            "4-shard succession preserves the corpus",
            row("e8-4-shard")["keys_exact"]
            and row("e8-4-shard")["payloads_exact"]
            and row("e8-4-shard")["relative_mse"] <= 1e-3
            and shard_evidence.recall_at_k >= 0.5,
            row("e8-4-shard"),
        ),
        _check(
            "portable succession",
            row("portable-e8")["keys_exact"]
            and row("portable-e8")["payloads_exact"]
            and row("portable-e8")["relative_mse"] <= 1e-3
            and portable_evidence.recall_at_k >= 0.95,
            row("portable-e8"),
        ),
        _check(
            "sharded portable reads back exactly",
            len(shard_files) == SHARDED.shards
            and shard_magic
            and shard_portable_evidence.count == len(keys)
            and row("portable-e8-sharded")["keys_exact"]
            and row("portable-e8-sharded")["payloads_exact"]
            and shard_portable_evidence.recall_at_k >= 0.5,
            {
                "files": len(shard_files),
                "magic": shard_magic,
                "shard_counts": [item["count"] for item in shard_portable_meta["shards"]],
                "evidence": row("portable-e8-sharded"),
            },
        ),
        _check("rollback to the exact generation", rollback_exact, row("exact-flat")),
        _check(
            "post-succession mutation",
            dynamic_evidence.count == len(dynamic_keys)
            and dynamic_row["keys_exact"]
            and dynamic_row["payloads_exact"]
            and dynamic_evidence.recall_at_k >= 0.9,
            dynamic_row,
        ),
        _check("truncation rejected", truncated_ok, truncated_detail),
        _check("portable tamper rejected", tampered_ok, tampered_detail),
        _check(
            "least-volatile policy selects e8",
            selected.name == E8.name,
            candidates,
        ),
    ]

    return {
        "name": name,
        "status": "proven" if all(item["ok"] for item in checks) else "failed",
        "source": corpus["source"],
        "seed": corpus["seed"],
        "dim": dim,
        "counts": {
            "corpus": len(keys),
            "queries": int(len(queries)),
            "extra": len(corpus["extra_keys"]),
            "added": len(added_keys),
            "deleted": len(deleted_keys),
        },
        "dataset": {"count": len(keys), "dim": dim, **original},
        "energy": round(energy, 8),
        "peak": round(peak, 8),
        "meta": corpus["meta"],
        "generations": generations,
        "portable": {
            "format": portable_meta["format"],
            "code_nbytes": portable_meta["code_nbytes"],
            "checksum": portable_meta["checksum"],
            "bytes": portable_evidence.bytes,
        },
        "sharded_portable": {
            "shard_count": int(shard_portable_meta["shard_count"]),
            "shard_counts": [item["count"] for item in shard_portable_meta["shards"]],
            "magic": shard_magic,
            "bytes": shard_portable_evidence.bytes,
        },
        "dynamic": dynamic_row,
        "rollback": row("exact-flat"),
        "policy": {
            "max_mse": policy.max_mse,
            "min_recall": policy.min_recall,
            "max_changes": policy.max_changes,
            "selected": selected.name,
            "rejected": [item["generation"] for item in candidates if not item["eligible"]],
            "candidates": candidates,
        },
        "checks": checks,
    }


def run_succession_real(
    root,
    datasets=("digits", "20news"),
    seed: int = 7,
    digits_count: int = 1500,
    news_count: int = 1500,
    fetch_news: bool = False,
    policy: SuccessionPolicy = SuccessionPolicy(),
    k: int = 10,
) -> dict:
    root = Path(root)
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)

    report = {
        "schema": SCHEMA,
        "status": "proven",
        "policy": {
            "max_mse": policy.max_mse,
            "min_recall": policy.min_recall,
            "max_changes": policy.max_changes,
        },
        "environment": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "scikit_learn": _sklearn_version(),
        },
        "datasets": [],
        "skipped": [],
        "limitations": LIMITATIONS,
    }

    loaders = {
        "digits": lambda: load_digits_corpus(count=digits_count, seed=seed),
        "20news": lambda: load_news_corpus(count=news_count, seed=seed, fetch=fetch_news),
    }
    for name in datasets:
        if name not in loaders:
            raise ValueError(f"unknown dataset: {name}")
        try:
            corpus = loaders[name]()
        except Exception as error:  # noqa: BLE001 - a missing optional corpus is reported
            report["skipped"].append(
                {"name": name, "reason": f"{type(error).__name__}: {error}"}
            )
            continue
        report["datasets"].append(run_dataset(corpus, root, policy, k))

    statuses = [item["status"] for item in report["datasets"]]
    if "failed" in statuses or not statuses:
        report["status"] = "failed"
    elif report["skipped"]:
        report["status"] = "partial"
    return report


def _sklearn_version() -> str:
    try:
        import sklearn

        return sklearn.__version__
    except Exception:  # noqa: BLE001 - the digits loader already reports a missing sklearn
        return "unavailable"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=str(ROOT / "labs/data/succession_real"))
    parser.add_argument(
        "--output", default=str(ROOT / "labs/data/succession_real_report.json")
    )
    parser.add_argument("--datasets", default="digits,20news")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--digits-count", type=int, default=1500)
    parser.add_argument("--news-count", type=int, default=1500)
    parser.add_argument(
        "--fetch-news",
        action="store_true",
        help="allow the 20 Newsgroups download; default uses the local sklearn cache only",
    )
    args = parser.parse_args()

    report = run_succession_real(
        args.root,
        datasets=[name.strip() for name in args.datasets.split(",") if name.strip()],
        seed=args.seed,
        digits_count=args.digits_count,
        news_count=args.news_count,
        fetch_news=args.fetch_news,
    )
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    print(f"succession-real: {report['status']} ({output})")
    for dataset in report["datasets"]:
        print(f"  {dataset['name']}: {dataset['status']} ({dataset['counts']['corpus']} records)")
        for check in dataset["checks"]:
            print(f"    {'PASS' if check['ok'] else 'FAIL'} {check['name']}")
    for skipped in report["skipped"]:
        print(f"  skipped {skipped['name']}: {skipped['reason']}")


if __name__ == "__main__":
    main()
