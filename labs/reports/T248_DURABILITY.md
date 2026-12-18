# T248 - Durability failure matrix

Date: 2026-12-18
Status: done (bounded local slice)
Receipt: `labs/data/t248_reliability.json`

## Scope

T248 extends `experiments/reliability.py` with the site-relevant failure modes
that were missing from the S5 slice. It does not claim power-loss, physical
disk-full, or durable-host coverage.

## New scenarios

| Scenario | Fault | Required result |
| --- | --- | --- |
| `snapshot_fsync_failure` | `os.fsync` raises `ENOSPC` while writing a snapshot | old snapshot bytes stay, temporary file removed |
| `backup_fsync_failure` | `os.fsync` raises `ENOSPC` while writing a backup | old target stays, temporary file removed, source still verifies |
| `readonly_media` | target directory is read-only | flush raises `PermissionError`, directory stays empty |
| `shard_manifest_failure` | manifest `os.replace` raises `ENOSPC` after shard files are written | old manifest and file set stay; new generation files removed; acknowledged WAL records replay |
| `reader_blocks_writer` | read-only handle holds the shared lock | writable open is rejected; writer opens after reader close |
| `restore_after_failed_backup` | backup fails with `ENOSPC` | the earlier good backup still restores to the original count |

The shard case deliberately expects the acknowledged `put` to replay from the
old WAL. The manifest is the commit point; losing that acknowledged write would
be worse than replaying it. The check asserts both the old manifest and the
replayed count.

## Result

`python -m experiments.reliability --soak-seconds 10 --rss-interval 5
--window-seconds 10 --fuzz-iterations 100
--out labs/data/t248_reliability.json`

- 23 scenarios, 0 failed.
- 0 fuzz non-`ValueError` exceptions.
- 100/100 mutated `MYCS3` and 100/100 mutated `MYCS4` inputs rejected.
- WAL fuzz: 100/100 opened with a reported repair; no non-`ValueError` crash.
  A repaired WAL is recorded, not treated as healthy.
- 10 s soak: 395 cycles, 30,217 operations, 0 errors, RSS 49.2 -> 68.9 MB,
  `verify_ok=true`.

## Tests

`tests/test_reliability.py` runs the full slice in
`test_bounded_reliability_slice_passes`; the new scenarios are also covered by
the same receipt.

## Residual risks

- `ENOSPC` is injected at `fsync`/`replace`, not by filling a real filesystem.
- `readonly_media` uses a read-only directory; Windows skips it.
- The shard failure is an injected manifest replace, not a process crash
  between writes.
- Power loss and a 10-minute WAN outage still need the durable S7 host.
