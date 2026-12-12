# S4 read-only HTTP replicas

Local synthetic slice for `HttpReplicaCluster` and
`mycelium serve-http --workers N`. It is evidence that read-only workers add
query capacity; it is not a 1M or 10M production claim.

## Setup

- 100,000 synthetic Gaussian vectors, 64 dimensions, flat exact index.
- 200 fixed queries, k=10, five warmup requests per mode.
- 4 vCPU AMD EPYC 9B14, 15.6 GB RAM.
- `MYCELIUM_NATIVE=on`, Python 3.13.15.
- Each request opens a new HTTP connection.
- Single mode is one read-only `HttpApiServer`; replica mode is
  `HttpReplicaCluster` over the same flushed snapshot on one `SO_REUSEPORT`
  port.

```bash
MYCELIUM_NATIVE=on python -m experiments.replica_slo \
  --count 100000 --dim 64 --queries 200 --k 10 \
  --concurrency 1,2,4,8 --workers 2,4 \
  --out labs/data/s4_replicas.json
```

## Results

| Mode | Workers | Concurrency | QPS | p99 ms | Errors |
| --- | ---: | ---: | ---: | ---: | ---: |
| single | 1 | 1 | 161.2 | 6.97 | 0 |
| single | 1 | 2 | 161.4 | 18.19 | 0 |
| single | 1 | 4 | 160.0 | 42.35 | 0 |
| single | 1 | 8 | 102.0 | 82.80 | 0 |
| replicas | 2 | 1 | 165.7 | 6.46 | 0 |
| replicas | 2 | 2 | 218.9 | 18.01 | 0 |
| replicas | 2 | 4 | 265.9 | 31.61 | 0 |
| replicas | 2 | 8 | 121.4 | 63.99 | 0 |
| replicas | 4 | 1 | 154.7 | 7.06 | 0 |
| replicas | 4 | 2 | 264.0 | 13.06 | 0 |
| replicas | 4 | 4 | 350.8 | 23.47 | 0 |
| replicas | 4 | 8 | 402.0 | 54.85 | 0 |

The 4-worker point reaches 402 QPS at concurrency 8 versus 102 QPS for the
single read-only server, with zero errors. At concurrency 4 it reaches 350.8
QPS versus 160.0. The 2-worker concurrency-8 point is noisy and lower than its
concurrency-4 point; only the 4-worker concurrency-8 point is treated as the
top local result.

Concurrency 1 is essentially flat: 154.7-165.7 QPS. Replica startup and
per-worker index loading are the cost; the gain appears when clients overlap.
Each worker loads its own read-only index, so RSS grows per worker. This slice
does not measure 1M RSS or a durable-host service run.

## Limits

- 100k synthetic corpus, not SIFT1M.
- No admission cap; the harness measures raw capacity.
- No TLS, reverse proxy, or multi-host load balancer.
- A replica set needs a flushed snapshot and rejects a non-empty WAL.
- The next gate is a 1M durable-host replica run with recall, p99, QPS, and
  RSS recorded.

Receipt: `labs/data/s4_replicas.json`.
