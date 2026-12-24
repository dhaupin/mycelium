### Added
- Lane attestation records the issue body hash and edit time, re-verifies edited issues, removes the valid label on invalid edits, deduplicates outcome comments, uploads verification artifacts, and has a manual self-test job.
- `scripts/preflight.py` maps changed paths to focused checks, `scripts/pr_contract.py` enforces a task key or external-proposal marker and a fresh base, and named CI gate failures point at the failing check.
- `/lanes` and `/ideas` show the verified lane-results ledger (empty until the workflow records a live attestation), and `/lanes` shows the rate-floor and search-budget frontier.
- Timing-free sweep reports have their own gate, `experiments/lane_plan.py` prints a data-only next-experiment plan, and the browser codec path is covered across the full 224-lane LaneSpec grid.
- SQL insert plans are cached per schema generation, and ordered tombstone point delete compacts the row map only when dense reads or snapshots need it.

### Changed
- `experiments/search_perf.py` receipts record source, corpus, config, commit, and plan provenance; `experiments/search_gate.py` rejects stale baselines and config or plan drift, and the scale gate uses a fresh pinned baseline.
- Changelog entries use `changelog.d/` fragments, and `CONTRIBUTING.md` plus the PR template document task keys, fresh bases, focused preflight, and shared-doc bookkeeping.

### Fixed
- SQL point delete no longer shifts the whole key map per statement, and transaction batches no longer copy caller-owned vectors and payloads.
