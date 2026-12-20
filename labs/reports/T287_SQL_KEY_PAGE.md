# T287-SQL-RG50M: read only the page a key-ordered LIMIT asks for

## The gap

T284 taught the executor to read a comparison on a one-column text key as a
storage-key range. That fixed the *predicate* and left the *page* alone:
`SELECT id FROM docs WHERE id > ? ORDER BY id LIMIT 100` still read every row in
the range, built a dict for each, sorted them, and threw all but 100 away.

On 50,000 rows that query cost **194.48 ms** to return 100 rows. It is the
pagination shape: a cursor bound, an ordered limit, and a page of results.

The key order *is* the requested order, so the first `offset + limit` rows of
the range are exactly the first page of the result. There is nothing to sort and
nothing to discard.

## The design

`_key_range_rows(..., stop_after=..., reverse=...)` reads one bounded page with
`db.scan(limit=stop_after, reverse=reverse)` instead of paging the whole range.

`_select_impl` sets `stop_after = offset + limit` when all of these hold:

- the statement has a `LIMIT` greater than zero and no `GROUP BY`, `HAVING`,
  `DISTINCT`, `DISTINCT ON`, aggregate, or window in the select list;
- the `ORDER BY` is exactly the one key column (`_key_order`), ascending or
  descending, with no explicit `NULLS` clause, or the statement has no
  `ORDER BY` at all, where any `n` rows are a valid answer;
- the predicate is nothing but bounds on that key column
  (`_key_bounds_only`), so no row outside the page can belong to the result.

The last condition is what keeps the shortcut honest. A residual predicate such
as `WHERE id > 'k090' AND body <> 'n95'` filters *after* the read, so the read
must not stop early; `_key_bounds_only` returns false and the range is read in
full. A `GROUP BY`, `DISTINCT`, or non-key `ORDER BY` needs every row for the
same reason.

The coverage guard from T284 is skipped when the read is bounded, and only then.
The guard exists because a range read walks the rows it returns; a bounded read
walks `offset + limit` rows whatever the range covers, so a `LIMIT 100` over the
whole table is cheap and no longer has to fall back to the scan.

## Measurements

`python -m experiments.sql_key_probe --single-rows 50000`, 50,000 rows,
`docs(id TEXT PRIMARY KEY, n INTEGER)`:

| case | rows | probe | scan | |
| --- | --- | --- | --- | --- |
| `id > 'k000500' ORDER BY id LIMIT 100` | 100 | 0.98 ms | 193.17 ms | 197x |
| same, `LIMIT 10 OFFSET 500` | 10 | 2.98 ms | 195.75 ms | 66x |
| same, `ORDER BY id DESC LIMIT 10` | 10 | 0.47 ms | 208.60 ms | 449x |
| `id > 'k045833'` (8% range) | 4,166 | 17.37 ms | 170.70 ms | 9.8x |
| `id BETWEEN 'k020833' AND 'k020933'` | 101 | 1.35 ms | 439.41 ms | 327x |
| `id > 'k037500'` (25% range) | 12,499 | 54.61 ms | 187.53 ms | 3.4x |
| `id > 'k025000'` (50%, control) | 24,999 | 184.65 ms | 175.81 ms | 0.95x |
| `id >= ''` (full, control) | 50,000 | 174.96 ms | 173.05 ms | 0.99x |
| `sku > 's03000'` on `(sku, region)` (control) | 6,000 | 233.86 ms | 237.13 ms | 1.01x |

The same probe at the 12,000-row default: page 50.45 -> 0.74 ms (68x), descending
page 49.56 -> 0.23 ms (216x), offset page 47.00 -> 2.41 ms (19.5x), 8% range
40.30 -> 4.23 ms (9.5x), 100-row window 47.83 -> 0.72 ms (67x), 25% range
40.66 -> 12.11 ms (3.4x), and the 50%, full, and composite controls at 0.99-1.0x.

The two controls that matter are unchanged by this task: a range over half the
table with no `LIMIT` still keeps the scan, and a composite key range still
keeps the scan. The bounded read only removes the cost of *reading rows nobody
asked for*.

Receipts: `labs/data/sql_key_probe_t287.json` (12,000 rows) and
`labs/data/sql_key_probe_t287_50k.json` (50,000 rows). The T280-T284 cases are
unchanged in the same runs.

## Verification

- `tests/test_sql_key_range.py` (57 tests, 17 new): every bounded page is
  compared against the same statement with the key path forced off, so the
  shortcut is proved by equality rather than by inspection. The new cases cover
  the plain page, `OFFSET`, descending order, `BETWEEN`, an `OFFSET` past the
  end, `LIMIT 0`, no `ORDER BY`, and the declines (non-key order, explicit
  `NULLS`, `GROUP BY`, `DISTINCT`, two order keys). A residual predicate is
  pinned to a full read of the range with the filter applied before the page.
- Full suite: 2347 passed, 48 skipped.
- Corpora unchanged (PostgreSQL 88/88, MySQL 88/88, SQLite 57/57) and shared
  conformance 15/15: this is a plan choice, not a grammar change.

`docs/SQL.md` records the rule next to the range it extends.

## Next

Two costs are now visible and still open, both measured in the same 50,000-row
probe:

- `SELECT count(*) FROM docs WHERE n > 50000` costs 70.90 ms through the
  executor and 2.91 ms through `db.count(where=...)`. The executor builds a row
  dict per candidate to count it. A `count(*)` pushdown would need an *exact*
  JSON translation of the SQL predicate (`store.exact_payload_candidates`), not
  the conservative one `to_json_filter` already produces, because the count
  cannot re-check rows it never builds.
- `WHERE id > ? AND n > 50000 ORDER BY id LIMIT 10` costs 228.06 ms: the
  residual payload predicate forces a full range read, so `_key_bounds_only` is
  false. A residual predicate that is itself index-backed could intersect the
  key range with the payload candidates, but the page order and the exact
  predicate both have to survive the intersection.
