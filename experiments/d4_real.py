"""Real-embedding benchmark: 20 Newsgroups LSA, D4 index, D4-PQ, packed codes.

Run: python -m experiments.d4_real
Writes labs/data/d4_real_report.json (committed for the site).
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from sklearn.datasets import fetch_20newsgroups, load_digits
from sklearn.decomposition import PCA, TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer

from experiments.d4_store import _brute_ms, _measure
from mycelium.store import (
    D4IVFPQIndex,
    D4Index,
    D4PQIndex,
    D4ProductQuantizer,
    PackedD4Codec,
    PackedD4PQIndex,
)

OUT = Path(__file__).resolve().parent.parent / "labs" / "data"


def load_embeddings(dim: int = 64, seed: int = 0):
    try:
        data = fetch_20newsgroups(
            subset="train", remove=("headers", "footers", "quotes")
        )
        vectorizer = TfidfVectorizer(
            max_features=20000, stop_words="english", min_df=2
        )
        matrix = vectorizer.fit_transform(data.data)
        svd = TruncatedSVD(n_components=dim, random_state=seed)
        embeddings = svd.fit_transform(matrix)
        norms = np.linalg.norm(embeddings, axis=1, keepdims=True)
        embeddings = embeddings / np.maximum(norms, 1e-12)
        return embeddings.astype(np.float64), {
            "source": "20newsgroups-lsa",
            "documents": int(len(data.data)),
            "dim": dim,
            "explained_variance": round(
                float(svd.explained_variance_ratio_.sum()), 4
            ),
        }
    except Exception as exc:  # offline fallback: real image data
        digits = load_digits()
        embeddings = digits.data.astype(np.float64)
        embeddings = (embeddings - embeddings.mean(axis=0)) / (
            embeddings.std(axis=0) + 1e-9
        )
        return embeddings, {
            "source": "digits",
            "documents": int(len(embeddings)),
            "dim": embeddings.shape[1],
            "fallback_reason": f"{type(exc).__name__}: {exc}",
        }


def main() -> None:
    seed = 7
    embeddings, meta = load_embeddings(64, seed=seed)
    rng = np.random.default_rng(seed)
    order = rng.permutation(len(embeddings))
    n_train = min(8000, len(embeddings) - 400)
    n_query = min(300, len(embeddings) - n_train)
    train = embeddings[order[:n_train]]
    queries = embeddings[order[n_train : n_train + n_query]]
    meta.update({"train": len(train), "queries": len(queries), "seed": seed})

    # 4D index on a PCA-4 projection of the real embeddings
    pca = PCA(n_components=4, random_state=seed).fit(train)
    train4 = pca.transform(train)
    query4 = pca.transform(queries)
    # Spread the projection over several lattice cells without changing the
    # ranking (a global center/scale is a similarity transform).
    center4 = train4.mean(axis=0)
    scale4 = float(train4.std()) or 1.0
    train4 = (train4 - center4) / scale4
    query4 = (query4 - center4) / scale4
    index4 = D4Index(probes=1.5).add(train4)
    four = {
        "n": len(train4),
        "brute_ms": _brute_ms(query4, train4),
        "explained_variance": round(float(pca.explained_variance_ratio_.sum()), 4),
    }
    for probes in (0.0, 1.5, 2.5):
        four[f"probes_{probes}"] = _measure(
            index4, query4, train4, probes=probes
        )

    # D4-PQ on the full 64D embeddings
    pq = D4ProductQuantizer(64, affine=True).fit(train)
    codes = [pq.encode(vector) for vector in train]
    mean_bits = round(
        float(np.mean([sum(int(k).bit_length() for k in c) for c in codes])), 1
    )
    index64 = D4PQIndex(64, candidates=300, affine=True).add(train)
    six = {
        "n": len(train),
        "dim": 64,
        "blocks": 16,
        "reconstruction_mse": round(pq.reconstruction_mse(train[:1000]), 4),
        "mean_code_bits": mean_bits,
        "compression_ratio": round(64 * 32 / mean_bits, 2),
        "brute_ms": _brute_ms(queries, train),
    }
    for cap in (100, 300):
        six[f"adc_{cap}"] = _measure(
            index64, queries, train, candidates=cap, mode="adc"
        )

    # Fixed-width packed codes at 6 and 8 bits per coordinate
    packed = {}
    for bits in (6, 8):
        codec = PackedD4Codec(64, bits=bits).fit(train)
        packed_index = (
            PackedD4PQIndex(64, bits=bits, candidates=300).fit(train).add(train)
        )
        packed[f"bits_{bits}"] = {
            "bytes_per_vector": codec.nbytes,
            "compression_ratio": round(codec.compression_ratio, 2),
            "reconstruction_mse": round(codec.reconstruction_mse(train[:1000]), 4),
            "adc_300": _measure(packed_index, queries, train, candidates=300),
            "packed_bytes_total": packed_index.packed_bytes,
        }

    ivf = D4IVFPQIndex(
        64, nlist=64, nprobe=8, candidates=300, affine=True, seed=seed
    )
    ivf.fit(train).add(train)
    ivf_report = {
        "n": len(train),
        "queries": len(queries),
        "nlist": 64,
        "candidates": 300,
        "brute_ms": six["brute_ms"],
    }
    for nprobe in (2, 4, 8, 16):
        ivf_report[f"nprobe_{nprobe}"] = _measure(
            ivf, queries, train, nprobe=nprobe, candidates=300
        )

    report = {
        "dataset": meta,
        "index_4d": four,
        "pq_64d": six,
        "packed_64d": packed,
        "ivf_64d": ivf_report,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "d4_real_report.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
