# T450-OPS-DGBNV: release readiness for 0.5.1

Task: `T450-OPS-DGBNV`. Date: 2026-12-28.

## Scope and version decision

The repository's canonical version was `0.5.0` (latest tag `v0.5.0`,
2026-12-25). No `1.5.x` tag or release exists in this repo, so the next patch
was prepared as **`0.5.1`**. If the user intended `1.5.1`, the version surfaces
and changelog heading need another bump before tagging.

## Prepared

- Fixed `changelog.d/t434-sql-array-access.md`, whose `### Notes` heading is
  not a Keep a Changelog type, to `### Added`.
- Ran `coreforge release cut 0.5.1 --date 2026-12-28`: folded all 48 open
  fragments into `## [0.5.1] - 2026-12-28` and left `[Unreleased]` empty.
- Bumped from `0.5.0` to `0.5.1` in `pyproject.toml`, `mycelium/__init__.py`,
  `Cargo.toml`, `crates/mycelium-core/pyproject.toml`, `package.json`, both
  `package-lock.json` fields, `Cargo.lock` (`mycelium-db`), `capi/Cargo.toml`
  and `capi/Cargo.lock`, `srv/rust/Cargo.toml` and `srv/rust/Cargo.lock`, and
  the `docs/` frontmatter (`connectors.md`, `theme.md`, `release-lanes.md`).
- Regenerated `web/src/data/releases.json` and `releases_ui.json` from the
  changelog and live registries, then regenerated the five live-frame outputs
  (`web/public/data/live-frame.json`, `docs/_data/live_frame.json`, badge, and
  Markdown markers).
- Refreshed `labs/data/lane_sweep_report_timing_free.json` because the
  timing-free gate compares it with a fresh sweep at the current code version.
- Refreshed `labs/data/search_perf_baseline_20k.json` because T448 changed
  `mycelium/db.py` and `mycelium/store/kv.py`, which are in the T379 source
  fingerprint. The scale-gate baseline was remeasured with the pinned plan
  (median of three runs: p99 0.621 ms, QPS 2,776, recall@10 0.982, 12,800
  bytes/query); a fresh candidate passed `search_gate --require-same-plan`.

## Checks run

All passed from `rnd-151` unless noted:

- `python3 scripts/check_release.py --tag v0.5.1` -> versions agree.
- `python3 scripts/generate_releases.py --check` -> matches changelog/local.
- `python3 scripts/live_frame.py --check` -> 5 frames match receipts.
- `python3 scripts/check_docs.py` -> 469 Markdown files, 0 missing links,
  0 version drift (run after staging the deleted fragments).
- `npm run doctor` -> 49 gates ran, 5 skipped, 0 failures; changelog gate
  reports `[0.5.1] - 2026-12-28` top and 0 open fragments; version census
  agrees at `0.5.1`.
- `npm run build` -> web build and prerender succeeded (29/29 pages), head and
  shipped-tree audits clean.
- `MYCELIUM_NATIVE=off` baseline + fresh candidate + `experiments.search_gate
  --require-same-plan` -> `ok: true`, no changed sources, all 4 checks pass.
- Release/search/lane tests (`test_release.py`, `test_releases.py`,
  `test_release_notes.py`, `test_verify_release.py`,
  `test_changelog_fragments.py`, `test_live_frame.py`, `test_web_contract.py`,
  `test_timing_free_gate.py`, `test_search_gate.py`, `test_search_perf.py`,
  `test_lane_sweep_profile.py`, `test_lane_plan.py`) passed with the venv
  Python (see limit below).

## Limits and open items

- `pytest` was run with a workspace venv that has `gistory-sync==1.3.0` and
  `pyyaml` installed, because the system Python lacks them and two tests set
  `PYTHONPATH` to the worktree only. The engine suites were run with the
  `.pydeps` path.
- No tag was created, no registry publish was run, and no push was made by this
  task. After merge, the release procedure in `DEPLOY.md` still needs the tag
  push and registry verification.
- `web/public/data/browser_bench_example.json` still records the historical
  browser observation at `code_version: 0.5.0`; it was not regenerated because
  it is a historical receipt, not a version surface. The `labs/data` SQL
  receipts from earlier tasks keep their historical `0.5.0` values.
