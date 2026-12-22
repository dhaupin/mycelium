# T335-OPS-DAM73: the rendered publish lane, dry-run twice

The lane was re-rendered when the tree moved to coreforge 1.10.4 (T331, PR #227),
and a rendered lane had never been dispatched from that tree. Two
`workflow_dispatch` runs with `mode: dry-run` prove it now, one from `6180739`
and one from `f227622`.

| run | sha | result | note |
| --- | --- | --- | --- |
| [51095613397](https://github.com/dhaupin/mycelium/actions/runs/51095613397) | `6180739` | failure | `publish-pypi-native (macos-latest)` cancelled with `runner_name: ""` and zero steps |
| [51099535832](https://github.com/dhaupin/mycelium/actions/runs/51099535832) | `f227622` | **success** | all seven publisher jobs green, `release` and `verify` skipped |

The first run's only red is runner capacity, not the tree: the job never
started, which is the failure mode recorded for the previous macOS stalls. The
re-dispatch took the runner and passed.

## What each leg proves

- `publish` (npm): the tarball builds and `check:package` passes.
- `publish-pypi`: the sdist and wheel build, the version is not already served.
- `publish-pypi-native`: four platform wheels build and smoke-install, on
  `ubuntu-latest`, `ubuntu-24.04-arm`, `macos-latest`, and `windows-latest`.
  This is the leg that failed the `v0.3.1` tag run: `pypa/gh-action-pypi-publish`
  is a Linux-only Docker action, and the three non-x86_64 jobs died at upload.
  The T274 split (`scripts/pypi_oidc_publish.py` off `ubuntu-latest`) is now
  exercised on macOS, Windows, and the arm runner, and all three pass.
- `publish-crates`: the crate packages and the version is not already served.
- `release` and `verify`: **skipped** in dry-run, as designed.

## What it did not do

`python scripts/check_published.py` after both runs still reports `0.3.1` for
npm, PyPI, PyPI native, and crates.io against the local `0.4.0`, and the only
releases and tags are `v0.3.1` and `v0.3.0`. No credential was fetched for an
upload and no registry entry was created, which is the dry-run contract.

## What this leaves open

The first real cut of this lane. It needs the changelog fold that turns the
unpublished `[0.4.0] - 2026-12-19` section into the dated section that ships
(issue #175 is the fragment mechanism that makes it repeatable), and then a
`v0.4.0` tag push. That is deliberately not done here.
