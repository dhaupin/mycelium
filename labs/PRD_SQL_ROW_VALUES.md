# PRD - SQL row values and set-returning function completion

**Version:** 0.2
**Status:** accepted and implemented (SL9a-SL9j shipped)
**Owner:** unassigned
**Updated:** 2026-12-20
**Related:** [PRD_SQL_LANES.md](./PRD_SQL_LANES.md) (SL9), [docs/SQL.md](../docs/SQL.md),
[docs/FORMAT.md](../docs/FORMAT.md), [labs/TASKS.md](./TASKS.md)

## Agent brief

- **Build:** transient row values (`ROW(...)`, field access, row comparison,
  `ROW_TO_JSON`), the two small FROM gaps that need no design (comma join with a
  table function, `json_each`), and target-list set-returning functions.
- **Start here:** SL9a, the two FROM gaps. They are mechanical and prove the
  table-function path before anything new is designed.
- **Do not:** add a composite *column* type. Row values never enter a snapshot,
  the WAL, the payload index, or a schema. Do not implement `LATERAL` here.
- **Done when:** each phase has corpus cases, a test file, and `EXPLAIN` output
  that shows a function source; `tests/test_format_freeze.py` is untouched and
  a test proves a row value cannot be stored.
- **Blocked by:** nothing for SL9a and SL9b. SL9d needs the projection contract
  change described below accepted first.
- **Read next:** [docs/SQL.md](../docs/SQL.md) table functions section,
  `mycelium_ext/adapters/sql/executor.py` (`_table_function_rows`,
  `_project_with`), `mycelium_ext/adapters/sql/planner.py`.

## Problem

PostgreSQL users write three things this engine cannot express, and they are
often mistaken for one missing feature:

```sql
SELECT ROW(1, 'a');                    -- 42883 function does not exist: row
SELECT ROW_TO_JSON(d) FROM documents d; -- 42883
SELECT generate_series(1, 3);           -- 42883 (works in FROM, not here)
```

The third line is the misleading one. `generate_series` **already works in
`FROM`**, so the gap is not "set-returning functions" but "a set-returning
function in the target list", which is a different semantic: it multiplies
rows. Reading the three together as one gap is how a parser ends up with a
half-supported composite type.

## What already exists

Measured against the PostgreSQL engine on 2026-12-20, not assumed:

| form | state |
| --- | --- |
| `FROM generate_series(1, 3)` | works; column `generate_series`; `AS g(n)` renames |
| `FROM unnest(ARRAY['a','b'])` | works |
| `FROM json_array_elements('[1,2,3]')` | works; column `value` |
| `FROM jsonb_object_keys('{...}')` | works |
| `FROM regexp_split_to_table('a,b', ',')` | works |
| `WHERE`, `count(*)`, `LIMIT` over a function source | works |
| `FROM f(...) JOIN t ON true` | works |
| `FROM (SELECT 1) s` derived table | works |
| `d.*` expansion | works |
| `FROM t, f(...)` comma join | works (T421); implicit cross join is shared grammar |
| `FROM t, LATERAL f(...)` and `JOIN LATERAL (SELECT ...) s` | works |
| correlated function args without `LATERAL` | works, where PostgreSQL requires the keyword |
| `SELECT generate_series(1, 3)` | **42883** |
| `ROW(1, 'a')` | **42883** |
| `ROW_TO_JSON(d)` | **42883** |
| `(1, 2) = (1, 2)` | **42601** |
| `(d).t` | **42601** |
| `FROM json_each('{...}')` | works (T421) |

`MAX_TABLE_FUNCTION_ROWS` is `1_000_000` and an oversized generator raises
`54000`. That cap and its error code are the precedent for every row-producing
feature in this PRD.

`generate_series` sits in `DOCUMENTED_MISSING` in
`tests/test_sql_function_coverage.py` because a plain *call* answers `42883`.
That entry is about the scalar call shape, not about `FROM`. Do not read it as
"the function is unimplemented".

## Decisions

### D1. A row value is a transient query value, never a column type

This is the decision that keeps the format safe. Row values exist only while a
statement runs: they are produced by `ROW(...)` or by naming a table, consumed
by comparison, field access, or `ROW_TO_JSON`, and discarded.

They are never written. No `MYCS3`/`MYCS4` section, no WAL frame, no payload
index posting, no `<database>.schema.json` column, no SQLite schema version
bump. A composite column type would touch every one of those plus Node parity,
for a feature whose whole value is expression-level.

Enforced, not documented: casting or assigning a row value raises `42804`, and
`tests/test_format_freeze.py` must keep passing without a digest update. If a
phase needs to change a frozen digest, the phase is wrong.

### D2. One representation, deliberately not a list

`RowValue` is a small immutable wrapper around a tuple, with `names` for the
field labels. It is **not** a `list`, because arrays are lists: making a row a
list would let `ARRAY[ROW(1,2)]`, `ARRAY_LENGTH`, `unnest`, and `ARRAY_AGG`
silently accept rows, and every one of those would then need a special case.

This mirrors the two value types that already work: `Interval` and `Temporal`
are `str` subclasses so they serialize without a new output path, while
`RowValue` is not serializable at all, which is the point.

### D3. Anonymous rows and table rows share one type

- `ROW(a, b)` is anonymous; fields are `f1`, `f2`, which is what
  `ROW_TO_JSON(ROW(1,2))` must produce.
- A table alias used as a value (`d`) is a row with the table's column names, so
  `(d).t` reads a field and `ROW_TO_JSON(d)` uses `{"id": ..., "t": ...}`.

Field access is `(expr).name`; the parenthesised form is required so `d.t`
keeps meaning "qualified column" exactly as it does today. T424 completed it
against any parenthesised column reference, not only a row constructor, so
`(d).t` reads a field of a table row and a scalar operand raises `42809`.
T426 added `(expr).*`: a row constructor expands to `f1`..`fn` and a
parenthesised table alias expands like `t.*`, both by rewriting in the
select-item parser, so the projection never sees a new node. `(1 + 1).f1` and
`(1 + 1).*` stop at parse time (`42601`) where PostgreSQL answers `42809`,
because a parenthesised expression is not retained as a node.

### D4. Row comparison is lexicographic and arity-checked

`(a, b) = (c, d)` compares element-wise, left to right, first difference wins,
for `=`, `<>`, `<`, `<=`, `>`, `>=`. Rules:

- unequal arity raises `42601`, never a silent partial compare;
- a NULL in a compared pair yields unknown, like scalar comparison, so `<>` on a
  row containing NULL is not true;
- `(a, b) IN ((1, 2), (3, 4))` desugars to an OR of row equalities, so the
  existing `IN` planner path keeps working.

`TupleExpr` already exists for `BETWEEN` and `IN` lists; this reuses it and adds
the comparison parse, which is why the syntax gap is small.

### D5. Target-list set-returning functions are their own task

An SRF in the target list is evaluated once per input row and the results are
expanded, so one input row can produce many output rows. The rules to match:

- multiple SRFs in one target list expand in lockstep; the longest wins and
  shorter results are padded with NULL;
- an SRF inside an aggregate is an error;
- SRFs are not allowed in `WHERE`, `GROUP BY`, `HAVING`, or `ORDER BY`;
- `LIMIT`/`OFFSET` count output rows, not input rows.

Why it is not folded into SL9b: it changes the projection contract from 1:1 to
1:N in `_project_with`, which every aggregate, window, and `DISTINCT` path
assumes. That is a real change with a real blast radius, and it deserves its own
PR with its own tests.

#### SL9d contract (accepted 2026-12-20)

1. An SRF in the target list is evaluated once per input row, after window
   functions and aggregation, so a window value repeats across the expansion.
2. Several SRFs in one target list expand in lockstep, following PostgreSQL's
   documented `ROWS FROM` rule: the longest result wins and shorter results pad
   with NULL, including a zero-row result. The input row disappears only when
   every SRF is empty, which is also the single-SRF case. Without a server to
   ask, the documented padding rule is the one to follow, not a guessed
   row-drop.
3. `LIMIT` and `OFFSET` count output rows. Expansion stops as soon as the limit
   is satisfied, so `LIMIT 5` over `generate_series(1, 1000000)` costs five
   rows.
4. Expanded output is capped at `MAX_TABLE_FUNCTION_ROWS` (1,000,000) with
   `54000`, the same cap and code as `FROM generate_series`.
5. SRF inside an aggregate raises `42803`; SRF in `WHERE`, `GROUP BY`,
   `HAVING`, or directly in `ORDER BY` raises `0A000`. An SRF beside an
   aggregate in the same target list raises `0A000` until PostgreSQL's exact
   rule is verified against a server, because this repository has no PostgreSQL
   to ask.
6. `DISTINCT` deduplicates the expanded rows. The `_distinct_stop` scan
   short-circuit counts input rows, so it is disabled whenever the target list
   holds an SRF.
7. PostgreSQL only, through the `Dialect.select_srf` field. MySQL and SQLite
   keep answering `42883`, and D8 already records the family as a deliberate
   non-goal there.
8. Added while implementing: multi-column SRFs (`json_each` and friends) stay in
   `FROM` and raise `0A000` in a target list, and an `ORDER BY` that names an
   expanded alias raises `0A000` because the sort runs on input rows. Both are
   documented in `docs/SQL.md`.

The implementation seam is one method, `_project_rows_raw`, that falls back to
the existing 1:1 path when no SRF is present. The dialect decision is the
`Dialect.select_srf` field, not a new executor branch. Four call sites project rows today
(the `_select_impl` main path and its inline DISTINCT loop, the
table-projection helper, and `_distinct_stop`), and the DISTINCT pair is where a
1:N change breaks silently.

### D6. `LATERAL` is supported; the divergence is that it is not required

Correction: this PRD first called `LATERAL` a non-goal on the assumption that
the source pipeline materialises each source once. Probing showed that
`JOIN LATERAL (SELECT ...) s` and `LATERAL` table functions both work, and after
T421 the comma forms do too. The real divergence runs the other way: a
PostgreSQL table function is always evaluated per outer row, so
`FROM t, f(t.n)` succeeds where PostgreSQL demands `LATERAL`. That is a
superset. Porting Mycelium SQL to PostgreSQL may need the keyword added, so it
is documented in `docs/SQL.md` and tracked as a follow-up rather than left
implicit. Rejecting the correlated form without the keyword would need scope
resolution in the parser, which is a larger change than the behaviour is worth.

### D7. Two FROM gaps need no design

- `FROM t, f(...)` — a comma join where the right item is a table function.
  Today the comma is a syntax error while `JOIN ... ON true` works, so the
  source machinery is already there.
- `FROM json_each('{...}')` — a table function returning `key`/`value`, the same
  shape as `jsonb_object_keys` and `json_array_elements`.

Both are mechanical and belong in the first phase precisely because they prove
the existing path without new semantics.

### D8. Dialect matrix: PostgreSQL only

`ROW(...)`, row comparison, `ROW_TO_JSON`, and target-list SRFs are PostgreSQL
only in this PRD. MySQL and SQLite have row values too, but only in comparisons,
and their lanes are closed; adding a partial row type to them would be worse
than the honest syntax error they raise today. Record the decision in
`sql/corpus/<dialect>/unsupported.json` so `experiments/sql_conformance.py`
reports it as a deliberate non-goal rather than an accident.

## Non-goals

`json_build_object`, `json_build_array`, and `json_agg` were listed here as a
separate decision. SL9c made it: they are part of the row-value surface because
`ROW_TO_JSON` needs the same serializer, and a row type without a way to emit it
is not usable. `json_agg` of a row is an array of objects, which is how
`SELECT json_agg(ROW_TO_JSON(d)) FROM d` works.

| item | reason |
| --- | --- |
| composite column types, `CREATE TYPE ... AS` | storage and format change; D1 |
| requiring `LATERAL` for correlated function args | needs parser scope resolution; D6 |
| `ROWS FROM (...)` | multi-function FROM form; lockstep target-list SRF covers the common case |
| SRFs in `WHERE`/`GROUP BY`/`ORDER BY` | PostgreSQL rejects them too |
| row values in MySQL/SQLite | closed lanes; D8 |


## Phases

| phase | content | gate |
| --- | --- | --- |
| SL9a | implicit cross join in the `FROM` list; `json_each`/`json_each_text`/`json_object_keys` (done, T421) | corpus case; no behaviour change elsewhere |
| SL9b | `ROW(...)`, `RowValue`, `(expr).field`, row comparison, row `IN` (done, T422; field access on table rows finished in T424) | corpus case; `42804` on storage; format freeze untouched |
| SL9c | `ROW_TO_JSON`, `json_build_object`/`json_build_array`, `json_agg`, table rows (done, T423) | corpus case; JSON output matches PostgreSQL |
| SL9d | target-list SRF with lockstep expansion (done, T425) | corpus case; aggregates/window/`DISTINCT` regression tests |
| SL9e | array element access, `ANY`/`ALL`, `\|\|` concat, `unnest(a, b)` (done, T434) | corpus case; three-valued-logic and slicing tests |
| SL9f | `x op ANY/ALL (SELECT ...)` quantified subquery (done, T435) | corpus case `postgres-any-subquery`; correlated, empty-set, and one-column tests |
| SL9g | partial `AND` pushdown with a `where_partial` plan field (done, T437) | corpus case `postgres-partial-pushdown`; order/limit and fuzz comparisons; `sql_partial_pushdown` receipt
| SL9h | `VALUES (...), (...)` as a query and as a `FROM` source, MySQL `VALUES ROW(...)` (done, T440) | corpus cases `postgres-values-rows`, `mysql-values-rows`, `sqlite-values-rows`; `tests/test_sql_values.py` |
| SL9i | `VALUES` as an expression: scalar subquery `SELECT (VALUES (1))` and row membership `(a, b) IN (VALUES (1, 2))` (done, T446-SQL-VM51H) | corpus cases `postgres-values-subquery`, `sqlite-values-subquery`; `tests/test_sql_values_subquery.py`; null-semantics and arity tests |
| SL9j | a multi-column subquery as a row value: `(a, b) = (SELECT x, y ...)`, `x op ANY\|ALL (SELECT ...)`, row `IS [NOT] NULL`, duplicate-key `row_to_json` (done, T461-SQL-978HA) | corpus case `postgres-row-subquery` plus the MySQL/SQLite `*-row-subquery-scalar-only` rejections; `tests/test_sql_row_subquery.py`; `Dialect.row_subquery` gate |
| SL9k | multiple-column assignment `UPDATE t SET (a, b) = <row>`, including `ON CONFLICT ... DO UPDATE` (done, T462-SQL-KGDAX) | corpus cases `postgres-row-assignment` and the MySQL/SQLite `*-row-assignment` rejections; `tests/test_sql_row_assignment.py`; `Dialect.row_assignment` gate |

SL9a was deliberately first, and it paid off: the "comma join with a table
function" gap turned out to be **no comma join at all** in `SELECT`. `FROM a, b`
had never parsed. The fix is four lines that mirror what `UPDATE ... FROM` and
`DELETE ... USING` already did.

## Proof

- corpus: one case per phase in `sql/corpus/postgres/corpus.json`, plus
  `unsupported.json` entries for MySQL and SQLite;
- tests: `tests/test_sql_row_values.py` (SL9b/SL9c/T424) and
  `tests/test_sql_table_functions.py` (SL9a/SL9d);
- `EXPLAIN` shows the function source for SL9a;
- `tests/test_format_freeze.py`, `docs/FORMAT.md`, and the SQLite schema version
  are unchanged by every phase — this is the D1 gate;
- full suite, three corpora, and shared conformance green.

## Open questions

1. **Answered: yes, shipped in SL9c (T423).** `ROW_TO_JSON` needed the same
   serializer, and a row type nobody can emit is not usable.
2. **Answered 2026-12-20: no opt-in switch.** Two reasons. First, there is
   nothing to protect: `SELECT generate_series(1, 3)` answers `42883` today, so
   turning the form on cannot change the meaning of an existing query, which is
   the whole purpose of a gate. The one opt-in switch in the SQL surface,
   `MYCELIUM_SQL_ALLOW_UNSAFE_FSYNC`, gates a durability guarantee that
   previously held; syntax is not that. Second, the risks a switch would cover
   are already bounded elsewhere: runaway expansion by the 1,000,000-row cap and
   `54000`, latency by stopping at `LIMIT`, and contract churn by one
   `_project_rows` seam. A switch would add a second code path to test and a
   portability gap for PostgreSQL SQL that uses the form.
3. **Answered: yes.** `SELECT (d) FROM d` and `SELECT d FROM d` both return the
   row, and T424 added `(d).t`. `(expr).*` stays out because it needs static
   field expansion and `d.*` covers the table case.
