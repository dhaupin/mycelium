# T283 browser high-recall lane support

Schema: `mycelium-browser-high-recall@1`

Task key: `T283-CORE-99ZBK`

Generated: 2026-12-20

## Question

Can the shared browser codec, lane lab, and trusted receipt path fit, encode,
decode, measure, and verify the reviewed high-recall kernels while keeping the
existing lanes, defaults, codec formats, snapshot formats, and served 56-lane
task manifest unchanged?

## Behavior

- `shared/codec-core.js` (and its generated `web/public/js/codec-core.js` copy)
  adds `fitE8HP` and `fitE8E8` and reuses the reviewed `e8-hp` and `e8-e8`
  encoders and decoders. Node and browser encode/decode match Python golden
  vectors, and a cross-language fit test checks parity.
- `web/public/js/lane-codec.mjs` exports the high-recall fit/encode/decode
  helpers, codec manifest parsers, `HIGH_RECALL_RESIDUAL_BITS`, and
  `sweepSpecs`. Default sweeps return the existing 56 lanes; opt-in sweeps add
  the six reviewed lanes (`e8-hp` and `e8-e8` at 6+10, 6+14, and 6+16) for 62
  lanes at 64D.
- The lane lab adds a default-off high-recall checkbox. The worker accepts
  `highRecall` (default `false`); opt-in output uses `task_id`
  `local-synthetic-62`, `corpus.high_recall: true`, and `corpus.lanes: 62`.
  Default output stays `local-synthetic-56` with 56 rows and no
  `corpus.high_recall`.
- The trusted verifier reads the boolean flag and recomputes all 62 lanes.
  The receipt endpoint and lane-grid binding accept `local-synthetic-62` only
  with `corpus.high_recall: true` and reject that flag on the default task.
  The served task manifest is unchanged: `local-synthetic-56`, 56 lanes, and
  `manifest_sha256`
  `bb5370396ac6b4698129e8bd48649f7f5149129a21f24a67afae75a2534cc9ad`.

## Measurement

Method: Node 24.22.1 run of `web/public/js/lane-lab-worker.mjs` with a
`self.postMessage` shim (the worker loop, not a browser UI run). Corpus:
deterministic synthetic 64D, 192 train vectors, 64 queries, seed 39, 1 run.

| mode | task_id | `corpus.high_recall` | rows | frontier lanes | worker elapsed ms |
| --- | --- | --- | ---: | ---: | ---: |
| default | `local-synthetic-56` | absent | 56 | 19 | 348.9 |
| opt-in | `local-synthetic-62` | `true` | 62 | 24 | 312.2 |

The six opt-in rows:

| lane | kernel | bytes | MSE | recall@10 | frontier |
| --- | --- | ---: | ---: | ---: | --- |
| `e8-hp.v1.d64.b8.q6.r10` | `e8-hp` | 133 | 6.444e-08 | 1.0 | no |
| `e8-e8.v1.d64.b8.q6.r10` | `e8-e8` | 134 | 5.705e-08 | 1.0 | yes |
| `e8-hp.v1.d64.b8.q6.r14` | `e8-hp` | 165 | 2.468e-10 | 1.0 | yes |
| `e8-e8.v1.d64.b8.q6.r14` | `e8-e8` | 166 | 2.212e-10 | 1.0 | yes |
| `e8-hp.v1.d64.b8.q6.r16` | `e8-hp` | 181 | 1.561e-11 | 1.0 | yes |
| `e8-e8.v1.d64.b8.q6.r16` | `e8-e8` | 182 | 1.385e-11 | 1.0 | yes |

Five of the six opt-in rows join the 24-lane frontier. `e8-hp` 6+10 is not on
the frontier because `e8-e8` 6+10 uses 1 more byte and has lower MSE at equal
recall. The cheapest lane stays `d4.v1.d64.b4.q2` at 16 bytes in both modes.

Trusted verification:

```bash
node experiments/browser_verify.mjs \
  labs/data/browser_high_recall_t283_99zbk.json \
  labs/data/browser_high_recall_verification_t283_99zbk.json
```

Result: `verified: true`, `lanes_checked: 62`, `lanes_expected: 62`,
`coverage: 1`, `pareto_expected: 24`, `errors: []`, `warnings: []`.

The default committed example `labs/data/browser_receipt_example.json` still
verifies: `verified: true`, 56 expected lanes, 29 recomputed frontier lanes,
2 lanes checked, and the expected warning that the example declares 2 of 29
frontier lanes. `web/public/task-manifest.json` is unchanged.

## Checks

- `node --test tests/*.test.mjs`: 303 passed.
- `python3 -m pytest -q tests/test_codec_shared.py tests/test_0_5_codec_hp_node.py tests/test_browser_receipt.py tests/test_lane_grid.py tests/test_public_data.py tests/test_lab_page.py`: 32 passed.
- `npm run build`: passed (27/27 pages rendered).
- `npm run check`: passed (33 gates ran, 8 skipped; `DOCS STYLE` 64 files).
- Visual baselines: `npm run eyes:check` in CI flagged the two desktop Lab slots; refreshed `lab-theme-dark/desktop-1280/current.png` and `lab-theme-light/desktop-1280/current.png` from the pinned-Chrome CI candidates and recorded adopt wave `row-0008`. Both screenshots show the unchecked `High-recall lanes (opt-in)` checkbox. `npm run eyes:gate` passed (24 artifacts, 8 ledger rows).
- `python3 scripts/check_docs.py`: 300 markdown files, 0 missing links.
- `python3 scripts/check_release.py` and `python3 scripts/generate_releases.py --check`: passed.
- `python3 scripts/task_ids.py check`: passed after this task row was added.
- `git diff --check`: clean.

## Limits

- Timing is one local Node run of the worker on a synthetic corpus. It is not
  a browser benchmark and was not observed in a rendered browser UI.
- The full Python suite was not run in this worktree; the focused Python tests
  cover the changed browser receipt, lane grid, task manifest, lab page, and
  codec-shared modules.
- The opt-in lane set is not added to the served task manifest, so submissions
  must opt in explicitly and bind `task_id` `local-synthetic-62` to
  `corpus.high_recall: true`.
