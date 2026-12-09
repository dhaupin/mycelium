# Shared-reader lock contract: cross-process probe and the read-only-media gap

Date: 2026-12-09
Base: `staging` @ `870379f`
Branch: `hunter/readonly-lock-20261209`
Environment: Linux 6.8.0-1055-gke (x86_64), CPython 3.13.15, numpy 2.5.5
Scope: one bounded adversarial run on the T50 shared-reader lock contract,
across separate processes. Every database lived under `/tmp`; the repository
was not used as scratch space.

## Hypothesis (written before running)

The T50 contract claims five things. Each was attempted as a falsification:

1. Two readers coexist in separate processes while a writer is rejected.
2. A reader is rejected while a writer holds the exclusive lock.
3. `SIGKILL` of a writer leaves no unbreakable lock.
4. A read-only open of a torn WAL does not truncate it.
5. A read-only open does not flush or mutate the snapshot.

Secondary probes: partial reader close, five concurrent readers, an exception
inside `with`, double `close()`, a legacy JSON WAL with a torn tail, an orphan
WAL, and read-only media.

## Repro

All of it is one script; the lock holder is a child process that prints
`ready` and waits.

```bash
export PYTHONPATH=/path/to/mycelium
mkdir -p /tmp/bh-ro && cd /tmp/bh-ro

# reader / writer holder
cat > hold.py <<'PY'
import sys, time, os
from mycelium import MyceliumDB, DatabaseLockedError
path, mode, ready, stop = sys.argv[1:5]
try:
    db = MyceliumDB.open(path, readonly=(mode == "read"),
                         **({"dim": 8} if mode == "write" and not os.path.exists(path) else {}))
except DatabaseLockedError:
    print("LOCKED"); sys.exit(0)
print("ACQUIRED", flush=True)
open(ready, "w").close()
while not os.path.exists(stop):
    time.sleep(0.02)
db.close()
PY

# snapshot with one key
python - <<'PY'
import numpy as np
from mycelium import MyceliumDB
with MyceliumDB.open("/tmp/bh-ro/db.npz", dim=8) as db:
    db.put("a", np.ones(8))
PY
```

The gap repro (read-only media):

```bash
python - <<'PY'
import shutil, numpy as np
from pathlib import Path
from mycelium import MyceliumDB

base = Path("/tmp/bh-ro/ro_media")
shutil.rmtree(base, ignore_errors=True); base.mkdir(parents=True)
db = base / "db.npz"
with MyceliumDB.open(db, dim=8) as w:
    w.put("a", np.ones(8))

Path(f"{db}.lock").chmod(0o444)   # sidecar present but not writable
base.chmod(0o555)                 # directory not writable: read-only media
try:
    with MyceliumDB.open(db, readonly=True) as r:
        print("READONLY OK", r.keys())
finally:
    base.chmod(0o755)
    Path(f"{db}.lock").chmod(0o644)
PY
```

## Observed

Before the fix the gap repro prints:

```text
PermissionError: [Errno 13] Permission denied: '/tmp/bh-ro/ro_media/db.npz.lock'
```

The five primary claims held in every run:

| Probe | Result |
| --- | --- |
| Two reader processes | both `ACQUIRED`; keys readable |
| Writer process while two readers hold | `DatabaseLockedError` |
| Writer after readers close | `ACQUIRED` |
| Reader process while writer holds | `DatabaseLockedError` |
| Reader after writer closes | `ACQUIRED` |
| `SIGKILL` writer, then writer / reader | both `ACQUIRED`; stale `.lock` harmless |
| `SIGKILL` reader, then writer | `ACQUIRED` |
| Five readers, writer blocked; close all but one | still `DatabaseLockedError` |
| Exception inside `with` (reader) | lock released, writer `ACQUIRED` |
| Double `close()` of one reader | other reader still blocks the writer |
| Torn binary WAL, readonly open | WAL bytes unchanged; snapshot hash/mtime unchanged |
| Torn legacy JSON WAL, readonly open | WAL bytes unchanged |
| Clean WAL, readonly open | no `.wal` created, snapshot unchanged |

The one real defect: a `readonly=True` open still opened `<path>.lock` with
`"a+"`. That asks for write access, so on read-only media (or a sidecar that is
not writable) the reader failed before taking any shared lock. This contradicts
the purpose of a read-only handle: it should only read.

## Class and severity

Class: `gap`. Severity: `low`.

Low, not medium: it fails closed and loudly (`PermissionError`), loses no data,
and does not corrupt anything. It is worth fixing because read-only media is a
canonical reason to ask for a read-only handle.

## Fix and test

- `mycelium/store/locking.py`: shared readers now open the sidecar with `"rb"`
  (read-only) and only fall back to creating it (`"a+b"`) when it is absent.
  Exclusive writers still open `"a+"` and still truncate/write their pid.
  `flock(LOCK_SH)` is equally strong on a read-only descriptor, so exclusion is
  not weakened. The Windows `msvcrt` path is unchanged.
- `tests/test_db_contract.py::test_readonly_open_does_not_require_writable_lock_sidecar`
  reproduces the gap: it fails on `staging` with the `PermissionError` above and
  passes with the fix.
- `tests/test_db_contract.py::test_shared_reader_lock_contract_across_processes`
  locks in claims 1-3 with real child processes (two readers, a blocked writer,
  a blocked reader while a writer holds, and `SIGKILL` release). It passed
  before and after, as intended for a boundary that was already correct.
- `docs/DB.md`: the shared-reader bullet now states the read-access requirement
  and the residual first-open directory requirement.

Results: `python -m pytest -q --ignore=tests/test_lane_real.py` -> 183 passed,
1 skipped (Windows-only skip). `git diff --check` clean.

## Boundaries that held (no bug)

| Probe | Result |
| --- | --- |
| Partial reader close | writer stays blocked until the last reader closes |
| `with` body raising | lock released for readers |
| Double `close()` | does not release another handle's lock |
| Legacy JSON torn tail, readonly | untouched |
| Orphan WAL, readonly open | `FileNotFoundError` (database does not exist) |

## Gaps noted, not fixed in this run

1. **Lock sidecar absence on read-only media.** A first-ever readonly open
   still creates `<path>.lock`, so a directory that is not writable fails. This
   is unavoidable with a sidecar lock: a writer cannot exist on such media, but
   a lockless read would weaken exclusion, so the fix above stops short.
   Class: `gap`, severity `low`.
2. **Path aliases split the lock domain.** The lock is per path spelling, not
   per inode. A reader on `db.npz` and a writer on a symlink or hardlink to the
   same snapshot take different sidecars and run concurrently. `docs/DB.md`
   says "one writer per path", so this is inside the stated limit, but a
   symlinked deployment can silently lose exclusion. Class: `gap`, severity
   `low`.
3. **Lower-level bypass.** `MyceliumKV.load(...)` / `db.store.put(...)` skip the
   facade lock, so a direct writer can append to the WAL while a locked reader
   holds the shared lock. The documented surface is `MyceliumDB`. Class: `gap`,
   severity `low` (same note as the earlier WAL report).
4. **Reader during first creation.** While a writer creates a brand-new database
   (no snapshot yet), a concurrent `readonly=True` open raises
   `FileNotFoundError`, not `DatabaseLockedError`, because the existence check
   precedes the lock. The database genuinely does not exist yet, so the error is
   defensible; callers that retry on `DatabaseLockedError` will not retry here.
   Class: `gap`, severity `low`.

## Next

Probe the sidecar-absence case directly: bake a database image, remove
`<path>.lock`, mount it read-only, and confirm the first readonly open either
creates a sidecar elsewhere or documents the failure. A per-inode lock (lock the
snapshot directory or use `O_EXCL` sidecar creation) would also close gap 2.
