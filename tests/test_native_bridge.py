"""Optional native codec bridge: fallback, parity, and shadow checks."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from mycelium.portable import read_snapshot
from mycelium.store import native
from mycelium.store.packed import PackedE8Codec
from mycelium.store.codecs import codec_from_metadata

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "experiments/conformance/golden"
LANES = ("d4_6", "e8_6_5", "e8_7_5")


def _lane(name: str):
    manifest, codes, _ = read_snapshot(GOLDEN / f"{name}.mycs")
    corpus = json.loads((GOLDEN / "corpus.json").read_text(encoding="utf-8"))
    vectors = [np.asarray(vector, dtype=float) for vector in corpus["vectors"]]
    return codec_from_metadata(manifest), codes, vectors


def _per_code(codec, codes: bytes) -> list[bytes]:
    return [codes[index * codec.nbytes : (index + 1) * codec.nbytes] for index in range(6)]


@pytest.mark.parametrize("name", LANES)
def test_fallback_without_extension(monkeypatch, name):
    monkeypatch.setenv("MYCELIUM_NATIVE", "off")
    codec, codes, vectors = _lane(name)
    for vector, code in zip(vectors, _per_code(codec, codes)):
        assert codec.encode(vector) == code
        assert codec.decode(code).shape == (codec.dim,)
    assert codec.encode_batch(vectors) == _per_code(codec, codes)


def test_auto_falls_back_when_extension_is_missing(monkeypatch):
    monkeypatch.setattr(native, "_core", None)
    monkeypatch.setenv("MYCELIUM_NATIVE", "auto")
    codec, codes, vectors = _lane("e8_6_5")
    assert codec.encode(vectors[0]) == _per_code(codec, codes)[0]


def test_on_requires_extension(monkeypatch):
    monkeypatch.setattr(native, "_core", None)
    monkeypatch.setenv("MYCELIUM_NATIVE", "on")
    codec, _, vectors = _lane("d4_6")
    with pytest.raises(RuntimeError, match="mycelium_core"):
        codec.encode(vectors[0])


@pytest.mark.skipif(not native.available(), reason="native extension not built")
@pytest.mark.parametrize("name", LANES)
def test_native_matches_python(monkeypatch, name):
    monkeypatch.setenv("MYCELIUM_NATIVE", "off")
    python_codec, codes, vectors = _lane(name)
    expected_codes = _per_code(python_codec, codes)
    expected_vectors = [python_codec.decode(code) for code in expected_codes]

    monkeypatch.setenv("MYCELIUM_NATIVE", "on")
    native_codec, _, _ = _lane(name)
    for vector, code, decoded in zip(vectors, expected_codes, expected_vectors):
        assert native_codec.encode(vector) == code
        assert np.array_equal(native_codec.decode(code), decoded)
    assert native_codec.encode_batch(vectors) == expected_codes
    assert np.array_equal(native_codec.decode_batch(expected_codes), np.asarray(expected_vectors))


@pytest.mark.skipif(not native.available(), reason="native extension not built")
@pytest.mark.parametrize("name", LANES)
def test_shadow_matches_python(monkeypatch, name):
    monkeypatch.setenv("MYCELIUM_NATIVE", "off")
    python_codec, codes, vectors = _lane(name)
    expected = _per_code(python_codec, codes)
    expected_decoded = python_codec.decode_batch(expected)
    monkeypatch.setenv("MYCELIUM_NATIVE", "shadow")
    codec, _, _ = _lane(name)
    assert codec.encode_batch(vectors) == expected
    assert np.array_equal(codec.decode_batch(expected), expected_decoded)


@pytest.mark.parametrize("name", LANES)
def test_empty_batch(name):
    codec, _, _ = _lane(name)
    assert codec.encode_batch([]) == []
    assert codec.decode_batch([]).shape == (0, codec.dim)


@pytest.mark.skipif(not native.available(), reason="native extension not built")
def test_native_base_e8_matches_python(monkeypatch):
    rng = np.random.default_rng(12)
    vectors = rng.normal(size=(64, 64))
    monkeypatch.setenv("MYCELIUM_NATIVE", "off")
    python_codec = PackedE8Codec(64, 6).fit(vectors)
    expected_codes = python_codec.encode_batch(vectors)
    expected_vectors = python_codec.decode_batch(expected_codes)

    monkeypatch.setenv("MYCELIUM_NATIVE", "on")
    native_codec = PackedE8Codec(64, 6).fit(vectors)
    assert native_codec.encode_batch(vectors) == expected_codes
    assert np.array_equal(native_codec.decode_batch(expected_codes), expected_vectors)
    assert native_codec.encode_batch([]) == []
    assert native_codec.decode_batch([]).shape == (0, 64)


@pytest.mark.skipif(not native.available(), reason="native extension not built")
def test_native_l2_matches_numpy(monkeypatch):
    monkeypatch.setenv("MYCELIUM_NATIVE", "on")
    rng = np.random.default_rng(7)
    matrix = rng.normal(size=(100, 8))
    query = rng.normal(size=8)
    ids, distances = native.nearest_l2(matrix, query, 5)
    expected = np.sum((matrix - query) ** 2, axis=1)
    order = np.argsort(expected)[:5]
    assert ids == order.tolist()
    assert np.allclose(distances, expected[order], rtol=0, atol=1e-12)
    assert len(native.nearest_l2(matrix, query, 1000)[0]) == len(matrix)
    assert native.nearest_l2(np.empty((0, 8)), query, 5) == ([], [])


@pytest.mark.skipif(
    not native.available() or not hasattr(native._core, "nearest_l2_f32"),
    reason="native float32 scan not built",
)
def test_native_l2_f32_matches_numpy(monkeypatch):
    monkeypatch.setenv("MYCELIUM_NATIVE", "on")
    rng = np.random.default_rng(17)
    matrix = rng.normal(size=(100, 8)).astype(np.float32)
    query = rng.normal(size=8).astype(np.float32)
    ids, distances = native.nearest_l2(matrix, query, 5)
    expected = np.sum(
        (matrix.astype(np.float64) - query.astype(np.float64)) ** 2, axis=1
    )
    order = np.argsort(expected)[:5]
    assert ids == order.tolist()
    assert np.allclose(distances, expected[order], rtol=1e-5, atol=1e-5)


@pytest.mark.skipif(
    not native.available() or not hasattr(native._core, "nearest_l2_subset_f32"),
    reason="native float32 subset scan not built",
)
def test_native_l2_subset_matches_numpy(monkeypatch):
    monkeypatch.setenv("MYCELIUM_NATIVE", "on")
    rng = np.random.default_rng(18)
    matrix = rng.normal(size=(100, 8)).astype(np.float32)
    query = rng.normal(size=8).astype(np.float32)
    subset = np.array([3, 17, 42, 99], dtype=np.int64)
    positions, distances = native.nearest_l2_subset(matrix, subset, query, 2)
    expected = np.sum(
        (matrix[subset].astype(np.float64) - query.astype(np.float64)) ** 2, axis=1
    )
    order = np.argsort(expected)[:2]
    assert positions == order.tolist()
    assert np.allclose(distances, expected[order], rtol=1e-5, atol=1e-5)


def test_native_l2_subset_respects_mode(monkeypatch):
    monkeypatch.setenv("MYCELIUM_NATIVE", "off")
    assert native.nearest_l2_subset(np.zeros((2, 4), dtype=np.float32), [0], np.zeros(4), 1) is None


def test_native_l2_respects_mode(monkeypatch):
    monkeypatch.setenv("MYCELIUM_NATIVE", "off")
    assert native.nearest_l2(np.zeros((2, 4)), np.zeros(4), 1) is None
    monkeypatch.setenv("MYCELIUM_NATIVE", "shadow")
    assert native.nearest_l2(np.zeros((2, 4)), np.zeros(4), 1) is None


@pytest.mark.skipif(not native.available(), reason="native extension not built")
def test_native_l2_rejects_width_mismatch(monkeypatch):
    monkeypatch.setenv("MYCELIUM_NATIVE", "on")
    with pytest.raises(ValueError, match="width"):
        native.nearest_l2(np.zeros((2, 4)), np.zeros(3), 1)


def test_unknown_mode_is_rejected(monkeypatch):
    monkeypatch.setenv("MYCELIUM_NATIVE", "shdaow")
    with pytest.raises(ValueError, match="unknown MYCELIUM_NATIVE mode"):
        native.mode()


def test_check_rejects_encode_drift():
    with pytest.raises(RuntimeError, match="encode mismatch"):
        native.check("encode", b"a", b"b")


def test_check_rejects_float_bit_drift():
    with pytest.raises(RuntimeError, match="decode mismatch"):
        native.check("decode", [1.0], [np.nextafter(1.0, 2.0)])
