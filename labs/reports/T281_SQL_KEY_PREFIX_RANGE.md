# T281-SQL: composite primary-key prefix range

T280 read a composite primary key by storage key when every key column was
constrained. A predicate on the leading columns only (`WHERE sku = ?` on
`(sku, region)`) still scanned, and that is the shape a UI sends when it lists
one parent's children.

The storage key is `\x1e` plus a compact JSON array of typed components, so a
fully constrained leading prefix is a contiguous range of that array. The
executor now seeks it instead of scanning.

## What changed

`_primary_key_rows()` counts how many leading key columns are constrained
(`=` or `IN`). When all of them are, it keeps the exact-key path from T280. When
some are, it calls `_key_prefix_rows()`, which:

- resolves the leading values through the same `_key_columns()` helper, so a
  `NULL` list entry is skipped, a `NULL` equality matches no row, and a value
  that does not coerce to the column type falls back to the scan;
- encodes each value tuple as an open prefix of the key array
  (`_encode_composite_prefix()`), and reads `db.scan(prefix=...)` for it;
- pages the range in `MAX_IN_KEY_VALUES` steps, filters with
  `_table_key_visible()`, and returns the rows in storage-key order;
- leaves the trailing key columns to the caller's exact predicate, which every
  call site already applies.

`_key_columns()` and `_key_probe_declines()` are shared with the T280 path, so
both probes resolve and guard values the same way.

## Why the prefix is safe

`_encode_composite_prefix(("a",))` returns `\x1e[["s","a"]`, which is a strict
prefix of `\x1e[["s","a"],["s","b"]]` and not a prefix of `\x1e[["s","ab"]...]`,
because the encoding of a component includes its closing quote and bracket. A
value that carries JSON syntax (`a]`, `a"`) is escaped by `json.dumps` before
the bracket is stripped, so the prefix cannot straddle two different values.
`tests/test_sql_key_probe.py` pins both cases.

## Collation

The range is a byte-order comparison, so it cannot answer a case-insensitive
text match. MySQL folds text (`plain_compare = False`), and the prefix path
declines when any leading key column is a text type under a folding adapter.
An integer leading column under MySQL still probes, because numeric comparison
is exact. Both cases are pinned by tests.

## The crossover

A prefix probe reads a range per value tuple, so a tuple costs about as much as
scanning a dozen rows. 36,000 rows, 10 regions, 3,600 leading values,
`WHERE sku IN (...)`:

| tuples | probe | scan | ratio |
| --- | --- | --- | --- |
| 50 | 3.1 ms | 158.1 ms | 51x |
| 100 | 6.1 ms | 157.4 ms | 26x |
| 300 | 18.1 ms | 156.9 ms | 8.7x |
| 600 | 36.0 ms | 158.1 ms | 4.4x |
| 1,200 | 74.4 ms | 165.5 ms | 2.2x |
| 2,400 | 148.5 ms | 162.3 ms | 1.09x |
| 3,600 | 228.6 ms | 164.8 ms | 0.72x |

The crossover is about 2,600 tuples of 3,600, so the prefix path uses its own
guard: above 64 tuples it compares the tuple count with the table row count and
declines past a sixteenth of it (`MAX_KEY_PREFIX_FRACTION = 16`). The full-key
path keeps T280's factor of 4, because a full key reads only the named rows.

## Measurements

`python -m experiments.sql_key_probe --out labs/data/sql_key_probe_t281.json`.
Both columns come from one build: the scan column forces `_primary_key_rows()`
to return `None` for the same statement, and every case asserts that both
variants return the same row count.

36,000 rows, composite `(sku, region)`, 10 regions, d2:

| case | probe | scan | speedup |
| --- | --- | --- | --- |
| `pk_eq` | 0.26 ms | 167.46 ms | 649x |
| `pk_eq_reversed` | 0.25 ms | 170.56 ms | 688x |
| `pk_in_trailing` | 0.32 ms | 169.32 ms | 526x |
| `pk_in_leading` | 0.30 ms | 153.67 ms | 511x |
| `pk_in_both` | 0.34 ms | 153.01 ms | 447x |
| `pk_prefix_eq` | 0.29 ms | 161.12 ms | 558x |
| `pk_prefix_in` | 0.36 ms | 145.27 ms | 402x |
| `pk_prefix_extra` | 0.33 ms | 165.56 ms | 497x |
| `pk_partial_scan` (control) | 165.21 ms | 166.44 ms | 1.01x |
| `pk_trailing_scan` (control) | 162.45 ms | 161.54 ms | 0.99x |
| `pk_prefix_dense` (control) | 159.36 ms | 159.81 ms | 1.0x |

12,000 rows, single key `id`, d2:

| case | probe | scan | speedup |
| --- | --- | --- | --- |
| `single_eq` | 0.14 ms | 18.86 ms | 136x |
| `single_in_11k` (declines) | 62.09 ms | 63.77 ms | 1.03x |

`pk_prefix_dense` sends all 3,600 leading values, so the guard declines and the
query keeps the scan's own cost. `pk_trailing_scan` constrains only the trailing
column and `pk_partial_scan` is a range predicate; neither is a prefix.

## Tests

`tests/test_sql_key_probe.py` (24 tests) covers the T280 shapes plus the prefix
range: a leading equality reads the range and reports the leading column, a
trailing-only predicate does not call the prefix path, a range pages through
`MAX_IN_KEY_VALUES` without duplicates, a table-covering list declines, a
`NULL` list entry is skipped, the vector column comes back when selected, and
both MySQL collation cases (text declines, integer probes). The prefix tests
count calls to `_key_prefix_rows`, so a silent fallback to the scan fails the
test.

Gates: full Python suite 1885 passed, 28 skipped; corpora PostgreSQL 88/88,
MySQL 88/88, SQLite 56/56; shared conformance 15/15 per dialect.

## What still scans

- A leading *range* (`WHERE sku < 'x'`, `BETWEEN`) is not a prefix, and the
  encoded array does not preserve value order in general: integer components
  encode as `["i","10"]`, which sorts before `["i","9"]`, and `json.dumps`
  escapes a newline to `\\n` while a literal backslash becomes `\\\\`, so
  escaped text order differs from string order. A range bound would have to be
  compared after decoding, which is a scan. Do not translate a range into a key
  bound without a decoded comparison.
- `LIKE 'abc%'` on a text key column is a prefix in disguise and is not mapped.
- `NOT IN` over a key still scans, because it selects almost everything.
- A folding adapter (MySQL text) keeps the scan for text keys.
