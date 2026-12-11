# First publish bootstrap

Status before the first registry upload. The repository is public, `staging` and
`main` are green, and the release lane has passed a dry run. The remaining work
is account setup and the first manual upload for each registry.

## What is already verified

- `npm pack` contains only the Node library, CLI, shared codec, README, and
  license; a clean install requires `mycelium-db`, exposes
  `MyceliumSnapshot`, and runs `mycelium-db --help`.
- `cargo publish --dry-run -p mycelium-core` packages 18 files and compiles the
  crate from the packaged source.
- A release `workflow_dispatch` with `dry_run: true` builds the Python sdist and
  wheel, builds and installs `mycelium-core` abi3 wheels on Linux, macOS, and
  Windows, and skips every publish job.
- `scripts/check_release.py` keeps `pyproject.toml`, `mycelium/__init__.py`,
  `Cargo.toml`, and `package.json` on `0.1.0`.

## First uploads

Run these once, from a clean checkout of `main`, after logging in to each
registry. The first manual npm upload cannot carry provenance; later OIDC
uploads can.

```bash
# npm
npm pack --dry-run
npm publish --access public

# PyPI: two projects
python -m build --sdist --wheel --outdir python-dist
twine check python-dist/*
twine upload python-dist/*

# mycelium-core: use the three wheels from the green dry-run run.
# Download native-wheels-ubuntu-latest, native-wheels-macos-latest, and
# native-wheels-windows-latest from the workflow run, then upload them together.
twine upload native-wheels-*/*.whl

# crates.io
cargo publish -p mycelium-core
```

The first uploads only need to create each project. The automated release can
add the remaining platform wheels later. Do not push a `v0.1.0` tag until all
three uploads succeed; the tag runs the automated lane and expects the registry
projects to exist.

## Trusted publishing after the bootstrap

- PyPI: add a Trusted Publisher for `mycelium-db` and `mycelium-core` with
  repository `dhaupin/mycelium`, workflow `release.yml`, environment `pypi`.
- npm: add a Trusted Publisher for `mycelium-db` with repository
  `dhaupin/mycelium`, workflow `release.yml`, environment `npm`.
- crates.io: the current workflow does not publish the crate. Use a scoped
  `CARGO_REGISTRY_TOKEN` secret if that lane is added later.

The release workflow uses no long-lived PyPI or npm token.
