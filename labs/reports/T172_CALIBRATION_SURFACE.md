# T172 - calibration-backed search on CLI and HTTP

## What changed

T171 added `SearchCalibration` and the `mycelium-search-perf@1` receipt, but
only Python callers could use it. T172 puts the same measured plan behind the
two operator surfaces:

- `mycelium search ... --calibration FILE` selects a measured fixed plan for a
  `--budget` request. With no recall target it selects the lowest-latency
  measured fixed plan, subject to any p99 or byte limit.
- `mycelium serve-http ... --calibration FILE` loads one receipt at startup and
  applies it to budgeted searches on `/v1/collections/{name}/search`.
- `HttpApiServer(..., calibration=...)` and `HttpReplicaCluster(...,
  calibration=...)` accept a receipt object or path. The server validates the
  receipt against the open index and dimension and fails closed on a mismatch.
- `/health` reports `calibration: {index, dim, lane, rows}` or `null`.
- `search_with_budget()` now selects the lowest-latency measured fixed plan when a
  calibration is supplied without a recall target. A recall target still picks
  the lowest-p99 row that meets it.

## Evidence

Targeted suite:

```text
python -m pytest -q tests/test_search_calibration.py tests/test_http_api.py tests/test_cli.py tests/test_http_replicas.py
63 passed
```

Coverage includes:

- planner picks the lowest-latency row when no recall target is supplied;
- planner still fails closed with `calibration_no_plan` when no row meets a
  recall target;
- CLI reads a receipt and reports the measured recall and selected plan;
- HTTP budgeted and unbudgeted searches use the server receipt;
- HTTP rejects a receipt whose index does not match the open database;
- the multi-process replica cluster shares one receipt across workers;
- `/health` exposes the loaded receipt identity without the rows.

## Limit

A calibration is corpus-specific evidence. It is not a recall guarantee, and a
server does not choose a new receipt per request. Re-run
`python -m experiments.search_perf` when the corpus, lane, index, or query
distribution changes. The default lane and default `nprobe`/`candidates` remain
unchanged.
