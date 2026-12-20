# T291-SQL-WNYDQ: a residual predicate over a key range no longer reads the range

## The gap

T284 and T287 made a *bare* key range cheap: `WHERE id > ?` seeks the range,
`ORDER BY id LIMIT n` reads one page, and T290 counts a range without reading
it. A residual predicate broke all three. `_key_bounds_only` demanded that the
predicate be *nothing but* bounds, so `WHERE id > ? AND n > 500` fell back to a
full read of the range, and the count fell back to the row path.

On 50,000 rows that meant 201.67 ms to answer "how many rows are there past the
halfway key with `n > 500`", and 246.20 ms for the first ten.

## The design

`_split_key_bounds()` returns the bounds on the one key column and the residual
conjuncts. `_key_bounds_only()` is now "no residual". The residual goes through
the existing `_payload_filter()`, which translates a conjunct list into one JSON
filter with `planner.to_json_filter` and returns `None` when any conjunct cannot
be expressed exactly — `LIKE`, a pattern, a folding dialect's text, a SQLite
ordered comparison.

Two callers use that filter:

- **The count.** `_key_range_count()` passes it to
  `db.count(where=..., prefix=..., start=..., end=...)`. `MyceliumDB.count`
  already knows how to intersect a payload plan with a key range and picks the
  cheaper side of the intersection, so the SQL layer needed no new core surface.
- **The page.** `_key_range_rows()` passes it to `db.scan(where=...)`, so the
  filter runs inside the scan and `limit` counts matches rather than keys. The
  page is trusted only when the residual translated; an untranslatable residual
  keeps the old read of the whole range, because a page taken before the filter
  could miss a match.

The quarter-table guard stays on the unfiltered read. It exists because a range
read walks the rows it returns; a pushed filter makes the read cheaper than the
unfiltered read it replaces, so declining it would only send the query to a
whole-table scan. The exact SQL predicate still runs over the rows returned, so
the pushed filter is a narrowing hint, never the final answer.

`db.scan(where=...)` was already the source of `_scan_rows` pages, so the
assumption that `to_json_filter` is not narrower than the SQL predicate is not
new here; this change applies the same assumption to the range path.

## Measurements

`python -m experiments.sql_key_probe --single-rows 50000`, 50,000 rows,
`docs(id TEXT PRIMARY KEY, n INTEGER)`:

| case | probe | forced scan | |
| --- | --- | --- | --- |
| `count(*) WHERE id > 'k025000' AND n > 500` | 6.85 ms | 201.67 ms | 29x |
| `count(*) WHERE id >= '' AND n > 500` | 8.43 ms | 223.28 ms | 26x |
| `count(*) WHERE id BETWEEN ... AND n > 500` | 4.86 ms | 502.36 ms | 104x |
| `id > 'k000500' AND n > 500 ORDER BY id LIMIT 10` | 3.41 ms | 246.20 ms | 72x |
| the same page at `OFFSET 100` | 3.91 ms | 242.18 ms | 62x |
| `id < 'k037500' AND n > 500 ORDER BY id DESC LIMIT 10` | 3.37 ms | 234.92 ms | 70x |

At the 12,000-row default the same six cases fall from 49.10 / 55.01 / 123.42 /
59.90 / 59.92 / 58.23 ms to 1.69 / 2.10 / 1.29 / 1.03 / 1.71 / 1.05 ms.

Controls in the same runs: the composite-key range read (`pk_range_scan`) stays
at 1.0x, the three-value payload `IN` count stays at 0.08 ms, and an
untranslatable residual (`body LIKE 'n9%'`) keeps its 218.12 ms read of the
range, as designed.

A residual count now costs what the payload plan costs (`single_count_payload`
is 7.30 ms, `single_count_residual` 6.85 ms), so the range intersection is
effectively free.

Receipts: `labs/data/sql_key_probe_t290.json` (12,000 rows) and
`labs/data/sql_key_probe_t290_50k.json` (50,000 rows). Both were regenerated
with the new cases; the older rows are unchanged.

## Verification

- `tests/test_sql_count_plan.py` (24 tests): the residual counts are compared
  with the row count of the same predicate for `=`, `<>`, `IN`, `BETWEEN`, and
  a no-match value, and `_key_range_rows` is spied to prove none of them reads a
  row. An untranslatable residual (`LIKE`) is proved to fall back to the row
  path.
- `tests/test_sql_key_range.py` (60 tests): a pushed residual page reads three
  keys, not nine, still returns the same rows as the forced scan, and excludes a
  row *inside* the first page so the limit is proved to count matches. An
  untranslatable residual still reads the whole range and still matches the
  scan.
- Full suite: 2374 passed, 48 skipped.
- Corpora unchanged: PostgreSQL 88/88, MySQL 88/88, SQLite 57/57; shared
  conformance 15/15.

## Next

- `count(*) WHERE n > 500` is now 7.30 ms on 50,000 rows, of which about 1.9 ms
  is `payload_plan` materializing a 24,888-key match set and the rest is the
  count itself. An exact range *count* in the payload index — summing posting
  lengths instead of building the key set — would remove the materialization.
  That is core surface (`mycelium/payload_index.py`, `MyceliumDB.count`), not
  the SQL layer, so it is left for a core task.
- `_visible_count` scans the store key list once (about 1.7 ms at 50,000 keys)
  to prove the `documents` namespace holds no other table's keys. A store-level
  "has prefixed keys" flag would remove it.

## Correction (T293-SQL-PPM6T)

This report says the pushed filter "is a narrowing hint, never the final
answer". That is only true of the row path, which re-checks the predicate. The
count and page paths added here read the filtered key set directly, so the
filter has to be exact, and `to_json_filter` was not: `IS NULL` was narrower
than SQL (a payload without the field was dropped) and `<>`, `NOT IN`, and
`= NULL` were wider. T293 makes every translation exact or absent; see
`labs/reports/T293_SQL_NULL_FILTER_FIDELITY.md`.
