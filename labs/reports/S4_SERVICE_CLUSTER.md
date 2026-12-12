# S4c: forked read-only HTTP workers

Date: 2026-12-12. Scope: one local 100k synthetic collection, flat exact search,
read-only concurrent searches, 1/2/4 forked HTTP workers, 100 queries, k=10,
per-worker cap 16. This is not a 1M or 10M production SLO claim.

## Method

`experiments/service_cluster.py` builds a deterministic 100k x 64D collection,
closes it, and starts:

```bash
mycelium serve-http /tmp/cluster.npz \
  --read-only --workers N --warm-index \
  --host 127.0.0.1 --port <free> --max-concurrent 16 \
  --request-timeout 30
```

The parent opens the read-only database and warms the index, then forks. Workers
share the read-only arrays copy-on-write and bind the same port with
`SO_REUSEPORT`. Each worker gets `RAYON_NUM_THREADS=max(1, cores/workers)`.
Read-only `HttpApiServer` instances use the S4b concurrent read path, so requests
do not take the writable-path process lock.

The harness sends one fixed query set at concurrency 1, 2, 4, and 8. Each
request opens a new HTTP connection. Three warmup requests are excluded. The
receipts are `mycelium-service-slo@1` with `server.workers`,
`server.mode=forked-workers`, and `server.request_timeout_s=30`. `/health` and
`/v1/metrics` expose active/peak requests, active/peak connections, admission
rejections, and socket timeouts.

Reproduce:

```bash
for workers in 1 2 4; do
  python -m experiments.service_cluster \
    --count 100000 --dim 64 --queries 100 --k 10 \
    --concurrency 1,2,4,8 --workers "$workers" --max-concurrent 16 \
    --request-timeout 30 --warmup 3 \
    --out "labs/data/s4_service_cluster_${workers}.json"
done
```

## Results

All main runs have recall@10 1.0000 and 0 errors.

| Workers | Concurrency | p50 ms | p95 ms | p99 ms | QPS | Success QPS |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1 | 22.18 | 23.28 | 23.71 | 44.5 | 44.5 |
| 1 | 2 | 24.91 | 29.58 | 30.48 | 77.9 | 77.9 |
| 1 | 4 | 42.49 | 56.61 | 73.10 | 90.3 | 90.3 |
| 1 | 8 | 91.73 | 121.29 | 132.29 | 86.5 | 86.5 |
| 2 | 1 | 21.91 | 23.63 | 25.09 | 44.9 | 44.9 |
| 2 | 2 | 29.53 | 32.60 | 33.51 | 66.9 | 66.9 |
| 2 | 4 | 45.83 | 53.02 | 54.16 | 85.2 | 85.2 |
| 2 | 8 | 89.39 | 126.42 | 144.90 | 88.1 | 88.1 |
| 4 | 1 | 20.73 | 22.05 | 49.70 | 46.4 | 46.4 |
| 4 | 2 | 22.98 | 30.73 | 32.49 | 80.7 | 80.7 |
| 4 | 4 | 41.56 | 47.74 | 51.35 | 94.2 | 94.2 |
| 4 | 8 | 89.47 | 126.15 | 134.75 | 87.1 | 87.1 |

Receipts: `../data/s4_service_cluster_1.json`,
`../data/s4_service_cluster_2.json`, `../data/s4_service_cluster_4.json`.

## Findings

- Read-only concurrent searches make one process scale from 44.5 QPS at
  concurrency 1 to 90.3 QPS at concurrency 4. The 1M S4b slice shows the same
  effect: ~69 QPS on the read-only path.
- Forked workers do not add throughput on this host. Four workers reach 94.2
  QPS at concurrency 4, about 4% above one process, and 87.1 QPS at concurrency
  8, effectively flat. Two workers are also within noise.
- The earlier 47.4 -> 81.9 QPS result was measured before the read-only
  concurrent path merged. At that time the writable-style process lock
  serialized each process, so extra processes added capacity. With concurrent
  reads, one process already uses the four vCPUs; more processes mostly
  oversubscribe them.
- Tail latency does not improve: at concurrency 8, p99 is 132.29 ms for one
  worker, 144.90 ms for two, and 134.75 ms for four. The 1M p99 20 ms gate
  remains open.
- A four-worker drill with `--max-concurrent 2` produced 503s at concurrency 4
  and 8 (16 and 61 rejections), because the per-worker cap is not a cluster-wide
  admission limit and `SO_REUSEPORT` can distribute unevenly. Receipt:
  `../data/s4_service_cluster_4_cap2.json`. Use a cap sized for the
  distribution, or add a cluster-level queue.

## Verdict

The forked read-only worker path works and is opt-in, but it is not a QPS win on
this host once read-only searches are concurrent. Its remaining value is process
isolation, restart/failure containment, and hosts where one process cannot use
all cores. Keep the default at one process.

S4 remains open. The next measurement is a 1M read-only concurrent service run
on a durable host, with cluster-level admission and request timeouts. The 10M
and 24-hour gates still need a durable host.

Limits: 100k synthetic data, one collection, no TLS, no writes, no cluster-wide
queue, and a four-vCPU local sandbox with two physical cores. `--request-timeout`
bounds socket reads/writes and idle keep-alive, not a running search. The 1M gate
is not closed by this slice.

Docs: [SERVICE.md](../../docs/SERVICE.md).
