"""Guard the deterministic text holdout used by the transform gate."""

from __future__ import annotations

import numpy as np

from experiments.lane_text_corpus import embed_text, load_text_corpus, split_text


def test_text_corpus_is_large_enough_and_hashed():
    chunks, meta = load_text_corpus()
    assert len(chunks) >= 200
    assert meta["documents"] == len(chunks)
    assert meta["dim"] == 64
    assert len(meta["sha256"]) == 64
    assert all(len(chunk) >= 100 for chunk in chunks)


def test_text_split_is_deterministic_and_disjoint():
    chunks, _ = load_text_corpus()
    first = split_text(chunks, 400, 100, 7)
    second = split_text(chunks, 400, 100, 7)
    assert first == second
    assert len(first[0]) == 400
    assert len(first[1]) == 100
    assert not set(first[0]) & set(first[1])


def test_text_embedding_is_finite_and_normalized():
    chunks, _ = load_text_corpus()
    train_text, query_text = split_text(chunks, 200, 40, 11)
    query_text = [" ".join(text.split()[:40]) for text in query_text]
    train, queries = embed_text(train_text, query_text)
    assert train.shape == (200, 64)
    assert queries.shape == (40, 64)
    assert np.isfinite(train).all() and np.isfinite(queries).all()
    assert np.allclose(np.linalg.norm(train, axis=1), 1.0, atol=1e-9)
    assert np.allclose(np.linalg.norm(queries, axis=1), 1.0, atol=1e-9)
