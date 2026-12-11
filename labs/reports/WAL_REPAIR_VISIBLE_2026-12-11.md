# WAL repair is visible: report, degraded verify, explicit acknowledge

Date: 2026-12-11
Base: `staging` @ `245f8ec`
Branch: `hunter/wal-repair-visible-20261211`
Issue: #41 (gap 2 from `labs/reports/WAL_TORN_TAIL_2026-12-09.md`)
Environment: Linux, CPython 3.13.15, numpy 2.5.5

## Hypothesis

The torn-tail repair from 2026-12-09 is correct but silent: `read_records`
truncates the unreadable tail, `verify()` still returns `ok: true`, and no
surface names the dropped frames. An operator cannot tell a clean log from one
that lost acknowledged writes.

## Fix

- `mycelium/store/wal.py`: `read_records(path, repair=False, report=None)`
  fills `report` on truncation with `truncated_bytes`, `dropped_frames`, and
  the `keys` named by the dropped frames. `_dropped_frames` rescans the tail for
  the first offset whose frame chain reaches EOF, so the count survives a
  corrupted length prefix. The legacy JSON-lines reader reports the same shape.
  The truncation itself is unchanged and still runs before later appends.
- `mycelium/store/kv.py`: `_replay_log` stores the report on
  `MyceliumKV.wal_repair` (`None` for a clean log); `load` and the orphan-WAL
  open path inherit it.
- `mycelium/db.py`: `stats()` and `verify()` expose a `wal` block with `path`,
  `pending`, `repaired`, and `acknowledged`. `verify()` returns `ok: false` and
  `degraded: true` while a repair from this open is unacknowledged.
  `acknowledge_repair()` returns the report and restores `ok: true`.

## Pin

`tests/test_wal.py::test_corrupt_middle_frame_reports_repair` builds a snapshot
plus six 30-byte put frames, overwrites frame 3's length prefix with
`0xFFFFFFF0`, and reopens. It asserts keys `["seed", "k0", "k1"]`,
`{"truncated_bytes": 120, "dropped_frames": 3, "keys": ["k3", "k4", "k5"]}`,
and that a later append survives a reload. The DB-level pin asserts
`verify()["ok"] is False` before `acknowledge_repair()` and `True` after. All
five new tests fail on `staging` (no `wal_repair`, no `wal` block).

## Results

- `python -m pytest -q` -> 523 passed, 9 skipped (with `scikit-learn`
  installed for the `experiments` extra).
- `python -m examples.quickstart` and the Vant sidecar tests pass.
- `python -m mycelium stats` / `verify` still work on a clean database.

## Boundaries and risk

- The report is in-process only. A read-only open does not truncate and reports
  `repaired: null`; a later writable open starts clean because the tail is
  already gone. This matches the issue's "this process truncated" contract.
- `dropped_frames` counts complete frames after the damaged one; the damaged
  frame itself is not counted but its bytes are in `truncated_bytes`.
- The resync scan is bounded to 1 MiB of tail. A larger corrupt tail reports the
  longest chain found, which can undercount.
- `MyceliumDB.stats()["wal"]` changed from a path string to a block with
  `path`, `pending`, `repaired`, and `acknowledged`. The path is still
  available at `stats()["wal"]["path"]`.
