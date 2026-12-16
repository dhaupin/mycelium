# S3E: Linux aarch64 native wheel CI

Date: 2026-12-12. Status: implemented in CI. No 10M execution.

## Scope

Add a Linux aarch64 build of `mycelium-db-native` to the test and release
lanes. This closes the platform gap identified in
`S3D_NATIVE_10M_DESIGN.md`: Arm servers such as Oracle Cloud A1 (Ampere Altra),
AWS Graviton, and Ampere bare metal are the cheapest durable hosts, and the
pure-Python codec is 13-16x slower on the 10M build.

The 0.2.0 release was three wheels: Linux x86_64, macOS arm64, and Windows
x86_64. The 0.3.0 release adds the Linux aarch64 wheel and carries all four.

## Changes

`.github/workflows/test.yml`:

- `native-python` is now a matrix over `ubuntu-latest` and `ubuntu-24.04-arm`.
  Both run the native bridge tests and the full Python suite with
  `MYCELIUM_NATIVE=auto`.
- `native-wheel-matrix` adds `ubuntu-24.04-arm`, so the abi3 wheel is built and
  imported on Linux x86_64, Linux aarch64, macOS arm64, and Windows x86_64.

`.github/workflows/release.yml`:

- `native-wheels` adds `ubuntu-24.04-arm`. `maturin-action` uses
  `manylinux: auto`, so the Arm runner builds the aarch64 manylinux wheel
  natively. The artifact is `native-wheels-ubuntu-24.04-arm`.
- `publish-native` already downloads `native-wheels-*`, so no publish-job change
  is needed.

Docs updated: `docs/NATIVE.md`, `docs/PUBLISHING.md`, `docs/BENCHMARK.md`, and
`docs/SOAK.md`.

## Wheel

The release dry run `49017463384` produced:

```text
mycelium_db_native-0.2.0-cp311-abi3-manylinux2014_aarch64.manylinux_2_17_aarch64.whl
```

The artifact is 380,209 bytes and contains
`mycelium_core/mycelium_core.abi3.so`. The wheel must import on the Arm runner
and pass `tests/test_native_bridge.py` with `MYCELIUM_NATIVE=on`.

## Verification

- PR checks must show `native-python (ubuntu-latest)`,
  `native-python (ubuntu-24.04-arm)`, and
  `native-wheel-matrix (ubuntu-24.04-arm)` green.
- `python scripts/check_docs.py` must report 0 missing local links.
- The full Python and Node suites are unchanged because this is CI and docs
  only; run them on the branch before the PR.
- A release dry run must upload four native wheel artifacts and skip every
  publish job. Do not run the 10M gate here. Dry run `49017463384` uploaded
  `native-wheels-ubuntu-latest`, `native-wheels-ubuntu-24.04-arm`,
  `native-wheels-macos-latest`, and `native-wheels-windows-latest`; every
  publish job was skipped.

## Rollback

Remove `ubuntu-24.04-arm` from the two matrices. The source-build instructions
in `docs/NATIVE.md` remain valid, so a host can still produce the wheel locally.

## Notes

- `ubuntu-24.04-arm` is a GitHub-hosted Arm64 runner. Confirm the repository's
  plan and region have it; if not, use a self-hosted A1 runner with the same
  steps.
- Do not edit shared files in this lane. Any `README.md`, `AGENTS.md`,
  `CHANGELOG.md`, `labs/TASKS.md`, or `labs/PRD_SCALE.md` wording goes in the PR
  body for the integration lane to apply.
- No 10M SIFT run and no 24-hour soak were executed for this change.
