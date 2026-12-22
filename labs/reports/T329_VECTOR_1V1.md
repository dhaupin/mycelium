# T329-VECTOR-AGQRR: one vector workload against pgvector and Qdrant

`experiments/vector_1v1.py` loads the same SIFT1M slice into Mycelium, pgvector
17 (HNSW), and Qdrant 1.21 (HNSW), then asks each for the same top-10. It
records build time, on-disk bytes, recall against exact squared-L2 truth, and
the p50/p95/p99 latency and QPS of a sequential query loop. Every engine gets
five warm-up queries before the clock starts, so a first-query index build
cannot land in a percentile.

```bash
python -m experiments.vector_1v1 --vectors 1000000 --queries 200 \
  --mycelium-nprobe 8 16 --ef-search 40 100 --hnsw-ef 64 128 --out /tmp/vec_1m.json
```

Host: 4 cores, 15.6 GB, one container each for `pgvector/pgvector:pg17` and
`qdrant/qdrant:1.21.0`. Mycelium runs in-process, so its latency has no socket
hop; that is the deployment shape it is compared in, and it is called out
rather than corrected for.

## 1M x 128, 200 queries, k=10

| engine | build | snapshot | recall@10 | p50 | p99 | QPS |
| --- | --- | --- | --- | --- | --- | --- |
| mycelium `e8ivf` nprobe 8 | 37.7 s | 181 MB | 0.9995 | 6.11 ms | 8.59 ms | 161 |
| mycelium `e8ivf` nprobe 16 | 35.7 s | 181 MB | 1.0000 | 9.78 ms | 12.51 ms | 102 |
| pgvector HNSW m=16 ef_search 40 | 3,523 s | 1,427 MB | 0.9610 | 4.07 ms | 10.34 ms | 228 |
| pgvector HNSW m=16 ef_search 100 | 3,517 s | 1,427 MB | 0.9923 | 8.22 ms | 17.69 ms | 124 |
| Qdrant HNSW m=16 hnsw_ef 64 | 119 s | 875 MB | 0.9697 | 5.00 ms | 6.84 ms | 201 |
| Qdrant HNSW m=16 hnsw_ef 128 | 105 s | 875 MB | 0.9913 | 5.30 ms | 7.73 ms | 185 |

At a matched recall near 0.99, Mycelium is faster than pgvector (6.11 ms
against 8.22 ms at a higher 0.9995 recall) and 1.3x its QPS, with a snapshot
7.9x smaller and a build 93x shorter. Qdrant is 1.15x faster at p50 for a
lower 0.9913 recall, and its build is 2.8x shorter; it is a purpose-built
server with an HTTP hop, so that is the expected shape of the trade.

## 200k x 128, 200 queries, k=10

| engine | build | snapshot | recall@10 | p50 | p99 | QPS |
| --- | --- | --- | --- | --- | --- | --- |
| mycelium `e8ivf` nprobe 8 | 7.0 s | 36.3 MB | 0.9985 | 1.67 ms | 1.97 ms | 630 |
| mycelium `e8ivf` nprobe 16 | 6.8 s | 36.3 MB | 1.0000 | 2.47 ms | 3.92 ms | 404 |
| pgvector ef_search 40 | 159 s | 288 MB | 0.9728 | 1.77 ms | 2.78 ms | 562 |
| pgvector ef_search 100 | 162 s | 288 MB | 0.9959 | 3.13 ms | 6.54 ms | 319 |
| Qdrant hnsw_ef 64 | 26 s | 314 MB | 0.9826 | 4.58 ms | 8.70 ms | 216 |
| Qdrant hnsw_ef 128 | 21 s | 314 MB | 0.9954 | 5.07 ms | 8.07 ms | 193 |

The shape holds: at 200k the snapshot is 7.9x smaller than pgvector's, the
build is 23x shorter, and the lowest p50 among the points that clear 0.995
recall is Mycelium's 1.67 ms (`e8ivf` nprobe 8, table above; pgvector
ef_search 100 is 3.13 ms at 0.9959).

## What the numbers do not say

* **Build memory.** The in-process 1M build peaks near 5.0 GB RSS (T164 measured
  4.82 GB on the search path). pgvector's container holds 1.52 GB and Qdrant's
  635 MB. Mycelium's *artifact* is the smallest; its *build* is the hungriest.
* **Recall is exact truth.** Truth is squared-L2 top-10 over the same base set,
  computed in chunks, not the corpus `neighbors` field, so the slice is honest
  at any size.
* **Single query at a time.** QPS is one sequential client. It measures the
  engine, not a serving fleet; Mycelium's HTTP and replica lanes are measured
  separately in `docs/SERVICE.md`.
* **One index per engine.** pgvector and Qdrant are HNSW only, Mycelium is
  `e8ivf`. The graph lane (`index="graph"`, faiss HNSW) exists but needs
  `mycelium-db[graph]`; it is not in this comparison.

## Harness notes worth keeping

* Qdrant's default `indexing_threshold` leaves an appendable segment
  unindexed, and an unindexed search is a brute-force scan. The first run
  reported 1.000 recall at 6.9 ms on 200k, which is a scan, not HNSW. The
  collection now sets `indexing_threshold=1`, one default segment, one
  optimizer thread, and waits for `indexed_vectors_count >= points_count`
  before timing. With that, `hnsw_ef` changes both recall and latency as it
  should (0.9826 -> 0.9954 at 200k).
* pgvector rebuilds the table and the HNSW index once per `ef_search` value in
  this harness, which is why each 1M row costs ~58 minutes. The index build is
  the wall time, not the load.
* Both server legs use `m=16, ef_construction=200`; Mycelium uses its default
  `e8ivf` list layout (one list per 4,096 vectors, capped at 256).
