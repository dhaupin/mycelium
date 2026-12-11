# Publishing

How to create the registry projects and ship the first `0.1.0` release. npm and
PyPI are complete; crates.io is the remaining first upload. The automated lane
is `.github/workflows/release.yml`.

## What we need from you

- A verified PyPI account with 2FA enabled.
- A verified crates.io account with 2FA enabled.
- An npm account that can publish `mycelium-db`.
- Project owner: Creadev.org; maintainer: dhaupin.

Do not paste a registry token into chat, a commit, an issue, or a shell history
file. Put it in an environment variable or a one-line token file and delete the
file after use.

## Name status

Checked against the public registries during this pass:

| Registry | Name | Status |
| --- | --- | --- |
| npm | `mycelium-db` | published `0.1.0` manually |
| PyPI | `mycelium-db` | published `0.1.0` through OIDC |
| PyPI | `mycelium-db-native` | published `0.1.0` manually |
| PyPI | `mycelium-core` | not ours; reserved by `giskard09` |
| crates.io | `mycelium-db` | available |
| crates.io | `mycelium-core` | taken by an unrelated 2019 crate, `mycelium_core` 0.1.1 |

The PyPI `mycelium-core` placeholder is not ours. The native wheel uses
**`mycelium-db-native`**, which is published on PyPI and matches the product
name. Keep the library crate name `mycelium_core`; the extension module inside
the wheel is still `mycelium_core`.

The Cargo package is **`mycelium-db`**, the same name as the PyPI and npm
packages. It is available on crates.io, so the product name stays consistent
across all three registries.

## npm: checkout bootstrap

Use this for the first upload from a laptop or any shell that already has the
repository. The script keeps the tree in place, writes a temporary userconfig,
runs the same prepublish gate, publishes `mycelium-db`, and verifies the
published version.

```bash
# Prove the lane without a real token.
NPM_TOKEN=npm_PLACEHOLDER_0000000000000000 \
  node scripts/npm-bootstrap.cjs --dry-run

# First real upload. Replace the placeholder with a granular publish token.
NPM_TOKEN=<npm-token> node scripts/npm-bootstrap.cjs

# If the token is in a one-line file:
NPM_TOKEN=x node scripts/npm-bootstrap.cjs --token-file ~/npm-token
```

The placeholder is accepted only with `--dry-run`. The token is read from the
environment or `--token-file`, never from argv. The temporary userconfig uses
`${NPM_TOKEN}` expansion and is removed in a `finally`. The script refuses a
non-`mycelium-db` package, an invalid dist-tag, an already-published version,
and a token that is not `npm_`-prefixed. It does not run `npm login`.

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

## PyPI: `mycelium-db-native` wheels

`mycelium-db-native` is the optional PyO3 extension. It is a separate PyPI
project with its own wheels. Do not upload the pure-Python `mycelium-db` wheel
to this project.

Build the wheels in CI, or use the artifacts from the **latest** green release
dry run. Do not reuse artifacts from a run before the native-wheel rename: those
wheels carry the old `mycelium-core` metadata name.

1. Run the `release` workflow with `dry_run: true`.
2. Download `native-wheels-ubuntu-latest`, `native-wheels-macos-latest`, and
   `native-wheels-windows-latest`.
3. Confirm the filenames start with `mycelium_db_native-0.1.0-` and the wheel
   metadata says `Name: mycelium-db-native`.
4. Check and upload them together:

```bash
python -m twine check native-wheels-*/*.whl
TWINE_USERNAME=__token__ TWINE_PASSWORD=<pypi-token> \
  python -m twine upload native-wheels-*/*.whl
```

Then add the same Trusted Publisher for `mycelium-db-native`.

## crates.io: `mycelium-db`

The Cargo package is `mycelium-db`; it is live at 0.1.0 and matches the npm and
PyPI product names. The library crate name remains `mycelium_core`.

```bash
cargo publish --dry-run -p mycelium-db
cargo publish -p mycelium-db
```

The first publish created the crate. Later releases use Trusted Publishing:
configure the crate with repository `dhaupin/mycelium`, workflow `release.yml`,
and environment `crates-io`. The release workflow exchanges a short-lived token
with `rust-lang/crates-io-auth-action`; no long-lived `CARGO_REGISTRY_TOKEN`
secret is needed.

## Release order

1. npm `mycelium-db` - done
2. PyPI `mycelium-db` - done through OIDC
3. PyPI `mycelium-db-native` - done manually
4. crates.io `mycelium-db` - done manually

Do not push a `v0.1.0` tag until the `mycelium-db-native` and crates.io Trusted
Publishers are configured. The tag runs the automated lane and expects every
project to exist.

The tag lane is idempotent for an already-uploaded version: PyPI uses
`skip-existing`, the npm job checks `npm view`, and the crate job checks the
crates.io API before publishing. A `v0.1.0` tag after the manual uploads will
verify the lane without republishing 0.1.0. It cannot add provenance to the
already-published npm 0.1.0; bump the version and tag the new one for the first
provenance-bearing release.

## Verification after each upload

```bash
npm view mycelium-db version
python -m pip index versions mycelium-db
python -m pip index versions mycelium-db-native
cargo search mycelium-db --limit 1
cargo info mycelium-db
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

python -m venv /tmp/native-clean
/tmp/native-clean/bin/pip install mycelium-db-native
/tmp/native-clean/bin/python -c "import mycelium_core; print(mycelium_core.__name__)"
```

## Current blockers

- Trusted Publisher setup for `mycelium-db-native` on PyPI.
- Trusted Publisher setup for `mycelium-db` on crates.io.
- Then push the `v0.1.0` tag.
