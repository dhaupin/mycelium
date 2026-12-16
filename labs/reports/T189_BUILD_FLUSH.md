# T189: one fewer retained vector copy and atomic flush

Date: 2026-12-15
Branch: `perf/engine-pass`
Scope: first build-memory and flush slice. No format change and no change to
query results.

## What changed

`D4IVFPQIndex.add` now accepts `keep_vectors=False`, and `add_matrix` forwards
it. A caller that keeps its own row matrix can build codes, decoded rows, and
CSR lists without retaining a second vector copy.

`MyceliumKV._ensure_index` uses `add_matrix(..., keep_vectors=False)` for the
100k-row build batches, then calls `set_vector_rows(self._vectors)` once. The
index still reads the store's row list for rerank, so search behavior is
unchanged.

`MyceliumKV.flush()` writes `<snapshot>.tmp`, fsyncs it, and atomically replaces
the target. A failed replace removes the temporary file and leaves the prior
snapshot intact. The reliability slice covers the ENOSPC path.

## Measurement

Direct build probe, 64 dimensions, `e8ivf`, `nlist=32`, compact, warm index,
`ru_maxrss` peak:

| Rows | Before | After | Change |
| ---: | ---: | ---: | ---: |
| 300,000 | 1029.8 MB | 904.1 MB | -12.2% |
| 1,000,000 | 3321.5 MB | 2817.1 MB | -15.2% |

The 1M build probe is under the 4 GB target for this synthetic 64D corpus.
Build time moved from 55.4 s to 62.0 s in the same pair of runs; that is inside
the observed run-to-run variance for this sandbox and is not treated as a win
or a regression.

A 1M `scale_run` receipt with 244 lists, `nprobe=8`, `candidates=150`, compact,
warm, and reopen reported 2574 MB peak, 40.2 s build, 3.75 s reopen, and a
296 ms first search after reopen. Recall on that Gaussian corpus is low
(0.338) because the corpus is not clustered; it is a memory/startup probe, not
a quality claim. Receipt: `/workspace/project/t188.json` (local; not committed).

## Evidence

```bash
python -m pytest -q tests/test_ivf.py tests/test_index_persistence.py tests/test_store.py
24 passed
```

`test_add_matrix_can_defer_vector_storage_to_the_caller` proves the deferred
path searches identically after `set_vector_rows`.

## Open follow-up

SIFT1M is 128D and needed a durable host for the full build/reopen comparison
at this slice. T164 later measured the 0.3.0 1M SIFT1M query path on a 4-core
sandbox (`T164_1M_P99.md`); a durable-host build/reopen repeat remains open.
The 105 s historical reopen was a 1M SIFT number; this slice does not claim
that target.
