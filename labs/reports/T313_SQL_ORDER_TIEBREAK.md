# T313-SQL-KAH51: the key as an ORDER BY tiebreak

## The gap

`ORDER BY n, id LIMIT 10` is how a page is paged in practice: sort by the value
and break ties by the key so the order is total. The index already answers the
value, and its entries are stored `(value, key)`, so ties are already in key
order. T309 accepted only a single order item, so the pagination shape fell back
to a full scan and a two-key sort.

## The change

`_order_index_rows` accepts a second order item when it is the single-column
primary key:

- the value walk yields ties ascending, as stored;
- `ORDER BY n DESC` reverses equal-value runs so ties stay ascending;
- with a descending tiebreak the run is wrapped the other way around, so all four
  direction combinations match the row path's `(value, key)` order;
- the `NULL` group keeps its dialect placement and takes the same tie direction;
- an integer or non-text key is refused, because a storage key is text and the
  column order would not be the store order.

## Results

Same 100,000-row table as T309, best of five, every answer compared with the
row sort:

| Case | Index page | Row sort | Speedup |
| --- | --- | --- | --- |
| `ORDER BY n, id LIMIT 10` | 1.923 ms | 440.737 ms | 229.2x |
| `ORDER BY n DESC, id DESC LIMIT 10` | 1.904 ms | 453.998 ms | 238.4x |
| `ORDER BY n, id DESC LIMIT 10` | 2.117 ms | 442.565 ms | 209.1x |

The two-key row sort is slower than T309's single-key sort (440 ms against
288 ms) because every comparison becomes a tuple comparison, so the tiebreak
page saves more than the single-key page did.

## Evidence

- `tests/test_sql_order_limit.py` grows to 84 cases: the four direction
  combinations run on three dialects against the shortcut-disabled row path, a
  projection of the key plus a text column, `OFFSET`, a non-key second item, and
  a missing `LIMIT`; `test_the_key_tiebreak_follows_its_direction` checks the
  order directly rather than only against the row path, and
  `test_a_declared_integer_key_keeps_the_sort` pins the refusal.
- The fuzz `ORDERS` pool gains `ORDER BY n, id`, `n DESC, id DESC`, `n, id
  DESC`, `n DESC, id`, and `s, id DESC`: 1,350 statements across three dialects,
  0 differences.
- `experiments/sql_order_limit.py`; receipt `labs/data/sql_order_limit_t313.json`.
- Full suite: 3,093 passed, 55 skipped.
