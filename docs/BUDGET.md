---
permalink: budget
layout: default
title: "Query budgets and explain"
description: "MyceliumDB.search_with_budget() turns a search into an explicit contract."
---

# Query budgets and explain

`MyceliumDB.search_with_budget()` turns a search into an explicit contract. The
caller asks for an outcome, and the result reports what the engine actually did.

```python
result = db.search_with_budget(
    query,
    k=10,
    where={"tenant": "acme"},
    budget={
        "recall_target": 0.95,
        "latency_budget_ms": 20,
        "bytes_budget": 250_000,
        "max_candidates": 300,
        "nprobe": 8,
        "source": "vectors",
    },
)
for match in result.matches:
    ...
print(result.explain.to_dict())
```

The budget fields are all optional:

| Field | Meaning |
| --- | --- |
| `recall_target` | Requested recall in `[0, 1]`. It is a target, never a guarantee. |
| `latency_budget_ms` | Wall-clock limit for this call. |
| `bytes_budget` | Estimated candidate bytes the planner may touch. |
| `max_candidates` | Candidate cap for indexes that expose one. |
| `nprobe` | IVF probe count for indexes that expose one. |
| `source` | `vectors` or `codes`; defaults to what the handle scans. |

`explain` contains `lane`, `index`, `source`, `candidates`, `nprobe`, `shards`,
`bytes_read`, `bytes_estimated`, `latency_ms`, `recall_target`,
`estimated_recall`, `recall_target_met`, `budget_met`, and `fallback`.

## What the planner can and cannot do

- A flat exact vector scan reports `estimated_recall=1.0`. A code-only scan
  (`source="codes"`) reports `estimated_recall=None` because decoded codes can
  lose recall. `bytes_read` is `candidates * dim * 8` for `source="vectors"`
  and `candidates * code_nbytes` for `source="codes"`. Flat scans cannot honor
  `max_candidates`; they keep the full scan, set
  `fallback="candidates_not_supported"`, and report `budget_met=false`.
- An approximate index reports `estimated_recall=None` unless a calibration
  exists. Do not read `None` as zero recall.
- IVF indexes accept `nprobe` and candidate caps; PQ indexes accept candidate
  caps only. A `nprobe` on another index sets `fallback="nprobe_not_supported"`
  and `budget_met=false`. When an approximate index supports candidate caps and
  a byte budget is smaller than the requested candidate set, the planner reduces
  candidates and records `fallback="candidates_reduced"`.
- A code-only search decodes every code, so `candidates` is the full collection
  even when a payload filter is present. That keeps the byte report honest.
- A filter that can use the payload index reduces `candidates` to the indexed
  candidate set. A filter that cannot use the index still scans everything.
- `latency_budget_ms` is checked after the call. If it is exceeded, the result
  sets `budget_met=false` and reports `fallback="latency_budget_exceeded"` when
  no earlier fallback applies. The planner does not silently claim success. A
  bytes overrun reports `fallback="bytes_budget_exceeded"`.
- `shards` is `1` for a single database. The vector-shard range readers report
  their own shard counts and byte totals in `last_search`; `SearchExplain`
  currently covers one database.

## Calibration-backed plans

A calibration receipt turns measured search rows into a planner input:

```bash
python -m experiments.search_perf \
  --corpus digits --queries 200 \
  --out labs/data/search_perf_digits.json
```

```python
from mycelium import MyceliumDB, SearchCalibration

calibration = SearchCalibration.from_receipt(
    "labs/data/search_perf_digits.json"
)
result = db.search_with_budget(
    query,
    k=10,
    budget={"recall_target": 0.98, "latency_budget_ms": 10},
    calibration=calibration,
)
print(result.explain.to_dict())
```

The calibration must match the database index and dimension. The committed
`labs/data/search_perf_digits.json` receipt is a 64D `e8ivf` measurement on
sklearn digits. Only fixed-plan rows are eligible; adaptive rows stay in the
receipt for analysis. The planner picks the
lowest-p99 row that meets the recall target and optional p99 budget. Without a
recall target it picks the lowest-p99 fixed row, with p50 as the tie-breaker,
under the optional p99 and byte limits. If no row meets a recall request, it returns
`fallback="calibration_no_plan"` and `budget_met=false` instead of inventing a
recall estimate.

Calibration is corpus-specific evidence, not a guarantee. Re-run the harness
when the corpus, lane, index, or query distribution changes. The default lane
and default `nprobe`/`candidates` do not change when a calibration is used.

## CLI

```bash
mycelium search ./vectors.npz \
  --vector '[0.1, 0.2, ...]' \
  --budget '{"bytes_budget": 250000, "recall_target": 0.95}' \
  --calibration labs/data/search_perf_digits.json \
  --json
```

Use a 64D `e8ivf` database and query for this receipt. The output has a `budget`
object with the same fields as `explain`. `--source codes` ranks decoded codes;
it requires a compact database with fitted codes, so flush first. A calibration
without a budget selects the lowest-p99 measured fixed plan, so
`--calibration` alone is a useful smoke test.

## Tests

```bash
python -m pytest -q tests/test_search_budget.py tests/test_search_calibration.py tests/test_search_perf.py tests/test_cli.py
```
