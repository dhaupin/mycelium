# T216 - persist the int8 scan matrix

Status: done; PR #118, merged at `818d45b`.

## Question

The T213 stability runs showed a repeatable 3.83-3.95 s cold first query and a
5.48 GB search peak. Most of that cost is the IVF index decoding the compact
codes into a float32 matrix and quantizing it to int8 on the first search. Can
that scan state be persisted so a reopened snapshot starts at warm speed with
less memory?

## Method

- `D4IVFPQIndex.state_dict()` now includes `q8` and `q8_scale` when the index
  has already been warmed.
- `load_state()` restores them in list order and skips the float32 decode when
  the shapes and dtype validate. A legacy snapshot without `q8` decodes as
  before; a damaged CSR still falls back to labels.
- `MyceliumKV.warm_search()` makes the warm step explicit.
- The streaming builder calls `index.warm()` before its final flush, so a
  `--warm-index` build persists the scan matrix.
- `experiments.stream_scale --warmup` warms each shard before timing and
  records `cold_start_ms` separately.
- True SIFT 10M, 8 compact `e8ivf` shards, `nlist=256`, `nprobe=40`,
  `candidates=300`, 100 queries, `--workers 2`, 6 GB guard.
- Three independent query passes on the persisted-q8 root.

## Results

| metric | T212/T213 | T216 q8 | change |
| --- | ---: | ---: | ---: |
| recall@10 | 0.990 | 0.990 | same |
| p50 | 35.62 ms | 35.35 ms | same |
| p95 | 42.92 ms | 43.20 ms | +0.7% |
| p99 | 89.76 ms | 45.27 ms | -49.6% |
| max | 3,883.89 ms | 46.77 ms | -98.8% |
| QPS | 13.38 | 27.76 | 2.08x |
| search RSS | 5,482 MB | 3,390 MB | -38.2% |
| index bytes | 2.256 GB | 2.838 GB | +25.8% |
| build+warm wall | 533.1 s | 572.8 s | +7.4% |

### Repeat passes on the q8 root

| run | p50 ms | p99 ms | max ms | QPS | RSS MB | cold_start_ms |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 35.35 | 45.27 | 46.77 | 27.76 | 3389.5 | 0 |
| 2 (`--warmup`) | 36.13 | 46.03 | 46.57 | 27.52 | 3393.6 | 0.08 |
| 3 | 35.39 | 45.85 | 46.12 | 27.89 | 3393.2 | 0 |

## Findings

- The cold first query is gone. With q8 restored from the snapshot, the first
  timed query is already a warm scan; `--warmup` is a no-op at 0.08 ms.
- p50 is unchanged, which is the correct result: q8 does not make an individual
  warm scan faster. It removes the one-time decode/quantize and the memory
  pressure that was inflating the tail.
- The tail and maximum collapse: p99 roughly halves and max falls from 3.88 s
  to 47 ms. QPS doubles because the first pass no longer carries eight cold
  shard setups.
- Search RSS falls by 38% because the float32 decoded matrix is never rebuilt
  on load. The persisted int8 matrix compresses to about 73 MB per shard.
- The tradeoff is 26% more snapshot bytes and 7% more build+warm wall time.
  For a query-serving snapshot that is a good exchange; T226 later adds
  `persist_q8=False` to keep q8 out when bytes matter more than restart
  latency.

## Limits

- One host, one build, 100 queries per pass. The p99 improvement is measured on
  this SIFT 10M layout; it is not a universal claim.
- q8 is an approximate candidate scan. Reranking still uses the original
  vectors, and recall is unchanged at 0.990 in every pass.
- Legacy snapshots without q8 remain readable; they pay the old first-query
  cost.
- No 24-hour soak or multi-reader concurrency in this round.

## Reproduce

```bash
MYCELIUM_NATIVE=on python -m experiments.stream_scale \
  --corpus sift10m --data-dir /workspace/data/sift10m-bigann.hdf5 \
  --count 10000000 --dim 128 --queries 100 --k 10 --shards 8 \
  --index e8ivf --nlist 256 --nprobe 40 --candidates 300 --compact \
  --batch 10000 --exact-chunk 50000 --isolate-shards --workers 2 \
  --warm-index --max-rss-mb 6000 --root /tmp/mycelium-sift10m-q8 \
  --out labs/data/stream_sift10m_q8_np40.json
```

Receipts: `labs/data/stream_sift10m_q8_np40.json`,
`labs/data/stream_sift10m_q8_np40_r3.json`,
`labs/data/stream_sift10m_q8_warmup_np40.json`.
