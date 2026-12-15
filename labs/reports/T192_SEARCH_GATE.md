# T192: search-performance regression gate

Date: 2026-12-15
Branch: `perf/engine-pass`
Scope: CI guardrail for the search hot path. No runtime behavior change.

## What changed

- `experiments/search_perf.py` now writes the selected `chosen` row into its
  `mycelium-search-perf@1` receipt, so a gate can read the same plan the harness
  prints.
- `experiments/search_gate.py` compares the chosen plan's recall, p99, QPS, and
  bytes/query. It is data-only; exit 0 pass, 1 regression, 2 invalid input.
- `.github/workflows/scale-gate.yml` builds a native-off 20k search-perf
  candidate and gates it against
  `labs/data/search_perf_baseline_20k.json`.
- `tests/test_search_gate.py` covers pass, every failure kind, corpus mismatch,
  and schema validation.

## Baseline

20k synthetic, 64D, 50 queries, quick matrix, `MYCELIUM_NATIVE=off`:

```json
{
  "plan": {"kind": "fixed", "nprobe": 2, "candidates": 50},
  "recall_at_10": 0.982,
  "p99_ms": 0.348,
  "qps": 3862.629,
  "bytes_per_query": 12800.0
}
```

CI thresholds: recall drop <= 0.01, p99 growth <= 2x, QPS >= 60% of baseline,
bytes/query growth <= 2%. Timing is loose because shared runners vary; recall
and bytes are structural.

## Commands

```bash
python -m experiments.search_perf \
  --corpus synthetic --count 20000 --dim 64 --queries 50 \
  --matrix quick --path /tmp/search-perf.npz --out /tmp/search-perf.json
python -m experiments.search_gate \
  --baseline labs/data/search_perf_baseline_20k.json \
  --candidate /tmp/search-perf.json
```
