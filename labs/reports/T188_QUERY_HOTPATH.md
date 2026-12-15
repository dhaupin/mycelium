# T188: vectorized IVF candidate handoff

Date: 2026-12-15
Branch: `perf/engine-pass`
Scope: first query-hot-path slice. This is not a new index and does not change
the on-disk format.

## What changed

`D4IVFPQIndex._scan_sorted` used to return a Python list of global candidate
ids. `search` then rebuilt a second Python list by indexing `_decoded_order`
one id at a time before reranking.

The scan now returns the candidate ids as a NumPy array and `search` maps the
whole array through `_decoded_order` in one vectorized operation. The rerank
still uses the same `_gather` + `l2.nearest` path, so native/Python tie order is
unchanged.

## Measurement

Same index, same query set, 100,000 x 64 synthetic rows, `nprobe=8`,
`candidates=300`, 100 queries, native wheel installed:

| Path | Time per query |
| --- | ---: |
| old list conversion | 0.5147 ms |
| vectorized candidate handoff | 0.4578 ms |

That is about an 11% reduction on the isolated search path.

A 1M x 64 synthetic quick sweep with the vectorized path chose adaptive
`nprobe=2`, `candidates=300`: recall@10 0.984, p50 2.352 ms, p95 2.976 ms,
p99 3.380 ms, 462.5 QPS. Receipt: `/workspace/project/search_perf_1m_after.json`
(local run; not committed).

The SIFT1M receipt still needs a host with the SIFT HDF5 file; this slice does
not claim the 1M SIFT p50 target.

## Evidence

```bash
python -m pytest -q tests/test_ivf.py tests/test_l2.py
12 passed, 3 skipped
```

The full suite follows before the umbrella PR is marked ready.
