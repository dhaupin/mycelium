# T254-OPS - Task key allocation and collision checks

## Problem

Task IDs were allocated against `staging` only, while draft PRs held unmerged
IDs. The final 2026-12-18 merge exposed three failures:

- Draft PR #148 claimed `T249` while `T249-SQL` was already merged.
- Draft PR #149 hid `T251` in a changed report and receipt while its title said
  `T250`.
- Neither draft PR updated `labs/TASKS.md`, so the claims were invisible from
  staging.

A title-only check would have missed the hidden `T251`. The naming rule also
said the lane suffix was a label, not part of the ID, so `T249` remained
ambiguous after the collision.

## Decision

The canonical task key is `T<number>-<LANE>`, for example `T255-SQL` or
`T255-PERF`. The lane suffix is part of the key. The numeric part is a shared
sequence, but a key is unique only with its lane.

The main thread allocates every key before a branch starts. Subagents receive
the key in their launch prompt and must not choose their own. Unmerged work
renumbers; merged IDs are frozen and get an alias note.

## Implementation

- `scripts/task_ids.py next --lane LANE` scans `labs/TASKS.md`,
  `labs/reports/`, `labs/data/`, and open PR titles, bodies, and changed files.
  It returns the next free key. A GitHub scan is required by default; `--offline`
  is the explicit local-only escape hatch.
- `scripts/task_ids.py check` rejects duplicate canonical keys, rows without a
  lane from `T249` onward, and report/receipt IDs that have no TASKS mention.
  `check --github` also rejects a PR with no canonical key or a PR that adds a
  report/receipt whose ID is absent from its title and body.
- `AGENTS.md` adds the key to the subagent launch contract and working rules.
  `docs/SUBAGENTS.md` repeats it for the three project agents.
- CI runs `python scripts/task_ids.py check` on Python 3.12.
- `labs/TASKS.md` now uses hyphenated keys for the recent and previously
  contended rows: `T233-SQL`/`T233-ROUTING`, `T247-SQL`/`T247-SITE`,
  `T249-SQL`, `T250-PERF`, `T251-PERF`, `T252-PERF`, `T253-PERF`, and
  `T254-OPS`.

## Merge cleanup

The final staging state after PRs #148, #149, and #150 is:

| Original draft claim | Final key | PR |
| --- | --- | --- |
| `T249` vector-shard batch | `T251-PERF` | #148 |
| `T250` filtered-search prefilter | `T250-PERF` | #149 |
| `T251` bulk delete | `T252-PERF` | #149 |
| `T253` exact payload candidates | `T253-PERF` | #150 |

`T249-SQL` keeps its merged ID. `T253` had no TASKS row; this pass adds
`T253-PERF`.

## Verification

- `python scripts/task_ids.py check` passes: 142 rows, max `T254`.
- `python scripts/task_ids.py next --lane SQL --offline` returns `T255-SQL`.
- `python -m pytest -q tests/test_task_ids.py` passes 8 tests.
- Full Python suite: 1727 passed, 1 skipped. Docs check: 270 files, 0 missing.
  Release check: 0.3.1.
- Receipt: `labs/data/task_ids_t254.json`.

## Limits

- GitHub scanning needs `gh` plus `GH_TOKEN` or `GITHUB_TOKEN`. Without auth,
  `next` fails closed unless `--offline` is explicit.
- The local check verifies that an artifact ID is mentioned somewhere in
  `labs/TASKS.md`; it does not require a table row. The convention still asks
  for a reservation row before work starts.
- The numeric sequence remains shared across lanes. Two lanes may share a number
  only when both keys carry different suffixes, and new allocation still
  prefers the next unused number.
