# T217 - verify-only rechecks every registry

Date: 2026-12-16
Branch: `freebuff/verify-only-all-registries`

> **Update 2026-12-16:** the rendered `.github/workflows/publish.yml` no longer
> runs `scripts/verify_release.py` in `verify`. The verify leg runs
> `coreforge verify-release --npm` and `--gh` for npm and the GitHub Release;
> PyPI, native PyPI, and crates.io prove themselves in their publisher jobs, so
> `mode: verify-only` does not re-check them. `scripts/verify_release.py` is a
> manual cross-registry check (`docs/PUBLISHING.md`). The change below is the
> historical record of this lane revision.

## Why

`mode: verify-only` in `.github/workflows/publish.yml` re-ran the trust ladder
for npm and the GitHub Release only. The PyPI, native PyPI, and crates.io proof
steps live in their publish jobs, so those checks were skipped in verify-only
mode. `release.yml` also kept a tag-only `verify` job after version tags stopped
triggering that workflow, so the job never ran on manual dispatch.

## Change

- `.github/workflows/publish.yml` `verify` downloaded the artifacts attached
  to the GitHub Release: the Python wheel and sdist, all four native wheels, the
  npm tarball, and the crate. It then ran `scripts/verify_release.py` with 300
  seconds of retry. This rechecked PyPI, native PyPI, crates.io, and npm in both
  tag and `mode: verify-only` runs at that revision; the current lane keeps the
  npm and GitHub Release ladders and leaves the other registries to their
  publisher jobs.
- The existing `coreforge verify-release` npm and GitHub Release ladders remain
  in the same job.
- `.github/workflows/release.yml` no longer has the dead tag-only `verify` job.
  It remains a manual build and validation lane.
- `DEPLOY.md`, `docs/PUBLISHING.md`, `AGENTS.md`, and `labs/TASKS.md` describe
  the all-registry verify behavior and the manual-only release lane.
- `tests/test_release.py` checks the verify job downloads release assets and
  runs `scripts/verify_release.py`, and checks `release.yml` has no tag-only
  verify job.

No tag or publish was created.

## Verification

```text
node node_modules/coreforge/lib/gates/check-release-lane.cjs --root "$PWD"
RELEASE LANE: PASS (1 lanes: publish packs, release attaches, verify judges both ladders)

.venv/bin/python -m pytest -q tests/test_release.py tests/test_verify_release.py tests/test_release_notes.py
30 passed in 2.13s

.venv/bin/python scripts/check_docs.py
checked 230 markdown files; local links: 0 missing; release-version drift: 0

.venv/bin/python scripts/check_release.py
release versions agree: 0.3.0

node_modules/.bin/coreforge check --all
BIRTH-GATE: PASS (6 workflow(s) parsed, 4 checks clean)
coreforge check: 38 gate(s) ran, 2 skipped

git diff --check
clean
```

The current `v0.3.0` GitHub Release carries all eight expected asset files
(pure Python wheel and sdist, four native wheels, npm tarball, crate). A local
run over those downloaded assets against the live registries printed:

```text
PyPI         ok
native PyPI  ok
npm          ok
crates.io    ok
release 0.3.0: all registries serve the built artifacts
```
