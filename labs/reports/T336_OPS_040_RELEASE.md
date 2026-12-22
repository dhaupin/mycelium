# T336-OPS-ZGM38: the 0.4.0 release

0.4.0 was tagged at `b84d5d3` on 2026-12-22. The publish lane run
[51119248038](https://github.com/dhaupin/mycelium/actions/runs/51119248038) is
green on all nine jobs: npm, PyPI, PyPI native (four platforms), crates.io,
the GitHub Release, and the verify ladder.

## The QA ladder before the tag

| pass | what ran | result |
| --- | --- | --- |
| environment | `npm ci` against `coreforge` 1.10.4, `pip check` | clean |
| suites | `python -m pytest -q`; `node --test tests/*.test.mjs` | 3,557 passed, 71 skipped; 322 passed, 1 skipped |
| repo gates | `coreforge check`, `coreforge doctor`, `npm run build`, `npm run content`, `eyes:gate` | 40 gates 0 fail, 50 gates 0 fail, 27/27 pages with poststruct PASS, 24 artifacts over 13 rows |
| scripts | `check_docs.py`, `check_release.py`, `task_ids.py check`, `releases:check` | 0 missing links, 0.4.0 on 7 surfaces, 233 keys ok, releases.json matches |
| behavior | `examples.quickstart`, both CLIs, `sql_conformance`, three SQL corpora, `db_vslice` | conformance 15/15, corpora 90/90 / 90/90 / 59/59, slices rc 0 |
| lanes | `test`, `scale-gate`, `Deploy Docs`, `Sync staging to main`, soak smoke, `release.yml`, `publish.yml` dry run | all dispatched and green on this tree |

The changelog needed one fold first: the `[0.4.0]` section had been drafted on
2026-12-19 and everything after it piled into `[Unreleased]`, so two 39-item
sections described one release. The merge keeps all 78 items byte-identical,
drops only the two entries that pointed at the other section, and groups the
result by Added/Changed/Performance/Fixed.

## Verification after the tag

- `python scripts/check_published.py` - npm, PyPI, PyPI native, and crates.io
  all serve 0.4.0.
- `python scripts/verify_release.py --version 0.4.0` against the assets
  downloaded from the GitHub Release - "all registries serve the built
  artifacts".
- The GitHub Release carries 10 assets: the crate, the npm tarball, the pure
  wheel and sdist with their attestations, and all four native wheels
  (`macosx_11_0_arm64`, `manylinux2014_aarch64`, `manylinux2014_x86_64`,
  `win_amd64`).

## The one environmental failure

Six macOS jobs stalled in this session, every one of them with
`runner_name: ""` and zero steps: the first dry-run dispatch, the `release.yml`
artifact dispatch, two `test` runs, and one rerun. GitHub reported Actions
operational throughout, and a rerun eventually took a runner each time. This is
runner capacity, not the tree: no macOS job failed a step, and every one that
started passed. The lane is unchanged; expect to rerun a stalled macOS job.
