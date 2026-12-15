# T193: vectorized D4 batch build and candidate handoff

Date: 2026-12-15
Branch: `staging`
Scope: D4-IVFPQ build and search hot path. No format, lane, or default change.

## What changed

- `d4.quantize_batch()` replaces the per-row `_nearest_single` loop with a
  batched round plus parity correction.
- `d4.encode_batch()` vectorizes the bijective D4 key for small integer
  coordinates. Values with an absolute coordinate above 100 fall back to the
  scalar path, so large-coordinate behavior is unchanged.
- `d4.encode()` inlines the zigzag and pairing steps. `_zigzag`/`_pair` remain
  for the E8 codec.
- `D4ProductQuantizer.encode_batch()` now calls `d4.encode_batch()` once.
- `D4ProductQuantizer.decode_batch()` decodes unique keys per bounded chunk
  and gathers by inverse index. A high-cardinality chunk falls back to the
  cached per-key loop. Chunking caps the temporary `np.unique` arrays.
- `D4IVFPQIndex` no longer builds the unused `_lists` posting lists during
  `fit`, `add`, or `load_state`; `_list_arrays`/CSR remains the search source.
- `l2` adds NumPy-returning `nearest_arrays`, `nearest_subset_arrays`, and
  `nearest_subset_i8_arrays`. `_scan_sorted` uses them directly, so the scan
  no longer converts every candidate id and distance to Python scalars.

## Measurements

Synthetic 64-center clustered corpus, 100,000 rows, 64 dimensions,
`D4IVFPQIndex(nlist=64, nprobe=8, candidates=300)`, 100 queries, median of
three runs. Baseline is the clean `66f09b7` worktree at `/tmp/mycelium-base`.

| Metric | Before | After | Change |
| --- | ---: | ---: | ---: |
| `add_matrix` 100k | 10.638 s | 0.556 s | 19.1x faster |
| Search p50 100k | 1.476 ms | 1.348 ms | 1.09x faster |
| `encode_batch` 100k x 64D | 10.217 s | 0.220 s | 46.4x faster |
| `decode_batch` 100k x 64D | 0.697 s | 0.256 s | 2.72x faster |
| `quantize_batch` 1.6M blocks | 7.273 s | 0.122 s | 59.6x faster |

A 1M-row code batch decodes in 2.54 s at 1,026.7 MB peak RSS with the chunked
unique path. The measurement is codec-only, not a full 1M build.

## Why it is safe

- Vectorized quantization uses the same round-and-fix-parity rule as
  `_nearest_single`; ties choose the first maximum-deviation coordinate, as the
  scalar path does.
- `encode_batch` matches `encode` exactly on random small-coordinate points and
  on the >100 fallback path. Tests cover both.
- `decode_batch` matches per-code `decode` for repeated and high-cardinality
  code batches.
- Search output and tie order are unchanged. The search change only removes
  list round-trips in the private scan path.
- `encode_batch` returns `int64`; coordinates whose key would exceed `int64`
  still fail as before rather than silently truncating.

## Tests

```bash
python -m pytest -q
# 1100 passed, 23 skipped
node --test tests/*.test.mjs
# 247 passed
```

The local environment has no native extension, so the native-parity jobs are
covered by CI. The changed Python codec paths keep the same outputs the native
bridge compares against.

## Evidence

Receipt: `labs/data/t193_d4_batch_build.json`.

```bash
python /tmp/bench_repeat.py       # current
PYTHONPATH=/tmp/mycelium-base python /tmp/bench_repeat.py
python /tmp/bench_codec.py
PYTHONPATH=/tmp/mycelium-base python /tmp/bench_codec.py
```

The benchmark scripts are local scratch files and are not committed.
