# T381-DOCS-CVP4T: changelog fragments and parallel-doc conventions

## Outcome

Adopted the coreforge changelog-fragment workflow and documented the shared-doc
bookkeeping rules so parallel pull requests stop editing the same lines.

- `changelog.d/` exists with a `.gitkeep`; only dotfiles and valid `.md`
  fragments belong there.
- `CHANGELOG.md` now says new entries are `changelog.d/<slug>.md` files with a
  `### <type>` heading and at least one bullet, and that
  `coreforge release cut <version> --date YYYY-MM-DD` folds them. `[Unreleased]`
  stays empty and released sections were not changed.
- Open `[Unreleased]` entries found before the change: none. There was nothing
  to move into fragments, so this is bookkeeping plus the new workflow.
- `CONTRIBUTING.md` documents the task-key/external-marker contract, fragment
  format, `scripts/preflight.py --changed`, the rule to edit `labs/TASKS.md`
  only on a state change or bookkeeping pull request, and the rule to keep new
  long-form lane notes in `labs/reports/` with links from `labs/CODEC_SEARCH.md`
  added in a bookkeeping change.
- `.github/PULL_REQUEST_TEMPLATE.md` already existed; it was updated in place
  with a compact contract covering task key or `Task ID: none (external
  proposal)`, fresh `staging` base, focused preflight, changelog fragment or
  `no user-facing change`, report/evidence path, and the data-only/trusted-code
  reminder. The existing checks and DCO sign-off stayed.
- No new dependency, no package.json edit, and no release cut was run.

## Tests added

`tests/test_changelog_fragments.py` (6 tests):

- `changelog.d/` exists, `.gitkeep` is present, `[Unreleased]` carries no
  headings, and the changelog note and CONTRIBUTING/PR template needles exist.
- The installed coreforge changelog gate passes on this repository and reports
  the open fragment count.
- A temporary tree proves the real gate accepts a valid fragment, rejects a
  bullet before a heading, rejects an unknown Keep a Changelog type, and
  rejects a `###` entry under `[Unreleased]` when `changelog.d/` exists.
- The real `changelog-fragments.cjs` reader renders fragments in canonical type
  order, can preview without removing them, and consumes them when folding.

The live-gate tests skip only when Node or the installed coreforge package is
absent, so the pure repository assertions still run in a minimal Python CI
environment.

## Checks run

- `python3 -m pytest -q tests/test_changelog_fragments.py` -> 6 passed.
- `node_modules/.bin/coreforge check` -> 40 gates ran, 12 skipped, exit 0.
- `node node_modules/coreforge/lib/gates/check-changelog.cjs --root .` ->
  `CHANGELOG: PASS ([0.4.0] - 2026-12-22 is the top release, 0 fragments open)`.
- `npm run sync:check` -> PASS, all derived surfaces current.
- `python3 scripts/check_docs.py` -> 413 markdown files, 0 missing links,
  0 release-version drift.
- `python3 scripts/task_ids.py check` -> task keys ok (268 rows, max T382).
- `python3 scripts/generate_releases.py --check` -> releases data matches
  CHANGELOG and the local version.
- `python3 -m pytest -q tests/test_releases.py tests/test_ideas_archive.py` ->
  11 passed.

## Notes and limits

No release is being cut, so `coreforge release cut` was not exercised against
the real changelog (only the reader's fold path was tested in a temp tree).
There is no separate per-change fragment folder for `labs/CODEC_SEARCH.md`;
the documented convention keeps long-form notes in `labs/reports/` and limits
`CODEC_SEARCH.md`/`labs/TASKS.md` edits to bookkeeping changes.
