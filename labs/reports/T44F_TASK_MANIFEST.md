# T44f: task manifest and kill switch

Date: 2026-12-09
Status: done (local + edge code); production binding live since 2026-12-10.

## What ships

`experiments/task_manifest.py` is the single source for the task. It emits:

- `schema`: `mycelium-lane-task@1`
- `task_id`: `local-synthetic-56`
- `manifest_version`: `1`
- `enabled`: `true` or `false`
- `corpus`: `dim=64, train=192, queries=64, seed=39, runs=1`
- `lanes`: all 56 canonical `LaneSpec` ids
- `runs`: `1..10`
- `manifest_sha256`: SHA-256 over the canonical manifest body without the hash

`python -m experiments.build_web` writes the public copy to
`web/public/task-manifest.json` (the legacy builder also writes
`web/task-manifest.json`). The hash is content addressing, not a signature.

## Kill switch

Local:

```bash
python -m experiments.lane_grid --disabled
```

`GET /api/lanes/tasks` then returns `enabled: false`; `GET /health` reports
`disabled`; `POST /api/lanes/receipt` returns `503` and writes nothing.

Edge:

```text
LANE_GRID_ENABLED=false
```

`GET /api/lanes/receipts` reports `status: disabled`; `POST` returns `503` before
reading the body. Unset or any other value means enabled.

## Tests

- `tests/test_lane_grid.py`: manifest hash, enabled/disabled hashes differ,
  disabled task/health, disabled receipt write, no stored files.
- `tests/test_web_contract.py`: public manifest schema, version, hash, 56 lanes.
- `tests/lane_receipts.test.mjs`: `LANE_GRID_ENABLED=false` disables readiness
  and writes, and leaves KV untouched.

The production receipt store is live. T44g later ran the production receipt
smoke and T44h passed the production kill-switch drill; see
`T44G_PRODUCTION_RECEIPT_SMOKE.md`. The staging preview is degraded because the
Pages UI exposes no Preview binding.
