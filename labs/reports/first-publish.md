# First publish bootstrap

> **Historical snapshot (2026-12-08).** This records the 0.1.0 bootstrap. The
> current release is 0.3.0, all four projects are live, and Trusted Publishers
> now point at `.github/workflows/publish.yml`; `release.yml` is a manual
> artifact-build lane. Use [docs/PUBLISHING.md](../../docs/PUBLISHING.md) and
> [DEPLOY.md section 5](../../DEPLOY.md#5-release) for current steps.

Status after the first uploads. npm `mycelium-db@0.1.0`, PyPI
`mycelium-db@0.1.0`, PyPI `mycelium-db-native@0.1.0` with all three wheels, and
crates.io `mycelium-db@0.1.0` are live. The repository is public and `staging`
and `main` are green. Trusted Publishers are configured for npm, both PyPI
projects, and crates.io. 0.1.0 stays an untagged bootstrap; the first tagged,
provenance-bearing release is 0.2.0. Account setup, token scopes, the phone npm
lane, and current names are in [docs/PUBLISHING.md](../../docs/PUBLISHING.md).
The canonical runbook is [DEPLOY.md section 5](../../DEPLOY.md#5-release).

## What is already verified

- `npm pack` contains only the Node library, CLI, shared codec, README, and
  license; a clean install requires `mycelium-db`, exposes
  `MyceliumSnapshot`, and runs `mycelium-db --help`.
- `cargo publish --dry-run -p mycelium-db` packages 19 files and compiles the
  crate from the packaged source.
- A release `workflow_dispatch` with `dry_run: true` builds the Python sdist and
  wheel, builds and installs `mycelium-db-native` abi3 wheels on Linux, macOS,
  and Windows, and skips every publish job (run `48777250618`).
- A non-tag `workflow_dispatch` with `dry_run: false` at 0.1.0 succeeded (run
  `48777615314`): PyPI OIDC authenticated and `skip-existing` left the live
  files alone; npm and crates.io stopped at their version checks. The first
  attempt hit a transient `sigstore ... RekorClientError: 500`; rerunning the
  failed jobs passed.
- `scripts/check_release.py` keeps `pyproject.toml`, `mycelium/__init__.py`,
  `Cargo.toml`, `crates/mycelium-core/pyproject.toml`, and `package.json` on
  `0.1.0`.
- `scripts/check_published.py` reads npm, both PyPI projects, and crates.io and
  reports 0.1.0 on all four.

## First uploads

npm, PyPI, and crates.io are done. These are the bootstrap commands, kept for
reference. The first manual npm upload could not carry provenance; later OIDC
uploads can.

```bash
# npm from a laptop: dry-run, then the real first upload.
NPM_TOKEN=npm_PLACEHOLDER_0000000000000000 \
  node scripts/npm-bootstrap.cjs --dry-run
NPM_TOKEN=<npm-token> node scripts/npm-bootstrap.cjs

# npm from a phone (Termux), after unzipping the GitHub download:
#   NPM_TOKEN=<token> node scripts/ship-from-download.cjs --dry-run
#   NPM_TOKEN=<token> node scripts/ship-from-download.cjs
# The script auto-detects the extracted tree in Download (nested or flat) and
# stages under ~/web/mycelium-main. See docs/PUBLISHING.md.

# PyPI: two projects
python -m build --sdist --wheel --outdir python-dist
twine check python-dist/*
twine upload python-dist/*

# mycelium-db-native: use the three wheels from the latest green dry-run run.
# Download native-wheels-ubuntu-latest, native-wheels-macos-latest, and
# native-wheels-windows-latest from the workflow run, then upload them together.
# The filenames must start with mycelium_db_native-0.1.0-; older runs built
# wheels named mycelium_core and must not be uploaded.
twine upload native-wheels-*/*.whl

# crates.io: the Cargo package is mycelium-db, the same product name as npm
# and PyPI. The library crate name stays mycelium_core.
cargo publish --dry-run -p mycelium-db
cargo publish -p mycelium-db
```

All four registry projects exist and their Trusted Publishers are configured.
0.1.0 stayed untagged: the tag lane would skip the versions already on npm,
PyPI, and crates.io, and it cannot add npm provenance to 0.1.0. 0.2.0 became
the first tagged, provenance-bearing release; the current release is 0.3.0.

## Trusted publishing after the bootstrap

These were first configured for 0.1.0 against `release.yml`; the current
Trusted Publishers point at workflow `publish.yml`. Keep this matrix for
re-creation:

- PyPI: `mycelium-db` and `mycelium-db-native` use repository
  `dhaupin/mycelium`, workflow `publish.yml`, environment `pypi`.
- npm: `mycelium-db` uses repository `dhaupin/mycelium`, workflow `publish.yml`,
  environment `npm`.
- crates.io: `mycelium-db` uses repository `dhaupin/mycelium`, workflow
  `publish.yml`, environment `crates-io`. The lane uses
  `rust-lang/crates-io-auth-action` and needs no long-lived token. See
  [docs/PUBLISHING.md](../../docs/PUBLISHING.md).

The publish lane uses no long-lived PyPI, npm, or crates.io token.

## Registry README snapshots

Registry project pages embed the README from the uploaded version. The 0.1.0
npm and crates.io pages still show the pre-namespace copy, including the old
relative `crates/mycelium-core/LEGAL.md` link. The source README uses the
absolute canonical URL and `mycelium-db` naming; 0.2.0 published the corrected
copy, and the current release is 0.3.0. Do not treat the 0.1.0 registry page as
current docs.
