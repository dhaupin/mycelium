# T298-SQL-ZATFZ: the differential fuzz covers writes

## The gap

`experiments/sql_path_fuzz.py` compared the fast paths against the plain row
path, but it only generated `SELECT` statements. `UPDATE` and `DELETE` share
the same shortcuts: `_primary_key_rows` decides which rows a write visits, the
payload index decides the candidate set, and `_compile_predicate` decides the
match. A write that visits a different row set would have gone unnoticed.

## The change

- `make_write(rng)` builds an `UPDATE` or `DELETE` from the same predicate
  pools the reads use, with an assignment from `n`, `n + 1`, `NULL`, `'z'`,
  `s`, or `b`, and `RETURNING id` on a quarter of them.
- `make_statement(rng)` makes one statement in four a write.
- `store_state(db)` reads every key and payload straight from the store,
  bypassing the SQL layer, so the comparison cannot be fooled by the code under
  test.
- `run_seed` now builds **two** databases from the same seed. One takes the
  fast paths, the other the plain row path, and after every statement the two
  results *and* the two tables are compared. A failure records the statement,
  both results, and the first five differing rows with both row counts.

Two builds instead of one means a write never has to be undone, and a
difference in the resulting table is visible immediately.

## The harness can fail

A self-check corrupted one row on the fast side after an identical statement
and the comparison reported `state_equal: False`, so the state check is live
rather than comparing two empty lists.

## Results

| Run | Statements | Differences |
| --- | --- | --- |
| `run_seed(1..3, 200, 60)` PostgreSQL | 600 | 0 |
| `run_seed(1..2, 150, 60)` MySQL | 300 | 0 |
| `run_seed(1..2, 150, 60)` SQLite | 300 | 0 |
| `tests/test_sql_path_fuzz.py` (3 seeds x 300 x 3 dialects) | 2,700 | 0 |

The write paths agree with the row path on all three dialects.

## What it found

Not a difference between the two paths, but a real error on both of them: a
write whose `WHERE` names a column that at least one row never carried raised
`column does not exist: n` instead of reading the missing key as `NULL`.

```
DELETE FROM t WHERE n IS NOT NULL      -- SQLError: column does not exist: n
UPDATE t SET n = 9 WHERE n IS NULL     -- SQLError: column does not exist: n
```

`SELECT` on the same rows worked, because the read path fills declared columns
with `None`. The write path evaluated the predicate against the raw payload.
The fix and its tests are T300-SQL-7BS87, in the commit after this one.

## What is pinned

`tests/test_sql_path_fuzz.py` adds `test_the_fuzz_covers_writes`, which fails if
the generator stops producing `UPDATE` or `DELETE` statements, so the write
coverage cannot be dropped silently by a later refactor.

The fuzz test still runs in about 3 s: writes shrink the table quickly, and the
state comparison is 60 payload reads per statement.
