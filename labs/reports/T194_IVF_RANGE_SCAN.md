# T194: IVF range-scan distance evaluation

Date: 2026-12-15
Branch: `perf/t194-ivf-range-scan`
PR: #101
Scope: D4/E8 IVF candidate scan. No format, lane, default, or API change.

## What changed

`D4IVFPQIndex` stores decoded rows ordered by coarse cell. A query already
selects contiguous `(start, end)` row ranges, but the old scan gathered those
rows into a new `N x dim` matrix and computed `(row - query) ** 2` for every
candidate. That allocates a full broadcast temporary per query.

`l2.nearest_ranges_arrays()` evaluates the same squared L2 ordering with the
dot-product form:

```text
distance = row_norm - 2 * row @ query + query_norm
```

It scans the existing matrix slices directly, so the only per-query allocation
is the distance vector. `D4IVFPQIndex` caches decoded row norms once per
decoded matrix and invalidates them with the rest of the decoded cache on
`fit`, `add`, `load_state`, reorder, and q8 release.

The range path starts at `RANGE_SCAN_MIN_ROWS = 8192` scanned rows. Smaller
scans keep the previous gather path; this keeps small-corpus tie behavior and
test expectations exact. The native q8 candidate scan is unchanged.

`nearest_ranges_arrays()` maps selected positions back through the selected
ranges with `searchsorted`, so no per-candidate Python loop is added.

## Measurements

Synthetic 64-center clustered corpus, 100,000 rows, 64 dimensions, native
extension off, 200 queries, median of three runs. Baseline is the T193
worktree at `d734b2c`.

D4-IVFPQ (`nlist=64`, `nprobe=8`, `candidates=300`, 15,927 scanned rows):

| Metric | T193 | T194 | Change |
| --- | ---: | ---: | ---: |
| Search p50 | 1.551 ms | 0.481 ms | 3.22x faster |
| Search p95 | 1.818 ms | 0.556 ms | 3.27x faster |
| Search p99 | 1.875 ms | 0.631 ms | 2.97x faster |
| QPS | 647.7 | 2,054.9 | 3.17x |
| Peak RSS | 258.3 MB | 262.4 MB | +1.6% |

E8-IVFPQ on the same corpus and plan:

| Metric | T193 | T194 | Change |
| --- | ---: | ---: | ---: |
| Search p50 | 1.531 ms | 0.483 ms | 3.17x faster |
| Search p99 | 1.870 ms | 0.684 ms | 2.73x faster |
| QPS | 658.8 | 2,042.8 | 3.10x |
| Peak RSS | 263.9 MB | 263.1 MB | flat |

Build, fit, and warm times are unchanged within run noise.

## Why it is safe

- The dot-product form is algebraically the same squared L2 distance. On the
  100k benchmark, all 200 D4 queries and all 200 E8 queries returned the same
  top-10 ids in the same order as T193.
- The range path only changes which private scan routine runs; exact rerank
  over stored vectors is unchanged.
- The cache is invalidated wherever the decoded matrix changes. A regression
  test warms the range path, adds rows, checks the norms are cleared, and
  verifies the next result against exact truth.
- Small scans use the old path, so the existing small-corpus exact tests and
  tie behavior are unchanged.
- `nearest_arrays()` and the native q8 path keep their previous behavior.

## Tests

```bash
python -m pytest -q
# 1103 passed, 23 skipped
node --test tests/*.test.mjs
# 247 passed
```

New coverage:

- `tests/test_l2.py::test_range_scan_matches_gather_scan`
- `tests/test_ivf.py::test_ivf_range_scan_matches_gather_path`
- `tests/test_ivf.py::test_ivf_range_scan_rebuilds_norms_after_add`

## Evidence

Receipt: `labs/data/t194_ivf_range_scan.json`.

```bash
git worktree add /tmp/mycelium-t193 d734b2c
cd /tmp && PYTHONPATH=/tmp/mycelium-t193 python /tmp/bench_t194.py
cd /workspace/project/mycelium && python /tmp/bench_t194.py
# same commands with /tmp/bench_t194_e8.py for E8
```

The benchmark scripts are local scratch files and are not committed. This is a
synthetic corpus and a native-off measurement; it is not a SIFT1M or 10M gate.
