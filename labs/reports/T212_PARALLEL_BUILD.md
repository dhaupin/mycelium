# T212 - parallel isolated shard builds

Status: results complete; PR #114 open to staging.

## Question

T211 built the SIFT 10M e8ivf index one shard at a time to stay under the
6 GB memory guard. The serial build+warm wall was about 20 minutes. Can two
isolated workers run at once without breaking the guard, and how much wall time
does it save?

## Method

- Same true SIFT 10M corpus and 100 exact-L2 queries as T211.
- Eight compact key-hash shards, `e8ivf`, `nlist=256`, `nprobe=40`,
  `candidates=300`, warm index.
- `--isolate-shards --workers 2 --max-rss-mb 6000`.
- The parent divides the guard across workers: each child gets
  `--max-rss-mb 3000`. Two workers are started at a time; the parent waits for
  the pair, checks both exit codes, then starts the next pair.
- Each worker writes `build_meta.<shard>.tmp` and atomically replaces
  `build_meta.json`; the first parallel CI run exposed a shared-temp race that
  made one child fail. The unique temp name fixes it.
- Fresh root, so this is a full build, not a resumed query-only run.

## Results

| metric | serial T211 | parallel T212 |
| --- | ---: | ---: |
| shard build sum | 852.7 s | 1,057.3 s |
| warm index sum | 370.9 s | 409.8 s |
| build+warm wall | ~1,223.6 s | **533.1 s** |
| full run wall | ~1,300 s | **619 s** |
| build+warm speedup | 1.00x | **2.30x** |
| search peak RSS | 5,485 MB | 5,482 MB |
| recall@10 | 0.990 | 0.990 |
| p50 | 35.33 ms | 35.62 ms |
| p99 | 85.82 ms | 89.76 ms |

The shard build sum is higher under contention because each child is slower,
but the wall time is what matters: two workers finish the build and warm pass
in 533 s instead of about 1,224 s.

Memory during the build was about 2.57 GB per worker (5.14 GB aggregate),
inside the 3,000 MB per-worker cap and the 6,000 MB run guard. The query pass
peaked at 5,482 MB, the same as the serial run.

## Findings

- Two isolated workers are safe on this 15.6 GB / 4-core host and cut the
  build+warm wall by **2.30x**.
- Query quality and latency are unchanged: recall 0.990, p50 35.62 ms,
  p99 89.76 ms. The build change does not touch the read path.
- Three workers are not justified yet: observed per-worker RSS is about
  2.57 GB, so three would exceed the 6 GB guard unless the codec or index
  memory drops. Keep two as the documented parallel setting.
- The parent's per-worker cap is the safety mechanism. A worker that crosses
  its share exits non-zero and the parent fails the run instead of silently
  oversubscribing the host.

## Limits

- One run on a 4-core sandbox; the serial baseline is the T211 run, not a
  same-session control.
- Build sums include per-shard contention; compare wall times, not sums.
- No 24-hour soak or multi-reader concurrency run.

## Reproduce

```bash
MYCELIUM_NATIVE=on python -m experiments.stream_scale \
  --corpus sift10m --data-dir /workspace/data/sift10m-bigann.hdf5 \
  --count 10000000 --dim 128 --queries 100 --k 10 --shards 8 \
  --index e8ivf --nlist 256 --nprobe 40 --candidates 300 --compact \
  --batch 10000 --exact-chunk 50000 --isolate-shards --workers 2 \
  --warm-index --max-rss-mb 6000 --root /tmp/mycelium-sift10m-par \
  --out labs/data/stream_sift10m_parallel_np40.json
```
