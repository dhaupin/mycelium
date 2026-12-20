# T284-SQL-X99W5: a comparison on a one-column text key is a key range

## The gap

T281, T282, and T283 taught the SQL executor to read the storage key as a range
for an equality, an `IN` list, a `LIKE 'literal%'` head, and a `GLOB 'literal*'`
head. A plain comparison did not use the key at all: `WHERE id > 'k500'` scanned
the table and evaluated the predicate on every row, even though a one-column key
*is* the storage key.

That is the shape pagination takes. `WHERE id > ? ORDER BY id LIMIT 100` is the
common way to walk a collection, and it was the most expensive query in the set.

The earlier note said a range cannot be a key bound. That is true for the two
cases it was written about, and false for the third:

- A composite key stores a typed JSON array (`\x1e["s","r0"]`), and integers
  inside it sort lexically, so the encoded array does not preserve value order.
- A one-column non-text key is coerced to text (`str(value)`), so `9` sorts
  after `100`.
- A **one-column text key** stores the value's own bytes, so value order *is*
  storage order. Nothing stands in the way of a byte range.

## The design

`_key_range_rows()` maps the comparison to `MyceliumDB.scan(start=..., end=...)`.
`start` is inclusive and `end` exclusive, so the four operators are two
translations:

| SQL | range |
| --- | --- |
| `id >= v` | `start = v` |
| `id > v` | `start = v + "\x00"` |
| `id <= v` | `end = v + "\x00"` |
| `id < v` | `end = v` |

`v + "\x00"` is the smallest string greater than `v`, because NUL is the lowest
byte. That makes an exclusive bound exact for any text, with no assumption about
which characters a key contains, and it keeps the upper end inclusive without an
`end_inclusive` parameter.

`_primary_key_rows()` collects `>`, `>=`, `<`, `<=`, and `BETWEEN` into a bound
list per key column. `_tighter_lower`/`_tighter_upper` intersect several bounds
on the same column, and an exclusive tie wins over an inclusive one, so
`id >= 'c' AND id > 'b'` reads `> 'b'`. A reversed comparison (`'b' < id`) is the
same bound through `_FLIPPED_COMPARISON`. A tighter constraint on the same
column wins outright: `id = 'b' AND id > 'a'` uses the equality path, and
`id LIKE 'a%' AND id > 'a'` uses the pattern path.

The path declines, and the exact predicate still answers, when:

- the key has more than one column;
- the key column is not a text type;
- the adapter folds text (`plain_compare` false, as MySQL does);
- a bound is not a constant;
- the range covers more than a quarter of the table.

A `NULL` bound returns no rows, which is what `id > NULL` means, without reading
anything.

## The coverage guard

A range read walks the rows it returns, so unlike a prefix probe it is
proportional to its own width. At full coverage its paging costs more than the
single scan pass it replaces: 40.0 ms against 39.4 ms, or 0.81x before the guard
existed. `MAX_KEY_RANGE_FRACTION = 4` keeps the range at or below a quarter of
the table, and the width is counted exactly with `db.count(start=..., end=...)`,
which bisects the sorted key list.

Measured on 12,000 rows, `docs(id TEXT PRIMARY KEY, body TEXT)`:

| case | rows | probe | scan | |
| --- | --- | --- | --- | --- |
| `id > 'k011000'` | 999 (8%) | 4.28 ms | 39.96 ms | 9.3x |
| `id < 'k001000'` | 1,000 (8%) | 4.29 ms | 39.87 ms | 9.3x |
| `id BETWEEN 'k005000' AND 'k005999'` | 1,000 (8%) | 9.69 ms | 104.92 ms | 10.8x |
| `id >= 'k000500' AND id < 'k000600'` | 100 (0.8%) | 0.75 ms | 51.37 ms | 68.7x |
| `id > 'k009000'` | 2,999 (25%) | 12.28 ms | 40.20 ms | 3.3x |
| `id > 'k006000'` (control) | 5,999 (50%) | 40.32 ms | 39.89 ms | 0.99x |
| `id >= ''` (control) | 12,000 (100%) | 40.01 ms | 39.43 ms | 0.99x |
| `sku > 's03000'` on `(sku, region)` (control) | 6,000 | 237.58 ms | 235.51 ms | 0.99x |

The two controls are the point: a half or full range keeps the scan, and a
composite key range keeps the scan, so neither side of the guard is a
regression. The 25% row sits exactly at the threshold and still wins 3.3x.

`python -m experiments.sql_key_probe --out labs/data/sql_key_probe_t284.json`
regenerates the table; the receipt is `labs/data/sql_key_probe_t284.json` and the
T280-T283 cases are unchanged in the same run.

## Why the composite and integer cases stay scans

The `pk_range_scan` control is not a missed optimisation, it is the reason the
feature is narrow. `WHERE sku > 's03000'` on `(sku, region)` compares `sku`
values, while the storage key is `\x1e["sku","region"]`; a byte range over that
encoding would order by the JSON escape of the first component and then by the
second, so it would return the wrong rows. The same is true of an integer key:
`WHERE id > 10` must not return `9`, and it does not, because the path declines
for a non-text key and the exact scan answers. `tests/test_sql_key_range.py`
pins that with keys `9`, `10`, and `100`.

## Verification

- `tests/test_sql_key_range.py` (40 tests): 25 comparison shapes asserted
  against exact rows and counts, reversed operands, intersecting bounds, empty
  ranges, `NULL` bounds, parameters, a folded bound, the integer-order trap, the
  composite decline, the folding-dialect decline, a non-key column, the vector
  and alias path, table scoping on a multi-table store, `DELETE` and `UPDATE`,
  an empty store, and the guard from both sides.
- Full suite: 2311 passed, 41 skipped.
- Corpora unchanged (PostgreSQL 88/88, MySQL 88/88, SQLite 57/57) and shared
  conformance 15/15: this is a plan choice, not a grammar change.
- `python scripts/check_docs.py`, `python scripts/task_ids.py check`, and the
  release ledger check pass.

`docs/SQL.md` records the rule, corrects the earlier "a range cannot be a key
bound" note to name the two cases it applies to, and carries the measured
numbers.
