# T341-T348 codec discovery follow-ups 1-8

**Status:** ready for review on `freebuff/codec-followups`
**PRD:** [../PRD_CODEC_DISCOVERY.md](../PRD_CODEC_DISCOVERY.md)
**Updated:** 2026-12-24

## Scope

Follow-ups 1-8 from the ranked codec discovery/contribution list are built.
Follow-up 9 (community seat collection and ballots) was excluded by the user
because four real seats do not exist yet.

## Task mapping

| Task key | Work | Main files |
| --- | --- | --- |
| T341-CORE-VAE5V | Multi-dimension, real-holdout, and flat/exact lane profiles | `mycelium/lane_lab.py`, `experiments/lane_worker.py` |
| T342-CORE-WQAXX | Codec scaffold and Python/Node golden parity gate | `scripts/codec_scaffold.py`, `scripts/check_codec_parity.py`, `scripts/codec_parity_node.mjs` |
| T343-CLI-K345K | Package-native `mycelium lane bench/submit/verify` | `mycelium/cli.py`, `experiments/lane_submit.py` |
| T344-SITE-H085T | Transform and fit proposals in arena | `mycelium/store/algo_registry.py`, `experiments/algo_arena.py`, `schemas/algo_submission.schema.json` |
| T345-SITE-PG8CQ | Starter hypotheses and negative-results archive | `labs/data/codec_ideas.json`, `labs/data/codec_negative_results.json`, `web/src/pages/Ideas.jsx` |
| T346-DOCS-AP44G | Safe issue JSON validation and triage workflow | `scripts/validate_issue.py`, `.github/workflows/validate-issue.yml`, issue templates |
| T347-WEB-RDWKW | Browser custom lane builder, filters, validated export | `web/public/js/lane-corpus.mjs`, `web/src/pages/Lab.jsx`, `web/public/js/lane-codec.mjs` |
| T348-CORE-Z14YY | One-command verifier and validation integration | `mycelium/lane_lab.py`, `experiments/lane_submit.py`, `tests/test_lane_lab_core.py` |

## What changed

- `mycelium/lane_lab.py` is the single owner of the profile generator, legacy
  corpus helper, flat/exact search evaluation, data-only validation, submission
  generation, and local verification. `experiments/lane_sweep.py` and
  `experiments/lane_worker.py` delegate to it. It does not import `experiments`;
  scikit-learn is loaded only to build or verify `digits-64`.
- `digits-64` metadata and its split hash are pinned, so lane validation and
  issue triage work in base installs without scikit-learn. Bench and verify
  still fail closed with install guidance when scikit-learn is absent.
- Fixed profiles `fixed-64`, `fixed-128`, `fixed-384`, and `fixed-768` use a
  shared SplitMix32 generator in Python and JavaScript. Pinned hashes:
  - `fixed-64`: `b21f3db7fd2472320221d8d6a4c3f23ad04452ea5767e421c598cdd526b582b1`
  - `fixed-128`: `c8b8ff35ec0178218c555d1cdac79a4fbf5b6acf589ff092a4ba1692d0595cb6`
  - `fixed-384`: `768ec92be6d2ed506946718e6e4a22f9bab6086cfd271c0a5532f03e77cc87d4`
  - `fixed-768`: `6767a7f2cc708485b6ee02892e4568261f6658ac953d7db9ff4ca43e269df8c1`
- Legacy `synthetic-64` keeps the old hash `e2c290...`, metrics shape,
  worker command, and cached-score reproduction. `lane_lab.py` now uses one
  evaluation path for legacy receipts and held-out profiles.
- Lane validation rejects unknown top-level fields and forbidden keys such as
  `code`, `url`, `import`, or `module` at any depth. `bytes_per_code` must be
  an integer. `command` is allowed only as top-level metadata and is never
  executed. `scripts/validate_issue.py` calls this shared validator instead of
  keeping a second fallback implementation.
- `mycelium lane bench|submit|verify` is a nested CLI group; the old flat
  lane commands remain. The verifier rebuilds the selected profile, re-runs
  the data-only lane spec, ignores timings, and returns `reproduced` or
  `measured` without executing the submitted command.
- Codec scaffold writes starter Python, tests, Node adapter stub, golden
  template, and README only under `--out`. The parity gate runs all committed
  golden fixtures in Python and Node and fails on tampering.
- Arena submissions now accept optional data-only `proposal_type`, `transform`,
  `transform_seed`, and `fit`. The registry owns one proposal-axis validator
  shared with the arena. `hadamard` runs through the registered transform;
  `coordinate-standardize` is an arena-only fit study. Unknown codecs still
  validate as shapes but do not run.
- `/ideas` loads six grounded starter hypotheses and ten documented negative
  results from local static JSON and fixes its copy to match that local fetch.
  `/lab` filters the sweep and builds one custom lane on a fixed profile with a
  submitted data-only JSON export. Changing a custom field after a run clears
  the old result and disables the download until the lane runs again. No
  upload or third-party call is added.
- Issue validation extracts one fenced JSON block, applies the same data-only
  validators with a 256 KiB limit, and the workflow adds one triage label
  (`submission-valid`, `submission-invalid`, or `submission-needs-json`). It
  never runs the command field, imports from the issue, or fetches URLs.

## Checks run

Run from the repository root with `/tmp/soak-venv/bin/python` for Python
(numpy, pytest, and scikit-learn live there):

- `pytest -q tests/test_lane_lab_core.py tests/test_lane_worker.py tests/test_lane_submit.py tests/test_cli.py tests/test_algo_proposals.py tests/test_algo_arena.py tests/test_codec_scaffold.py tests/test_ideas_archive.py tests/test_issue_validation.py tests/test_codec_contribution_docs.py tests/test_web_marketing.py tests/test_web_contract.py tests/test_community_web.py` -> 144 passed, including the real `digits-64` holdout and the strict-field regression tests.
- `node --test tests/lane_builder.test.mjs tests/lane_lab.test.mjs` -> 19 passed.
- `python scripts/check_codec_parity.py --all --json` -> exit 0, 27 cases,
  216 checks passed, 0 failed across 5 fixtures.
- `python scripts/task_ids.py check` -> task keys ok (247 rows, max T348).
- `npm run build` -> 28/28 pages rendered including `/ideas` and `/lab`;
  HEAD, shipped prose, and SEO audits passed.
- `npm run doctor` -> 50 gates ran, 2 skipped, 0 failed; `npm run content` ->
  0 failures.
- `python scripts/check_docs.py` -> 0 missing local links and 0 release-version
  drift after the final docs edits.
- Real `digits-64` holdout with scikit-learn installed: hash
  `d86da8d18c2adca62990317dec6d75b22d4c22165129b6833c21a74b8818889a`,
  256 fit vectors and 64 held-out queries. E8 flat `e8.v1.d64.b8.q6.r5`
  measured 93 bytes, MSE `0.00155731`, recall@10 `1.0`; E8 exact
  `e8.v1.d64.b8.q7.r5.search-v1-exact-c0-n0-rexact` measured 101 bytes, MSE
  `0.00042228`, recall@10 `1.0`. Both returned `reproduced` with no metric
  mismatches. Pinned metadata and triage were also tested with scikit-learn
  blocked.
- Clean base-only virtual environment without scikit-learn: `pip install -e .`
  loaded the pinned `digits-64` metadata, the workflow triage command labeled a
  `digits-64` issue `submission-valid`, and its console command verified the
  fixed-64 browser download as `reproduced`.
- Actual `/lab` browser download: the page ran fixed-64 E8 flat locally and
  downloaded `mycelium-lane-e8.v1.d64.b8.q6.r5.json` (927 bytes, SHA-256
  `351e44e9aba90e37e8f7d95af6783bd21a49fe9259f0471301f1f167da616ca9`). The saved
  file returned `valid: true`, `status: reproduced`, with no mismatched metrics
  from `mycelium lane verify`. Changing the profile after a run cleared the
  result, disabled the download button, and showed the settings-changed status.
- Desktop and mobile browser checks: `/ideas` showed 6 hypotheses and 10
  negative results, filtered `hadamard` to 2, used a 3-column grid at 1280px
  and one column at 390px, and had no horizontal overflow. `/lab` at 1280px and
  390px had no horizontal overflow and kept the custom builder controls
  visible. Screenshots were inspected at both sizes.
- Eyes matrix: refreshed 20 changed slots for the new Ideas nav link and `/lab`
  builder, then `npm run eyes:check` passed all 24 slots under the pinned
  browser.
- Workflow checks: `.github/workflows/validate-issue.yml` parses as YAML; the
  triage step ran in the clean base-only environment; the label step ran
  against a local `gh` shim and added `submission-valid` while removing the
  other triage labels.
- Rust/WASM: built the `wasm32-unknown-unknown` WASM core with the `wasm,format`
  features, generated Node bindings with wasm-bindgen 0.2.130, passed
  `node experiments/rust_wasm_check.mjs` (208 struct calls, 148 free-function
  calls, 22 error-path calls, all golden and conformance cases), passed
  `tests/wasm_high_recall.test.mjs` with `MYCELIUM_WASM_DIR`, and passed
  `tests/test_wasm_high_recall.py` (4 passed, 1 skipped without the built
  directory). `cargo test -p mycelium-db --lib` passed 13 tests.
- Native: built a release `mycelium-db-native` wheel with maturin; 41 tests
  passed with `MYCELIUM_NATIVE=on python -m pytest -q tests/test_native_bridge.py`.

## Not verified and limits

- The issue workflow was simulated locally but was not triggered on GitHub
  Actions. The local YAML parse, clean-environment triage step, and `gh` shim
  label step are the evidence in this PR.
- Native testing ran on Linux x86_64 only; the cross-platform wheel matrix and
  Rust server workspace were not built. This slice changes no Rust, native,
  snapshot, or codec bytes.
- Fixed profiles are synthetic smoke/scaling checks. They are not real-corpus
  evidence and cannot promote a lane.
- `SearchSpec` policies `adc`, `ivf`, and `graph` remain identity metadata;
  `lane bench` and the browser builder fail closed unless the policy is `flat`
  or `exact`.

## Follow-up 9

Not started by request. No seats, aliases, ballots, votes, or promotion data
were added. It remains blocked until four real confirmed community seats exist.
