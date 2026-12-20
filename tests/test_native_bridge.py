"""Optional native codec bridge: fallback, parity, and shadow checks."""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pytest

from mycelium.portable import read_snapshot
from mycelium.store import native
from mycelium.store.codec_hp import (
    PackedResidualE8HPCodec,
    PackedResidualE8LatticeCodec,
)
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
@pytest.mark.parametrize(
    "filename,codec_cls",
    [
        ("packed_residual_e8_hp.json", PackedResidualE8HPCodec),
        ("packed_residual_e8_e8.json", PackedResidualE8LatticeCodec),
    ],
)
def test_native_high_precision_codec_matches_golden(monkeypatch, filename, codec_cls):
    golden = json.loads(
        (ROOT / "labs/data/codec_golden" / filename).read_text(encoding="utf-8")
    )
    for case in golden["cases"]:
        manifest = dict(case["manifest"])
        vectors = [np.asarray(vector, dtype=float) for vector in case["vectors"]]
        expected = [bytes.fromhex(code) for code in case["codes_hex"]]

        monkeypatch.setenv("MYCELIUM_NATIVE", "off")
        python_codec = codec_from_metadata(manifest)
        assert python_codec.encode_batch(vectors) == expected
        python_decoded = python_codec.decode_batch(expected)

        monkeypatch.setenv("MYCELIUM_NATIVE", "on")
        native_codec = codec_from_metadata(manifest)
        assert native_codec.encode_batch(vectors) == expected
        assert np.array_equal(native_codec.decode_batch(expected), python_decoded)
        for vector, code, decoded in zip(vectors, expected, python_decoded):
            assert native_codec.encode(vector) == code
            assert np.array_equal(native_codec.decode(code), decoded)

        monkeypatch.setenv("MYCELIUM_NATIVE", "shadow")
        shadow_codec = codec_from_metadata(manifest)
        assert shadow_codec.encode_batch(vectors) == expected
        assert np.array_equal(shadow_codec.decode_batch(expected), python_decoded)
        assert shadow_codec.encode(vectors[0]) == expected[0]
        assert np.array_equal(shadow_codec.decode(expected[0]), python_decoded[0])


@pytest.mark.skipif(not native.available(), reason="native extension not built")
@pytest.mark.parametrize(
    "codec_cls,dim,residual_bits",
    [
        (PackedResidualE8HPCodec, 8, 2),
        (PackedResidualE8HPCodec, 24, 9),
        (PackedResidualE8HPCodec, 64, 16),
        (PackedResidualE8LatticeCodec, 8, 2),
        (PackedResidualE8LatticeCodec, 24, 9),
        (PackedResidualE8LatticeCodec, 64, 16),
    ],
)
def test_native_high_precision_codec_random_parity(
    monkeypatch, codec_cls, dim, residual_bits
):
    rng = np.random.default_rng(71)
    vectors = rng.normal(size=(19, dim))

    monkeypatch.setenv("MYCELIUM_NATIVE", "off")
    python_codec = codec_cls(dim, 6, residual_bits).fit(vectors)
    expected_codes = python_codec.encode_batch(vectors)
    expected_decoded = python_codec.decode_batch(expected_codes)

    monkeypatch.setenv("MYCELIUM_NATIVE", "on")
    native_codec = codec_cls(dim, 6, residual_bits).fit(vectors)
    assert native_codec.encode_batch(vectors) == expected_codes
    assert np.array_equal(native_codec.decode_batch(expected_codes), expected_decoded)
    assert native_codec.encode(vectors[0]) == expected_codes[0]
    assert np.array_equal(native_codec.decode(expected_codes[0]), expected_decoded[0])
    assert native_codec.encode_batch(np.empty((0, dim))) == []
    assert native_codec.decode_batch([]).shape == (0, dim)

    monkeypatch.setenv("MYCELIUM_NATIVE", "shadow")
    shadow_codec = codec_cls(dim, 6, residual_bits).fit(vectors)
    assert shadow_codec.encode_batch(vectors) == expected_codes
    assert np.array_equal(shadow_codec.decode_batch(expected_codes), expected_decoded)


@pytest.mark.skipif(not native.available(), reason="native extension not built")
@pytest.mark.parametrize(
    "codec_cls",
    [PackedResidualE8HPCodec, PackedResidualE8LatticeCodec],
)
def test_native_shadow_load_state_resets_base_cache(monkeypatch, codec_cls):
    rng = np.random.default_rng(83)
    first = rng.normal(size=(16, 16))
    second = rng.normal(size=(16, 16)) + 2.0
    monkeypatch.setenv("MYCELIUM_NATIVE", "off")
    python_codec = codec_cls(16, 6, 10).fit(second)
    expected = python_codec.encode_batch(second)

    monkeypatch.setenv("MYCELIUM_NATIVE", "shadow")
    codec = codec_cls(16, 6, 10).fit(first)
    codec.encode(first[0])
    codec.load_state(
        {
            "base_center": python_codec.base.center,
            "base_scale": python_codec.base.scale,
        }
    )
    assert codec.encode_batch(second) == expected


def _parity_tie_codec():
    codec = PackedE8Codec(16, 6)
    codec.center = np.array(
        [
            [-0.17127228, -0.18821374, -0.23607624, -0.34384781, 0.37987384,
             -0.01531301, 0.05366575, 0.20061696],
            [0.18205953, 0.34039187, 0.0298589, -0.07850637, -0.23283164,
             0.71761608, 0.17877959, 0.30998117],
        ]
    )
    codec.scale = np.array([0.09322962, 0.08459445])
    return codec


def test_parity_tie_breaks_in_coordinate_order(monkeypatch):
    vector = np.array(
        [
            0.70195073, -0.67346776, -0.9913941, 1.54633248, -0.01616583,
            0.07297734, 1.19423461, -0.98733407, 0.47246313, -0.65752804,
            0.5324204, 1.72874677, 0.63090682, -2.45550036, -0.88825029,
            -3.12282348,
        ]
    )
    monkeypatch.setenv("MYCELIUM_NATIVE", "off")
    expected = _parity_tie_codec().encode(vector)
    assert expected.hex() == "e986d15cc84e46caac55610a02"


@pytest.mark.skipif(not native.available(), reason="native extension not built")
def test_native_base_e8_parity_tie_matches_python(monkeypatch):
    vector = np.array(
        [
            0.70195073, -0.67346776, -0.9913941, 1.54633248, -0.01616583,
            0.07297734, 1.19423461, -0.98733407, 0.47246313, -0.65752804,
            0.5324204, 1.72874677, 0.63090682, -2.45550036, -0.88825029,
            -3.12282348,
        ]
    )
    monkeypatch.setenv("MYCELIUM_NATIVE", "off")
    expected = _parity_tie_codec().encode(vector)
    monkeypatch.setenv("MYCELIUM_NATIVE", "on")
    assert _parity_tie_codec().encode(vector) == expected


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


@pytest.mark.skipif(
    not native.available()
    or not hasattr(native._core, "nearest_l2_subset_batch_f32"),
    reason="native float32 batch subset scan not built",
)
def test_native_l2_subset_batch_matches_single(monkeypatch):
    monkeypatch.setenv("MYCELIUM_NATIVE", "on")
    rng = np.random.default_rng(20)
    matrix = rng.normal(size=(200, 8)).astype(np.float32)
    query_batch = rng.normal(size=(6, 8)).astype(np.float32)
    subset = np.array([3, 17, 42, 99, 150], dtype=np.int64)
    result = native.nearest_l2_subset_batch(matrix, subset, query_batch, 2)
    assert len(result) == len(query_batch)
    for (positions, distances), query in zip(result, query_batch):
        expected_positions, expected_distances = native.nearest_l2_subset(
            matrix, subset, query, 2
        )
        assert positions == expected_positions
        assert distances == expected_distances
    assert native.nearest_l2_subset_batch(matrix, subset[:0], query_batch, 2) == [
        ([], [])
    ] * len(query_batch)
    assert native.nearest_l2_subset_batch(matrix, subset, query_batch, 0) == [
        ([], [])
    ] * len(query_batch)
    assert len(
        native.nearest_l2_subset_batch(matrix, subset, query_batch, 99)[0][0]
    ) == len(subset)
    with pytest.raises(ValueError, match="outside"):
        native.nearest_l2_subset_batch(
            matrix, np.array([-1], dtype=np.int64), query_batch, 2
        )
    with pytest.raises(ValueError, match="width"):
        native.nearest_l2_subset_batch(
            matrix, subset, rng.normal(size=(2, 7)).astype(np.float32), 2
        )


@pytest.mark.skipif(
    not native.available()
    or not hasattr(native._core, "nearest_l2_subset_batch_f32"),
    reason="native float32 batch subset scan not built",
)
def test_native_l2_subset_batch_respects_mode(monkeypatch):
    matrix = np.zeros((4, 8), dtype=np.float32)
    subset = np.array([0, 2], dtype=np.int64)
    query_batch = np.zeros((2, 8), dtype=np.float32)
    monkeypatch.setenv("MYCELIUM_NATIVE", "off")
    assert native.nearest_l2_subset_batch(matrix, subset, query_batch, 1) is None
    monkeypatch.setenv("MYCELIUM_NATIVE", "shadow")
    assert native.nearest_l2_subset_batch(matrix, subset, query_batch, 1) is None


@pytest.mark.skipif(
    not native.available() or not hasattr(native._core, "nearest_l2_subset_i8_f32"),
    reason="native int8 subset scan not built",
)
def test_native_l2_subset_i8_matches_numpy(monkeypatch):
    monkeypatch.setenv("MYCELIUM_NATIVE", "on")
    rng = np.random.default_rng(19)
    matrix = rng.integers(-127, 127, size=(100, 8), dtype=np.int8)
    scales = (rng.random(8).astype(np.float32) + 0.01)
    query = rng.normal(size=8).astype(np.float32)
    subset = np.array([3, 17, 42, 99], dtype=np.int64)
    positions, distances = native.nearest_l2_subset_i8(
        matrix, scales, subset, query, 2
    )
    expected = np.sum(
        (matrix[subset].astype(np.float64) * scales.astype(np.float64) - query) ** 2,
        axis=1,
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


def test_configure_threads_sets_rayon_env(monkeypatch):
    monkeypatch.delenv("RAYON_NUM_THREADS", raising=False)
    assert native.configure_threads(None) is None
    assert native.configure_threads(1) == 1
    assert os.environ["RAYON_NUM_THREADS"] == "1"
    with pytest.raises(ValueError, match="positive integer"):
        native.configure_threads(0)
    with pytest.raises(ValueError, match="positive integer"):
        native.configure_threads(True)


def test_check_rejects_encode_drift():
    with pytest.raises(RuntimeError, match="encode mismatch"):
        native.check("encode", b"a", b"b")


def test_check_rejects_float_bit_drift():
    with pytest.raises(RuntimeError, match="decode mismatch"):
        native.check("decode", [1.0], [np.nextafter(1.0, 2.0)])


@pytest.mark.skipif(not native.available(), reason="native extension not built")
def test_native_quantize_i8_matches_python(monkeypatch):
    rng = np.random.default_rng(21)
    matrix = rng.normal(size=(257, 128)).astype(np.float32)
    matrix[:, 0] = 0.0
    expected_q8, expected_scale = native._python_quantize_i8(matrix)

    monkeypatch.setenv("MYCELIUM_NATIVE", "on")
    q8, scale = native.quantize_i8(matrix)
    assert q8.dtype == np.int8
    assert np.array_equal(q8, expected_q8)
    assert np.allclose(scale, expected_scale, rtol=1e-6, atol=1e-8)

    monkeypatch.setenv("MYCELIUM_NATIVE", "shadow")
    assert native.quantize_i8(matrix) is None
    monkeypatch.setenv("MYCELIUM_NATIVE", "off")
    assert native.quantize_i8(matrix) is None
