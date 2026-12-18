# T228: S5 24-hour soak gate run

Run `49800274737` completed the S5 24-hour soak on the chained GitHub-hosted
workflow (T227). All five segment jobs passed. The final receipt reports
`complete=true`, `reason=complete`, and zero soak errors.

## Result

| Field | Value |
| --- | --- |
| Run | `49800274737` on `main` at `0800cd3` (`soak.yml`) |
| Target | 86,400 s cumulative active time |
| Cumulative active time | 86,400.048 s |
| Wall time | 86,532.028 s |
| Segments | 5 (four 19,800 s segments and one 7,199.909 s final segment) |
| Cycles | 4,182,770 |
| Operations | 403,635,305 |
| Soak errors | 0 |
| WAL repairs | 0 |
| `verify_ok` | true |
| p50 | 8.721 ms |
| p99 | 71.989 ms |
| RSS | 53.6 MB start, 242.6 MB end and peak |
| Retained cycles | 100 |
| Snapshot bytes | 47,844 |
| WAL bytes | 0 |

Receipt: `labs/data/t228_soak_24h.json`. It carries the full segment, RSS
sample, and window lists.

## Segments

| Segment | Active seconds | Cycles | Operations | Reason |
| --- | ---: | ---: | ---: | --- |
| 1 | 19,800.045 | 628,468 | 60,645,162 | segment |
| 2 | 19,800.024 | 1,235,482 | 119,224,013 | segment |
| 3 | 19,800.042 | 784,456 | 75,700,005 | segment |
| 4 | 19,800.028 | 1,121,311 | 108,206,511 | segment |
| 5 | 7,199.909 | 413,053 | 39,859,614 | complete |

## Scope

This is the 16-D bounded soak from `docs/SOAK.md` with `--retain-cycles 100`.
It is not the 10M gate. It does not cover power loss, a full WAL device, or
concurrent readers across hosts. The workflow is manual and never a
pull-request check.

## Reproduce

```bash
gh workflow run soak.yml --ref main \
  -f soak_seconds=86400 \
  -f segment_seconds=19800 \
  -f retain_cycles=100 \
  -f max_rss_mb=512
gh run watch <run-id>
gh run download <run-id> -n soak-24h-receipt
```

The same bounded loop runs on a durable host with the commands in
`docs/SOAK.md`.
