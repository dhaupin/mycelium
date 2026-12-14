---
permalink: publishing
layout: default
title: "Publishing"
description: "How to create the registry projects and ship mycelium-db through the OIDC and trusted-publishing release lane."
---

# Publishing

How to create the registry projects and ship `mycelium-db`. All first uploads
are live: npm, PyPI `mycelium-db`, PyPI `mycelium-db-native`, and crates.io
`mycelium-db`. Later releases use the OIDC lane in
`.github/workflows/release.yml`.

The canonical release runbook, including the full first-publish and automated
flow tables, is [DEPLOY.md section 5](https://github.com/dhaupin/mycelium/blob/main/DEPLOY.md#5-release).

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
| npm | `mycelium-db` | published `0.2.0`; `0.1.0` was the manual bootstrap |
| PyPI | `mycelium-db` | published `0.2.0`; `0.1.0` was the OIDC bootstrap |
| PyPI | `mycelium-db-native` | published `0.2.0`; `0.1.0` was manual |
| PyPI | `mycelium-core` | not ours; reserved by `giskard09` |
| crates.io | `mycelium-db` | published `0.2.0`; `0.1.0` was manual |
| crates.io | `mycelium-core` | taken by an unrelated 2019 crate, `mycelium_core` 0.1.1 |

The PyPI `mycelium-core` placeholder is not ours. The native wheel uses
**`mycelium-db-native`**, which is published on PyPI and matches the product
name. Keep the library crate name `mycelium_core`; the extension module inside
the wheel is still `mycelium_core`.

The Cargo package is **`mycelium-db`**, the same name as the PyPI, npm, and
crates.io packages. It is live on crates.io at 0.2.0, so the product name stays
consistent across all three registries.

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
exists. The first manual upload could not carry provenance. The configured
Trusted Publisher is repository `dhaupin/mycelium`, workflow `release.yml`,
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

PyPI supports a pending Trusted Publisher before the project exists; this
project used OIDC for the `mycelium-db` first upload. An account-scoped API token
is the fallback if the pending publisher is not set up. Do not use your PyPI
password.

The configured Trusted Publisher for `mycelium-db` is:

- owner: `dhaupin`
- repository: `mycelium`
- workflow: `release.yml`
- environment: `pypi`

## PyPI: `mycelium-db-native` wheels

`mycelium-db-native` is the optional PyO3 extension. It is a separate PyPI
project with its own wheels. Do not upload the pure-Python `mycelium-db` wheel
to this project. The 0.2.0 release published Linux x86_64, macOS arm64, and
Windows x86_64. The release matrix now includes `ubuntu-24.04-arm`; the next
release publishes a Linux aarch64 wheel. Until then, build it from source on the
target. See `docs/NATIVE.md`.

Build the wheels in CI, or use the artifacts from the **latest** green release
dry run. Do not reuse artifacts from a run before the native-wheel rename: those
wheels carry the old `mycelium-core` metadata name.

1. Run the `release` workflow with `dry_run: true`.
2. Download `native-wheels-ubuntu-latest`, `native-wheels-ubuntu-24.04-arm`,
   `native-wheels-macos-latest`, and `native-wheels-windows-latest`.
3. Confirm the filenames start with `mycelium_db_native-<version>-` and the
   wheel metadata says `Name: mycelium-db-native`. The aarch64 wheel is tagged
   `manylinux2014_aarch64.manylinux_2_17_aarch64` on the current Arm runner
   (the builder may emit a newer manylinux tag on a newer image).
4. Check and upload them together:

```bash
python -m twine check native-wheels-*/*.whl
TWINE_USERNAME=__token__ TWINE_PASSWORD=<pypi-token> \
  python -m twine upload native-wheels-*/*.whl
```

The configured Trusted Publisher for `mycelium-db-native` is the same:
repository `dhaupin/mycelium`, workflow `release.yml`, environment `pypi`.

## crates.io: `mycelium-db`

The Cargo package is `mycelium-db`; it is live at 0.2.0 and matches the npm and
PyPI product names. The library crate name remains `mycelium_core`.

```bash
cargo publish --dry-run -p mycelium-db
cargo publish -p mycelium-db
```

The first publish created the crate. That bootstrap token is revoked, and the
crate now requires Trusted Publishing for every new version (`trustpub_only:
true` on crates.io). Token publishing is disabled; the OIDC lane is the only
working path.

The trusted publisher is repository `dhaupin/mycelium`, workflow `release.yml`,
environment `crates-io`. The release workflow exchanges a short-lived token
with `rust-lang/crates-io-auth-action`; no long-lived `CARGO_REGISTRY_TOKEN`
secret is needed or stored.

Because token publishing is disabled, a missing or mismatched trusted
publisher blocks the next release. Before tagging 0.3.0, confirm that triple in
the crates.io crate settings. `cargo publish --dry-run -p mycelium-db`
validates packaging locally but does not exercise the OIDC exchange.

## Release order

1. npm `mycelium-db` - 0.1.0 bootstrap, 0.2.0 through OIDC
2. PyPI `mycelium-db` - 0.1.0 and 0.2.0 through OIDC
3. PyPI `mycelium-db-native` - 0.1.0 manual, 0.2.0 through OIDC
4. crates.io `mycelium-db` - 0.1.0 manual, 0.2.0 through OIDC

0.1.0 is intentionally untagged. It is the manual bootstrap, and its npm upload
cannot carry provenance. Do not tag it. 0.2.0 is the first tagged release.
Tag `v0.3.0` only after every version surface is bumped and the release dry run
plus `python scripts/check_published.py` are green.

### 0.2.0 status

`v0.2.0` is tagged and all four public projects publish 0.2.0. The first run
failed pure PyPI (`403`) and npm (`404`) because their trusted publishers were
not active. After the `mycelium-db` settings were fixed, rerunning the failed
jobs published both. npm and both PyPI projects carry provenance attestations;
`mycelium-db-native` has all three wheels; 0.3.0 adds the Linux aarch64
wheel. Evidence:
[labs/reports/T119_RELEASE.md](https://github.com/dhaupin/mycelium/blob/main/labs/reports/T119_RELEASE.md).

The tag lane is idempotent for an already-uploaded version: PyPI uses
`skip-existing`, the npm job checks `npm view`, and the crate job checks the
crates.io API before publishing. A `v0.1.0` tag would therefore be only a lane
check: it cannot add provenance to the already-published npm 0.1.0, and it does
not exercise the npm or crates.io OIDC exchange because those jobs stop at their
version checks. `v0.2.0` was the first full OIDC and provenance-bearing release;
`v0.3.0` is the next tag.

## Verification after each upload

The tag lane's `release` job creates or updates the GitHub Release from the
dated `CHANGELOG.md` section and attaches the built Python, native, npm, and
crates.io artifacts. Its `verify` job then re-reads every registry and compares
the served filenames and hashes with those artifacts; it retries for up to five
minutes before failing. A missing platform wheel, a stale version, or a changed
artifact fails the run.

The same checks can be run locally after downloading the four artifact sets:

```bash
python scripts/verify_release.py --version 0.3.0 \
  --python-dist python-dist --native-dist native-wheels \
  --npm-dist npm-dist --crate-dist target/package --wait 0
```

The fast one-command check reads every public project and compares its version
with `mycelium/__init__.py`:

```bash
python scripts/check_published.py
```

Expected:

```text
registry   project              published    status
npm        mycelium-db          0.2.0        ok
PyPI       mycelium-db          0.2.0        ok
PyPI       mycelium-db-native   0.2.0        ok
crates.io  mycelium-db          0.2.0        ok
```

The individual commands are:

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

## Current status

- All four public projects are live at 0.2.0. 0.1.0 was the untagged bootstrap.
- Trusted Publishers are configured for npm, both PyPI projects, and crates.io.
- The GitHub environments `npm`, `pypi`, and `crates-io` exist.
- The release dry run and the non-tag lane are green. Next: bump every version
  surface to 0.3.0 and tag `v0.3.0`. Do not tag until
  `python scripts/check_published.py` is green.
- A non-tag `workflow_dispatch` with `dry_run: false` is safe for an
  already-live version: PyPI uses `skip-existing`, and npm/crates.io skip at
  their version checks. It verifies the PyPI OIDC exchange but not npm/crates.io
  OIDC; those run on the next version.
- If PyPI attestation fails with `sigstore ... RekorClientError: 500`, rerun the
  failed jobs. That is an upstream transparency-log error, not a publisher
  misconfiguration.
- Registry pages embed the README from the uploaded version. The 0.1.0 npm and
  crates.io pages remain frozen with the old `crates/mycelium-core/LEGAL.md`
  link and pre-namespace copy. 0.2.0 and later publish the corrected README.
