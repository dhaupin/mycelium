# T327-SQL-EERNJ: `UPDATE ... FROM` and `DELETE ... USING` match through a key index

## The shape

Both statements built the cartesian product of the target table and the source
relation in Python, then merged and evaluated the predicate for every pair:

```python
for row in rows:                     # every target row
    for source in source_rows:       # every source row
        merged = self._merge_rows(...)
        if self._truth(self._eval(statement.where, merged, params)):
            context = merged
            break
```

A 5,000 x 5,000 statement therefore built 25M dicts before it touched storage.
`DELETE ... USING` guarded the source *product* (`54000` above 1,000,000 rows)
but never the target x source product, and `UPDATE ... FROM` had no guard at
all, so the statement either took minutes or hung.

## The change

`_source_equality_pairs()` walks the `AND` tree for `=` between a target column
and a source column, the same way `_equi_join_keys()` does for a `SELECT` join.
It resolves a side by qualifier (`t.id`, `s.id`, a self-join alias) and falls
back to "a target column the source row does not carry" for unqualified names.
`_source_index()` buckets the source rows once on those columns with
`self._value_key` (numeric equality across `int`/`float`, the dialect's
collation key for text), and `_source_candidates()` looks up one bucket per
target row.

The residual predicate still runs on every candidate, so the answers are the
predicate's answers, not the index's: the index only removes pairs the
predicate could never accept. Source order inside a bucket is preserved, so
"the first matching source row wins" keeps its meaning.

When no equality pair exists (a range join, an expression), the cartesian path
stays, now behind a `54000` guard that names the fix:

```
UPDATE ... FROM would exceed 1000000 row pairs; add an equality between the target and the source
```

That matches the cap the `SELECT` join and `DELETE ... USING` already apply.

## Measurements

`python -m experiments.sql_update_from`, 5,000-row tables, one equality
(`t.id = s.id`) plus a filter:

| Rows | Statement | Cartesian | Indexed | Speedup |
| --- | --- | --- | --- | --- |
| 1,000 x 1,000 | `UPDATE ... FROM` | 5.447 s | 0.0208 s | 262x |
| 1,000 x 1,000 | `DELETE ... USING` | 2.944 s | 0.0216 s | 136x |
| 5,000 x 5,000 | `UPDATE ... FROM` | not measured (25M pairs) | 0.0976 s | - |
| 5,000 x 5,000 | `DELETE ... USING` | not measured (25M pairs) | 0.1115 s | - |

The cartesian column is the shipped path with `_source_equality_pairs` forced
to return `None`, so it is the same code measuring both sides. The 5,000-row
cartesian number is left blank on purpose: the 1,000-row cost is quadratic
(25x the pairs would be ~136 s / ~74 s), and measuring it would only prove the
extrapolation.

Receipts: `labs/data/sql_update_from.json` (5,000),
`labs/data/sql_update_from_1k.json` (1,000).

## Tests

`tests/test_sql_update_from_index.py` (9):

- the key path matches only the source rows the predicate accepts, in
  PostgreSQL and SQLite;
- `DELETE ... USING` deletes through the key;
- the key path answers exactly like the cartesian path on the same data
  (`_source_equality_pairs` monkeypatched to `None`), which is the real
  invariant;
- a composite pair (`t.a = s.a AND t.b = s.b`) buckets on both columns;
- two source rows with the same join value keep source order;
- a statement without equality still runs below the cap and fails fast above
  it with `54000`;
- a vector table updates through the key and leaves the vectors alone.

## Side observation: the bulk `UPDATE` residual

T069-SYN measured 8.2 bulk `UPDATE` statements/s and blamed the per-row payload
index `replace`. T069-SYN-96MXM batched that replace (`PayloadIndex.replace_many`).
Re-measured with `python -m experiments.sql_bulk_update` (5,000 rows, 10
statements, payload index loaded): 144.4 -> 127.7 ms per statement (6.9 -> 7.8
statements/s); with the index held out of the write path, 94.5 ms per
statement. A profile of the index-free statement is flat - `_eval` 55 ms,
`_merge_rows`/dict work, WAL vector and payload encoding 61 ms, payload clone
12 ms - so there is no single next lever in the executor. The remaining cost is
the store's per-row `put_many` path, which is not this lane.

## Scope

No format, catalog, or storage change. `UPDATE ... FROM` stays PostgreSQL and
SQLite; `DELETE ... USING` stays PostgreSQL-only. MySQL still rejects both at
the grammar, and `tests/test_sql_update_from.py` keeps that.
