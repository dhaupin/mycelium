# T300-SQL-7BS87: read an omitted payload column as NULL

## The bug

A declared column that a row never carried reads as `NULL` in SQL. The read path
knew that: `_row_builder(fill_columns=True)` filled the bare name with `None`.
Three other places did not, so these all raised
`SQLError: column does not exist`:

```
SELECT x.id FROM t AS x WHERE x.n IS NULL                    -- aliased read
SELECT t.id, d.n FROM t JOIN t AS d ON t.id = d.id           -- join read
DELETE FROM t WHERE n IS NOT NULL                            -- write
DELETE FROM t USING t AS d WHERE t.id = d.id AND t.n IS NULL -- join write
UPDATE t SET n = 9 WHERE n IS NULL RETURNING n               -- RETURNING
```

Rows: `k0 {"n": 5, "s": "a"}`, `k1 {"other": 1}`, `k2 {"n": null, "s": null}`.
The catalog declares `n` and `s`; `k1` simply never carried either.

## Three causes

1. `_row_builder` filled only the **bare** name. A row built with an alias
   (`x`, `t`, `d`) has `_QUALIFIED_PREFIX + alias + "." + name` keys for the
   columns the payload carries, and nothing for the ones it omits, so
   `x.n` missed while `n` was filled.
2. `_collection_rows`, which builds the rows a join and a write walk, never
   asked for the fill at all.
3. The write paths evaluated the predicate and `RETURNING` against the raw
   payload, not a filled row.

## The fix

- `_row_builder(fill_columns=True)` also fills the alias-qualified name.
- `_collection_rows(..., fill_columns=False)` gains the flag, and
  `_relation_rows` (every join, subquery, and view side) passes `True`.
- `_eval_row(table, row, alias=None)` fills the bare and qualified names of
  every declared column the row omits. `_update` and `_delete` use it for
  predicate evaluation, and `_returning_result` uses it for the returned rows.
- The write paths deliberately keep `fill_columns=False` on the rows they
  rebuild, and `_eval_row` returns a *copy*, so an update never writes a field
  the row never had:

```
UPDATE t SET n = 9 WHERE id = 'k1'
k1 -> {"other": 1, "n": 9}      # not {"other": 1, "n": 9, "s": null}
```

An unknown column still fails closed: `DELETE FROM t WHERE missing = 1` and
`UPDATE t SET missing = 1` raise `42703`, and a read that names a column the
catalog does not declare still errors.

## How it surfaced

`experiments/sql_path_fuzz.py` gained `UPDATE`/`DELETE` generation (T298-SQL).
A write whose `WHERE` named a nullable column errored on both paths, which the
comparison reported as agreement until the harness started treating a write
error as a failure. Chasing that found the unqualified write case; the
qualified read and join cases came from the same fix.

## Tests

`tests/test_sql_write_path.py` is new: 17 cases across PostgreSQL, MySQL, and
SQLite (2 skipped, because MySQL has no `RETURNING`, `DELETE ... USING`, or
`UPDATE ... FROM`).

- `test_delete_matches_a_column_some_row_omits`
- `test_update_matches_a_column_some_row_omits`
- `test_an_update_does_not_materialize_the_columns_it_filled`
- `test_returning_reads_an_omitted_column_as_null`
- `test_a_write_from_a_join_reads_an_omitted_column`
- `test_an_unknown_column_still_fails`

`tests/test_sql_path_fuzz.py` adds `test_the_fuzz_sees_a_write_change_the_store`
so the harness is proven to observe a write reaching the store.

Full suite: 2511 passed, 53 skipped.

## Cost

The fill is one dictionary copy per row that omits a column, and only on the
rows a join or a write actually visits. The join corpus, the SQL corpora, and
the 2,700-statement differential fuzz are unchanged.
