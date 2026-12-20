"""Focused tests for the T276 error-bound certification harness."""

from __future__ import annotations

import json
import math
import struct
import types

import numpy as np

from experiments import error_bound_certification as ebc
from mycelium.store.codec_registry import make_codec


def test_scale_bound_formulas_and_safety_at_64d():
    assert ebc.SCALAR_SAFETY > 1.0
    assert ebc.E8_BLOCK_ERROR_BOUND_SQ == 3.0
    scalar = make_codec("packed-residual-e8-hp", 64, 6, 14)
    assert ebc.codec_scale_norm_factor(scalar) == math.sqrt(64) * 0.5 * 1.0001
    lattice = make_codec("packed-residual-e8-e8", 64, 6, 14)
    factor = ebc.codec_scale_norm_factor(lattice)
    limit = (1 << 13) - 1
    safety = 1.0 + (8.0 * limit * 2.0**-24) / 3.0 + 1e-5
    assert factor == math.sqrt(3.0 * 8) * safety
    assert factor > math.sqrt(8.0)  # naive E8 covering-radius factor is unsafe
    for bits in range(2, 17):
        assert ebc.e8_scale_safety(bits) > 1.0
        assert ebc.e8_scale_safety(bits) <= 1.0053


def test_scale_bound_norms_cover_random_and_boundary_vectors():
    rng = np.random.default_rng(20261220)
    codes_specs = [
        ("packed-residual-e8", 6, 5),
        ("packed-residual-e8", 6, 8),
        ("packed-residual-e8-hp", 6, 2),
        ("packed-residual-e8-hp", 6, 10),
        ("packed-residual-e8-hp", 6, 16),
        ("packed-residual-e8-e8", 6, 2),
        ("packed-residual-e8-e8", 6, 10),
        ("packed-residual-e8-e8", 6, 14),
        ("packed-residual-e8-e8", 6, 16),
    ]
    for name, base_bits, residual_bits in codes_specs:
        dim = 64
        train = rng.normal(size=(96, dim))
        train[0] = 0.0
        train[1] = 1.0
        train[2] = -1.0
        train[3] = np.linspace(-25.0, 25.0, dim)
        train[4] = 1e-9 * np.linspace(-1.0, 1.0, dim)
        codec = make_codec(name, dim, base_bits, residual_bits)
        fitted = codec.fit(train)
        codes = fitted.encode_batch(train)
        decoded = fitted.decode_batch(codes)
        scales = ebc.residual_scale_from_codes(fitted, codes)
        assert scales.shape == (len(train),)
        assert np.all(scales > 0.0)
        bounds = ebc.scale_bound_norms(fitted, codes)
        assert bounds.shape == (len(train),)
        assert np.all(np.isfinite(bounds))
        actual = np.linalg.norm(train - decoded, axis=1)
        assert np.all(actual <= bounds * (1.0 + 1e-12))
        assert np.max(actual / bounds) <= 1.0


def test_e8_audit_bound_covers_clipping_and_parity_counterexample():
    # Agent audit fixture: residual bits=2, limit=1, scale=1.  The naive
    # sqrt(n_blocks)*scale bound is violated; the 3-per-block bound holds.
    limit = 1
    bits = 2
    unit_vector = np.array(
        [-1.0, -1.0, -0.5029, -0.5016, 1.0, 0.502, 0.9898, -0.4974]
    )
    error_sq = 2.9899
    naive = math.sqrt(1.0) * 1.0
    safe = math.sqrt(3.0 * 1.0) * ebc.e8_scale_safety(bits) * 1.0
    assert math.sqrt(error_sq) > naive
    assert math.sqrt(error_sq) <= safe
    assert limit == (1 << (bits - 1)) - 1

    # Scale extraction and the factor work for an 8D code with scale=1.
    fake = types.SimpleNamespace(
        codec_id="packed-residual-e8-e8",
        dim=8,
        residual_bits=bits,
        limit=limit,
        nbytes=14,
    )
    code = bytes(10) + struct.pack("<f", 1.0)
    bounds = ebc.scale_bound_norms(fake, [code])
    assert bounds.shape == (1,)
    assert bounds[0] == math.sqrt(3.0) * ebc.e8_scale_safety(bits)
    assert bounds[0] >= math.sqrt(error_sq)
    assert np.linalg.norm(unit_vector) ** 2 > naive**2


def test_stored_bound_strategies_round_up_and_account_bytes():
    rng = np.random.default_rng(7)
    train = rng.normal(size=(64, 64))
    codec = make_codec("packed-residual-e8-e8", 64, 6, 14)
    fitted = codec.fit(train)
    codes = fitted.encode_batch(train)
    decoded = fitted.decode_batch(codes)
    actual = np.linalg.norm(train - decoded, axis=1)
    scale_norms = ebc.scale_bound_norms(fitted, codes)
    for sid, dtype, overhead in (
        ("scale", None, 0),
        ("stored_f16", np.float16, 2),
        ("stored_f32", np.float32, 4),
    ):
        bounds = ebc.bound_norms_for_strategy(sid, actual, scale_norms)
        assert bounds.shape == actual.shape
        assert np.all(bounds >= actual)
        assert ebc.STRATEGY_BY_ID[sid]["overhead_bytes"] == overhead
        if dtype is None:
            assert np.array_equal(bounds, scale_norms)
        else:
            assert np.array_equal(bounds, bounds.astype(dtype).astype(float))
            assert np.all(bounds >= actual)
    assert int(fitted.nbytes) + 2 == 168
    assert int(fitted.nbytes) + 4 == 170


def test_fast_cli_receipt_and_report_digits_only(tmp_path):
    receipt_path = tmp_path / "cert.json"
    report_path = tmp_path / "cert.md"
    exit_code = ebc.main(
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
    assert receipt["schema"] == "mycelium-error-bound-certification@1"
    assert receipt["task_key"] == "T276-CORE-1X0KC"
    assert list(receipt["corpora"]) == ["digits"]
    assert len(receipt["configs"]) == 17
    assert len(receipt["results"]) == 3 * 17

    existing = receipt["overall"]["existing_e8_b6_r5"]
    assert existing["bytes_code"] == 93
    assert existing["strategies"]["scale"]["total_bytes"] == 93
    assert existing["strategies"]["stored_f16"]["total_bytes"] == 95
    assert existing["strategies"]["stored_f32"]["total_bytes"] == 97

    hp = receipt["overall"]["hp_scalar_b6_r14"]
    assert hp["bytes_code"] == 165
    assert hp["strategies"]["stored_f16"]["total_bytes"] == 167
    assert hp["strategies"]["stored_f32"]["total_bytes"] == 169

    lattice = receipt["overall"]["hp_e8_b6_r16"]
    assert lattice["bytes_code"] == 182
    assert lattice["strategies"]["stored_f32"]["total_bytes"] == 186

    soundness = receipt["findings"]["soundness"]
    assert soundness["unsound_order_certifications_total"] == 0
    assert soundness["unsound_set_certifications_total"] == 0
    assert soundness["all_order_failures_flagged"] is True
    assert soundness["all_missed_queries_set_flagged"] is True
    scale_best = receipt["findings"]["by_strategy"]["scale"][
        "best_order_certified"
    ]
    f16_best = receipt["findings"]["by_strategy"]["stored_f16"][
        "best_order_certified"
    ]
    assert scale_best["strategy"] == "scale"
    assert f16_best["strategy"] == "stored_f16"
    assert f16_best["total_bytes"] < scale_best["total_bytes"]
    for sid in ebc.STRATEGY_IDS:
        strategy_findings = receipt["findings"]["by_strategy"][sid]
        assert strategy_findings["best_order_certified"] is not None
        assert strategy_findings["best_order_certified"]["strategy"] == sid
        assert "0.99" in strategy_findings["thresholds"]
        assert "0.98" in strategy_findings["thresholds"]
        assert receipt["overall"]["hp_e8_b6_r16"]["strategies"][sid][
            "unsound_order_certifications"
        ] == 0
        assert (
            receipt["overall"]["hp_e8_b6_r16"]["strategies"][sid][
                "unsound_set_certifications"
            ]
            == 0
        )
    assert receipt["findings"]["byte_frontier"]["order"]
    assert receipt["findings"]["stored_bound_gain"]["stored_f16_vs_scale"]
    report = report_path.read_text(encoding="utf-8")
    assert "T276-CORE-1X0KC" in report
    assert "## Bound formulas" in report
    assert "## Caveats" in report
    assert "Order-certified byte frontier" in report
