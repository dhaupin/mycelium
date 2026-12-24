# T378-PERF-CQ9QX: timing-free drift gate, floor frontier, and lane planner

## Timing-free reference and CI drift gate

- Committed reference: `labs/data/lane_sweep_report_timing_free.json`.
- Fixed invocation: `python -m experiments.lane_sweep --force --dim 16 --samples 16 --timing-free --out ... --scores-out ...`.
- Two local runs produced byte-identical JSON in about 2 seconds each; 56/56 lanes passed, 15 Pareto rows.
- `scripts/check_timing_free_report.py` reruns the fixed sweep and compares canonical JSON with the committed reference. It reports changed top-level keys and lane ids, and exits 2 on missing/invalid input. A mutated candidate returned exit 1 with the changed lane and regeneration command.
- `timing_free_report` also strips the timing-derived `within_budget` flag; `floor_bits`, `rate_floor_ratio`, and `search_budget_ms` stay deterministic.
- `.github/workflows/timing-free.yml` runs the check on pull requests and pushes to `main`/`staging` with `contents: read`, pinned checkout/setup-python actions, Python 3.12, and `pip install -e ".[experiments]"`.

## Rate-floor distance and search cost

- `scripts/lane_rate_floor.py` adds `rate_floor_fields(...)`, returning `floor_bits`, `rate_floor_ratio`, and an optional `within_budget` flag.
- `experiments/lane_sweep.py` adds `--search-budget-ms` (default `5.0`), per-Pareto floor fields, `search_budget_ms`, a `rate_floor` summary, and a flat `frontier` block. Existing keys remain.
- `scripts/lane_frontier.py` builds `labs/data/lane_frontier.json` and `web/public/data/lane_frontier.json` byte-identically from `labs/data/lane_sweep_report.json`; `--check` passes. The committed board has 15 rows and matches the sweep's 15 Pareto lanes. Required fields: `lane_id`, `bytes_per_code`, `mse`, `recall_at_10`, `search_ms`, `floor_bits`, `rate_floor_ratio`, `within_budget`.

## Experiment planner

- `experiments/lane_plan.py` is data-only and local. It reads the score cache, sweep report, candidate ledger, negative archive, and optional exported issue/PR JSON files.
- It excludes known lane ids/spec hashes and lanes named in negative results or exports, ignoring negative `control.lane_id` because a control lane is not a tested candidate.
- It ranks untried specs by same-kernel bit-parameter distance to a frontier lane, preferring same dimension then nearest dimension. Each row reports `score`, `nearest_known`, `parameter_distance`, a reason, and a safe suggested command.
- Default dimensions are 64/128/384/768. Dimension 64 is fully scored in the committed cache, so the default plan starts with untried 128D frontier neighbours; `--dim 64` correctly returns no untried lanes.
- The planner scans exported JSON as strings only and never runs an exported `command`; the test confirms a sentinel command does not execute.

## Checks run

- `python3 -m pytest -q tests/test_lane_rate_floor.py tests/test_timing_free_report.py tests/test_timing_free_gate.py tests/test_lane_frontier.py tests/test_lane_plan.py` -> 18 passed.
- `python3 -m pytest -q tests/test_lane_lab_core.py tests/test_lane_worker.py tests/test_lane_submit.py tests/test_public_data.py tests/test_lane_control.py` -> 23 passed.
- `python3 scripts/check_timing_free_report.py` -> PASS; mutated candidate -> exit 1 with drift details.
- `python3 scripts/lane_frontier.py --check` -> PASS; both frontier JSON copies byte-identical.
- `python3 -m experiments.lane_plan --limit 5` and `--dim 128` produced deterministic rankings; `--dim 64` exits 0 with no untried lanes because the committed cache covers all 56 lanes.
- `git diff --check` clean; `scripts/task_ids.py check` ok.

## Limits

- The CI workflow itself has not run on GitHub yet; only local YAML parsing and script execution were checked.
- The frontier board uses the committed older sweep report, so `recall_at_10` is `null` for rows from that synthetic report (it has `self_hit` instead); newer sweep reports include recall when measured.
