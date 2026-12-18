# T244 - MySQL multi-expression GROUP_CONCAT

MySQL's documented syntax is
`GROUP_CONCAT([DISTINCT] expr [, expr ...] [ORDER BY ...] [SEPARATOR str])`.
The engine previously rejected every multi-argument MySQL form as an arity
error because the second argument was reserved for SQLite's row separator.

## Behavior

- MySQL accepts one or more expressions. Each row's non-null argument values
  concatenate with no separator between arguments.
- Rows join with `SEPARATOR 'text'`, or `,` when `SEPARATOR` is absent.
- A row where every argument is null is skipped. A row with at least one
  non-null argument contributes the non-null values.
- `DISTINCT` keys the whole argument tuple, so `(t1, alpha)` and `(t1, beta)`
  both survive while an exact repeated tuple is dropped.
- Aggregate-local `ORDER BY`, `FILTER`, and window frames keep their T243
  behavior.
- SQLite still treats the second argument as the row separator. PostgreSQL
  `string_agg` is unchanged.
- An empty MySQL argument list raises `42883` with "at least one argument".

## Examples

```sql
SELECT group_concat(title, ':', price) FROM documents;
-- alpha:10,beta:20,gamma:30

SELECT group_concat(title, ':', price ORDER BY price DESC) FROM documents;
-- gamma:30,beta:20,alpha:10

SELECT group_concat(DISTINCT tenant, ':', title ORDER BY title) FROM documents;
-- t1:alpha,t1:beta,t2:gamma

SELECT group_concat(title, tag) FROM documents;
-- alpha,betax,gammay   (the null tag contributes nothing)
```

## Coverage

- `tests/test_sql_string_aggregates.py`: multi-argument values, null
  arguments, `DISTINCT` over a tuple, `ORDER BY`, and the empty-argument error.
- `tests/test_mysql_wire.py`: the multi-argument form over the MySQL wire.
- `sql/corpus/mysql/corpus.json`: a multi-expression step in the
  `group-concat` case. The corpus stays 88/88.
- `docs/SQL.md` and `CHANGELOG.md` describe the MySQL/SQLite split.

No benchmark change is claimed. The row loop evaluates each argument once and
reuses the T243 ordering and size cap.
