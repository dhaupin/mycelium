# PRD - SQLite and D1 lane

**Version:** 0.5
**Status:** active; SQ0-SQ22 done; 70/70 corpus passes; no active SQLite gate
**Owner:** unassigned
**Updated:** 2026-12-17
**Related:** [PRD_COMPATIBILITY.md](PRD_COMPATIBILITY.md),
[PRD_ENGINE.md](PRD_ENGINE.md), [PRD_RUNTIMES.md](PRD_RUNTIMES.md),
[PRD_INDEX.md](PRD_INDEX.md), [TASKS.md](TASKS.md),
[DECISIONS.md](DECISIONS.md)

## Agent brief

- **Build:** a first-class SQLite dialect adapter, an in-process
  `sql.embedded` connector, and a D1-style HTTP surface over the shared
  Mycelium SQL core, alongside PostgreSQL and MySQL.
- **Start here:** SQ13-SQ22 are done. No SQLite gate is active; the remaining
  file-format and extension items are non-goals. T232/T233 add shared scalar
  and edge parity that also covers the SQLite dialect, and T241 adds
  `group_concat`; see [PRD_COMPATIBILITY.md](PRD_COMPATIBILITY.md). Read
  [PRD_SQLITE_PRAGMAS.md](PRD_SQLITE_PRAGMAS.md) before changing PRAGMA or
  foreign-key behavior. Add a corpus case before extending the subset, and keep
  the non-goal list honest. Composite primary/foreign keys use a structured
  storage key; table and column renames migrate storage keys and payloads; a
  `.sqlite` file bridge is a separate connector decision.
- **Do not:** implement the SQLite file format, a second storage engine,
  FTS/R-Tree, loadable extensions, or a virtual-table ABI. Do not claim full
  `PRAGMA` or file-format parity. Do not merge SQLite grammar into the MySQL or
  PostgreSQL adapters.
- **Done when:** the SQLite corpus passes, the D1-style HTTP surface works,
  embedded/local results match the native API, and PostgreSQL and MySQL corpora
  stay green in the same CI pipeline.
- **Blocked by:** the shared SQL parser, catalog, and executor from
  [PRD_COMPATIBILITY.md](PRD_COMPATIBILITY.md). The C7b gate is closed.
- **Read next:** `PRD_COMPATIBILITY.md`, `PRD_INDEX.md`, `TASKS.md`.

## Problem

SQLite is the default embedded database, and Cloudflare D1 exposes a SQLite
dialect over HTTP. Users will expect a SQLite-shaped door. But SQLite has its own
semantics: dynamic typing, `rowid`, `sqlite_master`, `PRAGMA`, `ON CONFLICT`,
`AUTOINCREMENT`, and a file format that is not Mycelium's.

SQLite is now an active dialect lane in the same development and CI pipeline as
PostgreSQL and MySQL. The shared engine and dialect adapters keep semantics
separate, so all three corpora run together without forking the storage layer.
SQ10 adds `sql.embedded` so local users get the SQLite dialect without running
D1 HTTP.

## Goals

- Accept a documented SQLite SQL subset.
- Provide a D1-style HTTP query surface with atomic batches.
- Provide an in-process `sql.embedded` connector for embedded/local SQL.
- Work in embedded/local and serverless read modes.
- Reuse the shared parser, planner, catalog, and executor.
- Run the PostgreSQL, MySQL, and SQLite corpora in the same CI pipeline.
- Be honest about SQLite non-goals.

## Non-goals

- Reading or writing `.sqlite` / `.sqlite3` files.
- A SQLite B-tree implementation or a second storage engine.
- Full `PRAGMA` parity; the documented read/write set is the contract.
- FTS3/FTS4/FTS5, R-Tree, loadable extensions, or a virtual-table ABI. JSON1
  operators and the documented JSON functions are supported.
- Claiming "SQLite compatible" beyond the documented corpus.
- A separate SQL engine or a forked SQLite grammar.

## Scope

### First slice

- `CREATE TABLE` with a primary key and typed columns.
- `INSERT`, `SELECT`, `UPDATE`, `DELETE`.
- `WHERE`, `ORDER BY`, `LIMIT`, parameters.
- `ON CONFLICT` for primary-key upsert.
- `sqlite_master` as a read-only catalog view.
- `rowid` as an alias for the primary key where the table has one.
- A small `PRAGMA` set: `table_info`, `index_list`, `database_list`.
- D1-style `POST /query` and `POST /execute` HTTP endpoints.

### Done in SQ5

- Dynamic type affinity and coercion.
- `EXPLAIN QUERY PLAN`.
- D1 batch execution up to 100 statements (SQ7 later adds atomicity).
- `RETURNING` corpus coverage.

### Done in SQ6

- JSON1 `->` and `->>` operators plus the documented JSON functions.
- `WITHOUT ROWID`.
- `AUTOINCREMENT` for an integer primary key.
- Window functions and aggregate `FILTER`.
- SQLite savepoints.
- `CREATE INDEX`, `ALTER TABLE ADD COLUMN`, and the documented read-only
  `PRAGMA` set (`table_xinfo`, `foreign_keys`, `journal_mode`, `synchronous`,
  `user_version`, `schema_version`, `application_id`, `page_size`,
  `page_count`, `freelist_count`, `encoding`, `integrity_check`, and
  `compile_options`).

### Done in SQ7

- D1 JSON array batches execute in one transaction.
- Any failure rolls back every statement in the batch.
- Later statements see earlier writes.
- DDL is rejected in a batch and remains single-statement only.

### Done in SQ8

- Read-only `CREATE VIEW` / `DROP VIEW` with optional column aliases.
- Nested views, `sqlite_master` rows, and durable schema sidecar storage.
- Circular views fail closed; a view is never a write target.
- `CREATE TEMP VIEW` stays in memory.

### Done in SQ9

- Single-statement `BEFORE` / `AFTER` triggers for `INSERT`, `UPDATE`, and
  `DELETE`.
- `WHEN` predicates and `NEW` / `OLD` row references.
- `DROP TRIGGER`, `sqlite_master` rows, durable schema storage, and
  self-recursion suppression.

### Done in SQ10

- `sql.embedded` is an in-process SQLite-dialect connector.
- It opens a `MyceliumDB`, builds the shared `Catalog` and `Engine`, and exposes
  `execute`, `query`, `begin`, `commit`, `rollback`, and `transaction()`.
- It uses the same schema, views, triggers, transactions, and one-writer lock as
  every other Mycelium path, with no HTTP server and no SQLite file format.
- `sqlite` now aliases `sql.embedded`; `d1` remains the HTTP surface.

### Done in SQ11

- `ATTACH DATABASE` opens another Mycelium snapshot under a schema name;
  `DETACH DATABASE` releases it. SQ11 started read-only; SQ19 adds attached DML
  and DDL.
- Schema-qualified `SELECT`, joins, `sqlite_master`, `PRAGMA table_info`, and
  `PRAGMA database_list` work across the main and attached snapshots.
- Attached writes are rejected inside a transaction, attached views and
  triggers fail closed with `0A000`, and a statement may touch only one
  database.
- The path must be a Mycelium snapshot. `.sqlite` / `.sqlite3` paths and the
  primary database path are rejected; D1 and HTTP query endpoints reject
  `ATTACH`.

### Done in SQ12

- Durable write-side `PRAGMA` setters for `user_version`, `application_id`, and
  `journal_mode`; connection-local `synchronous` and `foreign_keys`.
- Persisted values live in `<database>.pragma.json`; setters validate inputs and
  reject read-only stores, transactions, and attached schemas.
- The SQ13-SQ16 follow-up makes `journal_mode`, `synchronous`, and
  `foreign_keys` functional; see [PRD_SQLITE_PRAGMAS.md](PRD_SQLITE_PRAGMAS.md).

### Done in SQ13-SQ16

- `synchronous` maps to `store.fsync`. `OFF` requires the unsafe opt-in;
  `NORMAL` is conservative because Mycelium has one durability switch.
- `journal_mode` selects WAL append/replay or snapshot-on-write and controls
  whether `<database>.wal` is removed or left as a zero-byte marker.
- Foreign-key DDL is parsed and persisted. `foreign_key_list` and
  `foreign_key_check` are implemented. `INSERT`, `UPDATE`, and `DELETE` enforce
  single-column foreign keys with `NO ACTION`, `RESTRICT`, `CASCADE`, `SET NULL`,
  and `SET DEFAULT`; SQ20 adds composite keys.
- Schema version 2 stores multiple tables in one snapshot using per-table key
  prefixes; version 3 adds `key_columns` for composite keys. Existing
  `documents` keys stay unprefixed; vectorless relational tables are allowed;
  v1/v2 schemas load.

### Active build

None. SQ0-SQ22 are complete; the remaining items are non-goals or explicit
follow-ups in [PRD_SQLITE_PRAGMAS.md](PRD_SQLITE_PRAGMAS.md). SQLite
file-format and rollback-journal parity remain non-goals for this dialect
lane.

### Never

- SQLite file-format compatibility.
- FTS3/FTS4/FTS5, R-Tree, or virtual-table modules.
- Loadable extensions or arbitrary native code.
- A second storage engine.

## Design

```text
SQLite SQL
   |
   v
SQLite dialect adapter (shared SQL parser + SQLite semantics)
   |
   v
shared logical plan
   |
   v
Mycelium planner + core
   |
   v
KV, filters, vector search, snapshot
```

- The dialect adapter owns SQLite grammar quirks and type affinity.
- The catalog maps `sqlite_master` to Mycelium tables and indexes.
- `rowid` maps to the primary key when available; otherwise fail clearly.
- D1 HTTP is a protocol adapter over the same executor.
- The file format remains Mycelium snapshots. A `.sqlite` file is not accepted.

## Work breakdown

| ID | Task | Depends on | Evidence |
| --- | --- | --- | --- |
| SQ0 | Collect SQLite/D1 corpus and unsupported list | shared SQL core | done: corpus grew through SQ22; T230 adds set operations, recursive CTEs, and `INSERT ... SELECT`, and T241 adds `group_concat`; current corpus has 70 cases and 202 steps; plan carries 0 planned features, 22 implemented features, and 10 unsupported items; receipt `labs/data/sqlite_corpus_plan.json` |
| SQ1 | Dialect adapter for L0 `SELECT` | SQ0, C1 | done: 21/21 corpus pass, SQLite upserts, `CASE`, `typeof`; receipt `labs/data/sql_corpus_sqlite_receipt.json` |
| SQ2 | DDL and remaining writes | SQ1, C2 | done: `CREATE TABLE [IF NOT EXISTS]`, `DROP TABLE [IF EXISTS]`, declared `NOT NULL`, durable `<database>.schema.json`; 26/26 corpus pass; `tests/test_sqlite_ddl.py` |
| SQ3 | `sqlite_master`, `rowid`, small `PRAGMA` set | SQ2 | done: `sqlite_master`/`sqlite_schema`, `rowid`, `last_insert_rowid()`, `changes()`, `PRAGMA table_info|index_list|database_list`; 33/33 corpus pass; `tests/test_sqlite_sq3.py` |
| SQ4 | D1-style HTTP endpoints | SQ3 | done: `/query` and `/execute` with D1 envelope, `meta.changes`/`last_row_id`/`changed_db`, SQLite-only grammar, scoped writes, single-statement DDL, transaction-statement rejection; `tests/test_sqlite_http.py`; receipt `labs/data/sqlite_http_receipt.json` |
| SQ5 | Dynamic affinity and later features | SQ4 | done: INTEGER/REAL/TEXT/BLOB/NUMERIC affinity, declared-type persistence, affinity-aware comparisons, SQLite `EXPLAIN QUERY PLAN`, D1 batch up to 100 statements, `RETURNING` corpus; 36/36 corpus pass at SQ5; D1 receipt 8/8 at SQ5 and 11/11 after SQ7; `tests/test_sqlite_affinity.py`, `tests/test_sqlite_http.py`; report `labs/reports/SQ5_SQLITE_AFFINITY.md` |
| SQ6 | Grammar completion | SQ5, C8 | done: JSON1 operators/functions, `WITHOUT ROWID`, `AUTOINCREMENT`, window functions, savepoints, `CREATE INDEX`, `ALTER TABLE ADD COLUMN`, documented read-only `PRAGMA` set; corpus pass at SQ6; `tests/test_sql_completion.py` |
| SQ7 | D1 batch transactions | SQ4, SQ6 | done: one transaction per batch, rollback on failure, read-your-writes, DDL rejected in batches; `tests/test_sqlite_http.py`; D1 receipt 11/11; report `labs/reports/SQ7_D1_TRANSACTIONS.md` |
| SQ8 | Views | SQ7 | done: read-only `CREATE VIEW` / `DROP VIEW`, optional column aliases, nested views, `sqlite_master` rows, durable schema storage, circular-view guard; `tests/test_sqlite_views.py`; report `labs/reports/SQ8_SQLITE_VIEWS.md` |
| SQ9 | Triggers | SQ8 | done: single-statement `BEFORE` / `AFTER` `INSERT`/`UPDATE`/`DELETE` triggers, `WHEN`, `NEW`/`OLD`, `DROP TRIGGER`, `sqlite_master` rows, durable storage, self-recursion suppression; `tests/test_sqlite_triggers.py`; report `labs/reports/SQ9_SQLITE_TRIGGERS.md` |
| SQ10 | In-process embedded connector | SQ9 | done: `sql.embedded` over `MyceliumDB` + `Catalog` + `Engine`; `execute`/`query`, explicit transactions, context-managed close, read-only mode, one-writer lock, no HTTP, no SQLite file format; `tests/test_sql_embedded.py`; report `labs/reports/SQ10_SQL_EMBEDDED.md` |
| SQ11 | `ATTACH DATABASE` | SQ10 | done: read-only attached Mycelium snapshots, schema-qualified reads and joins, `DETACH`, attached `sqlite_master`/`PRAGMA`; SQ19 extends attached snapshots to writable DML/DDL; `tests/test_sqlite_attach.py`; report `labs/reports/SQ11_ATTACH_DATABASE.md` |
| SQ12 | Documented `PRAGMA` setters | SQ11 | done: persisted `user_version`, `application_id`, and `journal_mode` in `<database>.pragma.json`; connection-local `synchronous` and `foreign_keys`; validation, read-only/transaction/attached rejection; `tests/test_sqlite_pragmas.py`; report `labs/reports/SQ12_PRAGMA_SETTERS.md` |
| SQ13 | `synchronous` fsync policy | SQ12 | done: 0/1/2/3 map to `store.fsync`, `OFF` requires the unsafe opt-in, `NORMAL` is conservative; `tests/test_sqlite_pragmas.py` |
| SQ14 | `journal_mode` storage policy | SQ13 | done: WAL append/replay versus snapshot-on-write; `delete`/`memory`/`off` remove the WAL, `truncate`/`persist` leave a zero-byte marker; persisted and reapplied; `tests/test_sqlite_pragmas.py` |
| SQ15 | Foreign-key parsing and enforcement | SQ14 | done: `REFERENCES` and `FOREIGN KEY`, schema persistence, self/cross-table checks, actions, `foreign_key_list`, `foreign_key_check`; `tests/test_sqlite_foreign_keys.py` |
| SQ16 | Multi-table relational storage | SQ15 | done: schema v2 table list, per-table key prefixes, vectorless tables, v1 compatibility; `tests/test_sqlite_ddl.py`, `tests/test_sqlite_foreign_keys.py` |
| SQ17 | `ON UPDATE` actions and literal column defaults | SQ16 | done: parent primary-key updates, `CASCADE`/`SET NULL`/`SET DEFAULT`, literal defaults, duplicate-key rejection; `tests/test_sqlite_foreign_keys.py` |
| SQ18 | Deferred foreign-key constraints | SQ17 | done: `DEFERRABLE INITIALLY DEFERRED/IMMEDIATE`, commit-time validation, rollback on violation; `tests/test_sqlite_foreign_keys.py` |
| SQ19 | Writable attached databases | SQ18 | done: attached DML and DDL, schema persistence, transaction rejection, fail-closed views/triggers; `tests/test_sqlite_attach.py` |
| SQ20 | Composite primary and foreign keys | SQ19 | done: `PRIMARY KEY (a, b)` and `FOREIGN KEY (a, b)`, typed structured storage keys, schema v3 `key_columns` with v1/v2 read compatibility, composite `ON DELETE`/`ON UPDATE` actions, `foreign_key_list` sequence rows; `tests/test_sqlite_composite_keys.py` |
| SQ21 | REPLACE parent actions | SQ20 | done: `INSERT OR REPLACE` and `REPLACE INTO` run parent-side `ON DELETE` actions before reinserting; `legacy_alter_table` reads/writes as a connection-local setting; `tests/test_sqlite_foreign_keys.py`; report `labs/reports/SQ21_REPLACE_FK.md` |
| SQ22 | Table and column rename, recursive triggers | SQ21 | done: `ALTER TABLE ... RENAME TO` and `RENAME COLUMN` migrate storage keys and payloads, rewrite view/trigger SQL, and update foreign-key parents; `PRAGMA recursive_triggers` defaults to 0 and toggles re-entry; `tests/test_sqlite_rename.py`, `tests/test_sqlite_recursive_triggers.py`; report `labs/reports/SQ22_RENAME.md` |

## Acceptance evidence

- A committed corpus of SQLite/D1 queries passes.
- Unsupported queries fail with a clear error and a documented reason.
- `sqlite_master` returns the expected tables and indexes.
- `rowid` behavior matches the documented subset.
- D1-style HTTP works against a local snapshot.
- The D1 receipt reports 16/16 endpoint checks, including atomic rollback,
  batch DDL rejection, and multi-table foreign keys.
- The D1-style HTTP surface enforces multi-table foreign keys in single
  statements and atomic batches, rolls back a failed batch, cascades parent
  deletes, and keeps `PRAGMA foreign_key_check` clean.
- Embedded and server results match the native API.
- `ATTACH DATABASE` reads and writes another Mycelium snapshot, rejects
  `.sqlite` paths and invalid snapshots, and refuses attached writes inside a
  transaction.
- The documented `PRAGMA` setters persist across a reopen and reject invalid
  values, read-only stores, transactions, and attached schemas.
- `synchronous` changes `store.fsync`; `journal_mode` changes the WAL/snapshot
  policy and the on-disk WAL marker.
- Foreign keys are enforced on `INSERT`, `UPDATE`, and `DELETE`; `ON UPDATE`
  actions, deferred commit checks, literal defaults, and composite
  parent/child keys pass; non-primary-key targets fail closed.
- Composite primary keys use a typed structured storage key, not concatenated
  text; `PRIMARY KEY (a, b)` rows round-trip through insert, update, delete,
  reopen, and cascade.
- Multiple tables share one snapshot with isolated key prefixes; schema v1 and
  v2 files still load, and a missing `key_columns` list means a single key.
- PostgreSQL, MySQL, and SQLite corpora run together in CI.
- No `.sqlite` file is read or written.

## Risks

| Risk | Mitigation |
| --- | --- |
| SQLite semantics leak into Postgres lane | dialect adapter boundary |
| Users expect file compatibility | state "dialect and API, not file format" everywhere |
| Dynamic typing complicates the planner | declared types plus SQ5 affinity; exact-scan fallback for mixed storage classes |
| D1 behavior differs from local | shared executor and conformance corpus |
| Scope grows into extensions | explicit non-goals and corpus gate |
| Multi-table prefixes leak into user keys | reserve `\x1f` and reject it in the unprefixed table |
| FK enforcement changes existing data | enforcement is opt-in per connection; `foreign_key_check` reports orphans without writing |

## Open questions

1. ~~Is D1 compatibility required for the first SQLite release, or is local
   first?~~ Resolved: both shipped; D1 HTTP and `sql.embedded` are live.
2. ~~Do we support `rowid` only for single-column primary keys?~~ Resolved:
   `rowid` displays the first primary-key component for a composite key. It is
   a display alias, not a second hidden rowid.
3. ~~Which `PRAGMA` statements are in the promised subset?~~ Resolved: the
   documented read set plus the five SQ12 setters; full parity is a non-goal.
   SQ13-SQ16 give `journal_mode`, `synchronous`, and `foreign_keys` real
   behavior; SQ17-SQ20 add deferred and composite foreign keys plus
   `ON UPDATE` actions; SQ21 adds REPLACE parent actions and
   `legacy_alter_table`; SQ22 adds table/column rename and
   `recursive_triggers`.
4. ~~Do we expose a SQLite-like embedded API, or only SQL text?~~ Resolved:
   `sql.embedded` exposes SQL text in process; no separate SQLite-like native
   API is planned.
5. ~~Is `ON CONFLICT` enough, or is `INSERT OR REPLACE` required?~~ Resolved:
   both are supported; `INSERT OR IGNORE` is also mapped.
6. ~~Do we need dynamic type affinity in v1?~~ Resolved: yes; SQ5 implements
   the SQLite affinity rules and preserves declared types.
7. ~~Which D1 HTTP response shape do we match?~~ Resolved: the D1 envelope
   `{success, errors, messages, result}` with per-page `results` and `meta`;
   Mycelium's text keys make `last_row_id` a string.

## Handoff

- C7b (MySQL wire hardening) and SQ0-SQ22 are closed. No SQLite roadmap item is
  active; the remaining file-format/extension items are non-goals.
- Schema migration is now shared. PostgreSQL and MySQL already accept
  `ALTER TABLE ... RENAME`; T220 adds corpus and docs for that path and adds
  shared `DROP INDEX` and `ALTER TABLE ... DROP COLUMN`. SQLite keeps the same
  behavior and corpus coverage.
- Do not add SQLite syntax to the PostgreSQL or MySQL dialect adapters. The
  `INSERT OR ...` forms, composite `PRIMARY KEY (a, b)`, and composite
  `FOREIGN KEY (a, b)` forms live behind the `sqlite` dialect; shared DDL and
  upsert behavior stays behind the dialect adapters.
- Composite keys use `\x1e` plus a compact typed JSON array; do not replace it
  with a delimiter-joined string. Existing single-key storage keys must stay
  byte-identical.
- Update `PRD_COMPATIBILITY.md` only if the shared core changes.
- `TASKS.md` records T203 (SQ12), the SQ17-SQ22 semantics pass, and T210
  (D1/HTTP multi-table foreign keys). Keep PostgreSQL, MySQL, and SQLite corpora
  green together; SQLite is no longer a second-stage lane. Do not add a SQLite
  feature without a corpus case and an unsupported-list decision.
