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
`.github/workflows/publish.yml`.

The canonical release runbook, including the full first-publish and automated
flow tables, is [DEPLOY.md section 5](https://github.com/dhaupin/mycelium/blob/main/DEPLOY.md#5-release).

## Prerequisites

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
| npm | `mycelium-db` | published; the bootstrap was manual |
| PyPI | `mycelium-db` | published; the bootstrap was OIDC |
| PyPI | `mycelium-db-native` | published; the bootstrap was manual |
| PyPI | `mycelium-core` | not ours; reserved by `giskard09` |
| crates.io | `mycelium-db` | published; the bootstrap was manual |
| crates.io | `mycelium-core` | taken by an unrelated 2019 crate, `mycelium_core` 0.1.1 |

The PyPI `mycelium-core` name is not ours. The native wheel uses
**`mycelium-db-native`**, which is published on PyPI and matches the product
name. Keep the library crate name `mycelium_core`; the extension module inside
the wheel is still `mycelium_core`.

The Cargo package is **`mycelium-db`**, matching the npm and PyPI product names.
It is live on crates.io at the current release, so the name stays consistent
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
exists. The first manual upload could not carry provenance. The configured
Trusted Publisher is repository `dhaupin/mycelium`, workflow `publish.yml`,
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
- workflow: `publish.yml`
- environment: `pypi`

## PyPI: `mycelium-db-native` wheels

`mycelium-db-native` is the optional PyO3 extension. It is a separate PyPI
project with its own wheels. Do not upload the pure-Python `mycelium-db` wheel
to this project. The current release publishes Linux x86_64, Linux aarch64,
macOS arm64, and Windows x86_64 wheels. The release matrix includes
`ubuntu-24.04-arm`; older releases required a source build on Arm. See
`docs/NATIVE.md`.

Build the wheels in CI, or use the artifacts from the **latest** green
dry-run dispatch or manual `release` workflow run. Do not reuse artifacts from
a run before the native-wheel rename: those wheels carry the old
`mycelium-core` metadata name.

1. Run `publish.yml` with `mode: dry-run` (or the manual `release` workflow)
   to build the wheels, or let the `publish` lane build them on a tag.
2. Download `native-wheels-ubuntu-latest`, `native-wheels-ubuntu-24.04-arm`,
   `native-wheels-macos-latest`, and `native-wheels-windows-latest` from that
   run.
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
repository `dhaupin/mycelium`, workflow `publish.yml`, environment `pypi`.

## crates.io: `mycelium-db`

The Cargo package is `mycelium-db`; it is live at the current release and matches
the npm and PyPI product names. The library crate name remains `mycelium_core`.

```bash
cargo publish --dry-run -p mycelium-db
cargo publish -p mycelium-db
```

The first publish created the crate. That bootstrap token is revoked, and the
crate now requires Trusted Publishing for every new version (`trustpub_only:
true` on crates.io). Token publishing is disabled; the OIDC lane is the only
working path.

The trusted publisher is repository `dhaupin/mycelium`, workflow `publish.yml`,
environment `crates-io`. The release workflow exchanges a short-lived token
with `rust-lang/crates-io-auth-action`; no long-lived `CARGO_REGISTRY_TOKEN`
secret is needed or stored.

Because token publishing is disabled, a missing or mismatched trusted
publisher blocks the next release. Before the next tag, confirm that triple in
the crates.io crate settings. `cargo publish --dry-run -p mycelium-db`
validates packaging locally but does not exercise the OIDC exchange.

Before a tag, confirm the npm triple too: repository `dhaupin/mycelium`,
workflow `publish.yml`, environment `npm`. A failed npm job with `ENEEDAUTH`
while GitHub OIDC itself answers 200 and the npm exchange endpoint returns 404
`OIDC token exchange error - package not found` means the trusted publisher is
missing or mismatched, not that the workflow lacks `id-token: write`. Re-add
it, then rerun all jobs: the PyPI, native, crates, release, and verify lanes
were skipped behind npm and do not rerun from a failed-job-only retry.

## Release order

1. npm `mycelium-db` - manual bootstrap, then OIDC
2. PyPI `mycelium-db` - bootstrap and later releases through OIDC
3. PyPI `mycelium-db-native` - manual bootstrap, then OIDC
4. crates.io `mycelium-db` - manual bootstrap, then OIDC

The bootstrap upload is intentionally untagged. Its npm upload cannot carry
provenance. Do not tag it. Tag the next version only after every version
surface is bumped and a `mode: dry-run` dispatch is green.

### Current release status

The current release is live; run 50582793223 is green. npm, PyPI, native PyPI,
crates.io, the GitHub Release, and the post-publish verify all pass. Native PyPI
serves the Linux x86_64 and aarch64, macOS arm64, and Windows x86_64 wheels. The
native lane uses `pypa/gh-action-pypi-publish` on Linux x86_64 and
`scripts/pypi_oidc_publish.py` on the other runners because the action is a
Linux-only Docker action; the script performs the same OIDC exchange and then
calls twine.

The tag lane is idempotent for an already-uploaded version: `publish-pypi`
skips a version already on PyPI, the native PyPI job uses `skip-existing`, the
npm job checks `npm view`, and `publish-crates` checks the crates.io API before
publishing. A tag for the bootstrap version would therefore be only a lane
check: it cannot add provenance to the already-published npm bootstrap, and it
does not exercise the npm or crates.io OIDC exchange because those jobs stop at
their version checks. The `publish-pypi` and `publish-crates` probes query with
a named User-Agent and read the HTTP status code: HTTP 200 skips the upload as
already served, HTTP 404 proceeds, and any other answer fails the job so a
refused probe cannot look like a missing version. The first tagged release was
the first full OIDC and provenance-bearing release; the current release is
live.

## The lane is generated

`.github/workflows/publish.yml` is rendered from `site.config.js` by
`coreforge publish declare` - the publishers, `cratesPackage`, the tag trigger,
and the environment names all come from the `release` line. Do not hand-edit
the lane; change the config and re-render. The per-distribution build for the
native wheels is this tree's own fragment,
`lib/publish/lane/jobs/pypi.native.adopter.yml`, which the renderer prefers
over the shell's.

The tree pins `coreforge: 1.11.0`, which carries the `tagTrigger` and
`environments` knobs (coreforge#240). `coreforge publish declare` therefore
reproduces this lane byte for byte: `coreforge publish declare --check` reports
PASS against the committed file, so a re-render cannot silently strip the tag
trigger or the environment names.

The renderer owns the native job's shape but not its `timeout-minutes`, so that
key lives in the fragment beside the steps it protects, not in the rendered
lane. A re-render is a no-op; `coreforge doctor` reports
`RELEASE LANE: PASS`.

The environment names are the registry ids unless `release.environments` says
otherwise. It is a map here because the trusted publishers are registered on
the registries' side under names this repository cannot rename:

| registry | GitHub environment | registered on |
| --- | --- | --- |
| npm | `npm` | npmjs.com, package settings |
| PyPI `mycelium-db` | `pypi` | pypi.org, publishing |
| PyPI `mycelium-db-native` | `pypi` | pypi.org, publishing |
| crates.io `mycelium-db` | `crates-io` | crates.io, trusted publishing |

`crates-io` is the one that is not its registry id: `environments: { crates:
'crates-io' }` in `site.config.js` is what puts it in the lane, and a
mismatched name fails the OIDC exchange rather than the publish.

## Verification after each upload

The tag lane's `release` job waits for all four publisher jobs, then creates
or updates the GitHub Release from the dated `CHANGELOG.md` section and
attaches every artifact uploaded by the publish jobs: the npm tarball, the
Python sdist/wheel, the native wheels, and the crate. A rerun edits the
existing Release notes from the current `CHANGELOG.md` section before attaching
assets, so a corrected changelog can land without re-cutting the tag. It
promotes an orphaned draft release and refuses to leave an unpublished draft. The `verify` job is
the post-publish trust ladder for the two things no publisher job can see -
the npm tarball's contents as npm serves them, and the release object targeting
the tag's commit with each attached asset's digest intact. Both the publish and
verify legs pack with npm 11, because the npm pack set can change between
majors. Every registry is proved where it is published instead:
`publish-pypi` and `publish-crates` prove the served bytes are the bytes they
built, and `publish-pypi-native` proves the version is served on all four
platforms. A missing platform wheel, a stale version, or a changed artifact
fails the run. `release.yml` is a manual artifact-build lane; it no longer
triggers on version tags.

`scripts/verify_release.py` still exists, but the lane no longer runs it: it
compares all four registries at once, which is what the per-job proofs already
do, and it needs the artifact sets downloaded. It is a manual cross-registry
check now, and it still works the same way:

```bash
VERSION=$(python -c 'import tomllib; print(tomllib.load(open("pyproject.toml", "rb"))["project"]["version"])')
python scripts/verify_release.py --version "$VERSION" \
  --python-dist python-dist --native-dist native-wheels \
  --npm-dist npm-dist --crate-dist target/package --wait 0
```

The fast one-command check reads every public project and compares its version
with the canonical `pyproject.toml` version:

```bash
python scripts/check_published.py
```

Expected:

```text
registry   project              published    status
npm        mycelium-db          <version>    ok
PyPI       mycelium-db          <version>    ok
PyPI       mycelium-db-native   <version>    ok
crates.io  mycelium-db          <version>    ok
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

- All four public projects are live at the current release. The bootstrap upload
  remains untagged.
- Trusted Publishers are configured for npm, both PyPI projects, and crates.io.
- The GitHub environments `npm`, `pypi`, and `crates-io` exist.
- The npm tarball carries 16 files, including `integrations/vant/README.md`.
  Keep that entry in the `files` allowlist in `package.json`;
  `coreforge verify-release` compares the served and packed sets and fails if a
  file drops or appears as extra.
- The current release is tagged and verified. T228 completed the durable-host
  24-hour soak (run `49800274737`, 0 errors). Do not tag the next version until
  `python scripts/check_published.py` is green.
- A `mode: dry-run` dispatch builds and checks all four lanes without
  publishing: npm package gate and pack, PyPI build and `twine check`, four-OS
  native wheel build and install smoke, and `cargo package`. Workflow
  artifacts upload for inspection; registry uploads, OIDC, the GitHub Release,
  and live verification are skipped. Dry-run jobs use the unprotected
  `dry-run` environment, so publish environment approval rules do not block
  them.
- A non-tag `workflow_dispatch` in `mode: publish` is a re-run path, not a
  cut: it publishes the version in `package.json` and every registry skips a
  version it already serves, so a dispatch after a partial cut finishes it. The
  release job still needs the tag (`gh release create --verify-tag`), so a
  dispatch for an untagged version publishes and then reds at the release. Tag
  first, or push the tag instead.
- `mode: verify-only` skips every publish job and re-runs the lane's verify leg
  for the version in `package.json` on the dispatched ref: npm's served tarball
  and the GitHub Release. That version must be the registry's latest and have a
  matching release. The PyPI and crates proofs belong to their own publisher
  jobs, so verify-only does not re-check them.
- If PyPI attestation fails with `sigstore ... RekorClientError: 500`, rerun the
  failed jobs. That is an upstream transparency-log error, not a publisher
  misconfiguration.
- Registry pages embed the README from the uploaded version. The bootstrap npm
  and crates.io pages remain frozen with the old `crates/mycelium-core/LEGAL.md`
  link and pre-namespace copy. Tagged releases publish the corrected README.
