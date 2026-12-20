# T302-SQL-5APA3: min and max from the key order and the index

## The gap

`SELECT min(n) FROM t` and `SELECT max(id) FROM t` built every row to keep one
value. On 100,000 rows that is about 355 ms, and the answer is already known:
the store keeps its keys sorted, and the payload index keeps one sorted
`(value, key)` list per ordered field.

## The change

- `mycelium/payload_index.py` adds `ordered_extreme(index, field, highest,
  candidates)`. It returns the first or last ordered entry, or the first entry
  from either end whose key is a candidate. `EXTREME_UNKNOWN` means the index
  cannot answer: the field has no ordered entries, holds both numbers and
  strings (affinity rules are dialect-specific), or the filter is not exact.
- `MyceliumKV.payload_extreme(field, highest, where)` answers from a **loaded**
  index only, so one aggregate never pays for building an index it does not
  already have. A filtered call uses `payload_plan` and refuses a conservative
  candidate set.
- `Engine._fast_extreme` accepts one `min(col)`/`max(col)` item with no CTE,
  set operation, grouping, `HAVING`, `DISTINCT`, `ORDER BY`, `LIMIT`, or
  `OFFSET`, and requires the whole predicate to be pushed (or absent). It
  refuses a transaction overlay, whose staged rows the store's key list cannot
  see.
- `_extreme_value` answers the single primary key from `ordered_keys()`
  without reading a payload, converting to `int` for a `bigint` key so `9`
  sorts below `10`. Other columns go to `payload_extreme`.

## Results

100,000 rows, 8 dimensions, payload index built, PostgreSQL grammar, best of 20
runs, each answer checked against the row path:

| Statement | Fast | Row path | Speedup |
| --- | --- | --- | --- |
| `SELECT min(n) FROM t` | 0.035 ms | 353.795 ms | 10,071x |
| `SELECT max(n) FROM t` | 0.035 ms | 355.809 ms | 10,065x |
| `SELECT min(id) FROM t` | 0.036 ms | 357.480 ms | 9,980x |
| `SELECT max(id) FROM t` | 0.034 ms | 358.130 ms | 10,453x |
| `SELECT min(n) FROM t WHERE s = 's7'` | 0.107 ms | 12.668 ms | 118x |
| `SELECT max(n) FROM t WHERE n > 500` | 3.343 ms | 337.085 ms | 101x |

The key and unfiltered payload cases are one list index. The `$gt` case walks
the ordered list from the top until a key is in the exact candidate set, which
is why it is 3.3 ms rather than microseconds: it still beats building 100,000
rows by 100x.

Receipt: `labs/data/sql_minmax_t302.json`; reproduce with
`python -m experiments.sql_minmax --count 100000 --out labs/data/sql_minmax_t302.json`.

## What it refuses

- No payload index loaded: the row path answers. Building one costs more than
  the scan it would replace.
- A filter the index cannot answer exactly (`payload_plan` returns no exact
  set): the row path answers, because the min over a conservative candidate
  set may be a row the predicate rejects.
- A field holding both numbers and strings: affinity comparison is
  dialect-specific, so the row path answers and raises its own error where the
  dialect rejects the comparison.
- A store that holds several declared tables, or a table with a key prefix:
  the key list is not the table's key column, so the row path answers.
- A transaction overlay: staged rows are not in the store.
- Two aggregates in one item (`min(n), max(n)`), an `ORDER BY`, a `LIMIT`, or
  a `GROUP BY`: the general aggregate path answers.

## Tests

`tests/test_sql_minmax.py`: 56 cases. Fifteen statements run on three dialects
against a database with the index and one without, and must return identical
rows; the rest pin the empty table, an all-null column, the mixed-type refusal,
the numeric integer key, a filtered key extreme, and `ordered_extreme` itself.

Full suite: 2585 passed, 53 skipped (2,572 before #174 merged).
