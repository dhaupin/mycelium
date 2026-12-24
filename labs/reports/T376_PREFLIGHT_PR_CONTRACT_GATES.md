# T376-OPS-NAP9Q: preflight, PR contract, and named CI gates

Follow-up after PR #243.

## Added

- `scripts/preflight.py`: one-command path-to-check mapping. It supports
  `--changed` (committed, staged, unstaged, and untracked paths against
  `--base`, default `origin/staging`), explicit `--paths`, `--dry-run`/`--list`,
  `--json`, and `--repo-root`. It always runs the environment check
  (`python -m experiments.doctor`) and selects focused checks for lane/codec,
  attestation, issue intake, PR contract, web, docs/labs, release, and SQL
  changes. Unknown and outside-repository paths are reported as skipped.
  Commands are fixed argument lists, never shell strings. It runs checks by
  default; `--dry-run` only prints the plan.
- `scripts/pr_contract.py`: checks that the PR title or body declares a
  canonical `T###-LANE-<nonce>` key or the documented
  `Task ID: none (external proposal)` marker. With `--check-fresh-base`, it uses
  `git merge-base --is-ancestor` to reject a branch whose base is not in its
  history. The event file is read as data only; git calls use argument lists.
- `.github/workflows/pr-contract.yml`: runs the contract on `pull_request`
  events with top-level `contents: read`, pinned checkout/setup-python actions,
  `persist-credentials: false`, and no secrets or `pull_request_target`. Base
  branch and PR number reach the shell only through environment variables.
- `scripts/run_gate.py`: runs one gate command, streams output, preserves the
  exit code, and on failure prints
  `::error title=gate:<name>::gate <name> failed with exit code <n>` and
  appends a line to `$GITHUB_STEP_SUMMARY` when set.

## Changed

- `.github/workflows/test.yml` wraps the Python and web gate steps with
  `scripts/run_gate.py` so failures name the gate: check-docs, task-ids,
  check-release, check-extensions, generate-releases, live-frame, sync-check,
  lint-packs, build, eyes-gate, eyes-check, coreforge-check, doctor,
  npm-package, and web-contract. Original commands remain visible in the
  workflow text.

## Tests

- `tests/test_preflight.py`, `tests/test_pr_contract.py`,
  `tests/test_run_gate.py`: 17 passed.
- Existing workflow/CI consumers: `tests/test_issue_workflow.py`,
  `tests/test_release.py`, `tests/test_content_gates.py`,
  `tests/test_live_frame.py`, `tests/test_wasm_high_recall.py`,
  `tests/test_web_marketing.py`, `tests/test_scale_gate.py`: 80 passed, 1
  skipped (together with the 17 new tests: 96 passed, 1 skipped before the
  final CLI-run test; final new-test run 17 passed).
- `python3 -m py_compile` on the three scripts passed; all workflow YAML parsed
  with PyYAML; `python3 scripts/check_issue_actions.py` passed.
- `python3 scripts/preflight.py --paths scripts/run_gate.py --json` ran the
  doctor and run-gate pytest checks and returned `ok: true`.

## Limits

- The new `pr-contract` GitHub Actions workflow was checked statically and its
  script was tested in temporary git repositories; the live workflow has not
  run on GitHub yet.
- `run_gate.py` was tested locally with subprocess commands; the wrapped
  workflow was checked statically, not executed in Actions.
