# T71 Node-only path decision

Decision: the live Vant path requires the Python sidecar. The Node snapshot
reader/writer remains an offline and read-only tool, not a full engine.

Receipt: HTTP `POST /search`, 32 dimensions, `top_k=10`, 30 self-queries,
flat index, one local sidecar process. The timing includes the HTTP round
trip but not query embedding.

| rows | p50 ms | p95 ms |
| ---: | ---: | ---: |
| 1,000 | 0.803 | 0.919 |
| 10,000 | 1.814 | 1.948 |

Raw data: `T71_NODE_PATH.json`.

`mycelium-db doctor` checks `/health` and fails closed with the sidecar start
command. See [DEPLOY.md](../../DEPLOY.md).
