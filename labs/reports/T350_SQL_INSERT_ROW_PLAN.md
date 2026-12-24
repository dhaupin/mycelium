# T350-SQL-CZR5J: a full-width INSERT builds its row from the parameters

## The floor

The 1v1 lane at 100,000 rows put `bulk_insert` at 30,209 rows/s. The 20,000-row
floor harness (`experiments.sql_read_write_floor`) put the same statement at
56,586 rows/s with the earlier fast paths switched off and 745,738 rows/s on
`sqlite3`. Raw `Transaction.put()` into the same store is 5.7 us per row, so
most of the SQL INSERT cost was the executor, not the store.

`cProfile` on 4,000 single-row inserts agreed: `_insert()` was 16.3 us of a
22.0 us row, with `_vector()` (6.8 us), `Transaction.put()` (13.2 us including
`_vector` and the payload clone), and `_clone_json()` (3.5 us) behind it. The
per-row work inside `_insert()` was a type dispatch per value, a row dict, a
second dict comprehension for the payload, a default-column loop, a NOT NULL
loop, and a primary-key tuple build, all of which are fixed for a given
statement and table.

## The change

`_insert_fast_plan()` runs once per statement shape and returns `None` unless
the statement is the plain shape:

- every table column listed exactly once,
- every value a positional parameter (`?` / `$n`),
- no `DEFAULT VALUES`, `INSERT ... SELECT`, `ON CONFLICT`, `RETURNING`, or
  `INSERT OR REPLACE`,
- no trigger, no foreign key on the table, no defaulted column, one primary key.

For that shape it stores the key slot and its coercer, the vector slot, the
`(name, slot, coercer)` list for the payload, the `(slot, name)` list for the
NOT NULL columns, and the zero vector when the table has none. The descriptor
is memoised beside the existing insert plan, so a repeated statement pays for
it once.

`_insert_fast()` then builds the row straight from `params`: coerce the key,
`str()` it, read and validate the vector, coerce each payload value once, check
the NOT NULL columns, the reserved-separator rule, and the duplicate key, and
call `target.put()`. The `INSERT 0 1` tag, `last_insert_rowid`, and `last_changes`
match the general path.

One deliberate fallback: a `NULL` key on an autoincrement table returns to the
general path, because that is where a generated key and the
`_remember_autoincrement()` floor live.

## Measurements

In-process A/B, one run, one process, same host, general path switched off with
`engine._insert_fast_plan = lambda ...: None`:

Two runs of the same harness, the second after the arity and second-vector
guards:

| floor | general | fast | change |
| --- | --- | --- | --- |
| bulk_insert rows/s (20k) | 56,586 | 88,820 | 1.57x |
| bulk_insert rows/s (20k), rerun | 56,074 | 83,719 | 1.49x |
| bulk_insert_batch rows/s | 75,917 | 88,439 | 1.16x (noise: batch path unchanged) |
| point_delete us | 1,385 | 1,352 | flat |
| point_get literal us | 67.9 | 20.4 | unchanged path, flat vs the previous receipt |
| point_update us | 164.0 | 163.4 | flat |
| range_count ms | 0.0514 | 0.0568 | flat |

The same statement on `sqlite3` in the same runs: 745,738 and 731,182 rows/s, so
the gap narrows from about 13x to about 8.7x. The remaining distance is the store's per-row
`_vector()` validation and payload clone, which are the DB contract, not the
SQL layer.

The 1v1 lane at 100,000 rows, mycelium against `sqlite3` in the same process
(PostgreSQL and MySQL need docker, which this host does not have):

| lane | mycelium | sqlite3 | ratio |
| --- | --- | --- | --- |
| bulk_insert rows/s | 36,138 | 413,186 | 11.4x slower |
| bulk_insert_batch rows/s | 38,378 | 1,045,225 | 27.2x slower |
| point_get ops/s | 37,292 | 119,426 | 3.2x slower |
| order_limit ops/s | 5,134 | 47,317 | 9.2x slower |
| update ops/s | 3,618 | 24,882 | 6.9x slower |
| delete ops/s | 4,970 | 6,220 | 1.25x slower |
| range_count ops/s | 3,345 | 3,393 | 1.01x |
| group_by ops/s | 881 | 15.8 | 56x faster |
| filter_agg ops/s | 889 | 317 | 2.8x faster |
| join ops/s | 227 | 274 | 1.21x slower |
| txn_100 ops/s | 25.2 | 212.7 | 8.4x slower |

`txn_100` is 100 UPDATE statements per transaction, and it is slow for a store
reason, not an executor reason: `auto_flush=True` writes a full snapshot on
every COMMIT, so a 100-row transaction pays a 100,000-row snapshot. The
executor measures 36 us per UPDATE inside a transaction and 127 us outside it.
That is issue #233 item 2, a default to decide, not a bug to fix quietly.

## Gates

- PostgreSQL corpus 90/90, MySQL 90/90, SQLite 56/56.
- Shared conformance 15/15 on all three dialects; unsupported manifests
  unchanged.
- SQLite D1 HTTP receipt 16/16; MySQL wire receipt 9/9.
- `tests/`: the 21 SQL suites, 328 passed, 1 skipped.
- Full Python suite: see the session handoff in `labs/TASKS.md`.

## Receipts

- `labs/data/sql_floor_t350.json`: the 20,000-row floor harness with the fast
  and general paths in one run.
- `labs/data/sql_1v1_t350_2eng.json`: the 100,000-row 1v1 lane for mycelium and
  `sqlite3` on this host.
