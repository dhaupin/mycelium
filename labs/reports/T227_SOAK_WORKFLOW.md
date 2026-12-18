# T227: Chained 24-hour soak workflow

Scope: the S5 runnable path, not the 24-hour result. The gate is still open until
a real 24-hour dispatch completes.

## What changed

`.github/workflows/soak.yml` chains five explicit GitHub-hosted jobs. Each job
calls `.github/workflows/soak-segment.yml`, runs one `--segment-seconds 19800`
slice, uploads `soak-state-N`, and the next job downloads the prior artifact and
resumes. The fifth job uploads `soak-24h-receipt` and fails unless the receipt is
`complete` with zero soak errors.

The workflow is manual (`workflow_dispatch`). It is not a pull-request check and
does not run on a schedule.

## Smoke run

- Run: `49799017784` on `main` at `826dc15`
- Inputs: `soak_seconds=60`, `segment_seconds=30`, `retain_cycles=100`,
  `max_rss_mb=512`
- Result: all five jobs succeeded; `complete=true`, `reason=complete`,
  `cumulative_seconds=60.098`, 2,580 cycles, 246,970 operations, zero soak
  errors, zero WAL repairs, peak RSS 61.3 MB.
- Segments 1 and 2 did the work; segments 3-5 resumed a completed state and
  exited. The artifact handoff and final completeness gate are therefore
  exercised, but this is not a reliability measurement.
- Receipt: `labs/data/t227_soak_smoke.json`

## Commands

Short smoke:

```bash
gh workflow run soak.yml --ref main \
  -f soak_seconds=60 -f segment_seconds=30 \
  -f retain_cycles=100 -f max_rss_mb=512
```

Real gate:

```bash
gh workflow run soak.yml --ref main \
  -f soak_seconds=86400 -f segment_seconds=19800 \
  -f retain_cycles=100 -f max_rss_mb=512
```

Download the final receipt:

```bash
gh run download <run-id> -n soak-24h-receipt
```

## Notes

GitHub Actions expressions do not support arithmetic. The first dispatch was
rejected on `inputs.segment - 1`; the workflow now passes `state_artifact` as an
explicit input. Do not reintroduce subtraction in workflow expressions.

The 16-D soak peaked at 61.3 MB RSS in the smoke run. The workflow default is
now a 512 MB abort threshold; the earlier 12 GB value was a loose guard, not a
memory reservation. The 16-24 GB host note belongs to the 10M SIFT gate.

T228 ran the real 24-hour gate (`49800274737`) and completed on 2026-12-17 with
`complete=true`, 86,400.048 s cumulative, 4,182,770 cycles, 403,635,305
operations, 0 errors, and `verify_ok` true. See `labs/reports/T228_SOAK_24H.md`.
The five segments cover 27.5 active hours, so the fifth segment normally stops
at the 24-hour target. A segment can be resumed after a reboot by dispatching
the same workflow and keeping the artifact chain.
