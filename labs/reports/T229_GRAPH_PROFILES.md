# T229: graph profiles for throughput and quality

Status: M=8, M=12, and M=16 measured on true SIFT 10M.

## Question

T226 showed the graph lane is the low-latency choice, but it used one
configuration: M=16, efConstruction=200, efSearch=256. That profile is 4.3x
slower to build than the q8 IVF lane. Can a smaller graph keep most of the
recall and recover build time, memory, and query throughput?

## Profiles

True SIFT 10M, 8 compact shards, 100 queries, exact L2 truth, `efSearch=256`:

| profile | M | efConstruction | recall@10 | p50 | p95 | p99 | QPS | batch p50 | batch QPS | RSS | index bytes | build wall |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| throughput | 8 | 128 | 0.978 | 3.63 ms | 4.20 ms | 5.01 ms | 276.35 | 1.25 ms | 803.00 | 3.69 GB | 3.76 GB | 1,534 s |
| balanced | 12 | 160 | 0.996 | 4.53 ms | 5.33 ms | 6.24 ms | 223.21 | 1.77 ms | 564.36 | 3.89 GB | 3.95 GB | 1,969 s |
| quality | 16 | 200 | 0.998 | 5.37 ms | 6.63 ms | 7.74 ms | 187.17 | 2.01 ms | 498.52 | 4.01 GB | 4.11 GB | 2,446 s |

The M=8 profile is **1.48x faster at p50**, **1.48x higher QPS**, and
**1.59x faster to build**. The index is only 8.6% smaller because the exact
vectors dominate the snapshot. It gives up 0.020 recall.

The M=12 profile gives up 0.002 recall for **1.18x lower p50**, **1.24x lower
p99**, **1.19x higher QPS**, **1.14x faster batch**, and a **1.24x faster
build**. Its index is 3.8% smaller. It is the best balanced profile when the
recall floor is 0.995.

## efSearch recovery

The M=8 graph can recover recall by searching wider, but then the latency
advantage disappears:

| efSearch | recall@10 | p50 | QPS |
| ---: | ---: | ---: | ---: |
| 256 | 0.978 | 3.63 ms | 276.35 |
| 384 | 0.984 | 5.15 ms | 196.30 |
| 512 | 0.990 | 6.54 ms | 154.50 |
| 768 | 0.995 | 9.97 ms | 102.50 |

M=16 with efSearch 256 reaches 0.998 at 5.37 ms, so it remains the quality
choice. M=8 is a throughput profile, not a drop-in replacement when the recall
floor is 0.99.

## 1M control

T234 measured the M=12 profile on the first 1M rows of the same true SIFT
corpus, 8 compact shards, 100 queries: 1.000 recall@10, 3.67 ms p50, and 280.73
QPS sequentially; four workers give 1.80 ms p50 and 557.57 QPS. See
`labs/reports/T234_PARALLEL_FANOUT.md` and the receipts
`labs/data/stream_sift1m_graph_m12_search1.json` and
`labs/data/stream_sift1m_graph_m12_search4.json`. Only M=12 has committed 1M
receipts, so this report does not rank M=8 against M=16 at 1M.

## Recommendation

Keep M=16 as the graph quality profile baseline. Document M=12 efC160 efS256 as
the balanced profile and M=8 efC128 efS256 as the throughput profile. Do not
change the product default without a target-corpus recall floor; the graph
lane is already opt-in.

## Receipts

- `labs/data/stream_sift10m_graph_m8.json`
- `labs/data/stream_sift10m_graph_m8_batch.json`
- `labs/data/stream_sift10m_graph_m12.json`
- `labs/data/stream_sift10m_graph_m12_batch.json`
- M=16 baseline: `labs/data/stream_sift10m_graph_ef256.json`

## Tests

`tests/test_graph_index.py` now checks that the M=8 / efConstruction=128 /
efSearch=256 profile survives a compact snapshot reopen.

## Commands

```bash
python -m experiments.stream_scale \
  --corpus sift10m --data-dir /workspace/data/sift10m-bigann.hdf5 \
  --count 10000000 --queries 100 --k 10 --shards 8 --index graph \
  --graph-m 8 --graph-ef-construction 128 --graph-ef-search 256 \
  --compact --warm-index --warmup --isolate-shards --workers 2 \
  --max-rss-mb 6000 --root /tmp/graph-m8-10m \
  --out labs/data/stream_sift10m_graph_m8.json

python -m experiments.stream_scale ... --resume --batch-queries \
  --out labs/data/stream_sift10m_graph_m8_batch.json
```
