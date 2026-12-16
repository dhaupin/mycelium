# S6: cost model and CI regression gate

Date: 2026-12-12. Status: first slice implemented; this slice has no 10M or 24-hour run.

## What was built

- `experiments/cost_model.py` normalizes `mycelium-scale-run@1` receipts to one
  million vectors or queries: bytes per vector, bytes per query, RSS per 1M,
  build seconds per 1M, query seconds per 1M, CPU cost per 1M queries, build CPU
  cost per 1M vectors, and storage cost per 1M vectors per month.
- `experiments/scale_gate.py` compares a candidate receipt with a baseline and
  fails on recall, latency, QPS, RSS, bytes, or build regressions.
- `.github/workflows/scale-gate.yml` runs a fixed 20k synthetic flat build and
  gates it against `labs/data/s6_baseline_20k.json`.
- [docs/COST.md](../../docs/COST.md) documents the formulas, thresholds, and
  limits.

## Cost table

Rates: `$0.10/hour` compute and `$0.02/GB-month` storage. These are
illustrative inputs, not vendor quotes. Source:
`labs/data/s6_cost_model.json`, table: `labs/data/s6_cost_model.md`.

| Source | Corpus | Count | Index | Recall | p50 ms | QPS | B/vector | B/query | RSS/1M MB | Build s/1M | CPU $/1M queries |
| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| t121_1m.json | sift1m | 1,000,000 | e8ivf | 0.9980 | 87.87 | 9.98 | 241.77 | 72532.30 | 10415.8 | 1136.8 | 2.7833 |
| t123_1m.json | sift1m | 1,000,000 | e8ivf | 0.9985 | 13.48 | 65.74 | 241.77 | 72532.30 | 9622.9 | 62.6 | 0.4225 |
| stream_10m.json | synthetic-gaussian | 10,000,000 | flat | 0.9940 | 1005.30 | 0.93 | 184.92 | 1849226469.00 | 460.9 | 83.3 | 29.8686 |
| stream_scale_smoke.json | sift1m-subset | 20,000 | e8ivf | 0.9970 | 1.75 | 568.37 | 249.97 | 4999484.00 | 6355.0 | 1490.5 | 0.0489 |
| scale-run-100k.json | synthetic-gaussian | 100,000 | flat | 1.0000 | 19.35 | 49.17 | 239.54 | 23953594.00 | 3407.0 | 32.5 | 0.5649 |

## Observations

- T123's native query path cuts the 1M E8-IVF p50 from 87.87 ms to 13.48 ms and
  CPU cost from $2.7833 to $0.4225 per 1M queries. Bytes per vector and bytes per
  query are unchanged, so the gain is the query path, not a codec change.
- The 10M synthetic flat row reads 1.85 GB per query and costs $29.87 per 1M
  queries at the illustrative rate. Flat is a baseline, not a scale claim.
- The 20k E8-IVF smoke normalizes to 6.36 GB RSS per 1M and 1,490 s build per
  1M. Those are linear extrapolations from a 20k run; do not treat them as a 1M
  result.
- The 100k flat run normalizes to 3.4 GB RSS per 1M and $0.565 per 1M queries.

## CI gate

`labs/data/s6_baseline_20k.json` is a deterministic 20k synthetic flat receipt
(4 shards, 64D, 50 queries, compact, warm index). The workflow rebuilds it and
runs:

```text
python -m experiments.scale_gate \
  --baseline labs/data/s6_baseline_20k.json \
  --candidate /tmp/s6-candidate.json \
  --max-recall-drop 0.002 \
  --max-latency-regression 2.0 \
  --max-qps-regression 0.6 \
  --max-rss-regression 2.0 \
  --max-bytes-regression 0.02 \
  --max-build-regression 2.0
```

Local check: recall stayed 0.9960; bytes per vector 96.2786 -> 96.27955;
bytes per query 1,925,572 -> 1,925,591; every gate passed. The small byte
difference is shard distribution, not a format change.

The 2% byte gate is the deterministic regression signal. The 3x timing/RSS and
40%-QPS gates are deliberately loose because shared CI is noisy. Use the
stricter defaults from `docs/COST.md` on a dedicated host.

## Limits and next

- Compute cost only; storage is separate and network, replicas, backups, egress,
  and payloads are not modeled.
- S4 later closed its local service SLO slices (`S4_QUERY_SLO.md`,
  `S4_SERVICE_SLO.md`, `S4_REPLICAS.md`, `T166_SERVICE_THREADS.md`); S6 still
  does not claim a production SLO.
- S2 external baselines use a different schema and are not in the cost table yet.
- T211/T226/T229 later measured true SIFT 10M on a 4-core sandbox; a
  durable-host repeat and the in-progress T228 24-hour run remain open. The S3F
  preflight now prevents a 10M file from being labeled `sift1m`.
