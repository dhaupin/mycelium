# T174: WAL damage visibility and failed-append rollback

Date: 2026-12-14
Branch: `db/wal-integrity`
Scope: reliability follow-up after T126. T126 added the `MYCW2` CRC-32 frame;
this slice closes the read-only and failed-append gaps.

## Why

The S5 report was written before T126 and still said WAL frames had no
checksum. That is no longer true. The remaining real gaps were:

1. A read-only open replayed the clean prefix of a damaged WAL and reported no
   repair, so `verify()` could say `ok` while the tail was unreadable.
2. An append that wrote a frame but failed during `fsync` left the frame on
   disk. The write returned an error, but a later reopen could replay it.

## Changes

- `mycelium/store/wal.py`: `read_records(repair=False, report=...)` now reports
  the same damaged tail with `deferred: true` and `truncated_bytes: 0`. A
  read-only reader still never truncates the log.
- `mycelium/store/wal.py`: `append_records()` writes through `_append_bytes()`;
  a write or fsync failure truncates back to the previous length before the
  exception returns. `_replace()` removes its temporary file on failure.
- `experiments/reliability.py`: adds `wal_checksum_rejected`,
  `readonly_wal_damage_reported`, and `failed_append_rolls_back` scenarios.
- `tests/test_wal_integrity.py`: new coverage for writable repair, read-only
  deferred reporting, torn tails, bad magic, and failed append rollback.
- Corrected the stale WAL claims in `labs/reports/S5_RELIABILITY.md`,
  `docs/FINDINGS.md`, `docs/DB.md`, and `docs/FORMAT.md`.

## Evidence

Targeted tests:

```bash
python -m pytest -q tests/test_wal_integrity.py tests/test_wal.py tests/test_db_contract.py
# 34 passed
```

Bounded reliability run:

```bash
python -m experiments.reliability --out labs/data/s5_reliability_t174.json
# 14 scenarios, 0 failed; 0 fuzz non-ValueError; 0 soak errors; 12.7 s
# WAL fuzz: 100/100 accepted with a repair report; 0 unclassified errors
```

The short run (`--soak-seconds 1 --fuzz-iterations 10`) also passed:

14 scenarios, 0 failed; 0 fuzz non-ValueError; 0 soak errors.

The new scenarios pass:

| Scenario | Result |
| --- | --- |
| `wal_checksum_rejected` | checksum failure stopped replay, reported `reason: "checksum"`, `verify()` false until acknowledge |
| `readonly_wal_damage_reported` | read-only open reported `deferred: true` and left the WAL bytes unchanged |
| `failed_append_rolls_back` | `ENOSPC` during fsync propagated, the WAL returned to its previous length, and the key did not replay |

## Limits

- The 24-hour soak and power-loss/disk-full matrix on a durable host remain
  open. This slice injects fsync failure in-process; it does not simulate a
  full filesystem or a kernel crash.
- A failed append rollback is best-effort. If truncation also fails, the error
  still propagates and the next writable open reports the damaged tail.
- Read-only opens report deferred damage, but they cannot repair it. A writable
  open is still required to truncate the tail.
