# T366-OPS-K28D6: incoming lane PRs and issue follow-ups

Date: 2026-12-24. Branch: `integration/lanes-2026-12-24` from `staging` at
`1974829f`. PR #234's trim commit `cd1908f7` was cherry-picked here because the
PR merged at `cc0ed05d` just before that commit was pushed.

## Incoming PRs

Six draft PRs from the CreadevOrg/theorums OpenHands agent targeted `staging`.
All six were reviewed and cherry-picked onto `staging`, with one commit each:

| PR | Commit | Change | Review notes |
| --- | --- | --- | --- |
| #236 | `16db2853` | `tests/test_lane_conformance_grid.py` | Passes: 224 lanes across dims 64/128/384/768, 2 vectors each, Python and Node bytes checked by the existing parity gate. |
| #237 | `67eff4ad` | `scripts/lane_rate_floor.py`, `labs/THEOREMS.md` RF-1/RF-2 | Passes: every lane ratio is at least 1.0; the floor is documented as a crude reference, not a proven optimum. |
| #238 | `8ac4998c` | `experiments/lane_control.py` + tests | Fixed: `--baseline` now accepts either a metrics object or a previous `mycelium-lane-control@1` report; `coverage.grid` reports the selected grid extent; `repeats` is clamped to at least 1. Verified CLI round trip: report as baseline exits 0, `passed` true, 23 candidates, extent d4 2..8 and e8 5..8 / 4..7. |
| #239 | `30198bbb` | `experiments/doctor.py`, `lane_submit --print-schema`, `LaneSpec.d4/e8`, `codec_golden --force` guard | Passes: 46 focused tests across lane conformance, rate floor, lane control, ergonomics, codec golden/scaffold, lane submit/spec. |
| #240 | `f1b15466` | macOS runner split: new `macos.yml` nightly/on demand; release/publish keep macOS | Fixed the comments and CONTRIBUTING text: `timeout-minutes` bounds run time only, not queue time, so a job stuck in the macOS queue still needs `gh run rerun --failed`. Nightly workflow mirrors the per-commit wheel steps. Live GitHub Actions behavior is not exercised here. |
| #242 | `89aa3aa5` | `experiments/lane_sweep.py --timing-free`, `--out`, `--scores-out`, tests | Passes: 3 tests; two `--force --dim 16 --samples 16 --timing-free` runs to `/tmp` produced identical bytes with no timing/timestamp/cache fields. `load_cache` now uses its path argument. Committed paths are untouched when `--out`/`--scores-out` are set. |

The PR branches' `web` jobs failed on their heads: #237-#240 at `eyes:check`
because their bases predate the six mobile-390 baselines adopted at `1974829f`,
and #236 at `npm run check` on its older branch (the CI annotation only records
exit code 1; the exact gate was not recovered). The integration branch starts
from `1974829f`, so it has those baselines. Even so, #242's `web` job passed
on its own head. The integration tree passes `npm run build` (29 baked pages)
and `npm run check` (40 gates, 0 fail) locally, with `PERF: PASS (JS gzip 148KB /
200KB, CSS gzip 7KB / 30KB)` after the release-data trim.

## Issue #235: scale-gate false failure on plan change

`experiments/search_perf` now takes `--pin-baseline-plan RECEIPT`. It reads
`chosen.plan` from the baseline receipt, measures that exact plan (adding it to
the matrix when omitted), and selects that row as `chosen`; the receipt records
`pinned_plan` at top level and under `config`. `.github/workflows/scale-gate.yml`
passes `labs/data/search_perf_baseline_20k.json`, so recall, p99, QPS, and
`bytes_per_query` compare the same plan on every run.

`experiments/search_gate.compare` adds `plan_changed` to the result and accepts
`require_same_plan` (`--require-same-plan`) to fail explicitly on a plan change;
the flag remains off by default. `docs/COST.md` documents both. Tests: 26 passed
across lane control, search perf, search gate, and scale gate. Verified
`search_perf --pin-baseline-plan labs/data/search_perf_baseline_20k.json` on a
small synthetic corpus: exit 0, `chosen.plan` and `pinned_plan` equal the
baseline fixed plan (nprobe 2, 50 candidates).

## Issue #241: reproduce and attest lane results; require a negative-result control

The workflow proposal in the issue asked to check out the submitter's commit and
run the issue's command. That conflicts with the repository rule that submitted
JSON, commands, URLs, and third-party code are never executed. The implementation
keeps the same validated -> reproduced -> attested chain with trusted code only:

- `.github/workflows/verify-lane-result.yml` triggers on an issue labeled
  `submission-valid` (the label `validate-issue.yml` applies after data-only
  validation). It checks out the default branch, installs the package with the
  experiments extra, and never checks out a submitted commit.
- `scripts/verify_lane_issue.py` parses the issue body with `validate_issue`,
  calls `mycelium.lane_lab.verify_submission` to rebuild the frozen corpus and
  recompute metrics, writes canonical `submission.json` plus `predicate.json`
  (report sha256, trusted commit, runner, compared metrics, mismatches, excluded
  timing fields) and a markdown comment. It does not import `subprocess`; the
  JSON `command` field is never run.
- `actions/attest` (pinned `v4.2.2`, commit
  `1e69f48acb82d1966a394da916b4c1698aa569d6`) signs the predicate with
  OIDC/Sigstore using `id-token: write` and `attestations: write`; the job then
  posts the outcome and attestation link with `gh issue comment`. The workflow
  uses `permissions: {}` at top level and no secrets.
- Negative results now require `control: {lane_id, profile, matched: true,
  evidence (optional repo path)}` in the schema, validator, template, docs, and
  event fixture. A missing control, a non-boolean or false `matched`, unknown
  control fields, or a URL evidence path is rejected; a non-committed evidence
  path is a warning.

Tests: `tests/test_lane_attestation.py` (5), `tests/test_issue_validation.py`,
`tests/test_issue_workflow.py`, and `tests/test_ideas_archive.py` (39) pass. The
script was exercised end to end with a real `fixed-64` lane submission whose
`command` carried a shell suffix: `reproduced: true`, report sha256 matches the
written file, the suffix is absent from the comment, and a doubled `mse` yields
`reproduced: false` with `mse` in `mismatched_metrics`.

Not verified: the GitHub Actions run of the attestation workflow and the actual
Sigstore attestation/comment posting (needs a live issue label event on the
default branch). Local YAML parse and static security checks pass.

## Checks

- Focused pytest runs listed above.
- Node: `npm run build` (29 baked pages) and `npm run check` (40 gates, 0 fail).
- `python scripts/check_issue_actions.py` (2 workflows ok), all workflow YAML
  parses, `python scripts/check_docs.py`, `python scripts/task_ids.py check`
  (run on the final tree).
- `.soak-24h/` stays untracked.
