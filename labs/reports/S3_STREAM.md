# S3 streaming loader and MYCS4 vector fanout

Date: 2026-12-12. Scope: host-independent work for the 10M gate. The 20k and
2k runs below are bounded smoke evidence, not a 10M claim.

## Streaming loader

`experiments/stream_scale.py` replaces the all-in-memory path for the 10M run:

- synthetic data is generated in fixed 4,096-row blocks, so a row does not
  depend on the requested batch size;
- HDF5 data is read one batch at a time from `train`;
- each key-hash shard is built and closed before the next one starts;
- exact ground truth is computed in chunks;
- `--max-rss-mb` writes a failure receipt instead of letting the OOM killer
  end the process.

The receipt uses `mycelium-scale-run@1`, so the normal validator checks it:

```bash
python experiments/scale_contract.py validate labs/data/stream_scale_smoke.json
```

## 20k SIFT smoke

SIFT1M first 20,000 vectors, 128D, 100 queries, 4 key-hash shards, `e8ivf`,
`nprobe=8`, compact, warm index:

| Metric | Value |
| --- | ---: |
| Recall@10 | 0.9970 |
| p50 / p95 / p99 | 1.75 / 1.86 / 1.96 ms |
| QPS | 568.4 |
| Peak RSS | 127.1 MB |
| Snapshot | 5.0 MB |
| Build | 29.81 s |
| Index warm | 7.30 s |
| Shards | 4,956 / 5,025 / 5,050 / 4,969 |

Latency is the sum of the per-shard search times for a query, measured while
one shard is loaded at a time. It is not a multi-threaded fanout number.

Receipt: `labs/data/stream_scale_smoke.json`.

This proves the chunked loader, shard build, exact truth, and receipt contract
on a real corpus. It does not prove 10M throughput or memory.

## MYCS4 vector-routed fanout

`VectorShardedDB.export_portable(format="mycs4")` writes one MYCS4 per shard
plus a centroid manifest. `VectorShardedRemote` opens only headers and
manifests, routes a query to `nprobe` shards, reads each probed shard's code
section once, and fetches keys/payloads only for the local top-k.

2,000 x 64D synthetic, 4 vector shards, compact, 100 queries, cold query
measurement (the decoded shard cache is cleared before each query):

| nprobe | Recall@10 | Bytes/query | Fraction of snapshot | p50 |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 0.3960 | 47,182 | 18.1% | 26.5 ms |
| 2 | 0.6720 | 94,275 | 36.1% | 54.7 ms |
| 4 | 0.9960 | 187,898 | 71.9% | 107.2 ms |

Receipt: `labs/data/vector_fanout_receipt.json`.

The fraction is below 100% even at `nprobe=4` because keys and payloads are
fetched only for the top-k; the code section is the dominant read. Recall is
for random Gaussian data, where vector routing is weak; the point of this
receipt is the byte path, not a corpus frontier.

## What remains

The 10M run needs a host with enough RAM and the native wheel. The streaming
path bounds the working set to one shard plus one batch, but the pure-Python
compact codec is still about 1.07 ms/vector. With four shards of 2.5M vectors,
expect a multi-hour build without native code and tens of GB of disk.

Node now has the matching reader: `VectorShardedRemote` in
`integrations/vant/lib/mycelium-range.js` validates the portable manifest,
routes with `routeVectorShards()`, and reads only probed shard ranges. The Node
test serves the Python export over HTTP and matches the Python top-k. The next
fanout slice is to repeat the vector-routed measurement at 200k/1M and then 10M.

## Reproduce

```bash
python -m experiments.stream_scale \
  --corpus sift1m --data-dir /workspace/data/sift-128-euclidean.hdf5 \
  --count 20000 --queries 100 --shards 4 --index e8ivf --nprobe 8 \
  --batch 5000 --compact --warm-index --max-rss-mb 8000 \
  --root /tmp/stream-sift20k --out labs/data/stream_scale_smoke.json

python -m experiments.vector_fanout_receipt \
  --count 2000 --dim 64 --queries 100 --shards 4 \
  --root /tmp/vector-fanout --out labs/data/vector_fanout_receipt.json
```
