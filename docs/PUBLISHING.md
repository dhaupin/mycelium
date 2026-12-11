# Publishing

How to create the registry projects and ship the first `0.1.0` release. The
automated lane is `.github/workflows/release.yml`; the first upload for each
project is manual.

## What we need from you

- A verified PyPI account with 2FA enabled.
- A verified crates.io account with 2FA enabled.
- An npm account that can publish `mycelium-db`.
- Confirmation that the PyPI `mycelium-core` placeholder belongs to you.
- A decision on the crates.io package name. See “Name status” below.

Do not paste a registry token into chat, a commit, an issue, or a shell history
file. Put it in an environment variable or a one-line token file and delete the
file after use.

## Name status

Checked against the public registries during this pass:

| Registry | Name | Status |
| --- | --- | --- |
| npm | `mycelium-db` | available |
| PyPI | `mycelium-db` | available |
| PyPI | `mycelium-core` | a placeholder exists, reserved by `giskard09` |
| crates.io | `mycelium-core` | taken by an unrelated 2019 crate, `mycelium_core` 0.1.1 |
| crates.io | `mycelium-codec` | available |

The PyPI `mycelium-core` placeholder looks like the project reservation. If it
is yours, keep the Python package name. If it is not, stop: the native wheel
needs a different PyPI name, and the release workflow must change with it.

The crates.io name cannot be reused. The recommended replacement is
**`mycelium-codec`** for the Cargo package, while keeping the library crate name
`mycelium_core` and the PyPI package `mycelium-core`. That keeps the Python
import and wheel name stable. This rename is not done yet; it needs an explicit
decision because crate names are public and effectively permanent.

## npm: phone publish lane

The phone lane stages the zip-extracted tree inside the Termux home. A GitHub
zip has no `.git` or `node_modules`, and shared storage refuses symlinks, so the
script copies the tree to `~/web/mycelium-main` first.

From Termux:

```bash
pkg install nodejs
cd ~/storage/downloads
unzip mycelium-main.zip
cd mycelium-main                 # or mycelium-main/mycelium-main if nested
NPM_TOKEN=<npm-token> node scripts/ship-from-download.cjs --dry-run
NPM_TOKEN=<npm-token> node scripts/ship-from-download.cjs
```

The script auto-detects the extracted tree in the usual Download locations:
`.../Download/mycelium-main/mycelium-main`, `.../Download/mycelium-main`, and
the `~/storage/downloads` equivalents. It picks the first folder whose
`package.json` is `mycelium-db`. The staging root defaults to
`~/web/mycelium-main`.

Override with `--target` or `--root` if the zip extracted elsewhere. Use
`--token-file ~/npm-token` if the token is in a file. `--clean` removes the
staged root after the run.

What the lane refuses:

- a tree whose `package.json` is not `mycelium-db`;
- a root on `/storage` or `/sdcard`, `$HOME` itself, the target itself, or a
  non-empty folder;
- a token that is not `npm_`-prefixed, contains whitespace, or is too short;
- an existing `.npmrc` in the staged tree.

It installs with `npm ci --omit=dev` (or `npm install --omit=dev` without a
lockfile), so the phone does not download `wrangler`. The repository’s
`prepublishOnly` gate (`scripts/check-npm-package.cjs`) still runs inside
`npm publish`.

For the first upload, an **Automation** token is the simplest choice; a
**Granular Access Token** scoped to `mycelium-db` can be used after the package
exists. The first manual upload cannot carry provenance. After it exists, add a
Trusted Publisher for repository `dhaupin/mycelium`, workflow `release.yml`,
environment `npm`.

## PyPI: `mycelium-db`

PyPI does not require you to pre-create the project; the first upload creates
it. Build and check locally:

```bash
python -m pip install "build>=1.2" "twine>=5"
python -m build --sdist --wheel --outdir python-dist
python -m twine check python-dist/*
TWINE_USERNAME=__token__ TWINE_PASSWORD=<pypi-token> \
  python -m twine upload python-dist/*
```

The first upload needs an account-scoped API token because the project does not
exist yet. After the project exists, replace it with a project-scoped token (or
Trusted Publishing). Do not use your PyPI password.

After the first upload, add a Trusted Publisher for `mycelium-db`:

- owner: `dhaupin`
- repository: `mycelium`
- workflow: `release.yml`
- environment: `pypi`

## PyPI: `mycelium-core` native wheels

`mycelium-core` is the optional PyO3 extension. It is a separate PyPI project
with its own wheels. Do not upload the pure-Python `mycelium-db` wheel to this
project.

Build the wheels in CI, or use the artifacts from a green release dry run:

1. Run the `release` workflow with `dry_run: true`.
2. Download `native-wheels-ubuntu-latest`, `native-wheels-macos-latest`, and
   `native-wheels-windows-latest`.
3. Check and upload them together:

```bash
python -m twine check native-wheels-*/*.whl
TWINE_USERNAME=__token__ TWINE_PASSWORD=<pypi-token> \
  python -m twine upload native-wheels-*/*.whl
```

Then add the same Trusted Publisher for `mycelium-core`. If the placeholder is
not yours, do not upload; choose a new PyPI name first.

## crates.io: `mycelium-codec`

The crate cannot publish as `mycelium-core` because that name is taken. After
the rename decision:

```bash
cargo login <crates-token>
cargo publish --dry-run -p mycelium-codec
cargo publish -p mycelium-codec
```

The first publish creates the crate. Crates.io does not currently support
Trusted Publishing here, so automated publishing would need a scoped
`CARGO_REGISTRY_TOKEN` secret. The current release workflow does not publish the
crate.

## Release order

1. npm `mycelium-db`
2. PyPI `mycelium-db`
3. PyPI `mycelium-core` (three native wheels)
4. crates.io `mycelium-codec` (after rename)

Do not push a `v0.1.0` tag until all four uploads succeed. The tag runs the
automated lane and expects every project to exist and every Trusted Publisher
to be configured.

## Verification after each upload

```bash
npm view mycelium-db version
python -m pip index versions mycelium-db
python -m pip index versions mycelium-core
cargo search mycelium-codec --limit 1
```

Then install in clean environments, not the checkout:

```bash
mkdir -p /tmp/npm-clean && cd /tmp/npm-clean
npm init -y >/dev/null
npm install mycelium-db
node -e "const m=require('mycelium-db'); console.log(typeof m.MyceliumSnapshot)"

python -m venv /tmp/pypi-clean
/tmp/pypi-clean/bin/pip install mycelium-db
/tmp/pypi-clean/bin/python -c "from mycelium import MyceliumDB; print(MyceliumDB)"
```

## Current blockers

- Confirm the PyPI `mycelium-core` placeholder is yours.
- Decide whether to rename the Cargo package to `mycelium-codec`.
- First manual upload for each registry.
- Trusted Publisher setup after the first upload.
