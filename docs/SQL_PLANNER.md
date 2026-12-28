---
permalink: sql-planner
layout: default
title: "SQL planner and performance"
description: "SQL planner strategies, payload-filter fidelity, key ranges, count shortcuts, write plans, grouped views, and measured performance paths."
---

# SQL planner and performance

## Planner and performance

`mycelium_ext/adapters/sql/planner.py` chooses one of three strategies:

- **vector_search**: a single `ORDER BY embedding <-> query LIMIT n` runs through
  `MyceliumDB.search_with_budget()` with the configured index, source (`vectors`
  or `codes`), candidate count, and budget. The SQL predicate is translated into
  the payload filter and pushed into the search; a final SQL predicate pass
  guards the result.
- **vector_join**: the same vector order plus a two-table `INNER` or `LEFT` join
  where the left side drives. The driving table returns `OFFSET + LIMIT` rows
  from the vector index and only those rows are joined, so neither side is
  materialized. The right side must be unique on its join keys (whole primary
  key, single or composite), making the first `OFFSET + LIMIT` joined rows a
  prefix of the driving vector order. Rows from another table are dropped because
  every declared table shares one store; a store-wide search deepens until the
  table's top-k is complete. The right side is probed by the driving rows' join
  keys, not materialized: a primary-key join column reads storage keys, other
  columns use a chunked `$in`/`$or` payload filter, and a right side of at most
  10,000 rows still uses one indexed scan. The search deepens in doubling steps
  when the right side has no match, so a `LEFT` join can drop rows without
  starving the result. Driving-side predicates push into the search, other-side
  predicates stay on the right-side probe, and a predicate spanning both sides
  falls back to the scan join. Descending order, non-L2 metrics, joins over
  subqueries or CTEs, right and full joins, join keys covering only part of a
  composite primary key, and non-unique right sides also fall back to the exact
  scan join.
- **scan**: everything else uses `MyceliumDB.scan()`. A supported predicate is
  pushed into the payload index; otherwise the exact SQL predicate runs after
  the scan. Payload and multi-key ordering stay on this path. The scan reads
  vector payloads only when the select list, predicate, grouping, or ordering
  references the vector column.

A primary key is the storage key, so an `=` or `IN` predicate on it reads named keys instead of
scanning; the key is not in the payload and the payload index cannot serve it. A composite key works
the same way once every key column is constrained by an equality or `IN` list; the product of those
lists is the key set read. A `NULL` candidate contributes no key, and a predicate constraining only
part of a composite key still scans. A constant `IN` list is folded once per statement, so a
1,000-value list is a set lookup per row, not 1,000 comparisons. Folding adapters such as the MySQL
collation keep the per-candidate comparison so case-insensitive matches stay correct.

A predicate that constrains only the *leading* key columns reads a key range. The storage key is the
encoded key array, so a constrained leading prefix is contiguous: `WHERE sku = ?` on `(sku, region)`
seeks the range and leaves `region` to the exact predicate. A folding adapter keeps the scan when a
leading column is text because the range compares bytes (MySQL text keys fall back; integer keys
still probe).

A `LIMIT` reaches the scan only when one scanned row is one output row. When `DISTINCT`, `GROUP BY`,
`HAVING`, a window frame, a set operation, or an aggregate can change the count, the scan reads
every match and counts afterwards. A plain projection stops after `offset + limit` matches. An
`ORDER BY` on the single primary-key column is scan order in either direction, so the page walks
from the start or end without a sort; a multi-column, expression, or `NULLS FIRST/LAST` order reads
every match and sorts.

`SELECT DISTINCT` also stops at `offset + limit` distinct projections when there is no grouping,
aggregate, window, set operation, or `DISTINCT ON`, the scan applies the whole predicate, and the
order is absent or key order. It reads in growing pages of 256 rows; an unpushable predicate or
projected-column sort still reads every match.

A case-sensitive `LIKE 'literal%'` on a text key column is the same range, and a wildcard-free
pattern is an exact key. Only a literal head can be a range: `'%literal'`, `'literal%d'`, `_`, an
`ESCAPE` clause, and every folding dialect (SQLite, MySQL) keep the scan. Since a pattern has no
width bound, the executor counts each range with a key bisect and keeps the scan once ranges cover
more than half the table.

SQLite's case-sensitive `GLOB 'literal*'` is the same range on a dialect whose `LIKE` folds, and a
wildcard-free `GLOB` is an exact key. `?`, `[`, or `*` before the end keeps the scan. `GLOB` is
SQLite-only; PostgreSQL and MySQL reject it as a syntax error.

A comparison on a *one-column* text key is also a range, and the one case where a range bound is
exact. The storage key is the value's own bytes, so value order is storage order: `WHERE id >
'k500'`, `>=`, `<`, `<=`, and `BETWEEN` seek the range, an exclusive bound is the value followed by
NUL, and two bounds on the same column intersect. A composite key encodes a typed JSON array and any
other key type is coerced to text, so neither keeps value order and both scan; thus `WHERE sku >
's5'` on `(sku, region)` and `WHERE n > 10` on an integer key are scans. A folding adapter also
keeps the scan because it compares text case-insensitively. A range read walks returned rows and
declines past a quarter of the table (`MAX_KEY_RANGE_FRACTION`), where paging costs more than one
scan pass.

`ORDER BY <key> LIMIT n` on that range reads only the page: the first `OFFSET + LIMIT` rows of the
range, or the same page from the other end for `DESC`. `GROUP BY`, `DISTINCT`, an aggregate, or a
different order reads the whole range first. A bounded read is not subject to the quarter-table
limit.

The rest of the predicate over that range pushes into the read when it translates to a payload
filter. `_split_key_bounds` separates bounds from residual conjuncts, and the residual becomes one
JSON filter for `db.scan(where=...)`, so `LIMIT` counts matches rather than keys. A residual that
cannot be expressed exactly (`LIKE`, a pattern, a folding dialect's text, a SQLite ordered
comparison) reads the whole range, and the exact SQL predicate still runs over returned rows.

`SELECT count(*)` never needs rows. Two shortcuts cover it when the statement is one `count` with no
`GROUP BY`, `HAVING`, `DISTINCT`, `ORDER BY`, `LIMIT`, `OFFSET`, CTE, or set operation, and the
argument is `*`, literal `1`, or a primary-key column. Bounds on the one key column count the key
range directly (the quarter-table limit does not apply because the range is never walked); a payload
predicate counts the index's match set when that plan is exact. Both count only the queried table's
keys. Both shortcuts decline inside a transaction so `count(*)` sees staged rows.

A count over a key range also carries the residual: bounds become the range and the rest becomes the
payload filter; an untranslatable residual keeps the range read. A `BETWEEN` count on a payload
column answers from the ordered payload index's cached sorted window list by bisection; any index
mutation drops the cache. Report: `labs/reports/T349_SQL_WRITE_COUNT_FLOOR.md`.

A single-row `INSERT` listing every column once and binding only positional parameters skips the
general row loop: `_insert_fast_plan()` pre-binds the key slot, vector slot, coercers, and NOT NULL
names per statement shape, and `_insert_fast()` builds the payload from `params` before one `put()`.
A defaulted column, conflict clause, `RETURNING`, trigger, foreign key, composite key, literal, or
`NULL` key on an autoincrement table keeps the general path. Report:
`labs/reports/T350_SQL_INSERT_ROW_PLAN.md`.

Write throughput uses `auto_flush=False` (the SQL engine's WAL journal sets that mode); default
`auto_flush=True` writes a full snapshot after every statement. At 20,000 rows and `fsync=True`, a
point insert costs about 1,069 us instead of about 75 us with WAL on and no flush. That durability
model is unchanged. For throughput, open with `auto_flush=False`, keep WAL enabled, or use an
explicit transaction and accept that a crash before commit loses uncommitted work. Point delete
marks its dense row position dead in O(1); dense reads, index builds, and snapshots compact dead
rows once in original row order.

The key probe chunks at `MAX_IN_KEY_VALUES` (10,000) keys, and the exact SQL predicate still runs
over returned rows. Above 1,000 values the executor compares key count with table row count and
stops probing past a quarter of it (`MAX_KEY_PROBE_FRACTION`); a `NOT IN` complement keeps the scan.
An `ORDER BY` on one payload column with `LIMIT` reads its page from the column's sorted `(value,
key)` list; ties keep key order in both directions, `NULL` placement follows the dialect, and a
whole-table page, second order key, expression, folded text column, or inexact filter keeps the
sort. `SELECT DISTINCT col ... ORDER BY col` reads distinct index values; without `ORDER BY`, a
multi-column `DISTINCT`, or the key or vector column, it keeps the scan. The primary key may be the
second `ORDER BY` item; an integer key, non-key second item, or second `NULLS` clause keeps the
sort. A range on the ordering column starts the page at its first match; a comparison on another
column, `$or`, `$ne`, `$in`, `$exists`, a bool, or a wrong-type bound keeps the candidate path.
`EXPLAIN` reports `estimated_candidates` as a bound: smallest child for `$and`, sum for `$or`.

`UPDATE ... FROM` and `DELETE ... USING` match through an equality index: target- source equality
conjuncts bucket the source once, and each target row tests only its bucket while the exact
predicate guards every candidate. Without an equality pair the cartesian path fails fast above
1,000,000 target x source pairs with `54000`. `UPDATE ... FROM` is PostgreSQL and SQLite; `DELETE
... USING` is PostgreSQL-only.

Inline literals use a literal-free shape key plus values in order: `literal_shape()` scans once, and
`rebind_literals()` rebuilds the parsed tree per call, so a run of `INSERT ... VALUES` parses once.
A shape caches only when literal order and types agree with the text scan; folded, reordered, or
dropped literals, comments, quoted identifiers, dollar quotes, named parameters, and backslash
escapes keep the exact-text path. Bound parameters were already cached. A payload index is built
once a range needs it, and `build_payload_index()` or `CREATE INDEX` persists it to skip the build
on reopen.

Single-row `INSERT` and `UPDATE` stage through one owned write-batch path that validates, clones,
and type-checks public batches; the plan's zero vector is copied per row. WAL encoding uses cached
`struct` packing for small vectors and a compiled flat-JSON writer that falls back to `json.dumps`
for nesting, non-string keys, and non-finite floats, so the fast lane reproduces canonical bytes. A
repeated multi-row shape reads each row's parameter slice from one descriptor and still checks every
row before writing.

A single-table `SELECT` whose only predicate is `primary_key = <literal|param>` compiles once per
statement shape: replay reads the storage key, builds the row, and projects. Joins, CTEs, views,
aggregates, windows, `DISTINCT`, `ORDER BY`, composite keys, multi-conjunct predicates, and a
non-literal right side stay general; DDL or a moved column list drops the plan. The predicate is
re-checked only when the bound type differs from the declared key type; an exact type match makes
the storage key the predicate, while coercing forms (SQLite affinity, `id = 5` against a `TEXT` key)
still evaluate it. Literals key by value node, so one statement's literal plan never answers
another's. Tests: `tests/test_sql_point_read.py`; report:
`labs/reports/T368_SQL_COMPARATIVE_PASS2.md`.

A point `UPDATE` reuses that rule: `UPDATE t SET ... WHERE primary_key = <literal|param>` resolves
its row from the storage key and uses the exact match as predicate. The fast path needs an
unqualified reference, one equality, one primary-key column, and a literal or bound value whose
Python type is the declared key type; coercing values, floats, nulls, composite keys, qualified
references, and wider trees stay general. Experiments: `python -m experiments.sql_read_write_floor`
and `python -m experiments.sql_point_update`; reports: `labs/reports/T341_SQL_READ_WRITE_FLOOR.md`,
`labs/reports/T394_SQL_POINT_UPDATE.md`; tests: `tests/test_sql_point_update.py`.

A windowed exact count stays linear in its matches: `count(*) WHERE price BETWEEN ? AND ?` on a
prefixed table filters every entry in the value slice by storage-key prefix. A prefix window
covering the whole store cannot change a count, but deciding coverage needs the store's ordered key
list and a count must not touch it; the fix belongs in a key-sorted view inside `PayloadIndex`.

## Filter fidelity

The executor pushes a `WHERE` conjunct into the payload index as a JSON filter so a scan visits
fewer keys, and exact and count shortcuts read that filtered key set directly. These paths are sound
only while the JSON filter answers exactly what the SQL predicate answers, so translation stays
exact, not merely narrow:

| SQL | Filter |
| --- | --- |
| `x = 1` | `{"x": 1}` |
| `x <> 1` | `{"$and": [{"x": {"$ne": null}}, {"x": {"$ne": 1}}]}` |
| `x IN (1, null)` | `{"x": {"$in": [1]}}` |
| `x IS NULL` | `{"$or": [{"x": null}, {"x": {"$exists": false}}]}` |
| `x IS NOT NULL` | `{"x": {"$ne": null}}` |
| `x = null`, `x <> null` | no pushdown |

Two rules follow from SQL three-valued logic. A comparison with `NULL` matches nothing, so it is
never pushed. A payload that never carried a field reads as `NULL`, while filter equality needs the
field present, so `IS NULL` matches both present-null and absent shapes. Anything the translation
cannot express exactly returns no filter and the row path answers instead.

`python -m experiments.sql_path_fuzz` generates statements over a table with nulls, absent fields,
and duplicates, runs each with every shortcut on and on the plain row path, and reports
disagreements; `tests/test_sql_path_fuzz.py` runs a bounded version in CI.
