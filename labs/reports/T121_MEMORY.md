# T121: 1M query-path memory and reopen

> **Update 2026-12-16:** T141 later changes E8 IVF codes to the smallest safe
> dtype (`int8` on 1M SIFT), and T211/T226/T229 later measure true SIFT 10M on
> a 15.6 GB, 4-core host with streaming. The `int32` code statement and the
> headroom statement below are the T121 snapshot.

Date: 2026-12-12. Scope: SIFT1M, 1M x 128D, `e8ivf`, `nprobe=8`,
`compact=True`, `--warm-index --reopen`, 200 evaluation queries, 11 GB RSS
abort threshold. This is a 1M result, not a 10M claim.

## Result

| Metric | Value |
| --- | --- |
| Recall@10 | 0.99799 |
| p50 / p95 / p99 | 87.87 / 138.22 / 146.04 ms |
| QPS | 9.98 |
| Build | 1,136.76 s |
| Warm index | 342.89 s |
| Reopen | 105.58 s |
| First search after reopen | 133.52 ms |
| Peak RSS (in-process) | 10,415.8 MB |
| Snapshot | 241,774,222 bytes |
| Rerank bytes per query | 72,532 |
| Total wall time | 1,760.31 s |

The receipt is `labs/data/t121_1m.json`. There are no failures.

## What changed

The crashed session held two full indexes in one process. `close()` flushes and
releases the lock, but it does not free the index arrays; the reopen then built
or loaded a second copy next to the first.

- `experiments/scale_run.py` now deletes the build database and runs
  `gc.collect()` before `--reopen`. The observed RSS drops from 10.4 GB to
  2.68 GB at reopen, so the reopen no longer doubles the footprint.
- `D4IVFPQIndex` decodes codes in bounded chunks, gathers only candidate rows,
  and stores E8 codes as `int32` (D4 keys stay `int64`). Decoded chunks are
  `float32`.
- `MyceliumKV._ensure_index` hands its matrix to the IVF index without a second
  copy.
- `scale_run` accepts `--max-rss-mb` and aborts cleanly instead of letting the
  host OOM-kill the process.

## What still costs memory

The 10.4 GB peak is the build and warm path, not the reopen: the store keeps
the `_vectors` list and matrix, the IVF index keeps `int32` code chunks and
`float32` decoded chunks, and the compact snapshot keeps its own code array.
The 15 GB host survives this run, but it is not enough headroom for a 10M run
or a 24-hour soak.

The Python compact codec is the build bottleneck: about 1.07 ms per 128D
vector, or roughly 18 minutes per million on this host without the native
wheel. The optional `mycelium-db-native` wheel removes that cost; it was not
installed in this sandbox.

## Bytes per query caveat

`bytes_per_query` is the snapshot size scaled by the rerank candidate count
(72.5 KB here). It is not the ADC code-scan cost. At `nprobe=8` of `nlist=32`,
an IVF scan reads about 25% of the codes, or roughly 60 MB for this 241.8 MB
snapshot. A range-readable design needs persisted IVF list locality (CSR
offsets and ids), which is not part of MYCS4 v1 (T140); see ADR-55.

## Reproduce

```bash
python3 experiments/scale_run.py \
  --corpus sift1m --data-dir /workspace/data/sift-128-euclidean.hdf5 \
  --queries 200 --index e8ivf --nprobe 8 --compact \
  --warm-index --reopen --max-rss-mb 11000 \
  --path /tmp/t121-1m.db --out labs/data/t121_1m.json
```

The run takes about 30 minutes on four cores without the native wheel. Use a
durable host for the 24-hour soak; do not run it in the development sandbox.
