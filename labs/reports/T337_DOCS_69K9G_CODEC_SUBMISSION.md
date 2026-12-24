# T337-DOCS-69K9G: codec and lane submission intake

Date: 2026-12-23. Branch: `freebuff/codec-submission` from `origin/staging`
(`bdae67ea`). Scope: community, web, docs, content, clarity, accuracy.

## Why

The community layers let a contributor validate a parameter lane for a
registered codec, but the path for a new codec, kernel, transform, or fit was
only a paragraph in `docs/ALGORITHMS.md`. The site did not link the arena or a
proposal template, the two submission schemas were easy to confuse, and the
arena had no way to check a proposal JSON without first running corpora.

## What changed

- `experiments/algo_arena.py` adds `--check-submission PATH` (repeatable). It
  validates the data-only schema and prints a JSON report. It never runs a
  corpus. A registered `codec_id` reports `codec_registered: true` and names
  the `--submission` next step; an unregistered `codec_id` passes the shape
  check with `codec_registered: false` and a clear note. A forbidden field or
  malformed JSON exits 2.
- `labs/data/algo_submission_example.json` is a working proposal (the schema
  example, pinned equal to it by test). `web/public/data/algo_submission_example.json`
  ships the site copy and `experiments/build_web.py` copies it too.
- `.github/ISSUE_TEMPLATE/codec_proposal.md` is the public intake form. It asks
  for the proposal type, the data-only JSON, the local check output, the arena
  command and receipt, conformance and failure modes, and confirms that a
  proposal is not a lane.
- `docs/CODECS.md` adds "Submit a codec": the two data-only tracks, the rule
  that a proposal is not a lane, and the pull request checklist for a new codec
  (codec class and `validate_codec()`, registry entry, golden fixtures, Node
  and browser parity in `shared/codec-core.js`, fail-closed tests, manifest
  fields in `docs/FORMAT.md`, optional Rust/native/WASM work).
- `docs/ALGORITHMS.md` separates the two schemas in a track table, replaces
  the taken task-key example with a contributor command, and gives concrete
  steps: check the shape, run the arena when the codec is registered, open the
  issue, then review and in-process implementation.
- `docs/LANES.md`, `docs/index.md`, and `labs/LANE_DEFAULT.md` point at the
  submission path. No default lane, codec, or snapshot byte changes.
- `/lanes` now has two cards: a lane result (`lane_worker` then `lane_submit`)
  and a new codec or kernel (`--check-submission`, example, schema, issue
  template, docs). `/community` adds a short "Submit a codec or a lane" section
  before Reproduce, and `/developer` links the proposal guide from "Prove a
  lane". No backend, upload, or new runtime path.
- Tests: `tests/test_algo_arena.py` pins the example to the schema example and
  the site copy, exercises `--check-submission` for a registered id, an
  unregistered id, and a forbidden field, and checks the issue template names
  the check, schema, and promotion doc. `tests/test_web_marketing.py` checks
  the submission page wiring.

## Checks

- `python -m experiments.algo_arena --check-submission labs/data/algo_submission_example.json`
  (valid, `codec_registered: true`).
- Focused pytest (`test_algo_arena`, `test_lane_submit`, `test_community_web`,
  `test_community_store`, `test_web_marketing`, `test_web_contract`,
  `test_codec_contract`): 80 passed.
- Node community tests: 23 passed.
- `npm run build`: 27/27 pages rendered, prestruct clean, HEAD PASS, SHIPPED
  PASS (poststruct, max-warnings 0).
- `npm run doctor`: 50 gates, 2 skipped, 0 fail. `npm run content`: 40 gates,
  12 skipped, 0 fail.
- `python3 scripts/check_docs.py`: 398 files, 0 missing, 0 drift.
- `python3 scripts/task_ids.py check`: 236 rows, max T337.
- `git diff --check`: clean.

## Soak

The local 24-hour soak resumed on 2026-12-23 from 47,508.8 s cumulative with 0
errors (target 86,400 s, `--retain-cycles 100`, `.soak-24h/` untracked). It was
at 47,929.3 s cumulative and still running during this pass.

## Not done

- No real codec proposal or roster seat exists yet. The intake is ready; it
  does not invent submissions or voters.
- No commit or pull request: the changes stay in the working tree until asked.
- The site preview was not opened in a browser; the built pages were checked by
  the build, poststruct, and `tests/test_web_contract.py`.
