# T233 - Routing: 32-shard vector routing on true SIFT 1M

Status: measured and rejected as the next 10M build.

## Question

Vector sharding was the open alternative to a 10M graph build. Does a
32-shard, vector-routed `e8ivf` layout reach a 0.99 recall target with lower
latency or fewer bytes per query than the graph lane?

## Setup

- True SIFT first 1,000,000 vectors from
  `/workspace/data/sift10m-bigann.hdf5`; 100 query vectors; exact L2 truth
  computed over the 1M subset.
- 32 vector shards, deterministic k-means trained on a 50,000-vector sample,
  10 iterations.
- `e8ivf` in each shard, compact `packed-residual-e8`, warmed indexes.
- Routing `nprobe` and the per-shard IVF `nprobe` are separate controls.
  `search_vector_shards(..., index_nprobe=N)` forwards `N` to each routed
  shard; without it the shard keeps its build-time probe count.

## nlist 256 per shard

The first run used `nlist=256` inside every shard. A 31k-vector shard split
into 256 lists is over-partitioned; even probing all shards cannot recover the
missing candidates.

| route nprobe | recall@10 | p50 | p99 | QPS |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 0.566 | 0.71 ms | 1.41 ms | 1,336.87 |
| 2 | 0.699 | 1.33 ms | 2.20 ms | 730.04 |
| 4 | 0.794 | 2.53 ms | 3.48 ms | 387.64 |
| 8 | 0.825 | 4.92 ms | 6.47 ms | 200.02 |
| 16 | 0.830 | 9.61 ms | 11.55 ms | 102.48 |
| 24 | 0.830 | 14.13 ms | 17.89 ms | 70.08 |
| 32 | 0.830 | 18.46 ms | 22.32 ms | 53.59 |

The ceiling is the per-shard index, not the routing. This run is a negative
control.

## nlist 32 per shard

`nlist=32` matches the earlier SIFT1M e8ivf receipt. It lifts the ceiling, but
the recall/latency trade-off still loses to the graph lane.

| route nprobe | recall@10 | p50 | p99 | QPS |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 0.660 | 1.62 ms | 2.62 ms | 619.63 |
| 2 | 0.817 | 2.77 ms | 3.83 ms | 359.41 |
| 4 | 0.926 | 5.31 ms | 8.61 ms | 189.12 |
| 8 | 0.961 | 10.49 ms | 14.03 ms | 94.88 |
| 16 | 0.967 | 20.28 ms | 26.42 ms | 48.77 |
| 32 | 0.968 | 37.78 ms | 46.57 ms | 25.58 |

Raising the per-shard IVF probe count reaches 0.99, but only by reading more
candidate lists in every routed shard:

| route | index nprobe | recall@10 | p50 | p99 | QPS |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 4 | 16 | 0.952 | 5.64 ms | 6.84 ms | 179.09 |
| 8 | 16 | 0.987 | 10.82 ms | 15.05 ms | 91.50 |
| 16 | 16 | 0.993 | 19.73 ms | 28.23 ms | 50.06 |
| 32 | 16 | 0.994 | 35.60 ms | 44.43 ms | 26.73 |
| 4 | 32 | 0.954 | 9.21 ms | 11.77 ms | 108.87 |
| 8 | 32 | 0.988 | 17.92 ms | 28.21 ms | 53.94 |
| 16 | 32 | 0.994 | 34.51 ms | 45.33 ms | 28.97 |
| 32 | 32 | 0.995 | 69.73 ms | 94.79 ms | 14.08 |

The 1M graph control is 1.000 recall at 3.67 ms sequentially and 1.80 ms with
four parallel shard workers (T234). At 0.993 recall, route 16 with
`index_nprobe=16` costs 19.73 ms p50: 5.4x the sequential graph control and
10.9x the four-worker control. The 0.994-0.995 rows cost 34.51-69.73 ms p50.

## Bytes per query

In the `nlist=32` receipt, the first range query at route `nprobe=1` reads
7.48 MB, about 3.6% of the 208 MB snapshot. The byte win is real, but the
latency cost is not. A remote reader that must read 7.5 MB to answer one query
is not a low-latency serving path.

## Decision

Do not build the 10M vector-shard layout. Keep vector sharding as an explicit
layout for byte-bounded or partition-local workloads, not as the next default
performance lane. The 32-shard result is a measured negative; it stays in the
record.

If vector routing is revisited, the promising direction is fewer shards with a
larger per-shard `nlist`, or a hybrid that routes coarsely and runs a graph
inside each shard. Neither is justified by this receipt.

## Changes

- `search_vector_shards()` and `VectorShardedDB.search()` accept
  `index_nprobe`, so routing and per-shard IVF probes are independent.
- `experiments/vector_stream_scale.py` accepts a real HDF5 corpus
  (`--corpus sift10m --data-dir ...`), computes exact truth for a subset,
  accepts `--index-nprobe`, and records a routing `--nprobe-sweep`.
- `tests/test_vector_shard.py` checks that `index_nprobe` reaches the IVF
  index and rejects a non-positive value.

## Receipts

- `labs/data/vector_shard_sift1m_32.json` (nlist 256)
- `labs/data/vector_shard_sift1m_32_n32.json` (nlist 32)
- `labs/data/vector_shard_sift1m_32_nprobe_sweep.json` (route x index probe)

## Commands

Command for the `nlist=32` receipt:

```bash
python -m experiments.vector_stream_scale \
  --corpus sift10m --data-dir /workspace/data/sift10m-bigann.hdf5 \
  --count 1000000 --queries 100 --shards 32 \
  --train-sample 50000 --train-iterations 10 --batch 50000 \
  --index e8ivf --nlist 32 --index-nprobe 8 \
  --nprobe-sweep 1,2,4,8,16,32 --compact --warm-index \
  --root /tmp/vs-sift1m-32-n32 \
  --out labs/data/vector_shard_sift1m_32_n32.json
```
