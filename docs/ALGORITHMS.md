---
permalink: algorithms
layout: default
title: "Algorithm arena"
description: "A data-only community registry and deterministic arena for codec lanes."
---

# Algorithm arena

Mycelium is a community-driven codec engine. The arena makes codec ideas
comparable on fixed data before anyone changes a default lane. It never runs
code supplied in a JSON file.

## What is in the arena

- **Data-only registry:** `mycelium/store/algo_registry.py` declares built-in
  algorithm families (`d4.packed`, `e8.packed`, `e8.residual`, `scalar.int8`),
  their codec ids, parameter grids, byte formulas, and status. If an optional
  in-process codec module (`mycelium.store.codec_hp`) is present or a new codec
  is registered in the core codec registry, the arena can include its
  declaration. Loaded data never names a module or import path.
- **Deterministic arena:** `experiments/algo_arena.py` evaluates fixed splits of
  digits, 20 Newsgroups LSA, repository text LSA, and synthetic clustered
  vectors. Each run reports bytes, compression, MSE, top-1/top-10 recall,
  exact-query rate, and timings. It also reports a Pareto front and a
  high-recall shelf: the smallest code meeting each recall threshold.
- **Data-only submissions:** `schemas/algo_submission.schema.json` is the
  public proposal shape. A submission names a registered `codec_id` and
  parameters; it cannot contain code, imports, module paths, commands, or
  callables.

## Run the arena

From a checkout:

```bash
PYTHONPATH=. python -m experiments.algo_arena \
  --profile standard \
  --task-key T269-API-8ATSD \
  --out labs/data/algo_arena.json \
  --report labs/reports/T269_ALGO_ARENA.md
```

Useful flags:

- `--profile quick|standard|full` chooses fixed corpus sizes.
- `--corpora digits,20newsgroups,repo-text,synthetic` selects corpora.
- `--algorithms d4.packed,e8.residual` limits the registry families.
- `--submission path/to/proposal.json` evaluates a validated data-only
  submission against registered in-process code.
- `--no-timings` leaves timing fields at zero for deterministic metric tests.
- `--trials N` repeats the query scan for a more stable timing sample.

## Metrics and the high-recall shelf

Truth is exact squared-L2 top-k on each fixed split. Ties are broken by row
index. `recall_at_1` is top-1 agreement. `recall_at_10` is the mean set overlap
with exact top-10 divided by ten. `exact_query_rate` counts queries whose full
ordered top-10 list matches truth. `mse` is the mean squared L2 reconstruction
error. Timings are single-host wall times and are not scale claims.

The high-recall shelf reports the smallest code that meets each threshold
(`0.95`, `0.99`, `0.995`, `0.999`, `1.0`) and any lane with exact query rate 1.
It is a guide to the precision shelf, not an automatic promotion.

## Propose an algorithm

1. Start from a registered codec family or describe a new proposal as JSON
   following `schemas/algo_submission.schema.json`.
2. Run the arena or attach your own reproducible receipt. Do not include code
   or executable URLs in the JSON.
3. Open an issue or pull request with the proposal, fixed corpus hashes, seed,
   and measurements. Negative results are useful and stay documented.
4. A maintainer reviews the algorithm, implements it in-process, adds tests and
   parity evidence, and registers it as an opt-in lane. The default lane changes
   only through the lane promotion gates in [lanes](/mycelium/lanes) and
   [promotion](/mycelium/promotion).

Submissions are untrusted metadata. `self_reported` numbers are displayed for
context only and never enter rankings, Pareto fronts, or promotion decisions.

## Why this stays safe

- The arena resolves only `codec_id` values already present in the process
  codec registry. No module is imported from submission data.
- The validator rejects forbidden fields such as `code`, `source`, `import`,
  `module`, `script`, `command`, `exec`, `eval`, `path`, `url`, `hook`, and
  `callable` at any depth.
- All manifests and receipts are strict finite JSON. Unknown codecs and bad
  parameters fail closed.
- Snapshot and lane formats do not change. A new codec becomes a lane only
  after its successor plan, reader parity, and rollback path are reviewed.

See [API reference](/mycelium/api) for the core collection surface and
[benchmark contract](/mycelium/benchmark) for the scale gates.
