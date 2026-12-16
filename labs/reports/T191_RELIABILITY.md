# T191: bounded reliability slice and 600 s soak

Date: 2026-12-15
Branch: `perf/engine-pass`
Scope: the lane reliability pass. No format change.

## What ran

`python -m experiments.reliability` runs the scenario matrix, the seeded
corpus fuzz pass, and the soak. The slice now has 17 scenarios:

- writable open, WAL replay, torn WAL repair, and acknowledged repair
- unreadable, truncated, and bit-flipped snapshots
- atomic backup failure and restore refusal for stale WAL or corrupt input
- MYCS3 and MYCS4 malformed sections and CRC failures
- one writer, shared read-only readers, and writer-blocks-reader
- snapshot flush failure (ENOSPC) leaves the previous snapshot intact
- range reads, portable shard validation, and lane hashes

The fuzz pass mutates MYCS3, MYCS4, and WAL bytes. Every rejection must be a
`ValueError`; no raw `zlib`, `EOFError`, `BadZipFile`, or `pickle` error is
accepted.

## Result

| Check | Value |
| --- | ---: |
| Scenarios | 17 |
| Failed scenarios | 0 |
| Fuzz cases | 300 (100 each for MYCS3, MYCS4, WAL) |
| Non-`ValueError` fuzz failures | 0 |
| Soak seconds | 600.0 |
| Soak cycles | 27,476 |
| Soak operations | 2,649,435 |
| Soak errors | 0 |
| RSS start / end / max | 48.8 / 59.7 / 59.7 MB |
| RSS growth | 10.9 MB |
| `verify()` after soak | true |
| WAL repairs | 0 |
| p50 / p99 | 6.55 ms / 81.6 ms |

The soak ran ten 60 s windows. Each window stayed below 60 MB RSS; the largest
window p99 was 98.9 ms. The soak used `--max-rss-mb 2000` and completed normally.

## Reproduce

```bash
python -m experiments.reliability \
  --soak-only --soak-seconds 600 --rss-interval 30 --window-seconds 60 \
  --retain-cycles 100 --checkpoint-interval 60 --max-rss-mb 2000 \
  --soak-dir /tmp/soak600 --out /tmp/s5_soak_600.json
```

The full slice writes `labs/data/s5_reliability.json`; the 600 s receipt is
`labs/data/s5_soak_600.json`.

## Limits

This is a single local process, not a distributed failure test. Power loss,
disk full on the WAL device, and concurrent readers across hosts remain out of
scope. `MYCW2` frames carry a CRC-32, so accidental corruption is detected;
CRC-32 is not an authentication code against an attacker who rewrites both the
body and the checksum. See `labs/reports/T126_WAL_CHECKSUMS.md` and
`labs/reports/T174_WAL_INTEGRITY.md`.
