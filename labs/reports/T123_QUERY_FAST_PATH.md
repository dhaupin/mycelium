# T123: Query-path v1 native float32 IVF scan

> **Update 2026-12-14:** T132/T133 closed the p99 gap this report records.
> T164 re-ran the 0.3.0 code on 1M SIFT1M at recall@10 0.998995, p50 5.60 ms,
> p99 6.65 ms, and 4,815.7 MB peak RSS. The T123 result below is historical.
> See `T164_1M_P99.md` and `labs/data/t164_1m_p99.json`.

Date: 2026-12-12. Scope: SIFT1M, 1M x 128D, `e8ivf`, `nprobe=8`,
`candidates=300`, `compact=True`, `--warm-index --reopen`, 200 evaluation
queries, 12 GB RSS abort threshold. This is a 1M result, not a 10M claim.

## Result

| Metric | T121 baseline | T123 |
| --- | ---: | ---: |
| Recall@10 | 0.99799 | 0.99849 |
| p50 | 87.87 ms | 13.48 ms |
| p95 | 138.22 ms | 20.25 ms |
| p99 | 146.04 ms | 23.00 ms |
| QPS | 9.98 | 65.74 |
| Peak RSS | 10,415.8 MB | 9,622.9 MB |
| Snapshot | 241,774,222 B | 241,774,219 B |
| Rerank bytes/query | 72,532 | 72,532 |

At T123, the p50 target (20 ms) was met. The PRD local p99 target (20 ms) was
still open by 3 ms. The prompt's p99 ceiling (50 ms) was met.

Mean query breakdown over the measured queries:

| Stage | ms |
| --- | ---: |
| scan | 14.549 |
| rerank | 0.136 |
| total | 15.111 |

The p50 wall time is lower than the mean total because the mean includes
outliers; the p50 is the number to compare with T121.

Receipt: `labs/data/t123_1m.json`. Contract validation:
`python3 experiments/scale_contract.py validate labs/data/t123_1m.json` returns
`mycelium-scale-run@1: ok`.

## Reproduce

```bash
MYCELIUM_NATIVE=on python3 experiments/scale_run.py \
  --corpus sift1m \
  --data-dir /workspace/data/sift-128-euclidean.hdf5 \
  --queries 200 --index e8ivf --nprobe 8 --compact \
  --warm-index --reopen --max-rss-mb 12288 \
  --path /tmp/t123_1m.db --out labs/data/t123_1m.json
```

## What changed

- `crates/mycelium-core/src/python.rs` adds `nearest_l2_f32` and
  `nearest_l2_subset_f32`. Both read contiguous `float32` buffers directly.
  The subset form returns positions into `ids`, so the caller does not gather
  or upcast the probed rows.
- The x86_64 distance kernel uses AVX2 and FMA when the CPU reports both,
  with a scalar fallback. Rayon parallelizes rows; `select_nth_unstable_by`
  keeps top-k selection bounded. The existing Python path remains the fallback
  when native is absent or `MYCELIUM_NATIVE=off`.
- `mycelium/store/l2.py` adds `nearest_subset`. `D4IVFPQIndex` caches per-cell
  `int64` id arrays, invalidates them on `fit`/`add`/`load_state`, and scans
  decoded chunks chunk by chunk instead of materializing the full matrix.
- `D4IVFPQIndex.last_timing` records `scan_ms`, `rerank_ms`, and `total_ms`;
  `experiments/scale_run.py` records their mean as `query_breakdown_ms`.
- Tests: native f32 full/subset parity, IVF timing, and cache invalidation.
  The f32 shadow comparison uses a relative tolerance because the native kernel
  accumulates in `float32` while the Python reference accumulates in
  `float64`.

## Verification

- `MYCELIUM_NATIVE=on python -m pytest -q`: 831 passed.
- `MYCELIUM_NATIVE=off python -m pytest -q`: 831 passed.
- `MYCELIUM_NATIVE=shadow` on `tests/test_native_bridge.py`,
  `tests/test_ivf.py`, and `tests/test_ivf_memory.py`: 36 passed.
- `cargo test --workspace`: all tests pass.
- `node --test tests/*.test.mjs`: 242 passed.
- `python scripts/check_docs.py`: 131 files, 0 missing links.
- `python scripts/check_release.py`: versions agree on 0.2.0.

## Shadow parity follow-up

The full `MYCELIUM_NATIVE=shadow` suite exposed a deterministic E8 base-code
mismatch in `test_soak_resume_continues_the_cumulative_clock`. The soak vector
clipped two coordinates to `-31`; both had the same magnitude, and the parity
repair chose different coordinates in Python and native.

Python used `np.argsort(-np.abs(units))`, whose tie order is unspecified. The
native codec walks coordinates in index order, and Node's stable sort does the
same. Python now uses `kind="stable"` for this repair, so the tie resolves to
the lower coordinate index and all three implementations produce the same
bytes.

Regression coverage:

- Python parity-tie bytes: `tests/test_native_bridge.py`.
- Native encode equality for the same vector: `tests/test_native_bridge.py`.
- Node base-code bytes: `tests/codec_golden.test.mjs`.
- Full `MYCELIUM_NATIVE=shadow` suite: 831 passed.

## Limits

- The measurement host is a 4-core x86_64 sandbox. T125 adds an AArch64 NEON
  kernel; the ARM CI job validates it, but no aarch64 latency number is
  measured here.
- This is a 1M result. At T123, the 10M gate and 24-hour soak still needed a
  durable host; T211/T226/T229 later measured true SIFT 10M on a 4-core
  sandbox, and T228 is the in-progress 24-hour run.
- p99 was 23.00 ms at T123, so the `PRD_SCALE` local p99 20 ms gate was not
  met at this revision. T132/T133 closed it; T164 confirms 6.65 ms on 0.3.0.
- nprobe 6 control: recall 0.9905, p50 11.18 ms, p99 22.31 ms, 80.8 QPS.
  Lowering probes does not close the p99 gate and breaks the 0.995 recall
  floor, so it is not a promotion candidate.
- The external baseline numbers are from `S2_BASELINES.md`; this slice did not
  rerun Qdrant, pgvector, or FAISS. Against those numbers, 13.48 ms p50 is
  about 11.8x slower than Qdrant's 1.14 ms and about 2.5-3x slower than
  pgvector's 4.53-5.39 ms. The gap is smaller, not closed.
