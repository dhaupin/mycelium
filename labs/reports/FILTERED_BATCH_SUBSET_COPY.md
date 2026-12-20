# Filtered batch search without the candidate copy

## Problem

`MyceliumDB.search_batch(where=...)` narrows the payload filter to matching
keys and calls `MyceliumKV.nearest_batch_keys()`. For a key subset, that method
built `submatrix = matrix[ids]` and `row_norms = norms[ids]`, copying every
matching candidate vector before ranking. The copied matrix was then scanned
once per query, so a 1M-vector collection with 100,000 matching candidates
copied 25.6 MB per batch call, and the full 1M candidate set copied 256 MB.

The copy also discarded the row reuse of the full matrix: every query read the
same copied candidate rows again.

## Change

- Added `nearest_l2_subset_batch_f32()` to the Rust PyO3 extension. It takes the
  full contiguous `float32` matrix, sorted candidate row ids, a contiguous query
  matrix, and `k`.
- The scan walks candidate rows once. For each row it scores every query while
  the row is hot in cache, then keeps only a per-query `k`-best max-heap
  (`BinaryHeap<ScoredRow>`). Candidate ids are split into at most `4 * threads`
  contiguous chunks and processed with Rayon. Chunk top-k lists are merged with
  the same comparator `(distance, position)`, so ties and distances match the
  old single-query subset scan.
- `nearest_batch_subset_arrays()` in `mycelium/store/l2.py` tries the native
  batch subset scan. It falls back to the previous one-copy batch path only
  when the native `float32` subset scan is unavailable (for example
  `MYCELIUM_NATIVE=off`, no extension, or a `float64` matrix).
- `MyceliumKV.nearest_batch_keys()` now calls the subset array helper for a key
  filter; `matrix[ids]` and `norms[ids]` are gone from that method.
- `native.nearest_l2_subset_batch()` wraps the PyO3 call and supports `on`,
  `off`, `shadow`, and `auto` modes. The shadow check compares against the
  Python single-query subset results.

No codec, snapshot, filter, distance, or result format changed. The result
digest includes each match key and exact float hex distance, so the benchmark
proves byte-identical keys and distances.

## Measurements

Host: shared 2-vCPU container, 3.8 GB RAM, CPU 0 pinned for every worker.
Corpus: deterministic Gaussian `float32` vectors, 64D, flat index, payload
`{"g": index % 100}`, 16 queries, `k = 10`, data seed 20261220, query seed
20261221. Native extension enabled (`MYCELIUM_NATIVE=on`).

Baseline is `staging` commit `b631eeb` with an extension built before this
change. Candidate is this branch with the new extension. Each round runs the
baseline and candidate in separate fresh subprocesses, reverses their order on
alternating rounds, and reports the median of per-round minimum-times. Every
row checks `search_batch` (public API, including payload filtering) and direct
`store.nearest_batch_keys()` ranking.

### 50,000 vectors

10 alternating rounds, 3 trials per worker; candidate counts are 500 / 5,000 /
1,000 / 50,000.

| Filter | `search_batch` baseline -> candidate | Median speedup (round range) | Direct ranking baseline -> candidate | Median speedup (range) | Digest |
| --- | ---: | ---: | ---: | ---: | --- |
| equality 1% | 1.2191 -> 1.0044 ms | 1.22x (0.76-1.41x) | 1.1006 -> 0.9627 ms | 1.11x (0.79-1.49x) | match |
| range 10% | 4.2974 -> 3.4404 ms | 1.22x (0.94-1.56x) | 4.2557 -> 3.0482 ms | 1.41x (1.00-1.89x) | match |
| `$or` pair 2% | 1.6327 -> 1.3748 ms | 1.21x (0.79-1.86x) | 1.5347 -> 1.2428 ms | 1.19x (0.85-2.04x) | match |
| range all 100% | 44.3427 -> 29.0286 ms | 1.48x (1.13-2.26x) | 39.1212 -> 22.7045 ms | 1.56x (1.22-2.59x) | match |

### 1,000,000 vectors

5 alternating rounds, 2 trials per worker; candidate counts are 10,000 /
100,000 / 20,000 / 1,000,000.

| Filter | `search_batch` baseline -> candidate | Median speedup (round range) | Direct ranking baseline -> candidate | Median speedup (range) | Digest |
| --- | ---: | ---: | ---: | ---: | --- |
| equality 1% | 17.3201 -> 12.5773 ms | 1.19x (1.01-1.62x) | 15.4511 -> 12.5161 ms | 1.10x (1.01-1.85x) | match |
| range 10% | 215.4760 -> 131.6908 ms | 1.64x (1.49-1.83x) | 173.9341 -> 90.1013 ms | 2.08x (1.33-2.16x) | match |
| `$or` pair 2% | 41.9129 -> 27.6158 ms | 1.52x (0.91-1.81x) | 39.7091 -> 23.5303 ms | 1.80x (1.17-2.05x) | match |
| range all 100% | 2038.8095 -> 1392.0161 ms | 1.46x (1.26-1.62x) | 1543.8645 -> 987.6686 ms | 1.56x (1.45-1.83x) | match |

All eight filter/corpus rows match the baseline digest exactly. The row at a
time scan is fastest on the larger candidate sets because it avoids re-reading
random candidate rows for each of the 16 queries. Narrow filters still spend
most of the public `search_batch` time in Python key-set materialization and
`Match` payload cloning; the copy removal is only part of that total.

## Verification

- `tests/test_native_bridge.py`: new tests prove the native batch subset scan
  matches single-query subset results exactly, handles empty ids, `k = 0`,
  `k > ids`, bad ids, and width errors, and respects `off`/`shadow` modes.
- `tests/test_filtered_search_prefilter.py`: new test proves filtered batch
  search calls the native subset path and does not call the candidate-gathering
  batch path. Existing brute-force filter tests pass with native on and off.
- Focused Python tests: 95 passed with the native extension enabled; 68 passed
  and 27 skipped with the extension unavailable.
- `cargo test --workspace` passed (2 unit, 11 edge, 9 parity, 2 security).
- `cargo fmt --all --check` passed.
- `cargo clippy --workspace --all-targets -- -D warnings` passed.

## Reproduce

```bash
mkdir -p /tmp/filtered-batch-baseline-src /tmp/filtered-batch-baseline-native
mkdir -p /tmp/filtered-batch-candidate
git archive b631eeb mycelium | tar -x -C /tmp/filtered-batch-baseline-src
# Build the baseline extension from a b631eeb worktree into
# /tmp/filtered-batch-baseline-native/mycelium_core.so, and the candidate
# extension from this branch into /tmp/filtered-batch-candidate/mycelium_core.so.

PYTHONPATH=. python3 experiments/filtered_batch_subset_speed.py \
  --count 50000 --trials 3 --cpu 0 --alternating-median --rounds 10 \
  --baseline-source /tmp/filtered-batch-baseline-src \
  --baseline-native-dir /tmp/filtered-batch-baseline-native \
  --candidate-native-dir /tmp/filtered-batch-candidate \
  --out labs/data/filtered_batch_subset_50k.json

PYTHONPATH=. python3 experiments/filtered_batch_subset_speed.py \
  --count 1000000 --trials 2 --cpu 0 --alternating-median --rounds 5 \
  --baseline-source /tmp/filtered-batch-baseline-src \
  --baseline-native-dir /tmp/filtered-batch-baseline-native \
  --candidate-native-dir /tmp/filtered-batch-candidate \
  --out labs/data/filtered_batch_subset_1m.json
```

Receipts: `labs/data/filtered_batch_subset_50k.json` and
`labs/data/filtered_batch_subset_1m.json`.

## Limits

- The no-copy path needs the native extension, `MYCELIUM_NATIVE` not `off`, a
  contiguous `float32` matrix, and dense int64 ids. The Python/`float64`
  fallback keeps the previous single-copy batch scan to preserve its BLAS
  behavior.
- The corpus is synthetic Gaussian data, 64D, one flat index, 16 queries,
  `k = 10`; it does not cover approximate indexes or other dimensions.
- The host is shared and some individual rounds were noisy, so the tables show
  both medians and round ranges. Direct ranking and public `search_batch`
  medians improved on every row, but narrow-filter rounds can fall below 1x.
- This change does not remove the Python `_matching_keys` key materialization
  or the `Match` payload clone. Those are separate costs in the public
  `search_batch` path.
