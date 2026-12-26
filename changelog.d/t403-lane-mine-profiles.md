### Added

- `python -m experiments.lane_sweep --profile fixed-128-lg` runs the sweep on a named profile with its held-out queries, records the profile name and pinned hash in the report, and writes to `labs/data/lane_sweep_<profile>.json` unless `--out` names another path.
- `mycelium lane profiles` lists every named profile and its pinned digest; `mycelium lane profiles --check` rebuilds them and exits non-zero on drift, marking an optional profile as skipped when its dependency is missing.
