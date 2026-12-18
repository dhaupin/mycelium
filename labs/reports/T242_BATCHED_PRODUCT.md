# T242 - Batched bounded product search

## Problem

`ShardedSearch` fanned a query list out one query at a time. Each shard's graph
index therefore saw one query per call and could not use FAISS's batch search,
even though `MyceliumKV.nearest_batch()` already shares one warmed index.

## Change

`ShardedSearch.search_batch(..., batch_queries=True)` sends the whole query
list to each resident shard's `nearest_batch()` once. Resident groups still
load and unload one at a time, results still merge by `(distance, key)`, and
the default per-query path is unchanged.

`experiments/product_fanout.py --batch-queries` measures the batch path. It
reports batch wall time (`batch_ms`) and batch throughput, not a per-query
p50.

## True SIFT 1M

8 compact graph shards, `M=12`, `efConstruction=160`, `efSearch=256`,
`resident_shards=4`, 4 search workers, 100 queries, 1.000 recall@10:

| Mode | RSS | p50 | QPS | Batch wall |
| --- | ---: | ---: | ---: | ---: |
| per-query | 1.08 GB | 2.03 ms | 496 | - |
| batch | 1.08 GB | - | 760 | 131.5 ms / 100 queries |

The batch path is 1.53x the per-query throughput at the same memory. Batch
wall is 1.32 ms per query amortized.

## True SIFT 10M

The 10M shard set was rebuilt with the same command and settings. The host
showed more variance than the T240 run, so the table reports the same-root
per-query control as well as the T240 reference.

| Mode | RSS | p50 | p95 | QPS | Batch wall |
| --- | ---: | ---: | ---: | ---: | ---: |
| per-query, same root | 9.80 GB | 2.69 ms | 4.02 ms | 355 | - |
| batch, same root | 9.81 GB | - | - | 552 | 181.0 ms / 100 queries |
| T240 per-query reference | 9.79 GB | 2.17 ms | 2.92 ms | 446 | - |

Batch is 1.56x the same-root per-query control and 1.24x the T240 reference.
Batch wall is 1.81 ms per query amortized. The absolute QPS spread between the
T240 and rebuilt per-query runs is host variance, not a code change; the
within-run comparison is the meaningful one.

## Reproduce

```bash
python -m experiments.stream_scale \
  --corpus sift10m --data-dir /workspace/data/sift10m-bigann.hdf5 \
  --count 1000000 --queries 100 --k 10 --shards 8 \
  --index graph --graph-m 12 --graph-ef-construction 160 \
  --graph-ef-search 256 --compact --warm-index \
  --isolate-shards --workers 2 \
  --root /tmp/product-sift1m --out /tmp/product-sift1m-build.json

python -m experiments.product_fanout \
  --root /tmp/product-sift1m \
  --corpus sift10m --data-dir /workspace/data/sift10m-bigann.hdf5 \
  --count 1000000 --queries 100 --k 10 --workers 4 \
  --ef-search 256 --warmup --resident-shards 4 --batch-queries \
  --out labs/data/product_fanout_sift1m_bounded_batch.json
```

## Verification

- `tests/test_sharded_search.py` compares per-query and batch results.
- `tests/test_product_fanout.py` covers the batch benchmark mode.
- Full Python suite and docs link check are recorded in the handoff.
