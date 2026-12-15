# PRD - SQLite and D1 lane

**Version:** 0.1 draft
**Status:** active; SQ0 corpus, SQ1 dialect adapter, SQ2 DDL, SQ3 catalog, and SQ4 D1 HTTP are done, SQ5 is next
**Owner:** unassigned
**Updated:** 2026-12-12
**Related:** [PRD_COMPATIBILITY.md](PRD_COMPATIBILITY.md),
[PRD_ENGINE.md](PRD_ENGINE.md), [PRD_RUNTIMES.md](PRD_RUNTIMES.md),
[PRD_INDEX.md](PRD_INDEX.md), [TASKS.md](TASKS.md),
[DECISIONS.md](DECISIONS.md)

## Agent brief

- **Build:** a SQLite dialect adapter and a D1-style HTTP surface over the shared
  Mycelium SQL core.
- **Start here:** SQ5. SQ4 added D1-style `POST /query` and `POST /execute`
  endpoints in `mycelium/http_api.py`; the corpus still passes 33/33 and the
  D1 receipt is `labs/data/sqlite_http_receipt.json`. The next slice is dynamic
  affinity and the remaining planned features. The corpus, `planned.json`,
  `unsupported.json`, and receipts are committed; add a corpus case before
  implementing a planned feature.
- **Do not:** implement the SQLite file format, a second storage engine, FTS,
  extensions, or full `PRAGMA` parity. Do not block PostgreSQL or MySQL on this
  lane, and do not merge SQLite grammar into the MySQL adapter.
- **Done when:** the documented SQLite subset passes its corpus, the D1-style
  HTTP surface works, and embedded/local results match the native API.
- **Blocked by:** the shared SQL parser, catalog, and executor from
  [PRD_COMPATIBILITY.md](PRD_COMPATIBILITY.md). The C7b gate is closed.
- **Read next:** `PRD_COMPATIBILITY.md`, `PRD_INDEX.md`, `TASKS.md`.

## Problem

SQLite is the default embedded database, and Cloudflare D1 exposes a SQLite
dialect over HTTP. Users will expect a SQLite-shaped door. But SQLite has its own
semantics: dynamic typing, `rowid`, `sqlite_master`, `PRAGMA`, `ON CONFLICT`,
`AUTOINCREMENT`, and a file format that is not Mycelium's.

If we mix SQLite into the PostgreSQL lane, we will stall the Postgres wire work
and blur the compatibility claim. This lane keeps the concern separate.

## Goals

- Accept a documented SQLite SQL subset.
- Provide a D1-style HTTP query surface.
- Work in embedded/local and serverless read modes.
- Reuse the shared parser, planner, catalog, and executor.
- Be honest about unsupported SQLite features.

## Non-goals

- Reading or writing `.sqlite` / `.sqlite3` files.
- A SQLite B-tree implementation.
- Full `PRAGMA` parity.
- FTS3/FTS4/FTS5, R-Tree, JSON1 extensions, or loadable extensions.
- `ATTACH DATABASE`, triggers, views, or virtual tables in v1.
- A separate SQL engine.
- Claiming "SQLite compatible" beyond the documented corpus.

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

### Later

- Dynamic type affinity and coercion.
- `AUTOINCREMENT`.
- `WITHOUT ROWID`.
- JSON1 path operators.
- `EXPLAIN QUERY PLAN`.
- D1 batch and transaction semantics.

### Never

- SQLite file-format compatibility.
- Arbitrary SQLite extensions.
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
| SQ0 | Collect SQLite/D1 corpus and unsupported list | shared SQL core | done: corpus grew through SQ4 to 33 cases and 78 steps, 3 remaining planned features, 15 unsupported features, plan receipt |
| SQ1 | Dialect adapter for L0 `SELECT` | SQ0, C1 | done: 21/21 corpus pass, SQLite upserts, `CASE`, `typeof`; receipt `labs/data/sql_corpus_sqlite_receipt.json` |
| SQ2 | DDL and remaining writes | SQ1, C2 | done: `CREATE TABLE [IF NOT EXISTS]`, `DROP TABLE [IF EXISTS]`, declared `NOT NULL`, durable `<database>.schema.json`; 26/26 corpus pass; `tests/test_sqlite_ddl.py` |
| SQ3 | `sqlite_master`, `rowid`, small `PRAGMA` set | SQ2 | done: `sqlite_master`/`sqlite_schema`, `rowid`, `last_insert_rowid()`, `changes()`, `PRAGMA table_info|index_list|database_list`; 33/33 corpus pass; `tests/test_sqlite_sq3.py` |
| SQ4 | D1-style HTTP endpoints | SQ3 | done: `/query` and `/execute` with D1 envelope, `meta.changes`/`last_row_id`/`changed_db`, SQLite-only grammar, scoped writes, batch/transaction rejection; `tests/test_sqlite_http.py`; receipt `labs/data/sqlite_http_receipt.json` |
| SQ5 | Dynamic affinity and later features | SQ4 | next: corpus cases for remaining planned features |

## Acceptance evidence

- A committed corpus of SQLite/D1 queries passes.
- Unsupported queries fail with a clear error and a documented reason.
- `sqlite_master` returns the expected tables and indexes.
- `rowid` behavior matches the documented subset.
- D1-style HTTP works against a local snapshot.
- The D1 receipt reports 7/7 endpoint checks.
- Embedded and server results match the native API.
- No `.sqlite` file is read or written.

## Risks

| Risk | Mitigation |
| --- | --- |
| SQLite semantics leak into Postgres lane | dialect adapter boundary |
| Users expect file compatibility | state "dialect and API, not file format" everywhere |
| Dynamic typing complicates the planner | start with declared types; add affinity later |
| D1 behavior differs from local | shared executor and conformance corpus |
| Scope grows into extensions | explicit non-goals and corpus gate |

## Open questions

1. Is D1 compatibility required for the first SQLite release, or is local first?
2. Do we support `rowid` only for single-column primary keys?
3. Which `PRAGMA` statements are in the promised subset?
4. Do we expose a SQLite-like embedded API, or only SQL text?
5. ~~Is `ON CONFLICT` enough, or is `INSERT OR REPLACE` required?~~ Resolved:
   both are supported; `INSERT OR IGNORE` is also mapped.
6. Do we need dynamic type affinity in v1?
7. ~~Which D1 HTTP response shape do we match?~~ Resolved: the D1 envelope
   `{success, errors, messages, result}` with per-page `results` and `meta`;
   Mycelium's text keys make `last_row_id` a string.

## Handoff

- C7b (MySQL wire hardening), SQ0, SQ1, SQ2, SQ3, and SQ4 are closed. SQ5 is
  next.
- Do not add SQLite syntax to the PostgreSQL or MySQL dialect adapters. The
  SQLite-only `INSERT OR ...`, `ON CONFLICT`, `CREATE TABLE`, and `DROP TABLE`
  forms live behind the `sqlite` dialect.
- Update `PRD_COMPATIBILITY.md` only if the shared core changes.
- `TASKS.md` records SQ4. Keep the sequence: MySQL wire first, SQLite second.
  Do not start SQ5 features that are still planned without a corpus case.
