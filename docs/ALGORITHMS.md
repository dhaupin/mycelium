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

For the whole contributor path, including registered-codec lane results and the
issue templates, start with [Find and submit a codec or
lane](/mycelium/codec-proposals). This page covers the arena itself.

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
  public proposal shape. A submission names a `codec_id` and parameters; it
  cannot contain code, imports, module paths, commands, or callables. Optional
  `proposal_type` (`codec`, `transform`, or `fit`), `transform` (`identity`,
  `hadamard`, seeded `orthogonal`, seeded `permutation`, or `dct`), and `fit`
  (`per-block-center-scale`, `coordinate-standardize`, `global-standardize`, or
  `per-block-standardize`) let transform and fit ideas enter the same check.
  Every option is an in-process allowlist entry; a
  codec id that is not registered yet passes the shape check, but the arena
  cannot run it until a maintainer implements it in-process.

## Transform and fit proposals

Transform proposals select a reviewed in-process preprocessing transform and
run it before the codec fits, encodes, and searches. The transform applies to
train and queries; truth is measured on the transformed arrays. For example:

```json
{
  "schema": "mycelium-algo-submission@1",
  "id": "e8.hadamard-example",
  "version": 1,
  "family": "e8",
  "codec_id": "packed-residual-e8",
  "params": {"base_bits": 6, "residual_bits": 5},
  "proposal_type": "transform",
  "transform": "hadamard",
  "transform_seed": 123,
  "description": "Hadamard rotation study on the default E8 lane."
}
```

Fit proposals select a reviewed in-process fit study. `per-block-center-scale`
is the current codec fit. `coordinate-standardize`, `global-standardize`, and
`per-block-standardize` are arena-only studies learned from the train split;
they fit and search in the standardized space, and inverse-map decoded vectors
for MSE. They do not change snapshot bytes, a runnable lane, or the default.
Transform and fit proposals keep the same data-only rules and forbidden-field
checks; the arena reports the metadata in each result row and run id.
`--check-submission` prints `proposal_type`, `transform`, `transform_seed`,
`fit`, and `codec_registered` before any run.

## Run the arena

From a checkout at the repository root:

```bash
python -m experiments.algo_arena \
  --profile standard \
  --out /tmp/algo-arena.json \
  --report /tmp/algo-arena.md
```

`--task-key` is optional; maintainers pass an allocated key when the run is a
tracked task. Contributors can omit it.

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

## Pick the right track

| What you have | Where it goes |
| --- | --- |
| A result for a registered codec (`packed-d4`, `packed-e8`, `packed-residual-e8`, `scalar-int8`, and the opt-in high-recall codecs) | Run `mycelium lane bench` or `experiments.lane_worker`, then verify with `mycelium lane verify` or validate with `experiments.lane_submit`; see [lanes](/mycelium/lanes) |
| A new codec, kernel, transform, or fit | Start with the data-only proposal JSON on this page and open an issue with the codec proposal template; transform/fit proposals run when their allowlisted settings are registered |
| A change to the default lane or an existing collection | Follow [promotion](/mycelium/promotion); the default moves only by the recorded decision and a release |

The two schemas are different. `mycelium-lane-submission@1`
(`labs/data/lane_submission_example.json`) carries a `LaneSpec`, its
`spec_hash`, a fixed-corpus `corpus_hash`, and metrics for the 56-lane sweep.
`mycelium-algo-submission@1` (`schemas/algo_submission.schema.json`) carries a
codec family, a `codec_id`, and one parameter object for the arena. Do not put
one object into the other tool.

## Propose an algorithm

1. Start from a registered codec family or describe a new proposal as JSON
   following `schemas/algo_submission.schema.json`.
   `labs/data/algo_submission_example.json` is a working example; a copy ships
   at `/data/algo_submission_example.json` on the site. Optional data-only
   `proposal_type`, `transform`, `transform_seed`, and `fit` fields select
   allowlisted arena studies: transforms `identity`, `hadamard`, seeded
   `orthogonal`, seeded `permutation`, and `dct`; fits
   `per-block-center-scale`, `coordinate-standardize`, `global-standardize`,
   and `per-block-standardize` (learned from the fit split only). No code or
   command enters the JSON.
2. Check the shape locally:

   ```bash
   python -m experiments.algo_arena --check-submission path/to/proposal.json
   ```

   The check validates the data-only schema and reports whether `codec_id` is
   registered in-process. A new codec id is valid JSON, but the arena cannot
   run it until a maintainer implements it.
3. If the codec is registered, run the arena on the fixed corpora and attach
   the receipt:

   ```bash
   python -m experiments.algo_arena --profile standard \
     --submission path/to/proposal.json \
     --out /tmp/proposal-arena.json
   ```

4. Open an issue with the
   [codec proposal template](https://github.com/dhaupin/mycelium/blob/main/.github/ISSUE_TEMPLATE/codec_proposal.md).
   Include the proposal JSON in one fenced `json` block, the command, the
   receipt path, the fixed corpus hashes, the seed, and the measurements.
   Negative results are useful and stay documented. Do not include code or
   executable URLs in the JSON. The validation workflow labels the issue
   `submission-valid`, `submission-invalid`, or `submission-needs-json` and
   never runs its `command` field. Negative results use the data-only
   `.github/ISSUE_TEMPLATE/negative_result.md` template and schema
   `schemas/negative_result.schema.json`; the workflow labels them
   `negative-result` after validation. A negative result must include a
   `control` object naming the reference `lane_id` and `profile` that were
   re-run and `matched: true`; a failed control is rejected until the sweep is
   re-run. New codec authors can start from
   `scripts/codec_scaffold.py --codec-id <id> --dim-multiple 8 --out /tmp/<name>`,
   run `scripts/check_codec_pilot.py --package /tmp/<name> --json` for the
   scaffold, golden, parity, fail-closed, registry, and docs checks, and run
   `scripts/check_codec_parity.py --all --json` for committed fixtures before
   review.
5. A maintainer reviews the algorithm, implements it in-process, adds tests and
   parity evidence, and registers it as an opt-in lane. [Codecs](/mycelium/codecs)
   lists the contract and the pull request requirements. The default lane changes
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
