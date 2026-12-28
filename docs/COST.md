---
permalink: cost
layout: default
title: "Cost model and scale regression gate"
description: "experiments/cost_model.py normalizes a mycelium-scale-run@1 receipt to one million vectors or queries."
---

# Cost model and scale regression gate

`experiments/cost_model.py` normalizes a `mycelium-scale-run@1` receipt to one
million vectors or queries. `experiments/scale_gate.py` compares a candidate
receipt with a baseline and fails on a measured regression.

The model reports CPU time cost and an illustrative storage charge in each
JSON row; the markdown table prints CPU cost only. Pass `--storage-gb-month 0`
to zero the storage charge. It is not a cloud quote: rates are inputs, not
vendor prices.

## Normalized metrics

For a receipt with `count` vectors, `index_bytes`, `rss_mb`, `build_s`, and
`qps`:

```text
bytes_per_vector        = index_bytes / count
bytes_per_query         = receipt.metrics.bytes_per_query
rss_per_million_mb      = rss_mb / (count / 1_000_000)
build_s_per_million     = build_s / (count / 1_000_000)
query_s_per_million     = 1_000_000 / qps
cpu_cost_per_million_queries =
    query_s_per_million / 3600 * hourly_rate
build_cpu_cost_per_million_vectors =
    build_s_per_million / 3600 * hourly_rate
storage_cost_per_million_vectors_month =
    index_bytes / 1e9 * (1_000_000 / count) * storage_gb_month
```

`bytes_per_query` is the receipt's own basis. Flat scans read the full snapshot;
E8-IVF reports rerank-candidate bytes. Do not compare a flat `bytes_per_query`
with an E8-IVF one as if they measured the same read.

`rss_per_million_mb` and `build_s_per_million` are linear normalizations. They
are useful for comparing runs at different sizes, but a 20k run does not prove a
1M memory or build result.

## Usage

```bash
python -m experiments.cost_model \
  labs/data/t121_1m.json labs/data/t123_1m.json labs/data/stream_10m.json \
  --hourly-rate 0.10 --storage-gb-month 0.02 \
  --out labs/data/s6_cost_model.json \
  --markdown-out labs/data/s6_cost_model.md
```

The default rates are illustrative. Pass the rates for the host or cloud you
are comparing.

## Regression gate

```bash
python -m experiments.scale_gate \
  --baseline labs/data/s6_baseline_20k.json \
  --candidate /tmp/s6-candidate.json
```

Exit codes:

- `0`: every gated metric is within tolerance;
- `1`: at least one regression;
- `2`: invalid input, corpus mismatch, or index mismatch.

Default rules:

| Metric | Rule |
| --- | --- |
| `recall_at_10` | candidate >= baseline - 0.005 |
| `p50_ms`, `p95_ms`, `p99_ms` | candidate <= baseline * 1.25 |
| `qps` | candidate >= baseline * 0.80 |
| `rss_mb` | candidate <= baseline * 1.25 |
| `bytes_per_vector` | candidate <= baseline * 1.10 |
| `bytes_per_query` | candidate <= baseline * 1.10 |
| `build_s` | candidate <= baseline * 1.25 |

The gate requires the same corpus name, dimension, count, and index. It is
data-only: it never runs a benchmark.

## CI

`.github/workflows/scale-gate.yml` runs a fixed 20k synthetic flat build and
compares it with `labs/data/s6_baseline_20k.json`. Shared CI is noisy, so the
workflow tightens the deterministic checks and loosens the timing and memory
checks:

```text
recall drop <= 0.002
bytes/vector and bytes/query growth <= 2%
p50/p95/p99 <= 3x baseline
qps >= 40% of baseline
RSS <= 3x baseline
build <= 3x baseline
```

The 2% byte gate catches codec or snapshot growth. The loose timing gates catch
large regressions without failing on shared-runner noise. A dedicated benchmark
host should use the stricter defaults.

## Search hot-path gate

`experiments/search_gate.py` reads two `mycelium-search-perf@1` receipts and
compares the selected `chosen` plan:

```bash
python -m experiments.search_perf \
  --corpus synthetic --count 20000 --dim 64 --queries 50 \
  --matrix quick --path /tmp/search-perf.npz --out /tmp/search-perf.json
python -m experiments.search_gate \
  --baseline labs/data/search_perf_baseline_20k.json \
  --candidate /tmp/search-perf.json
```

Exit `0` is pass, `1` is a regression, and `2` is invalid input. The gate checks
recall, p99, QPS, and `bytes_per_query`; the baseline is native-off so CI and a
local pure-Python run compare the same path. `scale-gate.yml` runs this pair
after the flat scale gate. Report: `labs/reports/T192_SEARCH_GATE.md`.

The gate compares metrics across plans, so CI passes
`--pin-baseline-plan labs/data/search_perf_baseline_20k.json` to `search_perf`.
The candidate measures and selects the baseline's own plan, and a noisy runner
cannot turn a plan change into a false `bytes_per_query` regression. Without a
pin, `search_gate` reports `plan_changed`; add `--require-same-plan` to fail on
a plan change explicitly.

Receipts also carry a `provenance` block: git commit and dirty flag, corpus
hash, normalized result-affecting config, and a source fingerprint over the
perf harness and store search files. `search_gate` validates the baseline and
candidate provenance first and fails closed (exit 2) when provenance is
missing, a config or corpus hash differs, a commit is not an ancestor, or a
fingerprinted source file changed. The error names the changed files and the
regeneration command. Regenerate the baseline after any fingerprinted source
change; `scale-gate.yml` checks out full history and requires the pinned plan.
Report: `labs/reports/T379_SEARCH_BASELINE_PROVENANCE.md`.

## Limits

- Compute cost uses only hourly rate and query/build time; storage uses only
  index bytes, and network, replicas, backups, egress, and payloads are not
  modeled.
- The 20k CI baseline is a structural regression check, not a 1M or 10M claim.
- S4 concurrency and p99-under-load are measured in `labs/reports/S4_QUERY_SLO.md`
  and `labs/reports/S4_SERVICE_SLO.md`; this cost model does not include them.
- S2 external baselines use a different schema and are not normalized by this
  model.

The measured table and CI gate record are in
[S6_COST_MODEL.md](https://github.com/dhaupin/mycelium/blob/main/labs/reports/S6_COST_MODEL.md).
