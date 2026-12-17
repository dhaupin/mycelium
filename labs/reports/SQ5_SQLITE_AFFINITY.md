# SQ5 - SQLite dynamic affinity, query plans, and D1 batch

> **Update 2026-12-16:** SQ7 later makes D1 batches atomic, SQ8-SQ22 and T230
> complete the SQLite/D1 and shared SQL lanes, and T197 adds JSON1 operators,
> `WITHOUT ROWID`, `AUTOINCREMENT`, window functions, savepoints, DDL, and the
> 21-feature SQLite plan; source paths moved to `mycelium_ext/adapters/sql/`.
> Current corpora pass PostgreSQL 87/87, MySQL 85/85, and SQLite 55/55 (161
> steps). FTS, R-Tree, extensions, and the SQLite file format remain non-goals.
> See `docs/SQL.md` and `labs/TASKS.md`.

## Verdict

SQ5 passes. The SQLite dialect now applies SQLite type affinity, preserves the
declared column type across reopen, returns SQLite-shaped
`EXPLAIN QUERY PLAN` rows, covers `RETURNING`, and accepts D1 batch bodies.
The PostgreSQL and MySQL doors keep their strict coercion and their corpora
still pass.

The SQLite planned list is empty: 36 cases and 92 steps pass, 14 unsupported
features remain (6 `later`, 8 `never`).

## Dynamic affinity

`mycelium/sql/affinity.py` implements the SQLite affinity order:

1. `INT` in the declared type -> INTEGER
2. `CHAR`, `CLOB`, or `TEXT` -> TEXT
3. `BLOB` or no declared type -> BLOB
4. `REAL`, `FLOA`, or `DOUB` -> REAL
5. otherwise -> NUMERIC

INTEGER, REAL, and NUMERIC affinity convert text only when the whole value is
numeric. INTEGER and NUMERIC also collapse a lossless real to an integer.
Non-numeric text stays text, so `'abc'` inserted into an INTEGER column is
stored as text instead of raising. TEXT affinity converts numbers and booleans
to text. BLOB affinity leaves the value unchanged.

`Column.declared_type` preserves the original declaration, including
`VARCHAR(255)` and `DECIMAL(10,2)`. It is written to
`<database>.schema.json`; older schema files without the field still load.
`PRAGMA table_info` and `sqlite_master.sql` use the preserved declaration.

SQLite comparisons apply the column affinity to the other operand. Mixed
storage classes compare in SQLite order: NULL, numeric, text, blob. Ordered
range predicates are not pushed into the numeric payload index because a text
value can sort above every number; they fall back to an exact scan.

PostgreSQL and MySQL still use the strict shared coercion. Inserting `'abc'`
into an inferred integer column fails with `22P02` in both doors.

## EXPLAIN QUERY PLAN

`EXPLAIN QUERY PLAN` is parsed only by the SQLite dialect and returns the
SQLite columns `id`, `parent`, `notused`, and `detail`.

- a table scan returns `SCAN <table>`
- a constant select returns `SCAN CONSTANT ROW`
- an indexed vector order returns `SEARCH <table> USING INDEX <index>`

PostgreSQL and MySQL reject the form with a syntax error.

## D1 batch

`POST /query` and `POST /execute` accept a JSON array of statement objects as
well as one object. A batch is capped at 100 statements. Each entry accepts
`sql`, `params`, and `max_rows`; the response has one result page per entry.

Batch execution is sequential and is not atomic. A later failure can leave
earlier writes in place. The endpoint reports the failure with the normal D1
error envelope and does not claim transaction semantics.

## Evidence

```bash
python -m experiments.sql_corpus
# postgres corpus: 75/75 passed, 0 failed

python -m experiments.sql_corpus --dialect mysql
# mysql corpus: 15/15 passed, 0 failed

python -m experiments.sql_corpus --dialect sqlite
# sqlite corpus: 36/36 passed, 0 failed

python -m experiments.sqlite_corpus
# sqlite SQ0: 36 cases, 92 steps, 0 planned, 14 unsupported

python -m experiments.sqlite_http_receipt
# sqlite D1 HTTP: 8/8 passed, 0 failed

python -m pytest -q
```

Focused tests:

- `tests/test_sqlite_affinity.py` - affinity, comparisons, declared-type
  persistence, query plans, and PostgreSQL/MySQL strictness
- `tests/test_sqlite_http.py` - D1 batch pages, batch write/read, error shapes
- `tests/test_sqlite_corpus.py` - 36-case corpus and plan receipt

## Limits

- No `.sqlite` or `.sqlite3` file is read or written.
- `AUTOINCREMENT`, `WITHOUT ROWID`, JSON1 operators, window functions,
  savepoints, full `PRAGMA` parity, FTS, R-Tree, and extensions remained
  unsupported at SQ5.
- D1 batch had no atomicity guarantee at SQ5.
- The SQLite planner still uses the shared payload and vector indexes; it does
  not model SQLite B-tree indexes.
