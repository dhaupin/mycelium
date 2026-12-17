# T180 - SQL joins, subqueries, and CTEs

> **Update 2026-12-16:** T230 later adds `WITH RECURSIVE`,
> `UNION`/`INTERSECT`/`EXCEPT`, `INSERT ... SELECT`, and read-only views in all
> three dialects; T197 adds window functions, DDL, and `RETURNING`; T231 adds
> a hash-bucket path for equi-joins and simple join counts plus
> qualified-column resolution across joins and CTEs. Source paths moved to
> `mycelium_ext/adapters/sql/`. The no-hash-join limits below are the T180
> snapshot; see `docs/SQL.md`.


Status: done.

## Scope

C4 of `labs/PRD_COMPATIBILITY.md`. The read slice now executes:

- inner, left, right, full, cross, self, and `USING` joins;
- table aliases, qualified columns, `alias.*`, and derived tables;
- non-recursive `WITH` CTEs, including multiple CTEs and column aliases;
- scalar subqueries, `IN (SELECT ...)`, `EXISTS`, `NOT EXISTS`, and
  correlated outer-row references.

Writes stay single-table on the primary collection. A catalog table may carry
a read-only database handle, so a join can read a second collection.

## Contract

`mycelium/sql/parser.py` adds `TableRef`, `SubqueryRef`, `Join`, `CTE`,
`SubqueryExpr`, `Exists`, and `Star(qualifier)`. `SelectStatement` carries
`from_item` and `ctes`.

`mycelium/sql/executor.py` builds relation rows with qualified keys, merges
them through a bounded nested loop, and materializes CTEs and derived tables.
Unqualified duplicate names fail with `42702`; missing relations fail with
`42P01`; scalar subqueries with more than one row fail with `21000`; a
recursive CTE is a parser error; a join above 1,000,000 estimated pairs fails
with `54000`.

`EXPLAIN` reports `nested_loop` for joins and includes the relation tree.
`Engine.describe()` infers join, CTE, and derived-table columns without
executing the query, so pgwire prepared statements keep working.

## Evidence

```bash
python -m experiments.sql_corpus
# postgres corpus: 59/59 passed, 0 failed

python -m pytest -q tests/test_sql_c4.py tests/test_sql_corpus.py
# 14 passed

python -m pytest -q
# 1026 passed, 22 warnings
```

The committed corpus is `sql/corpus/postgres/corpus.json`; the receipt is
`labs/data/sql_corpus_receipt.json` with corpus SHA-256
`1d16349a22c1a3ad...`. It now carries a second `tenants` table and cases for
inner/left/right/full/cross/self/`USING` joins, derived tables, scalar and
correlated subqueries, `IN`/`EXISTS` subqueries, CTE basics, CTE column
aliases, multi-CTE scope, `EXPLAIN` joins, ambiguity, missing relations,
recursive CTE rejection, CTE column-count errors, scalar-row cardinality,
missing `ON`/`USING`, and secondary-collection writes.

## Limits

- At T180, joins were nested loops and materialized in memory. There was no
  hash join and no index-aware join planning yet; T231 adds the hash-bucket
  equi-join path.
- At T180, `LATERAL`, `NATURAL`, `UNION`, recursive CTEs, window functions,
  DDL, and `RETURNING` were unsupported; T197 adds DDL, window functions,
  JSON1, and `RETURNING`, and T230 adds set operations and recursive CTEs.
  `LATERAL` and `NATURAL` joins remain out of scope.
- `IN`/`NOT IN` use the existing simple predicate rules rather than full SQL
  three-valued logic for `NULL`.
- Only the primary collection is writable. Secondary catalog tables are
  read-only.
- The 1,000,000-pair guard is a safety stop, not a scale claim.

## Files

- `mycelium/sql/parser.py`
- `mycelium/sql/executor.py`
- `mycelium/sql/catalog.py`
- `experiments/sql_corpus.py`
- `sql/corpus/postgres/corpus.json`
- `labs/data/sql_corpus_receipt.json`
- `tests/test_sql_c4.py`
- `tests/test_sql_corpus.py`
- `tests/test_sql_engine.py`
- `tests/test_sql_pgwire.py`
- `docs/SQL.md`
- `labs/PRD_COMPATIBILITY.md`
- `labs/PRD_INDEX.md`
- `labs/TASKS.md`
- `AGENTS.md`
- `CHANGELOG.md`
