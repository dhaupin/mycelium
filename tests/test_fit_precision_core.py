"""T279 fit-precision simulation helper tests (fast, no SIFT/network)."""

from __future__ import annotations

import numpy as np
import pytest

from experiments.fit_precision_core import (
    FIT_PRECISIONS,
    apply_fit_precision,
    fit_codec_with_precision,
    fit_storage_bytes,
    round_fit_array,
)
from mycelium.store.codec_registry import make_codec
from mycelium.store.lane_spec import LaneSpec


def _vectors(dim: int = 64, count: int = 24, seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.normal(size=(count, dim))


def test_precision_ladder_and_storage_bytes():
    assert FIT_PRECISIONS == ("float64", "float32", "bfloat16", "float16")
    assert fit_storage_bytes("float64", 64, 8) == 576
    assert fit_storage_bytes("float32", 64, 8) == 288
    assert fit_storage_bytes("bfloat16", 64, 8) == 144
    assert fit_storage_bytes("float16", 64, 8) == 144
    assert fit_storage_bytes("float64", 128, 16) == 1152
    assert fit_storage_bytes("float32", 128, 16) == 576
    assert fit_storage_bytes("bfloat16", 128, 16) == 288
    assert fit_storage_bytes("float16", 128, 16) == 288
    with pytest.raises(ValueError, match="precision"):
        fit_storage_bytes("int8", 64, 8)
    with pytest.raises(ValueError, match="center_count"):
        fit_storage_bytes("float32", -1, 8)
    with pytest.raises(ValueError, match="scale_count"):
        fit_storage_bytes("float32", 64, True)


def test_round_fit_array_ties_and_identity():
    values = np.array(
        [1.0, 1.0 + 2.0**-8, 1.0 + 3.0 * 2.0**-8, -1.0 - 2.0**-8],
        dtype=np.float64,
    )
    original = values.copy()
    bf16 = round_fit_array(values, "bfloat16")
    assert bf16.dtype == np.float64
    assert bf16.tolist() == [
        1.0,
        1.0,
        1.0 + 2.0**-6,
        -1.0,
    ]
    assert np.array_equal(values, original)

    f32 = round_fit_array(values, "float32")
    assert f32.tolist() == [
        1.0,
        1.0 + 2.0**-8,
        1.0 + 3.0 * 2.0**-8,
        -1.0 - 2.0**-8,
    ]
    f16 = round_fit_array(
        np.array([1.0, 1.0 + 2.0**-11, 1.0 + 3.0 * 2.0**-11]), "float16"
    )
    assert f16.tolist() == [1.0, 1.0, 1.0 + 2.0**-9]
    f64 = round_fit_array(values, "float64")
    assert np.array_equal(f64, values)
    assert f64 is not values


def test_round_fit_array_shape_empty_and_validation():
    matrix = np.arange(12, dtype=np.float64).reshape(2, 6) / 7.0
    rounded = round_fit_array(matrix, "float32")
    assert rounded.shape == matrix.shape
    assert rounded.dtype == np.float64
    empty = round_fit_array(np.array([], dtype=np.float64), "bfloat16")
    assert empty.shape == (0,) and empty.dtype == np.float64
    assert round_fit_array([1, 2, 3], "float32").tolist() == [1.0, 2.0, 3.0]
    with pytest.raises(ValueError, match="precision"):
        round_fit_array([1.0], "float8")
    with pytest.raises(ValueError, match="finite"):
        round_fit_array([1.0, np.nan], "float32")
    with pytest.raises(ValueError, match="finite"):
        round_fit_array([np.inf], "bfloat16")
    with pytest.raises(ValueError, match="numeric"):
        round_fit_array(["1.0"], "float32")
    with pytest.raises(ValueError, match="float16 range"):
        round_fit_array([1e10], "float16")


@pytest.mark.parametrize(
    "codec_id,kernel",
    [
        ("packed-residual-e8-hp", "e8-hp"),
        ("packed-residual-e8-e8", "e8-e8"),
    ],
)
@pytest.mark.parametrize("precision", ["float32", "bfloat16", "float16"])
def test_apply_fit_precision_on_product_codec(codec_id, kernel, precision):
    vectors = _vectors(64, 24)
    codec = make_codec(codec_id, 64, 6, 14).fit(vectors)
    nbytes = int(codec.nbytes)
    center_before = codec.base.center.copy()
    scale_before = codec.base.scale.copy()
    spec_hash = LaneSpec(kernel, 64, 6, 14).spec_hash()

    stats = apply_fit_precision(codec, precision)
    assert stats["precision"] == precision
    assert stats["center_elements"] == 64
    assert stats["scale_elements"] == 8
    # The product fit is declared at float32, so only narrower precisions move.
    changed = precision != "float32"
    for name in (
        "center_changed",
        "scale_changed",
        "max_center_abs_delta",
        "max_scale_abs_delta",
        "max_scale_rel_delta",
    ):
        assert (stats[name] > 0) is changed, name
    assert stats["storage_bytes"] == fit_storage_bytes(precision, 64, 8)
    assert stats["storage_bytes_float64"] == 576
    assert np.array_equal(
        codec.base.center, round_fit_array(center_before, precision)
    )
    assert np.array_equal(codec.base.scale, round_fit_array(scale_before, precision))
    assert codec.codec_id == codec_id
    assert int(codec.nbytes) == nbytes
    assert LaneSpec(kernel, 64, 6, 14).spec_hash() == spec_hash

    codes = codec.encode_batch(vectors)
    assert len(codes) == len(vectors)
    assert all(len(code) == nbytes for code in codes)
    decoded = codec.decode_batch(codes)
    assert decoded.shape == vectors.shape
    assert np.all(np.isfinite(decoded))
    assert codec.decode(codes[0]).shape == (64,)

    # Re-applying the same precision is stable.
    stable = apply_fit_precision(codec, precision)
    assert stable["center_changed"] == 0
    assert stable["scale_changed"] == 0
    assert stable["max_center_abs_delta"] == 0.0
    assert stable["max_scale_abs_delta"] == 0.0
    assert stable["max_scale_rel_delta"] == 0.0


def test_fit_precision_validation_and_edges():
    codec = make_codec("packed-residual-e8-hp", 64, 6, 14)
    with pytest.raises(ValueError, match="precision"):
        apply_fit_precision(codec, "float8")
    with pytest.raises(RuntimeError, match="fit"):
        apply_fit_precision(codec, "float32")

    vectors = _vectors(64, 16)
    codec = make_codec("packed-residual-e8-hp", 64, 6, 14).fit(vectors)

    bad = codec.base.center.copy()
    bad[0, 0] = np.nan
    codec.base.center = bad
    with pytest.raises(ValueError, match="finite"):
        apply_fit_precision(codec, "float32")

    codec = make_codec("packed-residual-e8-hp", 64, 6, 14).fit(vectors)
    codec.base.scale = np.full(codec.base.scale.shape, 1e-300)
    with pytest.raises(ValueError, match="non-positive"):
        apply_fit_precision(codec, "float32")

    codec = make_codec("packed-residual-e8-hp", 64, 6, 14).fit(vectors)
    codec.base.scale = np.ones(3)
    with pytest.raises(ValueError, match="block counts"):
        apply_fit_precision(codec, "float32")

    codec = make_codec("packed-residual-e8-hp", 64, 6, 14).fit(vectors)
    codec.base.center = codec.base.center.reshape(-1)
    with pytest.raises(ValueError, match="shape"):
        apply_fit_precision(codec, "float32")


def test_fit_codec_with_precision():
    vectors = _vectors(64, 20, seed=11)
    codec = make_codec("packed-residual-e8-e8", 64, 6, 14)
    with pytest.raises(ValueError, match="precision"):
        fit_codec_with_precision(codec, vectors, "int8")
    assert codec.base.center is None
    with pytest.raises(ValueError):
        fit_codec_with_precision(codec, vectors[:, :32], "float32")

    stats = fit_codec_with_precision(codec, vectors, "bfloat16")
    assert stats["precision"] == "bfloat16"
    assert stats["storage_bytes"] == fit_storage_bytes("bfloat16", 64, 8)
    codes = codec.encode_batch(vectors)
    decoded = codec.decode_batch(codes)
    assert decoded.shape == vectors.shape
    assert np.all(np.isfinite(decoded))
    assert codec.reconstruction_mse(vectors) == pytest.approx(
        float(np.mean(np.sum((vectors - decoded) ** 2, axis=1))),
        rel=1e-12,
    )
