# S5 reliability slice: fault injection, fuzz, and a 60 s soak

Date: 2026-12-12
Branch: `staging` (after `86dc1cc`, with the S2 service and S5 changes)
Scope: bounded S5 slice. The 24-hour soak and power-loss gate remain open.

Command:

```bash
python -m experiments.reliability --soak-seconds 60 --fuzz-iterations 200 \
  --rss-interval 5 --window-seconds 10
```

Result: **11/11 fault scenarios passed, 0 fuzz non-`ValueError` outcomes, 0
soak errors, `verify()["ok"]` true**. The run took 63.0 s.

**Update 2026-12-14:** this report is the 2026-12-12 slice. T126 then added the
`MYCW2` per-frame CRC-32, and T174 adds deferred damage reporting for read-only
opens plus append rollback on write/fsync failure. The WAL paragraphs below
describe the earlier `MYCW1` state and are kept as history.

**Update 2026-12-16:** T227 adds the chained GitHub-hosted 24-hour soak
workflow; T228 is the in-progress gate run (`49800274737`). T211/T226/T229
later measured true SIFT 10M on a 4-core sandbox, and a durable-host repeat
remains open. The 60 s slice and Next list below remain the 2026-12-12 record.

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
| `MYCS4` portable | 200 | 0 | 200 | 0 |
| WAL | 200 | 200 | 0 | 0 |

The earlier slice accepted one `MYCS4` mutation at byte 62, inside the 24
reserved header bytes after the header CRC. Those bytes are now a validated zero
field in both Python and Node (ADR-55), so the current corpus rejects 200/200.
They are still not covered by the header CRC; the zero check is the contract.

The WAL result was the important negative one at the time. A mutated WAL opened
in all 200 cases: 19 opened empty, 181 opened with at least one record, and 137
reported a repair. `MYCW1` frames had no per-frame checksum, so a mutation that
left a decodable frame could replay altered data. T126 superseded this with the
`MYCW2` CRC-32 frame format; T174 adds read-only deferred reporting and append
rollback. The current WAL tests are `tests/test_wal.py` and
`tests/test_wal_integrity.py`.

## Soak

| Measure | Value |
| --- | ---: |
| Duration | 60.0 s |
| Cycles | 546 |
| Operations | 41,770 |
| Errors | 0 |
| `verify()` | true |
| Cycle p50 | 14.44 ms |
| Cycle p99 | 637.04 ms |
| RSS start | 46.4 MB |
| RSS end | 77.6 MB |
| RSS growth | +31.2 MB |
| RSS max sampled | 77.6 MB |
| RSS peak (rusage) | 80.2 MB |
| RSS samples | 13 |
| Windows | 6 |
| Snapshot | 248,535 B |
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
- This slice predates T126. `MYCW2` frames now carry a CRC-32; T174 covers read-only reporting and append rollback.
- `MYCS4` reserved header bytes are validated zero, but they are not part of
  the header CRC.
- Fuzz snapshots are small (16 records); large-snapshot allocation behavior is
  not covered.
- Linux only in this run.

## 24-hour runner (resumable)

The soak runner checkpoints to `soak-state.json` and `soak-latencies.npy` every
`--checkpoint-interval` seconds. `--resume` reopens the same `soak.npz`,
continues the cumulative cycle count, and keeps the latency samples.
`--soak-dir` is required for resume; `--segment-seconds` stops one CI invocation
cleanly so a 6-hour job can hand off to the next one.

```bash
python -m experiments.reliability --soak-only \
  --soak-dir /var/lib/mycelium/soak-24h \
  --soak-seconds 86400 --rss-interval 30 --window-seconds 3600 \
  --max-rss-mb 512 --retain-cycles 100 --checkpoint-interval 60 \
  --out labs/data/s5_soak_24h.json

python -m experiments.reliability --resume \
  --soak-dir /var/lib/mycelium/soak-24h \
  --soak-seconds 86400 --rss-interval 30 --window-seconds 3600 \
  --max-rss-mb 512 --retain-cycles 100 --checkpoint-interval 60 \
  --out labs/data/s5_soak_24h.json
```

`--retain-cycles 100` is required for a long run: the soak adds 15 net keys per
cycle, so an unbounded 24-hour run grows to millions of keys. A killed segment
is recorded as `unclean`; a torn WAL tail is recorded in `wal_repairs` and
acknowledged before the final verify. `--max-rss-mb` records
`rss_budget_exceeded` and a named error instead of letting the host kill the
process. `--window-seconds` keeps the result bounded: one summary row per hour,
not one row per cycle. Runbook and host options: `docs/SOAK.md`.

The soak is not the 10M gate. The soak is 16-D and low-memory; the 10M
streaming build is S3c (`labs/reports/S3_10M_NATIVE.md`). The synthetic 10M
build peaked at 4.6 GB with the native wheel; T211/T226/T229 later measured
true SIFT 10M on a 4-core sandbox, and a durable-host repeat remains open. The
0.3.0 native wheel covers Linux x86_64, Linux aarch64, macOS arm64, and Windows
x86_64; see `docs/NATIVE.md`.

## Reproduce

```bash
python -m experiments.reliability --soak-seconds 60 --fuzz-iterations 200 \
  --rss-interval 5 --window-seconds 10
```

Raw result: `labs/data/s5_reliability.json`.

## Next

1. Run the 24-hour soak with RSS sampling and a bounded operation mix, using
   `--soak-dir`, `--resume`, and `--retain-cycles 100`.
2. Inject power-loss/fsync failure and disk-full during flush and backup.
3. ~~Decide whether WAL frames need a checksum~~. Done in T126; T174 adds the read-only and failed-append cases.
4. Add concurrent-reader and writer-race coverage.
5. Keep the 60 s slice in CI; keep the long soak out of the default job.
