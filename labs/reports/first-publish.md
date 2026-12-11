# First publish bootstrap

Status before the remaining registry upload. npm `mycelium-db@0.1.0` and PyPI
`mycelium-db@0.1.0` are live; PyPI `mycelium-db-native@0.1.0` was uploaded
manually with all three wheels. The repository is public, `staging` and `main`
are green, and the release lane has passed a dry run. The remaining work is the
crates.io first publish and the `mycelium-db-native` Trusted Publisher. Account
setup, token scopes, the phone npm lane, and current names are in
[docs/PUBLISHING.md](../../docs/PUBLISHING.md).

## What is already verified

- `npm pack` contains only the Node library, CLI, shared codec, README, and
  license; a clean install requires `mycelium-db`, exposes
  `MyceliumSnapshot`, and runs `mycelium-db --help`.
- `cargo publish --dry-run -p mycelium-db` packages 18 files and compiles the
  crate from the packaged source.
- A release `workflow_dispatch` with `dry_run: true` builds the Python sdist and
  wheel, builds and installs `mycelium-db-native` abi3 wheels on Linux, macOS,
  and Windows, and skips every publish job.
- `scripts/check_release.py` keeps `pyproject.toml`, `mycelium/__init__.py`,
  `Cargo.toml`, `crates/mycelium-core/pyproject.toml`, and `package.json` on
  `0.1.0`.

## First uploads

npm and PyPI are done. These are the bootstrap commands, kept for reference and
for the remaining crates.io publish. The first manual npm upload cannot carry
provenance; later OIDC uploads can.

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

npm and both PyPI projects now exist. Do not push a `v0.1.0` tag until the
crates.io upload succeeds; the tag runs the automated lane and expects the
registry projects to exist. The tag lane skips versions already on npm and
PyPI, so it is safe after the manual 0.1.0 uploads. It will not add npm
provenance to 0.1.0; bump the version for the first provenance-bearing release.

## Trusted publishing after the bootstrap

- PyPI: add a Trusted Publisher for `mycelium-db` and `mycelium-db-native` with
  repository `dhaupin/mycelium`, workflow `release.yml`, environment `pypi`.
- npm: add a Trusted Publisher for `mycelium-db` with repository
  `dhaupin/mycelium`, workflow `release.yml`, environment `npm`.
- crates.io: the current workflow does not publish the crate. Use a scoped
  `CARGO_REGISTRY_TOKEN` secret if that lane is added later. See
  [docs/PUBLISHING.md](../../docs/PUBLISHING.md).

The release workflow uses no long-lived PyPI or npm token.
