# T236 - Performance: product `ShardedDB` fanout

Status: measured on true SIFT 1M and 10M.

## Question

`experiments.stream_scale` measured a benchmark-owned bounded fanout. Does the
product `ShardedDB.search(search_workers=N)` path keep the same recall and give
the same latency win when it opens the shard directory directly?

## Method

`experiments/product_fanout.py` opens the `mycelium-shard-manifest@1`
directory with `ShardedDB(..., readonly=True)`. It computes exact top-k truth
once, then for each worker count warms the first query and times the queries
one at a time. GC is paused during timed search. `--index-only` uses
`load_vectors=False`, which keeps the persisted graph blobs and skips decoded
vectors.

Build command:

```bash
python -m experiments.stream_scale \
  --corpus sift10m --data-dir /workspace/data/sift10m-bigann.hdf5 \
  --count 1000000 --queries 100 --k 10 --shards 8 \
  --index graph --graph-m 12 --graph-ef-construction 160 \
  --graph-ef-search 256 --compact --warm-index \
  --isolate-shards --workers 2 \
  --root /tmp/product-sift1m --out /tmp/product-sift1m-build.json
```

Measure command:

```bash
python -m experiments.product_fanout \
  --root /tmp/product-sift1m \
  --corpus sift10m --data-dir /workspace/data/sift10m-bigann.hdf5 \
  --count 1000000 --queries 100 --k 10 --workers 1,2,4,8 \
  --ef-search 256 --warmup \
  --out labs/data/product_fanout_sift1m_vectors.json
```

## True SIFT 1M

8 compact graph shards, `M=12`, `efConstruction=160`, `efSearch=256`.

| Load | Workers | Recall@10 | p50 ms | p99 ms | QPS | RSS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| vectors | 1 | 1.000 | 3.70 | 4.42 | 279.25 | 1.87 GB |
| vectors | 2 | 1.000 | 2.48 | 2.82 | 414.23 | 1.87 GB |
| vectors | 4 | 1.000 | 2.13 | 2.80 | 476.62 | 1.87 GB |
| vectors | 8 | 1.000 | 2.21 | 2.90 | 445.92 | 1.87 GB |
| index-only | 1 | 1.000 | 3.70 | 4.50 | 279.45 | 0.95 GB |
| index-only | 2 | 1.000 | 2.52 | 3.47 | 405.27 | 0.95 GB |
| index-only | 4 | 1.000 | 2.14 | 2.60 | 474.44 | 0.95 GB |
| index-only | 8 | 1.000 | 2.19 | 3.32 | 447.19 | 0.95 GB |

Load time: 16.28 s with vectors, 4.26 s index-only. Four workers are the
practical peak on this four-core host; eight workers add overhead. The product
path keeps the same recall as the benchmark path.

## True SIFT 10M

8 compact graph shards, `M=12`, `efConstruction=160`, `efSearch=256`, built
with two isolated workers. Each shard holds 1,249,394-1,250,573 records and
about 494 MB (the T234 layout); the T234 two-worker build wall was 2,153 s.

| Load | Workers | Recall@10 | p50 ms | p95 ms | p99 ms | QPS | RSS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| index-only | 1 | 0.996 | 4.99 | 5.84 | 6.17 | 205.26 | 8.76 GB |
| index-only | 2 | 0.996 | 3.23 | 3.70 | 3.83 | 314.10 | 8.76 GB |
| index-only | 4 | 0.996 | 2.68 | 3.09 | 3.39 | 374.70 | 8.76 GB |
| index-only | 8 | 0.996 | 2.84 | 3.68 | 4.02 | 342.30 | 8.76 GB |

Index-only load took 62.9 s. Four workers cut p50 from 4.99 ms to 2.68 ms
(1.86x) and raised throughput from 205 to 375 QPS at the same 0.996 recall.
Eight workers are slower than four on this four-core host.

The full-vector 10M product handle was not measured. `ShardedDB` opens every
shard and decodes every vector, so the attempt exceeded the 15 GB host before
measurement could finish. The index-only handle is the memory-safe product path
at 10M. The 1M run shows the vector and index-only handles have the same recall
and close latency.

## Limits

`ShardedDB` loads every shard at open. It does not implement the bounded
resident-group load from `stream_scale`; the 10M index-only handle is the
memory-safe product path on this host.
