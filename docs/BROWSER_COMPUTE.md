---
permalink: browser-compute
layout: default
title: "Browser compute"
description: "The browser lab is opt-in local compute: it runs a fixed lane sweep in one Web Worker and never uploads vectors."
---

# Browser compute

The browser lab runs opt-in local compute on your device. It is local-first and
simple about safety: no hidden worker, no background service, no crypto, no
third-party code, no arbitrary submissions.

## The contract

- The user checks **Use this device for this job** before any worker starts.
- One worker at a time; visible progress and a Stop button.
- The page stops the worker when you leave it; it does not keep running in the
  background.
- No service worker, iframe, or auto-start.
- The T43 sweep makes no network call: no fetch, form, or submission endpoint.
- The fixed corpus is public and synthetic; user vectors never leave the tab.
- Browser compute is **not** promotion authority. One device, one task; no votes.

## What it runs

`web/public/js/lane-codec.mjs` runs the reviewed D4 and packed-residual-E8 codecs
on the shared core in `shared/codec-core.js`. `web/public/js/codec-core.js` is a
generated copy of that file because Pages cannot import outside `web/public`;
`python -m experiments.build_web` refreshes the `web/public` copy (the legacy
data copier; it also writes the ignored `web/dist`). The Node snapshot layer
requires the same source. `web/public/js/lane-lab-worker.mjs` sweeps the same 56
E8/D4 lane parameters as T33/T39 on a deterministic local corpus.

The browser D4 and E8 encoders are checked byte-for-byte against Python golden
vectors in `tests/lane_lab.test.mjs`. `tests/codec_shared.test.mjs` checks that
Node and the browser encode and decode the same vectors, and
`tests/test_codec_shared.py` keeps the generated copy and the single-source rule
in place. If browser and Python disagree by one bit, the lab result is not
reusable.

The worker also accepts `transform: "hadamard"` with `transformSeed`, and the
optional `outlierDims`/`outlierScale` fixture. The default synthetic Gaussian
corpus is rotation-invariant, so a transform sweep on that corpus alone proves
nothing; the outlier fixture exists to make the transform axis visible. The
browser and Python sign generator share the same xorshift32 contract, and the
transform tag is part of the lane id and spec hash. Non-power-of-two dimensions
use the largest power-of-two block that divides the dimension, so d72 uses
eight-wide FWHT blocks and d384 uses 128-wide blocks.

## T43 result

- one run: 56 lanes in **394 ms**, **20 Pareto**
- five runs: **1,849 ms**, **29 aggregate Pareto** appearances
- runs are selectable 1-1000; each run uses a new deterministic seed
- 100 runs = 5,600 lane evaluations
- D4 16..64 B; E8 37..133 B
- session badges: first sweep, pareto hunter, byte forager, full grid
- no upload path

A 100% recall on this synthetic corpus is possible for high-bit lanes. It is not
a real-corpus result; the real 20 Newsgroups holdout is 96.8% at 6+5 and 97.4%
at 7+5.

## T44: opt-in verified grid

A grid is only allowed after the production KV binding and T43 parity:

1. Static task manifest with public corpus and reviewed `LaneSpec` candidates.
2. Explicit per-run opt-in; one worker; an explicit Stop button; stop on close.
3. Small JSON receipt only; no raw vectors, no private data.
4. Edge is a receipt store, not a compute backend.
5. Trusted CI or a batch job recomputes the claimed lanes and checks the receipt.
6. Browser results never become votes; promotion stays in `docs/PROMOTION.md`.
7. Kill switch in the task manifest; no service worker or hidden execution.

Cloudflare Pages serves the static files. Heavy compute never runs in Pages
Functions or Workers. If the free-tier budget is tight, the local lab still
works with no backend at all.

## Receipt contract

A browser job exports `mycelium-browser-job@1` with `task_id`, `codec_version`,
`network: false`, `verification: false`, `runs`, per-lane `pareto_runs`, and an
optional device `calibration` object.
Validate structure with:

```bash
python -m experiments.browser_receipt mycelium-local-lane-sweep.json
```

The validator accepts the first device export's older `{type: "done"}` shape as
`legacy-browser-job@0` (one run). It does **not** verify metrics; a T44 trusted
job must recompute top candidates. The receipt can say `verification: false`
without pretending otherwise.

The trusted local recompute is now real:

```bash
node experiments/browser_verify.mjs mycelium-local-lane-sweep.json
```

It rebuilds the same deterministic corpus, reruns all 56 lanes with the browser
codec, and checks `bytes` exactly, `mse` within 0.1%, `recall_at_10` within
0.002, `runs`/`pareto_runs` exactly, `corpus.runs` against `runs`, and the
declared `best_bytes.bytes` against the recomputed cheapest lane. It writes
`mycelium-browser-verification@1` and rejects `network: true`, unknown lanes,
duplicate lanes, or more than 10 runs. A partial receipt is reported with its
coverage. This is recomputation, not the grid: the production edge receipt
store is live, while the staging preview is degraded and optional. See
`labs/reports/T44B_VERIFIER.md`.

A local receipt store is also available:

```bash
python -m experiments.lane_grid --port 8789
curl -s http://127.0.0.1:8789/api/lanes/tasks
```

It serves a data-only 56-lane task, accepts a receipt at
`POST /api/lanes/receipt` (256 KiB cap), stores it under `labs/data/grid/`, and
runs the trusted recompute. It is not a compute backend and does not change the
default. The grid binds a receipt to the served task: `task_id` and corpus
`dim/train/queries/seed` must match the manifest, `corpus.runs` (when present)
must match `runs`, `network` must be explicitly `false`, and runs must stay
within 1..10. A mismatched receipt is a 400 and is not stored. To submit an
exported receipt explicitly:

```bash
python -m experiments.lane_grid_submit mycelium-local-lane-sweep.json
```

## Task manifest and kill switch (T44f)

`web/public/task-manifest.json` is the public, data-only task manifest; the
build copies it to `web/dist/task-manifest.json`. It names the task, corpus,
runs, and all 56 lanes, and carries a `manifest_version` plus a
`manifest_sha256` over the canonical manifest body. It is content-addressed,
not a cryptographic signature.

The kill switch is runtime state, not the static file:

- Local grid: `python -m experiments.lane_grid --disabled` serves
  `enabled: false` and returns `503` for receipt writes.
- Edge: set `LANE_GRID_ENABLED=false` (or `0`) to report `status: disabled`
  and reject writes with `503`. The default is enabled.

A disabled manifest still describes the task; it does not accept results.

## Edge receipt store (T44e)

`web/functions/api/lanes/receipts.js` is the Pages Function half of T44. It is a
store, not a verifier: it checks structure, writes one normalized receipt, and
never recomputes a lane or executes a submitted command.

- `GET /api/lanes/receipts` reports readiness (`degraded` without the binding).
- `GET /api/lanes/receipts?id=<id>` returns one stored receipt by id.
- `POST /api/lanes/receipts` accepts one `mycelium-browser-job@1` receipt,
  JSON only, up to 256 KiB, with the same streamed byte-cap discipline as the
  validator.
- `network` must be `false`; `verification: true` is rejected. `runs` is
  `1..10`, lane ids must be canonical, and rows/`pareto_ids`/`best_bytes` are
  checked structurally. No metric is recomputed.
- An optional `calibration` object records a device-relative microbenchmark
  (`kind`, `ops`, `dim`, `elapsed_ms`). It is validated and stored, but excluded
  from the receipt id so hardware timing does not split otherwise identical
  receipts.
- The id is `sha256(canonical-json(normalized receipt without calibration))[:32]`;
  the normalized receipt is stored at `lane:receipt:v1:<id>` with a 30-day TTL.
- Re-posting the same canonical receipt is idempotent.
- If `MYCELIUM_LANE_EDGE_KV` is missing or throws, the store returns `503` and never
  reports a receipt as stored.
- A new receipt is limited to one write per hashed client per 60 seconds;
  a duplicate is still idempotent. The route is public CORS and answers
  `OPTIONS` for the canonical and direct-origin hosts.

The trusted recompute is still `experiments/browser_verify.mjs`. Promotion
remains in `docs/PROMOTION.md`; a stored receipt is not a vote. See
`web/functions/README.md` and `labs/reports/T44E_EDGE_RECEIPT_STORE.md`.

Reports: `labs/reports/T44C_LOCAL_GRID.md` and the probe in
`labs/reports/T44D_GRID_PROBE.md`.
