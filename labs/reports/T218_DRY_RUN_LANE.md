# T218 - dry-run mode for all four publish lanes

Date: 2026-12-16
Branch: `freebuff/verify-only-all-registries` (PR #117, merged at `542830e`)

> **Update 2026-12-16:** the rendered `verify` leg now checks npm and the GitHub
> Release; each publisher job proves its own registry. PR #124 later makes
> `release` wait for all four publisher jobs and flattens the npm tarball
> basename in the verify leg. The branch and run details below are the T218
> snapshot; see `docs/PUBLISHING.md`.

## Why

The publish lane had `publish` and `verify-only` dispatch modes. `verify-only`
rechecks already-published artifacts, but it does not test the build and
validation paths. `release.yml` has a `dry_run` input, but it is unused and
that workflow only builds the Python distribution and native wheels. There was
no workflow dry run covering npm, PyPI, native PyPI, and crates.io together.

## Change

- `.github/workflows/publish.yml` adds `mode: dry-run`.
- All four publisher jobs run in dry-run mode:
  - npm: version gate, package gate, `npm pack --dry-run`, and a real tarball
    pack for the workflow artifact.
  - PyPI: build the sdist and wheel even when the version is already served,
    then run `twine check`.
  - native PyPI: build the wheel on all four OS targets and smoke-install it.
  - crates.io: run `cargo package` even when the version is already served.
- Registry publish steps, OIDC auth steps, served-bytes proofs, the `release`
  job, and the live `verify` job are skipped in dry-run mode. The four built
  artifact sets upload only as workflow artifacts for inspection.
- The npm job runs `npm run check:package` in every mode. The PyPI build now
  runs `twine check` in every mode.
- Tests, `DEPLOY.md`, `docs/PUBLISHING.md`, and `AGENTS.md` describe the new
  mode. No tag or publish was created.

## Verification

```text
node node_modules/coreforge/lib/gates/check-release-lane.cjs --root "$PWD"
RELEASE LANE: PASS (1 lanes: publish packs, release attaches, verify judges both ladders)

.venv/bin/python -m pytest -q tests/test_release.py tests/test_verify_release.py tests/test_release_notes.py
31 passed in 2.84s

.venv/bin/python scripts/check_docs.py
checked 231 markdown files; local links: 0 missing; release-version drift: 0

.venv/bin/python scripts/check_release.py
release versions agree: 0.3.0

node_modules/.bin/coreforge check --all
BIRTH-GATE: PASS (6 workflow(s) parsed, 4 checks clean)
coreforge check: 38 gate(s) ran, 2 skipped

npm run check:package
package-check: mycelium-db@0.3.0 ok

npm pack --dry-run
mycelium-db-0.3.0.tgz

git diff --check
clean
```

## Workflow run

Dispatched `publish.yml` with `mode: dry-run` on the branch:
https://github.com/dhaupin/mycelium/actions/runs/49769830693

- Run completed with conclusion `success`.
- `publish`, `publish-pypi`, `publish-pypi-native` (all four OS targets), and
  `publish-crates` completed `success`.
- npm publish, PyPI publish, every native wheel publish, crate auth and
  publish, and every served-bytes proof step were skipped.
- `release` and `verify` were skipped.
- Seven workflow artifacts uploaded: npm tarball, Python dist, four native
  wheels, and crate.

Coreforge issue #234 tracks adding the same mode to the shared publish lane:
https://github.com/dhaupin/coreforge/issues/234
