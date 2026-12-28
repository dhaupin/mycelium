# T461: Local S5 24-hour soak

The local S5 24-hour soak completed on 2026-12-28 with zero errors. It is the
bounded 16-D loop from `docs/SOAK.md`, resumed across 11 segments after host
interruptions.

| Field | Value |
| --- | --- |
| Target | 86,400 s cumulative active time |
| Cumulative active time | 86,400.045 s |
| Cycles | 3,470,356 |
| Operations | 334,887,355 |
| Soak errors | 0 |
| WAL repairs | 0 |
| `verify_ok` | true |
| p50 | 10.664 ms |
| p99 | 154.642 ms |
| Peak RSS | 222.1 MB (start 50.1 MB, end 222.1 MB, growth 172.0 MB) |
| Retained cycles | 100 |
| Segments | 11 |

Receipt: `.soak-24h/receipt.json` (local state, not committed).
`labs/reports/T228_SOAK_24H.md` records the CI-hosted 24-hour gate.

## Command

```bash
python3 -u -m experiments.reliability --resume --soak-dir .soak-24h \
  --soak-seconds 86400 --rss-interval 30 --window-seconds 3600 \
  --max-rss-mb 512 --retain-cycles 100 --checkpoint-interval 60 \
  --out .soak-24h/receipt.json
```

Run the same command without `--resume` to start a new state file and
cumulative clock; use a fresh directory for a clean run. `--resume` continues
an existing `.soak-24h` directory.

## Scope

This is the 16-D bounded soak with `--retain-cycles 100`, not the 10M gate. See
`docs/SOAK.md` for the runbook.
