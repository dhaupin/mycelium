# T243 - Ordered string aggregates

## Verdict

PostgreSQL `string_agg`, MySQL `GROUP_CONCAT`, and SQLite `group_concat` now
accept an aggregate-local `ORDER BY`. The syntax matches each server's
placement of the clause:

```sql
SELECT string_agg(title, '|' ORDER BY price DESC) FROM documents;
SELECT group_concat(title ORDER BY price DESC SEPARATOR '|') FROM documents;
SELECT group_concat(title, '|' ORDER BY price DESC) FROM documents;
```

`ASC`, `DESC`, and multiple keys are supported. `DISTINCT` deduplicates before
the result is joined, `FILTER` still removes rows before ordering, and window
aggregates apply the aggregate-local order inside each frame. PostgreSQL and
SQLite accept `NULLS FIRST`/`NULLS LAST`; MySQL rejects it, matching the server.

## Implementation

- `mycelium_ext/adapters/sql/parser.py`: `Function.order_by` carries
  `OrderItem` records parsed after the argument list. Only `group_concat` and
  `string_agg` consume the clause, so other functions keep their existing
  syntax errors.
- `mycelium_ext/adapters/sql/executor.py`: `_string_aggregate()` evaluates the
  value and order keys once per non-null row, applies `DISTINCT`, then performs
  stable multi-key sorts with the dialect's null ordering. Nested aggregates in
  the order key raise `42803`.

## Evidence

- PostgreSQL corpus `88/88`, MySQL `88/88`, SQLite `56/56`; each string
  aggregate case now includes an ordered step.
- `tests/test_sql_string_aggregates.py`: 6 passed, including `DISTINCT` plus
  `ORDER BY`, MySQL `SEPARATOR` plus `ORDER BY`, SQLite's two-argument form,
  an ordered window frame, and nested-aggregate rejection.
- Both wire doors carry the ordered form: the PostgreSQL wire test runs
  `string_agg(title, '|' ORDER BY price DESC)` and the MySQL wire test runs
  `GROUP_CONCAT(title ORDER BY price DESC SEPARATOR '|')`.
- Full Python suite: `1553 passed, 1 skipped` before the pass-4 merge;
  `1648 passed, 1 skipped` after merging PR #142.
- `python -m experiments.sql_bench --rows 50000 --dim 8 --repeats 3`, best
  of 3: `string_agg(s, ',')` 168.1 ms, `string_agg(s, ',' ORDER BY score DESC)`
  309.7 ms. The unordered path keeps the previous single-pass fast path; the
  ordered path adds key evaluation and one sort. Receipt:
  `labs/data/sql_bench_t243.json`.

## Limits

- `ORDER BY` positions (`ORDER BY 1`) are not resolved inside an aggregate.
- `LIMIT` inside a string aggregate remains unsupported.
- MySQL's `group_concat_max_len` remains a fixed 1,000,000-character cap rather
  than a session variable.
