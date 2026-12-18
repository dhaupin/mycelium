# T246 - Join-side payload-index pushdown

## Verdict

SQL joins now use the payload index for predicates that belong to one join
side. The executor translates each pushable conjunct through the same
`to_json_filter()` used by single-table scans, reads only candidate rows with
`db.scan(where=...)`, and still applies the exact SQL predicate to every row as
a guard. A filter that cannot be translated, such as a MySQL text comparison,
keeps the previous full scan.

The fast join count uses the same filtered entries. It also no longer disables
itself when every pushed predicate is a simple equality, which restores the
index path for the common `JOIN ... WHERE right.column = value` count.

## Implementation

- `mycelium_ext/adapters/sql/executor.py`
  - `_collection_rows()` builds an `$and` filter from its pushed conjuncts and
    reads candidate rows through `db.scan(where=...)` when the source is a
    `MyceliumDB`. The existing `keep()` predicate remains the exact guard.
  - `_fast_join_count_direct()` applies the same translation per side and uses
    filtered entries for both the right-side count table and the left-side
    probe.
  - `_join_filter_plan()` no longer returns `None` for a conjunction of simple
    equalities, so the fast count path can use it.
- `experiments/sql_bench.py` adds `join_filter` and `join_filter_count` to the
  fixed 50k-row benchmark.
- `tests/test_sql_c4.py` covers a filtered join and a filtered join count, and
  asserts that the payload index was built.

## Evidence

Benchmark: 50k rows, d8, best of 5, same corpus for both runs.

| Query | Before | After | Speedup |
| --- | ---: | ---: | ---: |
| Filtered join (`LIMIT 100`) | 83.71 ms | 44.76 ms | 1.87x |
| Filtered join count | 141.72 ms | 26.78 ms | 5.29x |
| Range join count (`>= 500`) | 151.83 ms | 154.06 ms | 0.99x |

The range predicate matches half the table, so the index cannot prune enough
rows to pay for itself. It stays on the same path and the result is unchanged.

Receipts:

- `labs/data/sql_join_probe_t246.json` - paired before/after probe.
- `labs/data/sql_bench_t246.json` - full `experiments.sql_bench` run.

Correctness and compatibility:

- PostgreSQL corpus 88/88, MySQL 88/88, SQLite 56/56.
- Focused SQL suite: 472 passed, 1 skipped.
- Full Python suite: 1688 passed, 1 skipped after regenerating
  `web/src/data/releases.json` for the changelog entry.

## Limits

- Join-key index lookups remain open. This pass pushes side predicates; it does
  not replace the materialized join side with point lookups on the join key.
- `EXPLAIN` still reports the join shape and the single-table pushed filter; it
  does not yet show a per-side pushed filter for joins.
- MySQL text predicates still fall back to adapter evaluation because the
  byte-ordered payload index cannot represent the MySQL collation.
