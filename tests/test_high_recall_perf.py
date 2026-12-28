"""T286: hard-query and high-recall speed, memory, and snapshot-size checks."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from experiments import high_recall_perf as perf
from experiments.near_exact_holdout import top_k
from mycelium.store import native
from mycelium.store.lane_spec import LaneSpec

ROOT = Path(__file__).resolve().parents[1]
KERNELS = ("e8-hp", "e8-e8")
DIMS = (64, 128)
# Native-only comparisons need the optional mycelium_core wheel (mycelium-db-native).
NATIVE_REASON = "native extension not built"


@pytest.mark.parametrize("dim", DIMS)
def test_hard_query_set_is_deterministic_and_genuinely_near_tie(dim):
    first = perf.build_hard_query_set(dim)
    second = perf.build_hard_query_set(dim)
    assert first["hashes"] == second["hashes"]
    assert np.array_equal(first["vectors"], second["vectors"])
    assert np.array_equal(first["queries"], second["queries"])
    assert np.array_equal(first["truth"], second["truth"])

    vectors = first["vectors"]
    queries = first["queries"]
    truth = first["truth"]
    assert vectors.shape == (
        perf.HARD_CLUSTERS * perf.HARD_DOCS_PER_CLUSTER,
        dim,
    )
    assert queries.shape == (
        perf.HARD_CLUSTERS * perf.HARD_QUERIES_PER_CLUSTER,
        dim,
    )
    assert truth.shape == (len(queries), perf.K)
    assert len(set(first["keys"])) == len(vectors)
    assert np.isfinite(vectors).all()
    assert np.isfinite(queries).all()

    distances = perf._sq_l2(queries, vectors)
    assert np.array_equal(truth, top_k(distances, perf.K))
    ordered = np.take_along_axis(
        distances, np.argsort(distances, axis=1, kind="stable")[:, : perf.K + 1], axis=1
    )
    gaps = ordered[:, perf.K] - ordered[:, perf.K - 1]
    assert (gaps > 0).all()
    assert gaps.max() < 1e-8
    margins = first["margins"]
    assert margins["n_queries"] == len(queries) == 64
    assert margins["top10_boundary_gap"]["100"] < 1e-8
    assert margins["queries_with_top10_margin_below_1e-8"] == 64
    assert margins["relative_top10_boundary_gap"]["100"] < 0.05
    assert margins["min_adjacent_top10_gap"]["0"] > 0
    assert first["hashes"]["vectors_sha256"] == perf._sha256_f64(vectors)
    assert first["hashes"]["queries_sha256"] == perf._sha256_f64(queries)


@pytest.mark.parametrize("dim", DIMS)
def test_hard_query_set_shows_614_order_swaps_and_616_exact_order(dim):
    result = perf.evaluate_hard_queries(dim, "python")
    assert result["runtime"] == "python"
    by_key = {
        (row["kernel"], row["width"]): row for row in result["rows"]
    }
    assert len(by_key) == len(KERNELS) * len(perf.WIDTHS)
    for kernel in KERNELS:
        for width in perf.WIDTHS:
            row = by_key[(kernel, width)]
            assert row["bytes_per_code"] == perf.EXPECTED_CODE_NBYTES[dim][kernel][width]
            assert row["lane_id"] == LaneSpec(kernel, dim, 6, width).lane_id()
            assert row["n_queries"] == 64
            assert row["k"] == 10
            assert row["codes_sha256"]
            assert row["decoded_sha256"]
        r10 = by_key[(kernel, 10)]
        r14 = by_key[(kernel, 14)]
        r16 = by_key[(kernel, 16)]
        assert r10["exact_order_failures"] > r14["exact_order_failures"]
        assert r14["exact_order_failures"] >= 10
        assert r14["swapped_order_queries"] >= 5
        assert r16["exact_order_failures"] == 0
        assert r16["missed_queries"] == 0
        assert r16["swapped_order_queries"] == 0
        assert r16["recall_at_10"] == 1.0
    extra = 1 if dim == 64 else 2
    for width in perf.WIDTHS:
        hp = by_key[("e8-hp", width)]
        e8 = by_key[("e8-e8", width)]
        assert e8["bytes_per_code"] == hp["bytes_per_code"] + extra
        assert e8["mse"] < hp["mse"]


@pytest.mark.skipif(not native.available(), reason=NATIVE_REASON)
@pytest.mark.parametrize("dim", DIMS)
def test_hard_query_set_python_native_parity(dim):
    python_result = perf.evaluate_hard_queries(dim, "python")
    native_result = perf.evaluate_hard_queries(dim, "native")
    parity = perf._compare_runtimes(python_result, native_result)
    assert parity["available"] is True
    assert parity["passed"] is True, parity
    assert all(case["match"] for case in parity["cases"])
    assert all(row["runtime"] == "native" for row in native_result["rows"])


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required")
@pytest.mark.parametrize("dim", DIMS)
def test_hard_query_set_node_parity(dim):
    result = perf.evaluate_hard_queries_node(dim)
    assert result["available"] is True
    assert result["passed"] is True, result
    cases = {
        (case["kernel"], case["width"]): case for case in result["cases"]
    }
    assert len(cases) == len(KERNELS) * len(perf.WIDTHS)
    for kernel in KERNELS:
        for width in perf.WIDTHS:
            assert cases[(kernel, width)]["match"] is True
            assert cases[(kernel, width)]["mismatches"] == []
        assert cases[(kernel, 14)]["exact_order_failures"] > 0
        assert cases[(kernel, 16)]["exact_order_failures"] == 0


@pytest.mark.parametrize(
    "runtime",
    [
        "python",
        pytest.param(
            "native",
            marks=pytest.mark.skipif(not native.available(), reason=NATIVE_REASON),
        ),
    ],
)
def test_high_recall_speed_and_memory_regression(runtime):
    result = perf.benchmark_runtime(
        runtime,
        dims=DIMS,
        count=512,
        query_count=32,
        trials=3,
    )
    assert result["available"] is True
    assert len(result["rows"]) == len(DIMS) * len(KERNELS) * len(perf.WIDTHS)
    caps = perf.SPEED_CAPS_MS[runtime]
    seen = set()
    for row in result["rows"]:
        key = (row["dim"], row["kernel"], row["width"])
        seen.add(key)
        expected = perf.EXPECTED_CODE_NBYTES[row["dim"]][row["kernel"]][row["width"]]
        assert row["bytes_per_code"] == expected
        assert row["batch_scalar_parity"] is True
        assert row["batch_decode_parity"] is True
        assert row["fit_ms"] <= caps["fit"]
        assert row["encode_batch_ms"] <= caps["encode_batch"]
        assert row["decode_batch_ms"] <= caps["decode_batch"]
        assert row["search_ms"] <= caps["search"]
        assert (
            0
            <= row["encode_tracemalloc_peak_bytes"]
            <= perf.TRACEMALLOC_PEAK_CAP_BYTES
        )
        assert (
            0
            <= row["decode_tracemalloc_peak_bytes"]
            <= perf.TRACEMALLOC_PEAK_CAP_BYTES
        )
        assert row["codes_sha256"]
        assert row["decoded_sha256"]
    assert len(seen) == len(DIMS) * len(KERNELS) * len(perf.WIDTHS)


@pytest.mark.skipif(not native.available(), reason=NATIVE_REASON)
def test_native_high_recall_memory_stays_bounded_in_fresh_process():
    script = r"""
import gc
import json
from experiments import high_recall_perf as perf
from mycelium.store import native

def rss_mb():
    with open('/proc/self/status', encoding='ascii') as handle:
        for line in handle:
            if line.startswith('VmRSS:'):
                return int(line.split()[1]) / 1024.0
    raise RuntimeError('VmRSS missing')

def hwm_mb():
    with open('/proc/self/status', encoding='ascii') as handle:
        for line in handle:
            if line.startswith('VmHWM:'):
                return int(line.split()[1]) / 1024.0
    raise RuntimeError('VmHWM missing')

gc.collect()
baseline_rss = rss_mb()
baseline_hwm = hwm_mb()
result = perf.benchmark_runtime(
    'native', dims=(64, 128), count=1024, query_count=64, trials=1, widths=(14,)
)
print(json.dumps({
    'available': native.available(),
    'baseline_rss_mb': baseline_rss,
    'baseline_hwm_mb': baseline_hwm,
    'after_rss_mb': rss_mb(),
    'peak_hwm_mb': hwm_mb(),
    'rows': result['rows'],
}))
"""
    if not Path("/proc/self/status").exists():
        pytest.skip("Linux VmRSS/VmHWM probe is unavailable")
    env = dict(os.environ)
    env["MYCELIUM_NATIVE"] = "on"
    env["PYTHONPATH"] = str(ROOT) + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )
    process = subprocess.run(
        [sys.executable, "-c", script],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert process.returncode == 0, process.stderr or process.stdout
    payload = json.loads(process.stdout)
    assert payload["available"] is True
    assert len(payload["rows"]) == len(DIMS) * len(KERNELS)
    for row in payload["rows"]:
        assert row["runtime"] == "native"
        assert row["kernel"] in KERNELS
        assert row["width"] == 14
        assert row["bytes_per_code"] == perf.EXPECTED_CODE_NBYTES[row["dim"]][row["kernel"]][14]
        assert row["batch_scalar_parity"] is True
        assert row["batch_decode_parity"] is True
    assert payload["peak_hwm_mb"] - payload["baseline_hwm_mb"] < 256.0
    assert payload["after_rss_mb"] - payload["baseline_rss_mb"] < 256.0


@pytest.mark.parametrize(
    "runtime",
    [
        "python",
        pytest.param(
            "native",
            marks=pytest.mark.skipif(not native.available(), reason=NATIVE_REASON),
        ),
    ],
)
def test_high_recall_snapshot_sizes_and_format(runtime):
    result = perf.measure_snapshot_sizes(
        runtime,
        dims=DIMS,
        widths=perf.WIDTHS,
        count=perf.SNAPSHOT_COUNT,
    )
    assert result["available"] is True
    rows = result["rows"]
    assert len(rows) == len(DIMS) * len(KERNELS) * len(perf.WIDTHS)
    for row in rows:
        expected = perf.EXPECTED_CODE_NBYTES[row["dim"]][row["kernel"]][row["width"]]
        codes_bytes = row["count"] * expected
        assert row["code_nbytes"] == expected
        assert row["codes_bytes"] == codes_bytes
        assert row["mycs3_codes_bytes"] == codes_bytes
        assert row["mycs4_codes_bytes"] == codes_bytes
        assert row["mycs3_format"] == "MYCS3"
        assert row["mycs4_format"] == "MYCS4"
        assert row["mycs3_lane_id"] == row["lane_id"]
        assert row["mycs4_lane_id"] == row["lane_id"]
        assert row["mycs3_codec"] == row["codec"]
        assert row["mycs4_codec"] == row["codec"]
        assert row["mycs3_bytes"] == (
            6 + 4 + row["mycs3_manifest_bytes"] + 4 + codes_bytes + 32
        )
        assert (
            codes_bytes
            <= row["npz_snapshot_bytes"]
            <= codes_bytes + perf.SNAPSHOT_OVERHEAD_CAPS["npz"]
        )
        assert (
            codes_bytes
            <= row["mycs3_bytes"]
            <= codes_bytes + perf.SNAPSHOT_OVERHEAD_CAPS["mycs3"]
        )
        assert (
            codes_bytes
            <= row["mycs4_bytes"]
            <= codes_bytes + perf.SNAPSHOT_OVERHEAD_CAPS["mycs4"]
        )
    checks = perf._snapshot_checks([result])
    assert all(checks.values()), checks


@pytest.mark.skipif(not native.available(), reason=NATIVE_REASON)
def test_snapshot_sizes_match_between_python_and_native():
    python_result = perf.measure_snapshot_sizes(
        "python", dims=(64,), widths=perf.WIDTHS, count=perf.SNAPSHOT_COUNT
    )
    native_result = perf.measure_snapshot_sizes(
        "native", dims=(64,), widths=perf.WIDTHS, count=perf.SNAPSHOT_COUNT
    )
    parity = perf._snapshot_parity(python_result["rows"], native_result["rows"])
    assert parity["available"] is True
    assert parity["passed"] is True, parity
    assert all(case["match"] for case in parity["cases"])


def test_portable_snapshot_sizes_are_repeatable_on_fixed_fixture():
    first = perf.measure_snapshot_sizes(
        "python", dims=(64,), widths=(14,), count=perf.SNAPSHOT_COUNT
    )
    second = perf.measure_snapshot_sizes(
        "python", dims=(64,), widths=(14,), count=perf.SNAPSHOT_COUNT
    )
    for left, right in zip(first["rows"], second["rows"]):
        assert left["code_nbytes"] == right["code_nbytes"]
        assert left["mycs3_bytes"] == right["mycs3_bytes"]
        assert left["mycs4_bytes"] == right["mycs4_bytes"]
        assert left["mycs3_manifest_bytes"] == right["mycs3_manifest_bytes"]
        assert left["mycs3_codes_sha256"] == right["mycs3_codes_sha256"]
        assert left["mycs4_codes_sha256"] == right["mycs4_codes_sha256"]
        # The .npz metadata has an internal updated timestamp; its compressed
        # size can vary by a few bytes while the code payload stays fixed.
        assert abs(left["npz_snapshot_bytes"] - right["npz_snapshot_bytes"]) <= 32
