# SQL join materialization and bulk insert throughput

Date: 2026-12-22
Base: `origin/staging` at `b6d7c42` (includes PR #220 and #221; PR #222 is open separately)

## Gap

Joins materialized both base tables into Python row dictionaries before
filtering or limiting. Side predicates were evaluated in the collection pushdown
keeper and again in `_relation_rows`, the outer `WHERE` ran again after a join, a
target-side filter disabled the bounded join probe, and pure equality hash joins
re-checked `USING` or the join condition for every candidate pair. Limited
unfiltered joins (`JOIN ... LIMIT 100`) still materialized both 50k sides.

Bulk `INSERT ... VALUES` spent time in the full expression precedence ladder for
bare literals, re-tested value expression types, rebuilt column/default metadata
per row, created result rows and called key helpers even when no trigger,
foreign key, `RETURNING`, or conflict update needed them, and recomputed SQLite
affinity on every value.

## Change

- `mycelium_ext/adapters/sql/parser.py`: `_bare_literal` builds scalar
  `Literal` nodes directly for `NUMBER`, `STRING`, `TRUE`, `FALSE`, and `NULL`;
  `parse_insert` tries it before the full expression parser. Numbers with
  operators (such as `-2`) and expressions still use the normal parser.
- `mycelium_ext/adapters/sql/sqlite/affinity.py`: cache `affinity_for` with
  `lru_cache(maxsize=256)`.
- `mycelium_ext/adapters/sql/executor.py`:
  - `_ast_is_immutable` accepts scalar-only `Literal` nodes without walking
    their dataclass fields.
  - `_insert` precomputes column specs, default columns, required columns,
    trigger/FK/returning/conflict flags, hoists coercion, fast-paths `Literal`
    and `Param` values, skips result-row construction, key application, pending
    row dictionaries, and FK checks when `needs_row` is false, and reuses one
    zero vector for multi-row inserts on tables without a vector column.
    `needs_row` paths still call `_apply_key` and preserve trigger, FK,
    `RETURNING`, and conflict behavior. `last_insert_rowid` keeps the original
    display-key conversion.
  - `_collection_rows` adds a no-predicate, no-vector scan path for
    `MyceliumDB` stores that reads `_payload_rows` directly and checks the
    table prefix or separator without rechecking visibility per row.
  - `_relation_rows` passes safe side predicates only to `_collection_rows`
    (whose keeper already evaluates them) and rechecks outside only when
    pushdown is unsafe.
  - `_where_handled_by_join` skips the outer `WHERE` filter for simple
    INNER/LEFT joins when every conjunct targets one base-table alias (LEFT
    joins only when all conjuncts target the left side).
  - `_join_index_probe` now probes a target that also has a filter, guarded by
    `len(tuples) <= MAX_JOIN_INDEX_VALUES` (4096) when the target is filtered.
  - `_join_is_pure_equi` detects equality-only join conditions; `_hash_join`
    skips redundant per-pair `USING`/condition checks when the adapter uses
    plain comparison, tracks `matched_right` only for RIGHT/FULL joins, and
    `_merge_rows` has a fast path when `using` is empty.
  - `_limited_join_rows` streams simple unfiltered INNER/LEFT joins over two
    `MyceliumDB` base tables with pure equality keys. It walks left payload rows
    lazily, probes the right side per distinct key with a per-key cache, handles
    PK/payload/composite keys, `USING`, `SELECT *`, offset/limit/max_rows, and
    unmatched LEFT rows; it falls back for WHERE, ORDER BY, GROUP BY, HAVING,
    DISTINCT, set operations, aggregates, windows, CTEs, and non-plain
    comparisons.

No format, WAL, or payload-index change.

## Measurements

Host: shared CPU container, pure Python/NumPy fallback. Times are milliseconds;
each side warms once, then reports the median of 3 timed trials (best in the
receipts). Every join result digest matched between baseline and candidate.

### 50,000 rows x 8D SQL join benchmark

| Case | Baseline median | Candidate median | Speedup | Rows | Digest |
| --- | ---: | ---: | ---: | ---: | --- |
| `join_limit_narrow` | 131.88 | 5.10 | 25.86x | 100 | match |
| `join_limit_star` | 226.73 | 8.36 | 27.12x | 100 | match |
| `join_limit_offset` | 152.14 | 37.33 | 4.08x | 100 | match |
| `join_limit_left` | 132.75 | 6.94 | 19.13x | 100 | match |
| `join_both_filtered_limit` | 688.63 | 535.45 | 1.29x | 100 | match |
| `join_both_filtered_target` | 82.15 | 11.95 | 6.87x | 2,500 | match |
| `join_group_eq` | 22.29 | 15.17 | 1.47x | 1 | match |
| `join_composite_limit` | 1.22 | 0.88 | 1.39x | 100 | match |

### Bulk and transactional insert benchmarks

| Benchmark | Baseline median | Candidate median | Speedup / throughput | Rows |
| --- | ---: | ---: | ---: | ---: |
| 12k literal `INSERT` (existing script) | 485.06 | 368.51 | 1.32x | 12,000 |
| Parse-only 12k literals | 244.17 | 210.45 | 1.16x | — |
| 1,000 single literal inserts | 169.08 | 158.69 | 1.07x | 1,000 |
| 1,000-element `IN` select | 3.74 | 3.55 | 1.05x | 1,000 |
| 12k-row bulk literal benchmark | 443.00 | 345.10 | 36,762 rows/s (was 27,926) | 48,000 total |
| 20k parameterized inserts in one transaction | 798.47 | 802.31 | 26,669 rows/s best (was 25,834) | 80,000 total |

The T328-style transactional loop uses an explicit id parameter. The median was
unchanged within noise; the best trial improved from 774.19 ms to 749.93 ms
(25,834 to 26,669 rows/s). The explicit-id insert path is dominated by
transaction preparation and WAL commit, not expression evaluation.

Receipts:
- `labs/data/sql_join_insert_50k_baseline.json`
- `labs/data/sql_join_insert_50k.json`
- `labs/data/sql_bulk_insert_base3.json`
- `labs/data/sql_bulk_insert_wins3.json`

Reproduce:

```bash
python3 -m experiments.sql_join_insert_bench \
  --rows 50000 --dim 8 --repeats 3 \
  --out labs/data/sql_join_insert_50k.json
python3 -m experiments.sql_bulk_insert \
  --rows 12000 --chunk 1000 --repeats 3 \
  --out labs/data/sql_bulk_insert_wins3.json
```

## Verification

- New focused tests:
  - `tests/test_sql_join_materialize.py`: limited inner/left/star/using/
    composite joins against forced materialization, WHERE fallback and outer
    WHERE skip parity, unsafe side predicates, probe guard test in
    `test_sql_join_wide.py`, pure-equi hash join check parity, RIGHT/FULL
    unmatched rows, grouped filtered join, and the unfiltered collection path.
  - `tests/test_sql_bulk_insert.py`: literal/default/expression parity with
    parameters across SQLite and PostgreSQL, parser literal and error cases,
    AST immutability, transactional parameterized inserts, autoincrement and
    defaults, conflict update/nothing/returning and duplicate rows within one
    statement, plain duplicate rollback safety, pending-row FK checks and
    replace cascade, per-row triggers, and `RETURNING` row shape.
- `tests/test_sql*.py`: **1,761 passed, 6 skipped**.
- Supporting suites (`test_scan`, payload index/JSON, transactions, store, KV,
  WAL, write batch, get contract/get many, and the sidecar test): **179 passed**.
- `compileall`, `scripts/check_docs.py`, `scripts/task_ids.py check`, and
  `git diff --check`: passed.

## Limits

- Streaming applies only to simple unfiltered INNER/LEFT joins with pure
  equality keys; filtered, ordered, grouped, distinct, aggregate, window, CTE,
  set-operation, virtual/view/CTE, and non-plain-comparison joins keep the
  materializing path.
- A filtered target probe is skipped when the driving side has more than 4096
  distinct key tuples; it then uses the materializing path.
- The transactional benchmark uses the T328 explicit-id workload. An
  `AUTOINCREMENT` insert without an explicit id still calls `_next_key`, which
  scans existing keys and pending keys; that pre-existing quadratic path was
  not changed here.
- Measurements are on one shared host with the pure-Python/NumPy backend and
  three trials; absolute times can vary, so compare the paired receipts.
