"""Focused tests for the T275 high-precision baseline harness helpers."""

from __future__ import annotations

import json
import math

import numpy as np

from experiments import high_precision_baselines as hpb


def test_baseline_byte_accounting_at_64d():
    configs = {config["id"]: config for config in hpb.CONFIGS}
    expected = {
        "float16": 128,
        "global_uniform_b12": 96,
        "global_uniform_b14": 112,
        "global_uniform_b16": 128,
        "sym_vec_b12": 100,
        "sym_vec_b14": 116,
        "sym_vec_b16": 132,
        "sym_blk16_b12": 112,
        "sym_blk16_b14": 128,
        "sym_blk16_b16": 144,
        "sym_blk8_b12": 128,
        "sym_blk8_b14": 144,
        "sym_blk8_b16": 160,
        "affine_blk8_b12": 160,
        "affine_blk8_b14": 176,
        "affine_blk8_b16": 192,
    }
    for config_id, nbytes in expected.items():
        codec = hpb.make_codec_for_config(configs[config_id], 64)
        assert codec.nbytes == nbytes
    global_codec = hpb.make_codec_for_config(configs["global_uniform_b16"], 64)
    assert global_codec.payload_bytes == 128
    assert global_codec.metadata_bytes == 512


def test_symmetric_block_codec_roundtrip_and_error_bound():
    rng = np.random.default_rng(0)
    train = rng.normal(size=(7, 16))
    train[0] = 0.0
    for bits in (12, 14, 16):
        codec = hpb.SymmetricBlockCodec(16, bits, block_size=8)
        assert codec.nbytes == math.ceil(16 * bits / 8) + 8
        codes = codec.encode_batch(train)
        decoded = codec.decode_batch(codes)
        assert decoded.shape == train.shape
        assert np.all(np.isfinite(decoded))
        blocks = train.reshape(len(train), 2, 8)
        maxabs = np.max(np.abs(blocks), axis=2)
        limit = (1 << (bits - 1)) - 1
        scale = (maxabs / limit).astype(np.float32)
        safe_scale = np.where(scale > 0, scale, np.float32(1.0))
        error = np.abs(decoded.reshape(len(train), 2, 8) - blocks)
        bound = safe_scale[:, :, None] / 2.0 + 1e-5
        assert np.all(error <= bound)
        assert np.max(error) < np.max(np.abs(train))


def test_affine_block_codec_roundtrip_and_error_bound():
    rng = np.random.default_rng(1)
    train = np.array(
        [[0.0, 1.0, 2.0, 3.0, 100.0, 101.0, 102.0, 103.0]],
        dtype=float,
    )
    train = np.vstack([train, rng.normal(scale=50.0, size=(4, 8))])
    codec = hpb.AffineBlockCodec(8, 12, block_size=8)
    assert codec.nbytes == math.ceil(8 * 12 / 8) + 8
    codes = codec.encode_batch(train)
    decoded = codec.decode_batch(codes)
    assert decoded.shape == train.shape
    step = (train.max(axis=1) - train.min(axis=1)) / ((1 << 12) - 1)
    # Stored float32 metadata can add a small rounding margin.
    assert np.all(np.abs(decoded - train) <= step[:, None] / 2.0 + 1e-3)


def test_global_uniform_and_float16_codecs():
    train = np.array([[0.0, 2.0], [1.0, 4.0], [2.0, 6.0]], dtype=float)
    codec = hpb.GlobalUniformCodec(2, 12)
    assert codec.nbytes == math.ceil(2 * 12 / 8)
    assert codec.metadata_bytes == 16
    fitted = codec.fit(train)
    decoded = fitted.decode_batch(fitted.encode_batch(train))
    step = (train.max(axis=0) - train.min(axis=0)) / ((1 << 12) - 1)
    assert np.all(np.abs(decoded - train) <= step[None, :] / 2.0 + 1e-6)

    float_codec = hpb.FloatCodec(8, 16)
    vectors = np.linspace(-1.0, 1.0, 24, dtype=float).reshape(3, 8)
    codes = float_codec.fit(vectors).encode_batch(vectors)
    assert codes.dtype == np.float16
    assert float_codec.nbytes == 16
    assert np.allclose(
        float_codec.decode_batch(codes), vectors.astype(np.float16).astype(float)
    )


def test_fast_cli_receipt_and_report_digits_only(tmp_path):
    receipt_path = tmp_path / "baselines.json"
    report_path = tmp_path / "baselines.md"
    exit_code = hpb.main(
        [
            "--fast",
            "--corpora",
            "digits",
            "--out",
            str(receipt_path),
            "--report",
            str(report_path),
        ]
    )
    assert exit_code == 0
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["schema"] == "mycelium-high-precision-baselines@1"
    assert receipt["task_key"] == "T275-CORE-52P95"
    assert list(receipt["corpora"]) == ["digits"]
    assert receipt["overall"]["float16"]["bytes_per_vector"] == 128
    assert receipt["overall"]["global_uniform_b16"]["bytes_per_vector"] == 128
    assert receipt["overall"]["sym_vec_b12"]["bytes_per_vector"] == 100
    assert receipt["overall"]["sym_blk8_b14"]["bytes_per_vector"] == 144
    assert receipt["overall"]["affine_blk8_b12"]["bytes_per_vector"] == 160
    assert receipt["overall"]["e8_hp_b6_r16"]["bytes_per_vector"] == 181
    assert receipt["overall"]["e8_e8_b6_r16"]["bytes_per_vector"] == 182
    assert receipt["findings"]["by_category"]["simple_baseline"]
    assert receipt["findings"]["per_corpus"]["digits"]["residual_reference"]
    report = report_path.read_text(encoding="utf-8")
    assert "T275-CORE-52P95" in report
    assert "exact ordered top-10" in report
    assert "Caveats" in report
