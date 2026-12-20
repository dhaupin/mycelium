"""Drift and cross-runtime parity checks for the lane kernel tables."""

from __future__ import annotations

import shutil

import pytest

from experiments.lane_kernel_table_audit import run_audit
from mycelium import cli, lane_select
from mycelium.store import lane_spec, receipt
from mycelium.store.codecs import CODECS


def test_python_consumers_share_one_kernel_table():
    table = lane_spec.KERNEL_TABLE
    assert lane_spec.KERNEL_NAMES == tuple(table)
    assert lane_spec.KERNEL_BLOCKS == {
        name: spec.block for name, spec in table.items()
    }
    assert lane_spec.KERNEL_FAMILIES == {
        name: spec.family for name, spec in table.items()
    }
    assert lane_spec.KERNEL_CODECS == {
        name: spec.codec for name, spec in table.items()
    }
    assert lane_spec.HIGH_RECALL_KERNELS == tuple(
        name for name, spec in table.items() if spec.high_recall
    )
    assert lane_spec.HIGH_RECALL_CODECS == tuple(
        spec.codec for spec in table.values() if spec.high_recall
    )
    assert lane_spec.RESIDUAL_CODECS == frozenset(
        spec.codec for spec in table.values() if spec.residual_bits[1] > 0
    )

    assert cli.CODEC_CHOICES == tuple(CODECS) == lane_spec.CODEC_CHOICES
    assert cli.HIGH_RECALL_CODECS == lane_spec.HIGH_RECALL_CODECS
    assert cli.KERNEL_NAMES == lane_spec.KERNEL_NAMES
    assert lane_select.HIGH_RECALL_KERNELS == lane_spec.HIGH_RECALL_KERNELS
    assert receipt.RESIDUAL_CODECS == lane_spec.RESIDUAL_CODECS
    assert receipt.LANE_FIT == lane_spec.DEFAULT_FIT
    assert receipt.LANE_PACKING == lane_spec.DEFAULT_PACKING


def test_every_kernel_range_reaches_lane_block_and_cli():
    for kernel, kernel_spec in lane_spec.KERNEL_TABLE.items():
        low, high = kernel_spec.residual_bits
        residuals = [0] if high == 0 else list(range(low, high + 1))
        for residual in residuals:
            spec = lane_spec.LaneSpec(kernel, 64, 6, residual)
            block = lane_spec.lane_block(kernel_spec.codec, 64, 6, residual)
            assert block == {
                **spec.to_dict(),
                "codec": kernel_spec.codec,
                "lane_id": spec.lane_id(),
                "spec_hash": spec.spec_hash(),
            }
            assert receipt.lane_block(kernel_spec.codec, 64, 6, residual) == block
        # CLI --kernel accepts every kernel in the table and rejects the rest.
        parser = cli.build_parser()
        assert parser.parse_args(
            ["lane-recommend", "--dim", "64", "--kernel", kernel]
        ).kernel == kernel
        if kernel_spec.high_recall:
            assert kernel_spec.codec in lane_spec.HIGH_RECALL_CODECS
            assert kernel == "d4" or kernel_spec.default_residual_bits > 0


def test_lane_block_keeps_base_codec_and_rejects_invalid_widths():
    assert lane_spec.lane_block("packed-e8", 8, 6)["lane_id"] == "e8.v1.d8.b8.q6.r0"
    assert lane_spec.lane_block("packed-e8", 8, 6, 12)["residual_bits"] == 0
    assert lane_spec.lane_block("packed-d4", 8, 6, 12)["residual_bits"] == 0
    for kernel, kernel_spec in lane_spec.KERNEL_TABLE.items():
        low, high = kernel_spec.residual_bits
        with pytest.raises(ValueError):
            lane_spec.lane_block(kernel_spec.codec, 63, 6, low)
        with pytest.raises(ValueError):
            lane_spec.lane_block(kernel_spec.codec, 64, 1, low)
        with pytest.raises(ValueError):
            lane_spec.lane_block(kernel_spec.codec, 64, 9, low)
        if high > 0:
            with pytest.raises(ValueError):
                lane_spec.lane_block(kernel_spec.codec, 64, 6, low - 1)
            with pytest.raises(ValueError):
                lane_spec.lane_block(kernel_spec.codec, 64, 6, high + 1)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required")
def test_python_and_edge_javascript_tables_and_validation_agree():
    report = run_audit()
    assert report["passed"], report["parity"]["mismatches"]
    parity = report["parity"]
    assert parity["valid_specs"] >= 250
    assert parity["invalid_specs"] >= 80
    assert parity["hash_checks"] == parity["valid_specs"]
    assert parity["valid_rejections"] == parity["invalid_specs"]
    assert parity["parsed_lane_id_checks"] == parity["valid_lane_ids"]
    assert parity["valid_lane_ids"] >= 250
    assert parity["invalid_lane_rejections"] == parity["invalid_lane_ids"]
    assert report["pins"] == {
        "e8-hp.v1.d64.b8.q6.r10": (
            "f4aae438088d6d769534014198323a403a013c17d4c119bdef2e1d7b3b7a3b41"
        ),
        "e8-e8.v1.d64.b8.q6.r10": (
            "0c3274770584f6bbca506f2c6b072d08d23387fd7ae85787e585f2bf3ba93a5f"
        ),
    }
