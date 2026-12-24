# T380-CORE-67ZBV: browser-path conformance across the full LaneSpec grid

Base commit: `99a07ce2` (`integration/lanes-2026-12-24`).

The existing property test `tests/test_lane_conformance_grid.py` covers Python
against Node through `scripts/codec_parity_node.mjs` and
`shared/codec-core.js`. The `/lab` page instead runs
`web/public/js/lane-codec.mjs` with its browser copy of the codec core. This
change closes that gap.

## What changed

- `experiments/lane_browser_conformance.mjs`: a data-only runner that imports
  `web/public/js/lane-codec.mjs`, validates the fixture shape, fits every lane
  in the browser codec path, checks encode bytes against Python, checks
  deterministic re-encode, and checks decode values within the same `1e-5`
  relative tolerance as the Node parity gate. It never runs fixture commands,
  URLs, or code, and exits 2 for a malformed fixture and 1 for a mismatch.
- `tests/test_lane_browser_conformance.py`: generates deterministic Python
  expectations for every lane `generate_specs()` produces at dims 64, 128, 384,
  and 768 (224 cases total, 56 per dimension: 28 D4 and 196 E8), runs the
  browser runner in Node, and confirms tampered code bytes and tampered decode
  bytes fail closed. The fixture is generated fresh in the test, so there is no
  committed expected-byte fixture to go stale.
- `tests/lane_browser_grid.test.mjs`: gives the Node CI job the same full-grid
  check by generating the Python fixture through the existing `pythonCommand()`
  helper and running the browser runner; it also covers tampered bytes.

## Coverage

- Every valid `LaneSpec` lane at each grid dimension: D4 base bits 2..8 (7 x 4
  = 28 lanes) and E8 base/residual bits 2..8 (49 x 4 = 196 lanes), 224 cases.
- Each case fits the browser codec on a 16-vector deterministic train matrix and
  tests 2 probe vectors: 1 fit check plus encode, deterministic re-encode, and
  decode checks per probe, for 1,568 checks per full run (896 probe checks).
- Python produces expected codes and float32 decode bytes; the browser runner
  consumes only the generated JSON data.
- The Python test skips cleanly when `node` is absent; the Node test follows the
  repository's existing Python-backed Node test pattern.

## Checks

- `/tmp/soak-venv/bin/python -m pytest -q tests/test_lane_browser_conformance.py tests/test_lane_conformance_grid.py`
  -> 6 passed in 7.88s.
- `node --test tests/lane_browser_grid.test.mjs tests/lane_lab.test.mjs`
  -> 13 passed, 0 failed.
- No codec implementation change was needed: the browser lane path matched
  Python on all 224 cases with zero encode or decode mismatches.

## Limits

- This runs the browser lane module in Node, not inside a real browser Web
  Worker or DOM. Existing `tests/lane_lab.test.mjs` still covers the worker's
  calibration message; a live preview check of `/lab` remains separate.
- No full pytest suite or full web build was run for this task.
