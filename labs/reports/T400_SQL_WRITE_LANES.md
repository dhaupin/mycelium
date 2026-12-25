# T400-SQL-XD6J6: the write lanes are not bound by encode or the WAL

## The question

`bulk_insert` and `bulk_insert_batch` trailed the other engines, and the guess
was per-record JSON payload encoding plus the WAL write. A binary batch payload
would need a new `MYCW2` opcode, so the guess had to be checked before touching a
frozen frame.

## What the profile says

`python -m experiments.sql_write_lanes --rows 100000 --batch 1000` inserts 100k
rows one at a time in a transaction, then again through the multi-row lane, then
profiles the batch lane. The top frames of that profile:

| frame | tottime | share | what it is |
| --- | --- | --- | --- |
| `_insert_fast` own body | 0.283 s | 32% | the per-row insert statement |
| SQLite affinity helpers | 0.212 s | 24% | `_integer_value`, `_real_value`, `_text_value`, `_fit_integer` |
| `isinstance` | 0.091 s | 10% | the coercer ladders |
| `Transaction.__contains__` + `db.__contains__` | 0.103 s | 11% | duplicate-key checks |
| `ndarray.copy` | 0.051 s | 6% | the empty vector copied per row |
| `_stage_owned_many` | 0.027 s | 3% | staging the transaction batch |

Payload JSON encoding, the WAL frame build, and `fsync` do not appear at all. At
100k rows one transaction writes one frame, so the frame work is amortized to
nothing, and the payload is small enough that its encoding never reaches the top
twelve.

**Decision: no `MYCW2` change.** A binary batch payload would target roughly none
of the measured cost, and it would buy a format version for it.

## What did land

`_integer_value`, `_real_value`, `_text_value`, and `_numeric_value` gained an
exact-type fast path. A batch insert presents values that already have the
column's class, so the common case skips the isinstance ladder and the range
check that follows it. `type(value) is int` also keeps `bool` on the slow path,
because `bool` is an `int` subclass and must still become `1`/`0`.

Three runs each side, 100k rows, batch 1000:

| lane | before | after | change |
| --- | --- | --- | --- |
| `bulk_insert` (row at a time) | 79,670 rows/s | 81,296 rows/s | +2.0% |
| `bulk_insert_batch` (multi-row) | 119,325 rows/s | 123,636 rows/s | +3.6% |

Function calls in the profiled batch fall from 2.6M to 1.5M, and profiled time
from 0.897 s to 0.648 s. The wall gain is smaller than the call-count gain
because `_insert_fast` itself (32%) and the per-row bookkeeping around it are
untouched.

## Still measured, still open

Three pieces are worth a task each if the write lanes matter later:

- `_insert_fast` own body, 32%: the per-row statement path.
- The duplicate-key check, 11%: `Transaction.__contains__` followed by
  `db.__contains__` for every inserted row, where one set built per batch would
  answer the same question.
- The empty-vector copy, 6%: every row copies an `ndarray` it may not need.

None of the three needs a format change, which is the useful result: the write
lane is a Python-level problem, not a storage problem.

## Gates

`tests/test_sqlite_affinity.py`, `test_sql_engine.py`, `test_sqlite_ddl.py`: 58
passed. Full suite in the PR. Receipt: `labs/data/sql_write_lanes_t400.json`.
