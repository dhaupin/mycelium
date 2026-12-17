# S4 read-only HTTP replicas

Local synthetic slice for `HttpReplicaCluster` and
`mycelium serve-http --workers N`. It is evidence that read-only workers add
query capacity; it is not a 1M or 10M production claim.

> **Update 2026-12-16:** T142 later measured four forked workers over one warmed
> 1M snapshot at 1.33 GB total PSS (`T141_COMPACT_STORAGE.md`). That is a memory
> result; the 100k service and memory slices below remain the measured local
> service evidence, and a durable-host 1M service run is still open.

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
The default replica path now opens and warms one read-only snapshot in the
parent, then forks, so workers share arrays copy-on-write. `preload=False` (or
`--no-preload`) keeps the older per-worker load path. The 402 QPS result above
was measured before that change and is unchanged as a query-capacity result.

## Shared snapshot memory

The preload path was measured separately with
`python -m experiments.replica_memory --count 100000 --dim 64 --workers 4`.
It builds one 100k x 64D synthetic snapshot, starts four warmed workers in each
mode, and sums PSS across the parent and workers from
`/proc/<pid>/smaps_rollup`:

| Mode | Parent PSS | Worker PSS | Total PSS | Total RSS |
| --- | ---: | ---: | ---: | ---: |
| preload (COW) | 69.0 MB | 54.2-54.8 MB | 286.4 MB | 1131.6 MB |
| per-worker | 80.3 MB | 208.9-209.6 MB | 916.6 MB | 1029.6 MB |

The preloaded set saves 630.2 MB of PSS, or 68.8%, at the same worker count.
RSS is not a useful comparison here because shared pages are counted in every
process. This is a Linux-local 100k measurement, not a 1M RSS claim. Receipt:
`labs/data/s4_replica_memory.json`.

This slice does not measure 1M RSS or a durable-host service run.

## Limits

- 100k synthetic corpus, not SIFT1M.
- No admission cap; the harness measures raw capacity. The memory harness
  reports PSS on Linux only.
- No TLS, reverse proxy, or multi-host load balancer.
- A replica set needs a flushed snapshot and rejects a non-empty WAL.
- A 1M durable-host replica run with recall, p99, QPS, and RSS recorded remains
  unmeasured; S4 closed on the single-process query-SLO gate and local replica
  slices (`S4_QUERY_SLO.md`).

Receipt: `labs/data/s4_replicas.json`.
