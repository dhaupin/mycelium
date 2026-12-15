# PRD - SQLite and D1 lane

**Version:** 0.1 draft
**Status:** next after the MySQL wire gate; not started
**Owner:** unassigned
**Updated:** 2026-12-12
**Related:** [PRD_COMPATIBILITY.md](PRD_COMPATIBILITY.md),
[PRD_ENGINE.md](PRD_ENGINE.md), [PRD_RUNTIMES.md](PRD_RUNTIMES.md),
[PRD_INDEX.md](PRD_INDEX.md), [TASKS.md](TASKS.md),
[DECISIONS.md](DECISIONS.md)

## Agent brief

- **Build:** a SQLite dialect adapter and a D1-style HTTP surface over the shared
  Mycelium SQL core.
- **Start here:** after the C7b MySQL wire gate is reviewed. The first task is
  SQ0: collect the SQLite/D1 query corpus and the unsupported-feature list.
  Do not start SQ1 before the corpus exists.
- **Do not:** implement the SQLite file format, a second storage engine, FTS,
  extensions, or full `PRAGMA` parity. Do not block PostgreSQL or MySQL on this
  lane, and do not merge SQLite grammar into the MySQL adapter.
- **Done when:** the documented SQLite subset passes its corpus, the D1-style
  HTTP surface works, and embedded/local results match the native API.
- **Blocked by:** the C7b MySQL wire gate and the shared SQL parser, catalog,
  and executor from [PRD_COMPATIBILITY.md](PRD_COMPATIBILITY.md).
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
| SQ0 | Collect SQLite/D1 corpus and unsupported list | shared SQL core | corpus file |
| SQ1 | Dialect adapter for L0 `SELECT` | SQ0, C1 | corpus pass |
| SQ2 | Writes and `ON CONFLICT` | SQ1, C2 | write tests |
| SQ3 | `sqlite_master`, `rowid`, small `PRAGMA` set | SQ2 | catalog tests |
| SQ4 | D1-style HTTP endpoints | SQ2 | HTTP tests |
| SQ5 | Dynamic affinity and later features | SQ4 | corpus pass |

## Acceptance evidence

- A committed corpus of SQLite/D1 queries passes.
- Unsupported queries fail with a clear error and a documented reason.
- `sqlite_master` returns the expected tables and indexes.
- `rowid` behavior matches the documented subset.
- D1-style HTTP works against a local snapshot.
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
5. Is `ON CONFLICT` enough, or is `INSERT OR REPLACE` required?
6. Do we need dynamic type affinity in v1?
7. Which D1 HTTP response shape do we match?

## Handoff

- This lane does not start until C7b (MySQL wire hardening) is reviewed.
- Do not add SQLite syntax to the PostgreSQL or MySQL dialect adapters.
- Update `PRD_COMPATIBILITY.md` only if the shared core changes.
- Update `TASKS.md` with SQ0 when the C7b gate closes.
- Keep the sequence: MySQL wire first, SQLite second. Do not start SQ1 early
  because the corpus is missing.
