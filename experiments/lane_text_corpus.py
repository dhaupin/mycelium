"""Deterministic text-embedding holdout for lane transforms.

The corpus is the repository's own prose, chunked into paragraphs. The
embedding is LSA: TF-IDF over word unigrams and bigrams, then a 64D truncated
SVD. It is not a neural embedding, but it is real text with real vocabulary
sparsity and anisotropy, which the synthetic Gaussian corpus cannot provide.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
DIM = 64
MIN_CHARS = 220
MAX_CHARS = 900


def _source_paths() -> list[Path]:
    paths = [ROOT / "README.md", ROOT / "GOVERNANCE.md", ROOT / "LEGAL.md"]
    for directory in (ROOT / "docs", ROOT / "labs"):
        paths.extend(sorted(directory.glob("*.md")))
    return [path for path in paths if path.is_file()]


def _clean(text: str) -> str:
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"^\s{0,3}#{1,6}\s*", "", text, flags=re.M)
    text = re.sub(r"^\s*[-*+]\s+", "", text, flags=re.M)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def load_text_corpus() -> tuple[list[str], dict]:
    chunks: list[str] = []
    seen: set[str] = set()
    for path in _source_paths():
        raw = path.read_text(encoding="utf-8")
        paragraphs = [part.strip() for part in re.split(r"\n\s*\n", raw)]
        buffer: list[str] = []
        for paragraph in paragraphs:
            cleaned = _clean(paragraph)
            if not cleaned:
                continue
            buffer.append(cleaned)
            joined = " ".join(buffer)
            if len(joined) >= MIN_CHARS:
                if len(joined) > MAX_CHARS:
                    joined = joined[:MAX_CHARS].rsplit(" ", 1)[0]
                digest = hashlib.sha256(joined.encode("utf-8")).hexdigest()
                if digest not in seen:
                    seen.add(digest)
                    chunks.append(joined)
                buffer = []
        if buffer:
            joined = " ".join(buffer)
            if len(joined) >= MIN_CHARS:
                digest = hashlib.sha256(joined.encode("utf-8")).hexdigest()
                if digest not in seen:
                    seen.add(digest)
                    chunks.append(joined)
    if len(chunks) < 200:
        raise ValueError(f"text corpus is too small: {len(chunks)} chunks")
    digest = hashlib.sha256("\n".join(chunks).encode("utf-8")).hexdigest()
    return chunks, {
        "source": "repository-markdown",
        "documents": len(chunks),
        "dim": DIM,
        "modality": "text-lsa",
        "sha256": digest,
        "files": len(_source_paths()),
    }


def split_text(
    chunks: list[str], train_size: int = 900, queries: int = 300, seed: int = 7
) -> tuple[list[str], list[str]]:
    order = np.random.default_rng(seed).permutation(len(chunks))
    n_train = min(train_size, len(chunks) - queries)
    if n_train <= 0 or len(chunks) - n_train <= 0:
        raise ValueError("text corpus is too small for the requested split")
    return (
        [chunks[index] for index in order[:n_train]],
        [chunks[index] for index in order[n_train : n_train + queries]],
    )


def embed_text(
    train_texts: list[str], query_texts: list[str], dim: int = DIM
) -> tuple[np.ndarray, np.ndarray]:
    from sklearn.decomposition import TruncatedSVD
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.preprocessing import normalize

    vectorizer = TfidfVectorizer(
        ngram_range=(1, 2),
        min_df=2,
        max_features=20000,
        sublinear_tf=True,
        stop_words="english",
    )
    train_tfidf = vectorizer.fit_transform(train_texts)
    query_tfidf = vectorizer.transform(query_texts)
    components = min(dim, train_tfidf.shape[0] - 1, train_tfidf.shape[1] - 1)
    if components < 2:
        raise ValueError("text corpus has too few features for an SVD embedding")
    svd = TruncatedSVD(n_components=components, random_state=7)
    train = svd.fit_transform(train_tfidf)
    queries = svd.transform(query_tfidf)
    if components < dim:
        train = np.pad(train, ((0, 0), (0, dim - components)))
        queries = np.pad(queries, ((0, 0), (0, dim - components)))
    train = normalize(train)
    queries = normalize(queries)
    _unit_rows(train_texts, train)
    _unit_rows(query_texts, queries)
    return train, queries


def _unit_rows(texts: list[str], rows: np.ndarray) -> None:
    """A text with no in-vocabulary terms embeds to zero; cosine needs one.

    Replace such a row with a deterministic unit direction derived from the
    text's own digest, so the embedding contract (unit length) holds for every
    input instead of depending on the current TF-IDF vocabulary.
    """
    for index, row in enumerate(rows):
        if row.any():
            continue
        digest = hashlib.blake2b(
            texts[index].encode("utf-8"), digest_size=8
        ).digest()
        rng = np.random.default_rng(int.from_bytes(digest, "big"))
        direction = rng.standard_normal(len(row))
        rows[index] = direction / np.linalg.norm(direction)
