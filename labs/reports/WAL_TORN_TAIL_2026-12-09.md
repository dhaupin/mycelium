# Torn WAL tail after a valid snapshot: silent corruption and swallowed writes

> **Update 2026-12-16:** T59 later makes torn-tail repair visible through
> `stats()["wal"]["repaired"]`, a failed `verify()` until
> `acknowledge_repair()`, and `wal.repaired`; T126 adds per-frame CRC-32, and
> T174 adds deferred read-only damage reporting. The findings and next step
> below are the 2026-12-09 snapshot.

Date: 2026-12-09
Base: `staging` @ `77e9a81`
Branch: `hunter/wal-residual-20261209`
Environment: Linux 6.8.0-1055-gke (x86_64), CPython 3.13.15, numpy 2.5.5
Scope: one bounded adversarial run on one surface, WAL framing after the merged
WAL-only recovery fix (PR #1). Every database lived under `/tmp`; the repository
was not used as scratch space.

## Hypothesis (written before running)

The merged fix replays an orphan WAL and `wal.read_records` stops at a truncated
tail, but nothing removes the torn bytes. So after recovery, the next append
lands after the unreadable tail. Two failures follow:

1. the torn frame can be completed by the next frame's bytes and decode as a
   record with a garbage vector (silent corruption);
2. the reader then resumes mid-frame and stops, so every later fsync-acked
   write is invisible to replay and is lost on the next crash.

This is the default facade configuration: `compact = dim % 8 == 0`,
`auto_flush = False`, `fsync = True`, so writes stay WAL-only until `close()`.

## Repro

```bash
mkdir -p /tmp/bh-wal && cd /tmp/bh-wal && rm -rf torn && mkdir torn
export PYTHONPATH=/path/to/mycelium
DB=/tmp/bh-wal/torn/db.npz

# 1. snapshot + one complete frame, then a crash mid-append (torn frame)
python - "$DB" <<'PY'
import os, sys
import numpy as np
from mycelium import MyceliumDB
from mycelium.store.wal import encode_record
path = sys.argv[1]
db = MyceliumDB.open(path, dim=8, compact=True, fsync=True)
db.put("before", np.ones(8))
db.flush()
db.put("replayed", np.full(8, 2.0))
frame = encode_record({"op": "put", "key": "torn", "vector": np.zeros(8), "payload": None})
with open(path + ".wal", "ab") as handle:
    handle.write(frame[: len(frame) // 2]); handle.flush(); os.fsync(handle.fileno())
os._exit(9)
PY

# 2. recovery pass: replay, one fsynced put, crash before flush
python - "$DB" <<'PY'
import os, sys
import numpy as np
from mycelium import MyceliumDB
db = MyceliumDB.open(sys.argv[1], dim=8)
print("keys after replay:", db.keys())
db.put("after_recovery", np.full(8, 7.0), {"n": 3})
os._exit(9)
PY

# 3. reopen: is the fsynced write still there?
python - "$DB" <<'PY'
import sys
from mycelium import MyceliumDB
db = MyceliumDB.open(sys.argv[1], dim=8)
print("keys after second crash:", db.keys())
print("after_recovery present:", "after_recovery" in db)
if "torn" in db:
    print("'torn' vector:", db["torn"][0].tolist())
PY
```

Control: the same three steps without the torn frame.

## Observed

Before the fix:

```text
# control (no torn frame)
wal after crash: 47 B
keys after 2nd crash: ['before', 'replayed', 'after_recovery']
after_recovery present: True

# torn frame
wal after crash: 73 B
keys after replay: ['before', 'replayed']
keys after 2nd crash: ['before', 'replayed', 'torn']
after_recovery present: False
'torn' vector: [0.0, 1.6501690715889046e-41, 1.2871318758393456e-39,
                7.213412370639584e+22, 7.1535834006698555e+22,
                7.2734804817495265e+22, 6.8641484236179704e-40,
                3.40168431617327e-18]
```

Both failures are real and silent:

- `torn`, which never had a complete frame, is replayed with a vector built from
  the following frame's bytes. No exception, no warning.
- `after_recovery` was acknowledged by an `fsync`ed `put` and is gone after the
  next crash. The WAL grew 73 -> 123 B, so the bytes were on disk; replay just
  cannot reach them.

A reduced `MyceliumKV`-level repro (dim=4 flat, no subprocess) loses
`after_recovery` the same way; the garbage-record form depends on frame
alignment, the loss does not.

Root cause: `mycelium/store/wal.py::read_records` stops at the torn tail but
leaves it in place, and `append_records` always appends at EOF. The partial
frame's missing bytes are filled by the next frame, so the length prefix is
"honoured" by stealing bytes from the following record.

## Class and severity

Class: `silent-corruption` + `data-loss`. Severity: `medium`.

Medium rather than high: it needs a first crash that tears a frame (the common
case the merged fix already handles) and a second crash before any successful
flush. Once it happens it is silent and it corrupts a key that was never
acknowledged, so it is not `low`.

## Fix and test

- `mycelium/store/wal.py`: `read_records(path, repair=False)` tracks the last
  valid frame boundary and, when `repair=True`, truncates the unreadable tail (best effort,
  then `fsync`) so later appends start on a frame boundary. The
  legacy JSON-lines reader gets the same treatment and now reads bytes so it can
  report the offset of the first bad line. `repair=False` keeps the previous
  read-only behaviour for other callers.
- `mycelium/store/kv.py`: `_replay_log` passes `repair=True`; it is the single
  recovery entry point for both `MyceliumKV.load` and the orphan-WAL branch of
  `MyceliumDB.__init__`.
- `tests/test_wal.py`: `test_torn_tail_is_repaired_before_later_appends` and
  `test_torn_legacy_line_is_repaired_before_later_appends`. Both fail on
  `staging` (the later write is missing) and pass with the fix.

The repair cannot lose a readable record: it only removes bytes the reader
already refused, and it truncates after every good frame has been yielded.

Results: `python -m pytest -q --ignore=tests/test_lane_real.py` -> 172 passed.
`tests/test_lane_real.py` needs the `experiments` extra (`scikit-learn`), which
is not installed here. After the fix the torn case matches the control:
`after_recovery present: True`, no `torn` key.

## Boundaries that held (no bug)

| Probe | Result |
| --- | --- |
| Clean WAL tail | untouched by repair (size 40 -> 40 B), keys intact |
| Torn tail with no later append | torn frame dropped, prior frames replay |
| Legacy JSON WAL with a torn last line | bad line dropped, later append replays |
| Orphan WAL (no snapshot) with a torn tail, then a put | both keys replay |
| WAL with no `MAGIC` prefix (garbage) | yields nothing, truncated to 0 on repair |
| Stale `.lock` after `SIGKILL` | already covered by PR #1: OS `flock` is authoritative |

## Gaps noted, not fixed in this run

1. A caller that builds `MyceliumKV(dim, path=...)` directly (instead of
   `load`/`MyceliumDB.open`) never replays, so it neither repairs nor notices a
   torn tail before appending. The documented DB contract goes through
   `MyceliumDB.open`; the lower-level constructor still leaves recovery to the
   caller. Class: `gap`, severity `low`.
2. Repair is silent. An operator cannot tell "clean log" from "dropped a torn
   tail"; the earlier report's `gap` about a recovery counter still stands.
   Class: `gap`, severity `low`.

## Next

Probe `MyceliumDB.open_portable` lifecycle (`with`/`close()` on a read-only
portable snapshot), which PR #1 reproduced but left unfixed: `close()` calls
`flush()` on a store with no snapshot path and raises.
