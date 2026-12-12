# S5 reliability slice: fault injection, fuzz, and a 60 s soak

Date: 2026-12-12
Branch: `staging` (after `86dc1cc`, with the S2 service and S5 changes)
Scope: bounded S5 slice. The 24-hour soak and power-loss gate remain open.

Command:

```bash
python -m experiments.reliability --soak-seconds 60 --fuzz-iterations 200
```

Result: **11/11 fault scenarios passed, 0 fuzz non-`ValueError` outcomes, 0
soak errors, `verify()["ok"]` true**. The run took 63.3 s.

## Fault injection

| Scenario | Result | Detail |
| --- | --- | --- |
| `wal_replay_after_crash` | pass | 12 WAL records replayed, flushed, and reopened |
| `wal_torn_tail_repair` | pass | torn tail repaired; `verify()` failed closed until `acknowledge_repair()`, then passed |
| `snapshot_truncation_rejected` | pass | `ValueError: cannot read snapshot ...` |
| `snapshot_bitflip_rejected` | pass | `ValueError: cannot read snapshot ... zlib ...` |
| `mycs3_truncation_rejected` | pass | `ValueError: truncated mycelium portable snapshot` |
| `mycs3_checksum_rejected` | pass | `ValueError: mycelium portable snapshot checksum mismatch` |
| `mycs4_section_crc_rejected` | pass | `ValueError: MYCS4 section 5 checksum mismatch` |
| `atomic_backup_failure` | pass | injected `os.replace` failure left the old target and no temporary file |
| `second_writer_rejected` | pass | `DatabaseLockedError`; reopen after close passed |
| `restore_stale_wal_refused` | pass | `RuntimeError: backup has unflushed WAL records ...` |
| `restore_corrupt_refused` | pass | `ValueError: backup is not a readable Mycelium snapshot ...` |

The crash writer is a subprocess that calls `os._exit(0)` without `close()`, so
the replay and torn-tail paths exercise a real process death rather than a
simulated close.

## Fuzz

Each format got 200 deterministic cases: half truncations and half 1-4 byte
mutations, seed 5.

| Target | Iterations | Accepted | Rejected | Non-`ValueError` |
| --- | ---: | ---: | ---: | ---: |
| `MYCS3` portable | 200 | 0 | 200 | 0 |
| `MYCS4` portable | 200 | 1 | 199 | 0 |
| WAL | 200 | 200 | 0 | 0 |

The one accepted `MYCS4` mutation was at byte 62, inside the 24 reserved header
bytes after the header CRC. Those bytes are zero and are not covered by the
header CRC, so a mutation there does not change parsed content. It is recorded
as a limitation rather than hidden.

The WAL result is the important negative one. A mutated WAL opened in all 200
cases: 19 opened empty, 181 opened with at least one record, and 137 reported a
repair. WAL frames have no per-frame checksum, so a mutation that leaves a
decodable frame can replay altered data. The repair path is best-effort, not an
integrity check. A per-frame checksum or a format version with one is a
follow-up decision, not part of this slice.

## Soak

| Measure | Value |
| --- | ---: |
| Duration | 60.0 s |
| Cycles | 546 |
| Operations | 41,770 |
| Errors | 0 |
| `verify()` | true |
| Cycle p50 | 14.61 ms |
| Cycle p99 | 650.72 ms |
| RSS start | 47.1 MB |
| RSS end | 75.0 MB |
| RSS peak | 79.3 MB |
| Snapshot | 248,541 B |
| WAL at end | 0 B |

Each cycle writes 20 records, reads 50, searches top-5, and deletes 5. Every
five cycles it flushes and backs up; every ten cycles it restores the backup to
a new path and compares counts. The p99 is dominated by those flush/backup/
restore cycles, not by ordinary reads. The RSS rise is consistent with cache and
allocator growth over a short run; it is not evidence of a long-run leak either
way. That needs the 24-hour soak.

## Break found and fixed

The bit-flipped compressed `.npz` case initially leaked
`zlib.error: invalid distance too far back` out of `MyceliumDB.open()`. That
violated the T60 contract that unreadable snapshots raise `ValueError`.
`mycelium/store/kv.py` now catches `zlib.error` in both `_open_snapshot` stages.
Regression test:
`tests/test_snapshot_errors.py::test_bitflipped_compressed_snapshot_is_a_value_error`.

## Limits

- 60 s is a slice, not the 24-hour S5 gate.
- One process and one writer. The lock is tested, but concurrent readers under
  load are not.
- No power-loss, disk-full, read-only-media, or fsync-failure injection.
- WAL frames have no checksum; the fuzz result above is the evidence.
- `MYCS4` reserved header padding is not checksummed.
- Fuzz snapshots are small (16 records); large-snapshot allocation behavior is
  not covered.
- Linux only in this run.

## Reproduce

```bash
python -m experiments.reliability --soak-seconds 60 --fuzz-iterations 200
```

Raw result: `labs/data/s5_reliability.json`.

## Next

1. Run the 24-hour soak with RSS sampling and a bounded operation mix.
2. Inject power-loss/fsync failure and disk-full during flush and backup.
3. Decide whether WAL frames need a checksum; if yes, version the format.
4. Add concurrent-reader and writer-race coverage.
5. Keep the 60 s slice in CI; keep the long soak out of the default job.
