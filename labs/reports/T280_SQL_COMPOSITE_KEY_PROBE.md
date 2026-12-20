# T280-SQL: composite primary-key probe

A composite primary key is the storage key, so a fully constrained predicate on
it can read the named keys instead of scanning the table. T277 taught the
executor that trick for a single-column key; a composite key still scanned. The
gap mattered because a composite key is the primary access path for any table
declared with one: `WHERE sku = ? AND region = ?` paid a full scan.

## What changed

`_primary_key_rows()` collects per-column constraints instead of one key
expression. A key column is served by an equality or by an `IN` list, and the
probe reads the product of those lists:

- every key column must be constrained; a predicate that covers only part of a
  composite key returns `None` and the exact scan answers the query;
- `NULL` in a list contributes no key, and `NULL` equality returns no rows,
  matching SQL semantics;
- a value that does not coerce to the column type falls back to the scan, so a
  mismatch keeps its own error or empty result;
- the product is chunked at `MAX_IN_KEY_VALUES` (10,000) keys, so a long list
  never materializes an unbounded batch;
- the caller still applies the exact SQL predicate to the returned rows, so an
  extra condition cannot be skipped.

`_coerce_key_value()` now takes the key column, because a composite key has one
type per column rather than one type for the whole key.

## The crossover

A probe costs more per value than a scan costs per row, so probing a list that
covers most of the table is slower than scanning it. Measured on a 12,000-row
single-key table, `SELECT n FROM docs WHERE id IN (...)`:

| keys | probe | scan | ratio |
| --- | --- | --- | --- |
| 100 | 0.93 ms | 12.51 ms | 13.4x |
| 500 | 3.88 ms | 14.35 ms | 3.7x |
| 1,000 | 7.63 ms | 16.67 ms | 2.2x |
| 2,000 | 16.04 ms | 21.53 ms | 1.3x |
| 4,000 | 30.55 ms | 30.02 ms | 0.98x |
| 9,000 | 69.33 ms | 52.48 ms | 0.76x |
| 11,000 | 84.63 ms | 61.34 ms | 0.72x |

The crossover is about a third of the table. `MAX_KEY_PROBE_FRACTION = 4` keeps
the probe on the winning side of the noise: above 1,000 values the executor
compares the key count against the table's row count (`len(db)` for a
single-table store, `db.count(prefix=...)` otherwise, measured at 0.01-0.31 ms)
and declines past a quarter of it. The check runs before any value is resolved,
so a declined probe costs nothing.

## Measurements

`python -m experiments.sql_key_probe --out labs/data/sql_key_probe_t280.json`.
Both columns come from one build: the scan column forces `_primary_key_rows()`
to return `None` for the same statement, and every case asserts that both
variants return the same row count. Timings alternate probe/scan so neither
side pays the warm-up.

36,000 rows, composite key `(sku, region)`, 10 regions, d2:

| case | probe | scan | speedup |
| --- | --- | --- | --- |
| `pk_eq` | 0.24 ms | 171.88 ms | 704x |
| `pk_eq_reversed` | 0.25 ms | 171.52 ms | 678x |
| `pk_in_trailing` | 0.33 ms | 170.43 ms | 523x |
| `pk_in_leading` | 0.32 ms | 157.56 ms | 495x |
| `pk_in_both` | 0.38 ms | 160.16 ms | 419x |
| `pk_partial_scan` (control) | 167.97 ms | 167.08 ms | 0.99x |

12,000 rows, single key `id`, d2:

| case | probe | scan | speedup |
| --- | --- | --- | --- |
| `single_eq` | 0.11 ms | 19.37 ms | 171x |
| `single_in_11k` (declines) | 62.95 ms | 62.68 ms | 1.0x |

`pk_partial_scan` and `single_in_11k` are the controls: the first constrains
only the leading key column, the second covers most of the table. Both keep the
scan's cost, which is the intended behavior.

## Correctness

`tests/test_sql_key_probe.py` (17 tests) covers equality in both operand
orders, qualifiers and aliases, `IN` on the trailing, leading, and both key
columns, a product over the cap, a partial key, `NULL` in a list and `NULL`
equality, an extra non-key predicate, positional and named parameters, `UPDATE`
and `DELETE` by composite key, a type mismatch, the single-key regression, a
chunked probe, and a table-covering list that must scan. The probe tests patch
both `db.scan` and `store.ordered_keys` to raise, so a fallback scan fails the
test instead of passing silently.

Gates: full Python suite 1878 passed, 28 skipped; corpora PostgreSQL 88/88,
MySQL 88/88, SQLite 56/56; shared conformance 15/15 per dialect.

## What still scans

A predicate that constrains only part of a composite key (`WHERE sku = 'x'` on
`(sku, region)`) cannot be probed by storage key, because the payload does not
carry the key columns. The storage key is the encoded key array, so a prefix
range scan over the leading columns would serve it; that is a separate change
with its own collation and escaping questions, and it is not part of this task.
`NOT IN` over a key still scans for the same reason: it selects almost
everything.
