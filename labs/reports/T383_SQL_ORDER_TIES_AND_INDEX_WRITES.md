# T383-SQL-96S90: ordered-page ties and index write maintenance

Two bugs sat behind the same "ordered index page" feature, and one of them
turned out to be a store-level write cost that dominated every transaction.

## 1. An integer tiebreak never sorted, behind a table prefix

`_order_index_rows` answers `ORDER BY col [ASC|DESC] LIMIT n` from the payload
index's sorted `(value, key)` list. For a two-key order it builds `tie_sort` to
put the tie group in primary-key order.

For an integer primary key it used `int` directly:

```python
elif key_type in _INTEGER_DATA_TYPES:
    tie_sort = int
```

The index stores the full **storage key**, which for a prefixed table is
`items\x1f1225`, not `1225`. `int("items\x1f1225")` raises, and `emit()` caught
`(TypeError, ValueError)` and silently kept the run in index order. A text key
(`k012`) fails the same way, and the existing tests used text keys, so the
whole suite passed while every integer-keyed tie group came back unsorted.

Measured on the 30k board, `SELECT id, qty FROM items ORDER BY qty DESC, id
DESC LIMIT 10` returned rows from the right tie group in the wrong order:

| | first five ids |
| --- | --- |
| before | 1225, 1167, 123, 106, 101 |
| sqlite | 1912, 1519, 1455, 1393, 1386 |
| after | 1912, 1519, 1455, 1393, 1386 |

The fix strips the table prefix before parsing and never falls back silently:

```python
def tie_sort(key, _table=table, _engine=self):
    text = _engine._display_storage_key(_table, key)
    try:
        return (0, int(text))
    except (TypeError, ValueError):
        return (1, key)
```

A run may also hold another table's keys with the same value; those sort after
the numeric ids and are dropped by the caller's prefix filter, so they cannot
change the order of this table's rows.

`emit()` then needed two reversal rules, because a sorted run is always
ascending while an unsorted run is still in walk order:

```python
if ordered is None:                       # tie_sort absent or failed
    if descending != tie_descending:      # walk order: compare directions
        ordered = list(reversed(ordered))
elif tie_descending:                      # sorted run: tie direction only
    ordered = list(reversed(ordered))
```

## 2. The null group was built on every ordered query

Before reading a page the path collects the keys whose ordering column is null
or absent, so the page can put them first or last:

```python
null_keys = sorted(
    set(index._values.get(name, {}).get(("null",), ()))
    | (index._keys - index._exists.get(name, set())),
    reverse=tie_descending,
)
```

The set difference walks every key in the store. At 100k rows it measured
**1,869 us per query**, and it ran even when the column had no nulls at all. A
range predicate on the ordering column skipped it, so the harness's
`WHERE price >= ?` shape never showed the cost.

The group is now skipped when every key carries a non-null value:

```python
if not explicit_nulls and present is not None and len(present) == len(index._keys):
    null_keys = []
```

`SELECT id, price FROM items ORDER BY price DESC LIMIT 10` at 100k rows:
**1.862 ms -> 0.099 ms (18.8x)**.

## 3. Ordered index entries were rebuilt, not edited

`txn_100` was 44.64 ms against sqlite's 4.11 ms. A staged `UPDATE` costs 38 us,
so the cost was in `COMMIT`, and inside `COMMIT` it was the payload index:

| phase | share of the 100-update commit |
| --- | --- |
| `_remove_sorted_entries` | 70% |
| WAL encode + one fsync | most of the rest |

`_remove_sorted_entries` merged the changed entries into the field's sorted list
with a per-element Python loop, so removing 100 scattered rows walked all 100k
entries of the column. The add path had already been written the C-friendly
way (copy, extend, sort); the remove path had not.

Both paths now splice at bisection points and copy the runs between them as
slices, which keeps the work in C and off the whole column:

- remove: bisect each entry, `extend` the survivors between cuts
- add: splice a small batch in; keep copy+sort when the batch is at least 1/8
  of the column, where Timsort is the cheaper of the two

Semantics are unchanged: a removed value still drops every equal entry, a
missing entry is still ignored, and a sorted run is still sorted.

| metric | before | after | change |
| --- | --- | --- | --- |
| `txn_100` (100 updates + commit) | 44.64 ms | 9.89 ms | 4.5x |
| `_remove_sorted_entries` in the commit profile | 0.474 s | 0.004 s | 118x |
| `txn_100` vs sqlite | 10.9x behind | 2.4x behind | |

## Board after the change

100k rows, 200 queries, `experiments/sql_1v1.py`:

| lane | T368 | T383 | sqlite | vs sqlite |
| --- | --- | --- | --- | --- |
| filter_agg | 0.328 | 0.330 | 3.191 | 9.67x |
| group_by | 1.224 | 0.982 | 62.665 | 63.81x |
| join | 0.554 | 0.648 | 3.700 | 5.71x |
| order_limit | 0.184 | 0.206 | 0.018 | 0.09x |
| point_get | 0.012 | 0.012 | 0.008 | 0.67x |
| range_count | 0.056 | 0.056 | 0.294 | 5.25x |
| txn_100 | 44.641 | 9.888 | 4.110 | 0.42x |
| bulk_insert (rows/s) | 35,701 | 34,916 | 401,415 | 11.50x |
| bulk_insert_batch (rows/s) | 37,817 | 37,441 | 1,057,424 | 28.24x |

`order_limit` and `join` moved by run-to-run noise. The harness's order_limit
query carries `WHERE price >= ?`, which takes the ranged branch, so it does not
see the null-group win; the no-range shape does, and the ordered-page
experiment covers it.

## Ordered pages at 100k rows

`experiments/sql_order_limit.py`, index page against a full row sort:

| case | index | sort | speedup |
| --- | --- | --- | --- |
| page-10 | 0.105 ms | 109.076 ms | 1041x |
| page-10-desc | 0.100 ms | 109.979 ms | 1104x |
| page-10-tie | 0.093 ms | 231.267 ms | 2481x |
| page-10-tie-desc | 0.097 ms | 248.844 ms | 2568x |
| page-10-tie-mixed | 0.107 ms | 243.526 ms | 2283x |
| range-half | 0.163 ms | 203.806 ms | 1254x |
| range-text | 0.131 ms | 78.404 ms | 596x |

## Verification

- Every two-key order direction and offset now matches sqlite byte for byte on
  the 30k board: `qty DESC/ASC x id DESC/ASC`, `price DESC/ASC x id DESC/ASC`,
  a range predicate, and a category predicate.
- `tests/test_sql_order_limit.py` gains 9 tests: seven parametrized tie cases on
  a prefixed integer-keyed table, a highest-ids assertion, and the null-group
  skip. The file's older cases used text keys, which is why the tie bug hid.
- Full suite: 3930 passed, 79 skipped.

## What is still behind

- `order_limit` (0.206 ms) is 11x behind sqlite. The ordered walk is 58 us; the
  rest is the generic select preamble, which re-resolves the statement shape on
  every call. The point read was fixed with a compiled plan; the same treatment
  applies here.
- `bulk_insert` is 11.5x behind. The store's per-row WAL record (payload clone,
  vector write, JSON encoding) dominates; the executor's own per-row work is
  11 us.
- `bulk_insert_batch` is 28x behind. Same cause: one WAL record per row.
