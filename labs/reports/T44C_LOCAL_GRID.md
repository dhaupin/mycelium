# T44c: local verified grid receiver

Date: 2026-12-09

`experiments/lane_grid.py` is the local, no-cloud half of T44. It serves a
data-only task manifest, stores a bounded browser receipt, and runs the trusted
Node recompute from T44b.

## Contract

- `GET /api/lanes/tasks` returns `mycelium-lane-task@1`: task id
  `local-synthetic-56`, corpus `64D / 192 train / 64 queries / seed 39`,
  56 lane ids, `runs` 1..10, `enabled: true`, `network: false`,
  `verification: "trusted-local"`.
- `POST /api/lanes/receipt` accepts JSON up to 256 KiB, validates structure,
  stores the normalized receipt under `labs/data/grid/receipts/`, runs
  `experiments/browser_verify.mjs`, and stores the report under
  `labs/data/grid/reports/`.
- Duplicate receipt ids are idempotent.
- Invalid or tampered receipts are stored with `verified: false` and return 422.
- `GET /api/lanes/receipts` lists stored receipt ids and verification status.
- `python -m experiments.lane_grid_submit <receipt>` is the explicit CLI path;
  it never uploads until invoked.
- No command execution, no compute backend, no default change, no votes.

## Evidence

`python -m pytest -q tests/test_lane_grid.py` passes 5 tests in about 7.4 s:

- data-only task manifest has 56 lanes and a 1..10 run bound;
- the committed example receipt is stored and verified (2/56 coverage);
- a 10% MSE tamper is stored and rejected with 422;
- non-JSON and oversized bodies are rejected;
- the explicit submit helper reaches the same verified result.

## Scope

This is a local receiver, not the Cloudflare edge. The production edge receipt
store, versioned task manifest with a kill switch, and `MYCELIUM_LANE_EDGE_KV`
binding are live; the staging preview is degraded and optional.
