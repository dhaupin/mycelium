# T463-PERF-Y5D3C: early stop for filtered single-table SELECT LIMIT

Task: `T463-PERF-Y5D3C`. Branch: `hypha/t463-sql-limit`, worktree
`w-t461-sql`, base `31bf79d2`. Date: 2026-12-28.

## What changed

- `mycelium_ext/adapters/sql/executor.py` adds
  `_scan_filtered_rows_limited`. For a simple single-table `SELECT` with a
  `WHERE` filter, `LIMIT`, optional `OFFSET`, and no `ORDER BY`, the scan now
  reads rows in key order, evaluates the compiled SQL predicate per row, and
  stops after `OFFSET + LIMIT` matching rows. This applies when the planner
  could not push the filter into the store (`plan.where is None`, including
  residual expressions and other unpushed predicates).
- The existing path stays in place for pushed filters, `ORDER BY`, `DISTINCT`,
  `DISTINCT ON`, grouping/aggregates, windows, set-returning functions, joins,
  CTEs, set operations, vector search, and `LIMIT 0`/negative-limit validation.
  The caller still applies the same SQL predicate to the returned rows; rows
  keep the existing key order, alias-qualified shape, prefix visibility, and
  transaction/staged-overlay semantics.
- Plain `MyceliumDB` scans walk the existing ordered key list and build only
  rows up to the stop condition. Other stores, including transactions, page
  through `_scan_ref_page` in growing chunks and stop at the same match count.

Files changed: `mycelium_ext/adapters/sql/executor.py`,
`tests/test_sql_scan_limit_t463.py`, `experiments/sql_scan_limit_speed.py`.

## Paired measurement

Receipt: `labs/data/sql_scan_limit_t463_y5d3c.json`. Five alternating
baseline (`../base-t461` at `31bf79d2`) and candidate worker subprocesses on a
deterministic 40,000-row embedded SQL table. Each worker warmed the statement,
then recorded the median of 7 CPU-time (`time.process_time`) executions with GC
disabled. All result digests matched in every round.

| shape | baseline median (range) ms | candidate median (range) ms | speedup | noise |
| --- | ---: | ---: | ---: | --- |
| residual equality `WHERE n+0=500 LIMIT 10` | 155.629 (123.449-179.356) | 44.363 (34.215-63.239) | **3.51x** | ranges do not overlap |
| residual range `WHERE n+0>=500 AND n+0<900 LIMIT 10` | 240.456 (175.988-281.907) | 6.429 (5.829-9.521) | **37.40x** | ranges do not overlap |
| residual range `LIMIT 100 OFFSET 50` | 251.570 (192.806-273.616) | 10.028 (6.991-29.125) | **25.09x** | ranges do not overlap |
| `LIKE 'name05%' LIMIT 10` | 151.101 (120.461-186.585) | 6.172 (5.282-9.303) | **24.48x** | ranges do not overlap |
| pushed `WHERE n=500 LIMIT 10` control | 0.168 (0.160-0.191) | 0.186 (0.169-0.204) | -- | **ranges overlap = noise; unchanged pushed path** |

The unpushed LIMIT shapes stop near the first matches instead of building all
40,000 projected rows. The pushed equality control uses the old scan path and
is within noise, so it is not claimed as a speedup or treated as a regression.
The equality residual scans in key order until the first matching key, so its
win is smaller than the range/offset shapes that stop earlier in key order.

## Tests

New `tests/test_sql_scan_limit_t463.py` (7 passed) compares limited results
against the same query without LIMIT/OFFSET sliced at the offset across:

- SQLite, PostgreSQL, and MySQL dialects for residual equality, range, LIKE,
  NULL, compound AND/OR, LIMIT 0/1/large, offsets beyond the match count, and
  pushed equality/range controls;
- `ORDER BY` cases that keep the existing ordered path;
- a spy proving the new path runs for unpushed limited scans and stays off for
  pushed filters, ORDER BY, DISTINCT, and aggregates;
- inside a transaction with staged insert, update, and delete rows;
- multiple tables (prefix visibility) and a composite primary-key table.

Focused regression suite (SQL engine, dialects, corpus, planner, pushdown,
order pages, filters, transactions, payload index, and new tests):
**743 passed, 3 skipped** in 24 s. `py_compile` and `git diff --check` passed.

## Limits

- Only simple single-table, row-per-row `SELECT` shapes with no `ORDER BY`
  use the early stop. Ordered, grouped, distinct, windowed, joined, vector, and
  set-operation queries keep their existing paths.
- The filter is evaluated in row order; rows after the requested page are not
  read or validated, which is normal LIMIT semantics but can skip late-row
  expression errors that the old full scan happened to raise.
- Fully pushed filters keep the existing scan path; the win is for unpushed
  residual predicates and LIKE/NULL shapes that previously built the whole
  table before slicing.
