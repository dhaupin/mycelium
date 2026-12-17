# T132: int8 candidate scan and GIL-free concurrent search

> **Update 2026-12-16:** T216 later persists the int8 scan matrix in compact
> snapshots. The non-persisted q8 limit below is the T132 snapshot.

Date: 2026-12-12. Scope: one 4-core x86_64 sandbox, one 1M SIFT1M collection,
`e8ivf`, k=10. This is a local result, not a production SLO claim.

## What changed

1. **Quantized candidate scan.** After the decoded matrix is ordered by IVF
   cell, `D4IVFPQIndex` builds a per-dimension int8 view and a float32 scale
   once. The candidate scan reads 1 byte per coordinate instead of 4. The
   exact float32 vectors still rerank the top `candidates` rows, so returned
   neighbors and distances are unchanged.
2. **Native int8 subset kernel.** `nearest_l2_subset_i8_f32` reads contiguous
   `int8` rows, applies the per-dimension scale, and accumulates squared L2
   with AVX2/FMA on x86_64. Other targets use the scalar fallback. The Python
   path dequantizes the selected rows when native support is absent.
3. **GIL release.** `nearest_l2`, `nearest_l2_f32`, `nearest_l2_subset_f32`,
   and `nearest_l2_subset_i8_f32` now run their scans under
   `Python::allow_threads`. Before this, concurrent HTTP searches serialized
   on the GIL even though the native code used Rayon.
4. **Service harness controls.** `experiments/query_slo.py` accepts
   `--nprobe`, `--workers`, `--rayon-threads`, `--max-concurrent`, and
   `--request-timeout`; it freezes the GC after warmup so a measurement is not
   dominated by a collection pause.

The q8 path is enabled only when the native int8 subset kernel is available and
the index has at least 4,096 rows. `warm_index()` builds it explicitly; a
read-only open builds it on the first search if the caller does not warm.

## 1M store result

Command:

```bash
python experiments/scale_run.py --corpus sift1m \
  --data-dir /workspace/data/sift-128-euclidean.hdf5 \
  --queries 200 --index e8ivf --nprobe 8 --compact --warm-index \
  --reopen --path /tmp/t132_q8.db --out labs/data/t132_q8.json
```

| Run | recall@10 | p50 ms | p95 ms | p99 ms | QPS | peak RSS MB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| T123 float32 subset | 0.998492 | 13.48 | 20.25 | 23.00 | 65.7 | 9,622.9 |
| T132 int8 subset | 0.998492 | 4.91 | 7.55 | 7.81 | 182.2 | 9,734.1 |

The 111 MB RSS increase is the 128 MB int8 matrix minus allocator reuse. Scan
time falls to 5.22 ms and rerank stays at 0.13 ms. Build time is 69.3 s and
index warm is 264.1 s; both include the existing IVF build. Reopen is 8.4 s.
The first search after a cold reopen is 467 ms because it builds the int8 view;
`warm_index()` pays that cost during startup instead.

Receipt: `labs/data/t132_q8.json`.

## HTTP service result

The database is the same `/tmp/t132_q8.db`. Each run sends 1,000 requests
after 50 warmups; the budget is p99 <= 20 ms and zero errors.

| Concurrency | nprobe | p50 ms | p95 ms | p99 ms | QPS | Errors |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 8 | 6.04 | 8.67 | 9.79 | 150.98 | 0 |
| 4 | 2 | 7.23 | 11.63 | 14.85 | 515.73 | 0 |
| 8 | 1 | 10.62 | 15.91 | 17.83 | 392.54 | 0 |

The pre-T132 HTTP baseline was p99 21.15/98.13/193.48 ms at concurrency
1/4/8 and about 69 QPS. Releasing the GIL is the largest single change; the
int8 scan lowers the bytes each request reads.

The nprobe values are part of the measurement, not hidden defaults. At the
default nprobe 8, concurrency 4 is p50 16.11 / p99 27.35 ms and concurrency 8
is above 20 ms. A 1,000-query recall check on the same database gives:

| nprobe | recall@10 |
| ---: | ---: |
| 8 | 1.0000 |
| 4 | 1.0000 |
| 2 | 1.0000 |
| 1 | 0.9993 |

The 200-query scale receipt reports 0.998492 at nprobe 8. The lower-nprobe
HTTP runs stay above the 0.99 recall floor in the local check, so nprobe 2/1
are the measured service settings for concurrency 4/8. Receipt:
`labs/data/s4_q8_recall.json`.

Receipts: `labs/data/s4_q8_c1.json`, `labs/data/s4_q8_c4.json`,
`labs/data/s4_q8_c8.json`; control at nprobe 8:
`labs/data/s4_q8_c4_n8.json`.

Reproduce one service run:

```bash
python experiments/query_slo.py --path /tmp/t132_q8.db \
  --data-dir /workspace/data/sift-128-euclidean.hdf5 \
  --requests 1000 --concurrency 8 --nprobe 1 --warmup 50 \
  --out labs/data/s4_q8_c8.json
```

## Tests

- `tests/test_ivf.py` checks the q8 path against the float32 path on 5,000
  rows and checks that `warm()` is idempotent.
- `tests/test_native_bridge.py` checks the int8 native kernel against NumPy.
- Full Python suite: 894 passed with `MYCELIUM_NATIVE=on`; 892 passed and the
  two q8 tests skipped with `MYCELIUM_NATIVE=off`.
- Node suite: 247 passed. Rust workspace tests pass.

## Limits

- The host is a 4-core x86_64 sandbox with 15.6 GB RAM; the 1M build peaks near
  9.7 GB. This is not a durable-host or 10M claim.
- The int8 view is a candidate filter. It is only safe because the exact
  float32 vectors rerank the selected candidates; do not expose int8 distances
  as final distances.
- At T132, the q8 view was not persisted; T216 later persists the int8 scan
  matrix in compact snapshots. A legacy snapshot still pays a one-time
  quantization cost unless the caller warms the index.
- The aarch64 int8 path is scalar. The existing aarch64 f32 NEON kernel is
  unchanged; a NEON int8 kernel is future work.
- The concurrency-8 tail is sensitive to host scheduling. The 1,000-request
  run passes at 17.83 ms, but a 600-request run without GC freeze was above
  100 ms; keep the freeze and the request count in the receipt.
