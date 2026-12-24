# T394-SQL: a point UPDATE resolves its row from the storage key

## Why

T392 left `update` as the widest SQL lane on the 1v1 board: 16 ms for 200
updates against sqlite's 9 ms. A 100k-row profile put 29% of the per-statement
cost in `_primary_key_rows` and 13% in compiling and evaluating a WHERE that the
key lookup had already proved. A row named by `id = <typed value>` cannot fail
that predicate, so both phases were pure overhead.

## What changed

`Engine._point_key_row()` (`mycelium_ext/adapters/sql/executor.py`) resolves the
row from the storage key, and `_update` tries it before the general walk. On a
hit the statement uses `_always_true` as its predicate, so the per-row re-check
disappears with the conjunct walk.

The guard is deliberately narrow. The fast path applies only when

- the WHERE tree is one `Binary` with `=` whose other side is the primary key,
- the key reference is unqualified (`id = 2`, `2 = id`, but not `items.id = 2`),
- the table has exactly one primary-key column,
- the value arrives as a literal or a bound parameter, is not `None`, not
  `bool`, and not `float`,
- `type(value)` is exactly the declared key type (`int` for `integer`/`bigint`,
  `str` for `text`/`varchar`/`char`), so the storage key spelling is canonical
  and no coercion can change the match.

Everything else keeps the old path: composite keys, coercing literals
(`id = '2'`), float and null values, wider predicate trees, `AND`/`OR`
conjunctions, subqueries, and any statement that needs the payload-index
pushdown. The row itself still comes from `_get_ref` and is still built by
`_row_builder`, so contexts, `RETURNING`, triggers, foreign keys, key
assignments, NOT NULL checks, and the owned-triple staging path are unchanged.

## Grammar boundary

The agreement harness caught a real asymmetry while this was being written:
`UPDATE items SET price = 1 WHERE items.id = 2` is a `42703` on the general
path, because UPDATE reads unqualified rows and never resolves a qualified
column for the target. SQLite accepts that form, so this is a compatibility
gap, but it is a pre-existing one and not T394's to change. The fast path now
declines qualified references on purpose so the grammar does not quietly widen;
the case stays pinned in the agreement test as `("error", "42703")` on both
paths.

## Measurement

`python -m experiments.sql_point_update --rows 100000 --ops 1000 --blocks 5`
builds one table, copies the store family per variant, and runs the same update
loop twice in one process, so the two paths see identical data and host
conditions. Receipt: `labs/data/sql_point_update_t394.json`.

| variant | µs/op (median of 5 blocks of 1000) |
| --- | --- |
| general path | 50.36 |
| point-key path | 37.87 |

That is **1.33x** with byte-identical final rows (`digests_agree: true`).

The 1v1 lane moves 16 ms to 15 ms for its 200 updates, which is inside the
lane's 1 ms resolution; that lane cannot resolve a ten-microsecond change, which
is why the probe above exists.

## Tests

`tests/test_sql_point_update.py` (25 cases) covers the hit shapes, the fallbacks,
`RETURNING`, prefixed multi-table storage, composite keys, and key assignments.
Its centrepiece is `test_key_path_agrees_with_the_general_path`, which runs 14
statement shapes twice on identical databases, once with the fast path and once
with `_point_key_row` disabled, and requires the same tag, the same `RETURNING`
rows, the same final table, and the same error code. That harness is what caught
the qualified-reference asymmetry.

Gates: full Python suite green, SQL corpora PostgreSQL 90/90, shared conformance
15/15 (PostgreSQL, MySQL, SQLite).

## Not done

- DELETE has the same shape available and is already faster than sqlite
  (0.50-0.59x on the lane), so it was left alone.
- The qualified-reference gap above is a candidate for a separate compatibility
  task.
