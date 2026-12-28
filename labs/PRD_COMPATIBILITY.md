# PRD - SQL and dialect compatibility

**Version:** 0.1 draft
**Status:** active; C0-C9 are done for the documented subset. PostgreSQL
`pgwire`, the MySQL grammar adapter and wire door, prepared statements, the
field-list/metadata surface, the SQLite/D1 lane, the T230 shared grammar/DDL
surface, the T231 executor tuning pass, T232 scalar/collation parity, and the
T233 SQL edge pass are shipped. T237-T239 add SQL compatibility rounds,
PostgreSQL table functions and LATERAL joins, and MySQL `JSON_TABLE`; T241 adds
dialect string aggregates; T246 pushes join-side predicates into the payload
index; T247-SQL adds bounded left-value join-key pruning, and T249-SQL adds
filtered-right-side join-key pruning. The PostgREST-style HTTP read slice is
shipped as stage 2; Supabase platform parity remains deferred.
**Updated:** 2026-12-18
**Related:** [PRD.md](PRD.md), [PRD_ENGINE.md](PRD_ENGINE.md),
[PRD_RUNTIMES.md](PRD_RUNTIMES.md), [PRD_FEATURES.md](PRD_FEATURES.md),
[PRD_SQLITE.md](PRD_SQLITE.md), [PRD_INDEX.md](PRD_INDEX.md),
[../docs/FILTERS.md](../docs/FILTERS.md), [../docs/DB.md](../docs/DB.md)

## Agent brief

- **Build:** stage 1 is PostgreSQL SQL plus `pgwire`. C7 adds MySQL: first the
  grammar adapter, then the MySQL wire door, then the SQLite/D1 lane in
  `PRD_SQLITE.md`. Stage 2 is the PostgREST-style HTTP read slice; Supabase
  platform parity is deferred.
- **Start here:** No SQL compatibility gate is active. C8 is closed; it adds PostgreSQL `ON CONFLICT`, DDL,
  `CREATE INDEX`, `ALTER TABLE ADD COLUMN`, `TRUNCATE`, `ILIKE`, `DISTINCT ON`,
  JSON1 operators, window functions, and aggregate `FILTER`; MySQL
  `ON DUPLICATE KEY UPDATE`, `REPLACE INTO`, `INSERT IGNORE`, DDL, and
  `AUTO_INCREMENT`; and SQLite JSON1 operators, `WITHOUT ROWID`,
  `AUTOINCREMENT`, window functions, savepoints, and the documented extra
  `PRAGMA` set. T230 adds `INSERT ... SELECT`, `UNION`/`INTERSECT`/`EXCEPT`,
  `WITH RECURSIVE`, and read-only views across PostgreSQL, MySQL, and SQLite.
  T231 keeps that surface and tunes the shared executor with cached key order,
  payload-built scan rows, hash-bucket equi-joins and join counts, faster
  aggregate paths, equality pushdown, and qualified-column resolution across
  joins and CTEs; duplicate bare columns raise `42702`. T232 aligns shared
  scalar functions and MySQL collation/null ordering; T233 closes SQL edge and
  scan-cost gaps. T237-T239 add compatibility rounds, PostgreSQL table
  functions and LATERAL joins, and MySQL `JSON_TABLE`; T241 adds dialect string
  aggregates; T246 pushes join-side predicates into the payload index;
  T247-SQL adds bounded left-value join-key pruning, and T249-SQL adds
  filtered-right-side join-key pruning.
  The committed corpora are `sql/corpus/postgres/corpus.json`
  (121 cases), `sql/corpus/mysql/corpus.json` (107 cases), and
  `sql/corpus/sqlite/corpus.json` (69 cases); the MySQL wire receipts are
  `labs/data/mysql_wire_receipt.json` and
  `labs/data/mysql_prepared_receipt.json`. C4 joins, subqueries, CTEs, and the
  `pg_catalog` compatibility views are gated by the PostgreSQL corpus.
- **T220:** shared schema migration is now proven across all three dialects:
  rename table/column, `DROP INDEX`, and `ALTER TABLE ... DROP COLUMN` with
  dependency checks. Tests: `tests/test_sql_migration.py`.
- **Do not:** claim full MySQL protocol parity; claim native Supabase/RDS
  beyond the tested single-table slice; start Supabase Auth/RLS/Realtime/Storage
  parity before the PostgREST read slice is measured;
  add a dialect feature that the corpus cannot prove; terminate TLS in the
  MySQL door.
- **Done when:** a real MySQL client can connect, run the documented reads and
  writes, use prepared statements and metadata probes, receive MySQL error
  numbers, and pass both wire receipts; the MySQL grammar corpus, the
  PostgreSQL client lane, and the SQLite corpus still pass. C8 evidence:
  PostgreSQL 121/121, MySQL 107/107, SQLite 69/69; the SQLite plan now carries 0
  planned features, 22 implemented features, and 10 unsupported items.
- **Blocked by:** nothing. SQLite is an active lane: SQ7 (atomic D1 batches),
  SQ8 (views), SQ9 (triggers), SQ10 (`sql.embedded`), SQ11 (`ATTACH
  DATABASE`), SQ12 (durable `PRAGMA` setters), SQ13-SQ16 (functional
  `journal_mode`/`synchronous`/`foreign_keys`, foreign-key enforcement, and
  multi-table storage), and SQ17-SQ22 (deferred/composite keys, REPLACE
  actions, rename, and recursive triggers) are done. Keep PostgreSQL, MySQL, and SQLite corpora
  green together in CI.
- **Read next:** `PRD_INDEX.md`, `PRD_SQLITE.md`, `TASKS.md`.

## Completion scope

This pass closed the remaining in-scope grammar and DDL gaps for the three
committed dialects. It did not add new HTTP behavior; the PostgREST-style read
slice is tracked under C6 and Stage 2 below.

- **PostgreSQL:** `INSERT ... ON CONFLICT` for the primary key, `CREATE TABLE`,
  `DROP TABLE`, `CREATE INDEX ... USING mycelium`, `ALTER TABLE ADD COLUMN`,
  `TRUNCATE`, `ILIKE`, `DISTINCT ON`, JSON1 operators, window functions, and
  aggregate `FILTER`. The existing `pgwire`, `pg_catalog`, `information_schema`,
  joins, subqueries, CTEs, transactions, and `RETURNING` behavior stays green.
- **MySQL:** `INSERT ... ON DUPLICATE KEY UPDATE`, `REPLACE INTO`,
  `INSERT IGNORE`, `CREATE TABLE`, `DROP TABLE`, `CREATE INDEX`,
  `ALTER TABLE ADD COLUMN`, `TRUNCATE`, `AUTO_INCREMENT`, JSON1 operators,
  and window functions. The existing grammar corpus and both wire receipts stay
  green.
- **SQLite/D1:** JSON1 `->` and `->>` operators plus the documented JSON
  functions, `WITHOUT ROWID`, `AUTOINCREMENT` for an integer primary key,
  window functions, SQLite savepoints, `CREATE INDEX`, `ALTER TABLE ADD COLUMN`,
  `ALTER TABLE ... RENAME`, `PRAGMA recursive_triggers`, and the documented
  read-only `PRAGMA` additions. No SQLite file format is read or written.
- **Explicitly out of scope:** Supabase platform parity (Auth/RLS/Realtime/
  Storage) beyond the shipped PostgREST-style read slice, Redshift/Athena/Spark,
  full MySQL protocol parity, SQLite file-format compatibility, and a second
  storage engine.

## Thesis

SQL compatibility should be a **front-end over Mycelium**, not a second storage
engine. The parser, catalog, planner, and execution layer translate SQL into the
same core operations: exact key access, filters, vector search, and portable
snapshots.

This is compatibility, not a clone. We should support a documented subset,
measure it against a dialect test corpus, and never claim full SQL support.

The killer feature is:

```sql
SELECT id, title, embedding <-> :query AS distance
FROM documents
WHERE tenant = :tenant
ORDER BY distance
LIMIT 10;
```

A user gets a familiar SQL surface with a vector-native engine underneath.

Think of dialects as **doors into Mycelium**. The engine and the snapshot stay
the same; each door changes the grammar, types, and protocol a client expects.
SQL is the first door.

## Compatibility levels

| Level | Surface | Status |
| --- | --- | --- |
| L0 | single-table `SELECT`, `WHERE`, `ORDER BY`, `LIMIT`, parameters | done |
| L1 | `INSERT`, `UPDATE`, `DELETE`, schema/catalog, aggregates, group by, `SELECT DISTINCT` | done for the single-table SQL slice; online schema migration remains |
| L2 | joins, subqueries, CTEs, set operations, `EXPLAIN` | done for hash-bucket equi-joins with nested-loop fallback, derived tables, recursive CTEs, `UNION`/`INTERSECT`/`EXCEPT`, `INSERT ... SELECT`, and scalar/`IN`/`EXISTS` subqueries; join-side payload-index pushdown and bounded left-value join-key pruning are shipped; right/full and composite join-key lookups remain |
| L3 | transactions and savepoints within one shard | done for PostgreSQL and MySQL wire connections and the SQLite executor; HTTP stays stateless |
| L4 | PostgreSQL `pgwire` (stage 1 gate); MySQL wire; SQLite D1 HTTP | PostgreSQL done; MySQL handshake, text/binary results, prepared statements, `COM_FIELD_LIST`, and small metadata surface done; SQLite D1 `/query`/`/execute` done with atomic batches; TLS at the proxy |
| L5 | full SQL standard, stored procedures, foreign keys | not planned for PostgreSQL/MySQL; SQLite triggers are SQ9 and single-column/composite foreign keys are SQ15/SQ20 |

Each level is a contract. Do not advertise L2 because the parser accepts a
query; advertise only what the planner and executor can run correctly.

The levels are not strictly ordered. L4 wire protocol can land after L1 because
many clients only need single-table CRUD and parameters. Joins and transactions
are independent features, not prerequisites for a connection.

## Decision: PostgreSQL first

Stage 1 is PostgreSQL/Aurora/RDS: SQL text plus `pgwire`. Stage 2 is a
Supabase-style HTTP surface. SQLite is now an **active dialect lane** in
[PRD_SQLITE.md](PRD_SQLITE.md), alongside PostgreSQL and MySQL, not a separate
product. See `DECISIONS.md` ADR-48, ADR-49, and ADR-60.

The sequence matters:

1. PostgreSQL SQL text over HTTP/SDK, starting at L0.
2. Writes, filters, vector search, and `EXPLAIN`.
3. `pgwire`, `pg_catalog`, and `information_schema`; this is the gate for
   claiming native RDS/Supabase-direct compatibility.
4. Joins, subqueries, and transactions for the Postgres subset. Aggregates,
   `GROUP BY`/`HAVING`, joins, derived tables, recursive CTEs, set operations,
   `INSERT ... SELECT`, and scalar/`IN`/`EXISTS` subqueries are done;
   join-side payload-index pushdown and bounded left-value join-key pruning
   are done; right/full and composite join-key lookups remain.
5. Supabase-style HTTP stage 2, after the Postgres door is credible (the
   PostgREST-style read slice shipped; platform parity is deferred).
6. Additional Postgres-family surfaces and dialects.

SQLite is not a side project. It has its own PRD, corpus, and release gate, and
it runs in the same CI pipeline as PostgreSQL and MySQL. "SQLite compatibility"
means dialect and API compatibility, not reading or writing the SQLite file
format.

## Dialects

| Dialect | Why | First use |
| --- | --- | --- |
| SQLite | embedded/local, Cloudflare D1, single-file mental model | active lane: `PRD_SQLITE.md`; SQ0-SQ22 done |
| PostgreSQL | server and tooling ecosystem; AWS RDS/Aurora; Supabase | primary target |
| MySQL/MariaDB | broad hosting compatibility; AWS RDS/Aurora | grammar adapter and wire door live; prepared statements certified |
| Redshift | AWS warehouse SQL | later |
| Athena/Trino | AWS federated/read-only SQL over S3 | later |
| Spark SQL | AWS Glue/EMR analytics | later |
| PartiQL | DynamoDB item queries | separate door, not SQL |

### Adapter contract

`mycelium_ext/adapters/sql/base.py` defines `SqlAdapter`; parser, planner, and
executor call its behavior hooks. `mycelium_ext/adapters/sql/dialect.py` holds
the `Dialect` capability table for identifier quotes, parameter markers,
comments, string escapes, `LIMIT` spelling, and a small function and statement
allowlist. The `Engine`, catalog, planner, WAL, and snapshot stay shared.

A dialect ships only with a committed corpus under `sql/corpus/<dialect>/` and
a receipt under `labs/data/`. The corpus must cover reads, writes, parameters,
and an expected failure. A grammar adapter does not imply wire-protocol or
SQLSTATE parity; those are separate gates.

### AWS

AWS is a family of SQL surfaces, not one dialect. The first AWS door should be
**PostgreSQL**, because RDS/Aurora PostgreSQL is the default managed SQL target
and `pgwire` lets existing clients and tools connect.

Recommended order:

1. PostgreSQL (Aurora/RDS): SQL text and, later, `pgwire`.
2. MySQL/MariaDB (Aurora/RDS): grammar adapter, wire door, and prepared
   statements done; TLS terminates at a proxy.
3. Redshift: warehouse SQL; PostgreSQL-derived but not identical.
4. Athena/Trino: read-only federated SQL over S3; separate connector.
5. Spark SQL (Glue/EMR): batch/analytics; later.
6. PartiQL (DynamoDB): not SQL; a separate door, not part of this PRD.

Product sequence now: **PostgreSQL, MySQL, and SQLite are all active**. The
MySQL grammar adapter is done (T184), the first wire slice is done (T186), and
C7b hardening is done (T187): prepared statements, the TLS proxy policy,
`COM_FIELD_LIST`, and a small `information_schema` / `SHOW VARIABLES` surface.
The SQLite/D1 lane passes its 69-case corpus and the 16/16 D1 receipt; SQ7
atomic batches, SQ8 views, SQ9 triggers, SQ10 in-process connector, SQ11
`ATTACH DATABASE`, SQ12 durable `PRAGMA` setters, SQ13-SQ16 functional
PRAGMA/foreign-key semantics, and SQ17-SQ22 deferred/composite keys, REPLACE
actions, rename, and recursive triggers are done.
Redshift, Athena, and Spark stay behind the three active dialects.

Before we commit to AWS compatibility, decide:

- which AWS service is first: Aurora PostgreSQL, Redshift, or Athena;
- whether "compatibility" means SQL text, `pgwire`, or both;
- authentication: IAM, username/password, Secrets Manager, or a proxy;
- type mapping and unsupported functions;
- transaction and isolation expectations;
- vector support and whether `pgvector` syntax matters;
- a conformance corpus from the target service.

The design should expose a `Dialect` adapter so each AWS surface can be added
without forking the planner. Do not guess at semantics the target does not
document.

## SQL surface

### Schema

```sql
CREATE TABLE documents (
  id TEXT PRIMARY KEY,
  tenant TEXT NOT NULL,
  title TEXT,
  embedding VECTOR(64) NOT NULL,
  metadata JSON
);

CREATE INDEX documents_embedding
  ON documents USING mycelium (embedding);
```

Mapping:

- table -> collection/namespace;
- row -> key + payload;
- `PRIMARY KEY` -> Mycelium key;
- scalar columns -> payload fields;
- `VECTOR(dim)` -> vector column;
- index -> lane/index selection.

### Writes

```sql
INSERT INTO documents (id, tenant, title, embedding)
VALUES (:id, :tenant, :title, :embedding);

UPDATE documents
SET title = :title
WHERE id = :id AND tenant = :tenant;

DELETE FROM documents
WHERE tenant = :tenant AND id = :id;
```

### Reads

```sql
SELECT id, title
FROM documents
WHERE tenant = :tenant
ORDER BY embedding <-> :query
LIMIT 10;
```

Optional vector syntax:

```sql
SELECT id, vector_distance(embedding, :query, 'cosine') AS distance
FROM documents
WHERE tenant = :tenant
ORDER BY distance
LIMIT 10;
```

The planner supports the `<->` operator and the `vector_distance` function. Do
not add more spellings without a compatibility reason.

### Aggregates and filters

```sql
SELECT tenant, COUNT(*)
FROM documents
WHERE created_at >= :since
GROUP BY tenant;
```

Filter pushdown matters. A SQL `WHERE` on payload fields should use the payload
index, not decode every vector.

## Architecture

```text
SQL text
   |
   v
shared SQL parser (`mycelium_ext/adapters/sql/parser.py`)
   |
   v
logical plan: scan, filter, vector_search, project, aggregate, join
   |
   v
Mycelium planner: index choice, lane choice, candidate count, shard fanout
   |
   v
core execution: exact KV, filters, vector search, rerank
```

### Parser

- The shared parser is `mycelium_ext/adapters/sql/parser.py` over the dialect
  capability table.
- A Rust parser shared by Python and Node remains deferred with the
  `mycelium-sql` crate in [PRD_REPO.md](PRD_REPO.md); add it only when a second
  SQL host needs the shared parser.
- Keep the parser separate from execution.
- Reject unsupported syntax with a clear error, not a silent rewrite.

### Catalog

`mycelium_ext/adapters/sql/catalog.py` builds the catalog from a payload sample
and `<database>.schema.json`. It tracks:

- tables and attached schemas;
- columns, declared types, and primary keys;
- vector dimensions;
- indexes, views, triggers, and connection-local PRAGMA state;
- schema version.

PostgreSQL exposes it through `information_schema` and the `pg_catalog`
compatibility views; SQLite exposes `sqlite_master` and PRAGMA tables. Tenant
metadata, vector metrics, lane choices, and planner statistics remain open.
The schema sidecar is versioned and travels with the data.

### Planner

The planner must answer:

- which index to use;
- which lane/codec to use;
- whether to use exact rerank;
- which filters push down;
- whether the query needs all shards;
- what the estimated cost is.

`EXPLAIN` should show the Mycelium plan, not only the SQL plan.

### Execution

- exact key operations use the KV path;
- filters use the payload index;
- vector search uses flat/IVF/lane paths;
- joins and aggregates run in the host or a shared execution layer;
- results preserve deterministic ordering for ties.

## Semantics decisions

| Topic | Current choice / open point |
| --- | --- |
| Types | SQLite dynamic affinity plus typed PostgreSQL and MySQL columns; cross-dialect mapping remains open |
| NULL | SQL three-valued logic; dialect-specific ordering and index behavior |
| Text | dialect identifier and string rules; SQLite `LIKE` is ASCII case-insensitive; Unicode normalization remains open |
| Numbers | integer/float subset; overflow boundaries remain open |
| JSON | JSON1 operators and documented JSON functions are implemented |
| Time | no dedicated timestamp type yet; timestamps use text |
| Vector | `VECTOR(dim)` in the catalog; `<->` and `vector_distance` are supported; exact rerank |
| Transactions | autocommit plus transactions and savepoints on pgwire, MySQL wire, and SQLite; HTTP query stays stateless |
| Joins | hash-bucket equi-joins with nested-loop fallback; materialized joins have a 1,000,000-pair guard; simple inner equi-join `COUNT(*)` avoids materialization; join-side predicates use the payload index, and a bounded filtered inner/left side prunes the other side through a join-key `$in` filter; right/full and composite join-key lookups remain |
| Aggregates | exact aggregate subset; approximate aggregates remain open |
| Errors | SQLSTATE-like codes |
| Limits | bounded query, result, and vector k limits; see `docs/SQL.md` |

These are product decisions, not parser details. A query that parses but has
undefined semantics is a bug.

## Wire protocol

A SQL text API over HTTP is much cheaper than PostgreSQL/MySQL wire
compatibility. Wire protocol is a separate project:

- PostgreSQL `pgwire` is the most valuable for tooling;
- MySQL protocol is useful for hosting compatibility;
- both need authentication, prepared statements, transactions, and type
  mapping;
- both create a large compatibility surface.

For AWS, PostgreSQL `pgwire` is the first wire target. Redshift,
Athena, and Spark SQL need separate adapters; do not pretend one wire protocol
covers them.

The first executable slice was SQL over HTTP/SDK; `pgwire` and the catalog
views then cleared the stage-1 gate. Do not call the door "native" beyond the
tested slice.

## Stage 2 - Supabase-style HTTP

Stage 2 is an HTTP/API door over the same engine, not a second database. The
first decision is what "Supabase-style" means:

- **PostgREST-style table endpoints** over the catalog;
- **Supabase client query compatibility** (`select`, filters, upsert, RPC);
- **schema cache and OpenAPI**;
- **Auth, RLS, Realtime, and Storage** only if separately approved.

Recommended stage 2 scope: PostgREST-style HTTP plus the query operators needed
by Supabase clients. Auth/RLS/Realtime/Storage are separate doors and are not
implied by "Supabase-style."

Stage 1 connects a PostgreSQL client and passes the committed corpus. The
PostgREST-style read slice shipped as stage 2; write verbs, schema cache/
OpenAPI, and Supabase client compatibility remain separate follow-up decisions.

## Non-goals

- Full SQL standard compliance.
- SQLite dialect work in this PRD: it lives in `PRD_SQLITE.md`; SQLite
  file-format compatibility remains a no-go.
- Full Supabase platform parity (Auth, RLS, Realtime, Storage) unless stage 2
  explicitly approves it.
- Full MySQL protocol parity: compression, server-side cursors, long data,
  in-process TLS, and the full `information_schema` / `SHOW VARIABLES` surface
  remain out of scope.
- Redshift, Athena, or Spark in stage 1. They stay behind MySQL and SQLite.
- Stored procedures, triggers, foreign keys, and user-defined functions for
  PostgreSQL and MySQL; SQLite covers triggers and foreign keys in
  `PRD_SQLITE.md`.
- Multi-writer or cross-shard transactions.
- A general-purpose relational optimizer.
- Silent acceptance of unsupported syntax.
- Claiming a dialect is supported without a conformance corpus.

## Compatibility testing

- A golden query corpus per dialect. The PostgreSQL corpus is committed at
  `sql/corpus/postgres/corpus.json` and runs with
  `python -m experiments.sql_corpus`; the MySQL corpus is at
  `sql/corpus/mysql/corpus.json` and runs with
  `python -m experiments.sql_corpus --dialect mysql`; the SQLite corpus is at
  `sql/corpus/sqlite/corpus.json` and runs with
  `python -m experiments.sql_corpus --dialect sqlite`.
- `python -m experiments.sql_conformance` runs the shared 15-case
  cross-dialect set on all three dialects.
- A wire receipt per protocol door. `python -m experiments.mysql_wire_receipt`
  runs the real PyMySQL client against a temporary database and writes
  `labs/data/mysql_wire_receipt.json`. The receipt is separate from the
  grammar corpus so a protocol regression cannot hide behind a grammar pass.
- `sqllogictest`-style cases where applicable.
- Parser fuzz tests for malformed SQL.
- Planner tests for filter pushdown and vector index choice.
- Execution tests against the Python and Node APIs.
- Cross-dialect tests for the same logical query.
- A documented unsupported-feature list.
- `EXPLAIN` snapshots for cost regressions.

The compatibility claim is the test corpus, not the parser's grammar.

## Phases

| Phase | Scope | Status |
| --- | --- | --- |
| C0 | PostgreSQL-first decision; collect Supabase/RDS query corpus | done; corpus committed at `sql/corpus/postgres/corpus.json` |
| C1 | parser, catalog, read-only PostgreSQL single-table `SELECT` | done |
| C2 | writes, filters, vector search, `EXPLAIN` | done |
| C3 | `pgwire`, `pg_catalog`, `information_schema`; native-compat gate | done for the tested slice; namespace/class/attribute/type/tables/index/constraint/indexes views added |
| C4 | aggregates, group by, joins, subqueries, CTEs | done: aggregates/`GROUP BY`, inner/left/right/full/cross/`USING` joins, derived tables, recursive CTEs, set operations, `INSERT ... SELECT`, and scalar/correlated/`IN`/`EXISTS` subqueries; 121-case corpus |
| C5 | transactions/savepoints within one shard | done for PostgreSQL and MySQL wire connections; `BEGIN`/`COMMIT`/`ROLLBACK`, savepoints, abort status, and staged reads |
| C6 | Supabase-style HTTP stage 2 | done for the read slice: `GET /rest/v1/{table}` with `select`, filters, `order`, `limit`, and `offset` over the shared `Engine`; Supabase Auth/RLS/Realtime/Storage stay deferred |
| C7a | MySQL grammar adapter | done: backtick/ANSI identifiers, `?` parameters, `#` comments, backslash escapes, `LIMIT offset, count`, `SHOW TABLES`, `CONCAT`/`IFNULL`/`NULLIF`, `INSERT ... SELECT`, recursive CTEs, set operations, views; 107-case corpus |
| C7b | MySQL wire hardening | done: prepared statements with binary rows, `COM_FIELD_LIST`, `SHOW VARIABLES`/`COLUMNS`/`WARNINGS`, `@@variables`, `information_schema.schemata`; TLS terminates at a proxy; PyMySQL receipt 9/9 and MySQL Connector/Python prepared receipt 6/6 |
| C7c | SQLite/D1 lane | done: 69/69 corpus, D1 HTTP 16/16, SQ0-SQ22 complete in `PRD_SQLITE.md` |
| C8 | grammar/DDL completion across PostgreSQL, MySQL, and SQLite | done: PostgreSQL 121/121, MySQL 107/107, SQLite 69/69; DDL, upserts, JSON1, window functions, aggregate `FILTER`, and documented `PRAGMA` surface; T230 adds `INSERT ... SELECT`, set operations, recursive CTEs, and read-only views in all three dialects; tests `tests/test_sql_completion.py`, `tests/test_sqlite_pragmas.py`, `tests/test_sqlite_foreign_keys.py`, `tests/test_sql_insert_select.py`, `tests/test_sql_set_ops.py`, `tests/test_sql_recursive_cte.py` |
| C9 | cross-dialect conformance and explicit non-goals | done: `sql/corpus/{postgres,mysql,sqlite}/unsupported.json`; `experiments/sql_conformance.py` runs 15 shared cases on all three dialects and records `EXPLAIN` snapshots; tests `tests/test_sql_conformance.py` |
| C10 | PostgreSQL standard paging: `LIMIT ALL`, `OFFSET n [ROW|ROWS]`, `FETCH FIRST|NEXT [n|ALL] ROW|ROWS ONLY`, and `OFFSET` before `LIMIT` (done, T464-SQL-YEAPR) | corpus cases `postgres-paging` and the MySQL/SQLite `*-paging` rejections; `tests/test_sql_paging.py`; `Dialect.limit_all`/`fetch_clause`; `FETCH ... WITH TIES` is `0A000` |
| C11 | PostgreSQL ordered-set aggregates: `percentile_cont`, `percentile_disc`, and `mode` with `WITHIN GROUP (ORDER BY ...)` (done, T465-SQL-9F19F) | corpus case `postgres-within-group` and the MySQL/SQLite `*-within-group` rejections; `tests/test_sql_within_group.py`; `Dialect.within_group`; window and `DISTINCT` forms are `0A000` |

## Stage 2 decision

Stage 2 is a **PostgREST-style HTTP surface**, not full Supabase platform
parity. The first slice is shipped: read-only `GET /rest/v1/{table}` over the
existing `Engine` and `Catalog`, with `select`, comparison and `IN`/`IS`/`LIKE`
filters, `not.`, `order`, `limit`, and `offset`. It reuses the SQL parser and
result types, so the wire and HTTP surfaces cannot diverge. Write verbs and
Supabase client compatibility remain separate follow-up decisions.
The contract is [POSTGREST.md](../docs/POSTGREST.md); evidence is
`tests/test_postgrest.py`.

Supabase Auth, RLS, Realtime, Storage, and client-library parity remain out of
scope until the read slice is measured. Do not add a second parser or a second
storage path for HTTP.

## Open questions

1. ~~Does stage 2 mean PostgREST-style HTTP, Supabase client compatibility, or
   both?~~ Resolved: the PostgREST-style read slice is shipped; Supabase client
   compatibility remains a separate decision.
2. ~~Are Auth, RLS, Realtime, and Storage out of scope for stage 2?~~
   Resolved: they are deferred beyond the PostgREST-style read slice and need a
   separate decision.
3. Which AWS service is the first real deployment target: Aurora PostgreSQL or
   RDS PostgreSQL?
4. ~~Which Postgres client is the first certification target: `psql`, a Python
   driver, a Node driver, or an ORM?~~ Resolved: `pg8000` is the first Python
   driver in the dev test lane; `psql` and ORM certification remain open.
5. ~~Is the first interface HTTP SQL, an SDK, or a CLI?~~ Resolved: the
   shipped surfaces are the JSON HTTP API, `pgwire`, the MySQL wire door, and
   the in-process `sql.embedded` connector.
6. What type system do we expose: strict Postgres types or a smaller set?
7. ~~Which vector syntax is canonical?~~ Resolved: `<->` with the
   `vector_distance` function; do not add more spellings without a compatibility
   reason.
8. ~~Are joins required for the first release?~~ Resolved: the documented
   hash-bucket equi-join with nested-loop fallback, derived-table, CTE, and
   subquery subset is in the C4 corpus. Index-aware joins remain a later
   optimization.
9. ~~Are transactions required, or is autocommit enough?~~ Resolved: pgwire
   sessions support transactions and savepoints; the HTTP query endpoint stays
   stateless and uses the transaction write endpoint instead.
10. ~~Where does the catalog live?~~ Resolved: it is derived from the local
    `Catalog` and exposed through `information_schema` and the `pg_catalog`
    compatibility views. Index and constraint metadata is the implicit
    primary-key index and constraint; additional index types remain open.
11. ~~Which MySQL wire features are required before SQLite SQ0?~~ Resolved:
    prepared statements, `COM_FIELD_LIST`, and a small metadata surface are in;
    TLS terminates at a proxy; cursors and long data are no-go.

## Success definition

A user can write a familiar SQL query with a vector `ORDER BY`, payload
filters, and the documented join/subquery/CTE subset, and get the same result
as the native API. The query plan shows the Mycelium index and lane. Unsupported
SQL fails clearly. Each dialect names its non-goals in `unsupported.json`, 15
shared cases pass on PostgreSQL, MySQL, and SQLite, and a documented dialect
corpus proves the compatibility claim:

```bash
python -m experiments.sql_corpus
# postgres corpus: 121/121 passed, 0 failed
python -m experiments.sql_corpus --dialect mysql
# mysql corpus: 107/107 passed, 0 failed
python -m experiments.mysql_wire_receipt
# mysql wire: 9/9 passed, 0 failed
python -m experiments.mysql_prepared_receipt
# mysql prepared: 6/6 passed, 0 failed
python -m experiments.sql_corpus --dialect sqlite
# sqlite corpus: 69/69 passed, 0 failed
python -m experiments.sqlite_corpus
# sqlite plan: 69 cases, 202 steps, 0 planned, 22 implemented, 10 unsupported
python -m experiments.sqlite_http_receipt
# sqlite D1 HTTP: 16/16 passed, 0 failed
```

C7c, C8, and C9 are closed. Do not advertise MySQL protocol support beyond the
receipts and the tests named in [../docs/SQL.md](../docs/SQL.md). `UNION`,
`INTERSECT`, `EXCEPT`, recursive CTEs, `INSERT ... SELECT`, read-only views,
`LATERAL` derived tables, PostgreSQL table functions, `JSON_TABLE`, and dialect
string aggregates are in scope across the documented dialects. Do not claim
`NATURAL` joins, PostgreSQL/MySQL triggers, or full-text search; they remain out
of scope. SQLite single-statement triggers are documented in
[PRD_SQLITE.md](PRD_SQLITE.md).
