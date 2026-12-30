---
permalink: sql-sqlite
layout: default
title: "SQLite and D1 SQL lane"
description: "The SQLite dialect, PRAGMA and foreign-key contract, D1 HTTP surface, and the in-process sql.embedded connector."
---

# SQLite and D1 SQL lane

## SQLite/D1 lane

SQLite and Cloudflare D1 are an active lane alongside PostgreSQL and MySQL, not part of the MySQL
adapter. `sql.embedded` is the in-process SQLite surface; `sql.d1_http` is the remote D1 surface.
The SQLite dialect implements the committed corpus:

- `sql/corpus/sqlite/corpus.json` - 70 executable cases;
- `sql/corpus/sqlite/planned.json` - no planned features;
- `sql/corpus/sqlite/unsupported.json` - 10 unsupported entries;
- `labs/data/sql_corpus_sqlite_receipt.json` - 70/70 corpus pass;
- `labs/data/sqlite_corpus_plan.json` - plan receipt with `next_gate: done`.

`python -m experiments.sql_corpus --dialect sqlite` runs it. A step may use `{extra:<name>}` for the
temporary file of an `extra_tables` entry, giving the `ATTACH DATABASE` case a second snapshot. The
dialect enables `?`, `?NNN`, `:name`/`@name`/`$name` parameters, `/* */` comments, `LIMIT offset,
count`, `LIMIT -1` as unlimited, `RETURNING`, ASCII case-insensitive `LIKE`, `CASE`, `typeof()`,
`sqlite_version()`, `ifnull()`, `INSERT OR REPLACE`, `INSERT OR IGNORE`, and `ON CONFLICT DO
NOTHING|UPDATE` with `excluded.*`. `ON CONFLICT` targets must be the primary key. `NULL` sorts first
ascending, as in SQLite.

DDL is shared by all three dialects. A table needs one or more text or integer primary-key columns
and an optional vector column; `NOT NULL` is enforced for declared columns. `<database>.schema.json`
stores the schema, so an empty table survives reopen; the sidecar is outside the snapshot, so copy
it with the database when moving or backing up. `CREATE TABLE` adopts an inferred schema on an
existing collection; a later duplicate fails with SQLSTATE `42P07`. `DROP TABLE` deletes its rows
and writes the sidecar, so it stays gone after reopen. DDL inside a transaction fails with SQLSTATE
`0A000`.

Schema version 3 stores a `tables` list: the original `documents` table keeps prefix `""`, and a new
table `notes` uses `"notes\x1f"`. The separator is reserved in the unprefixed table, and a key
containing it fails with `22023`. A vectorless table stores a hidden zero vector because every
record has one; `SELECT *` does not expose it. Versions 1 and 2 still load as single-key tables; a
missing `key_columns` means `[key]`, so storage keys do not change.

SQ3 adds the SQLite catalog and connection state. `sqlite_master` and `sqlite_schema` expose catalog
tables and implicit `<table>_pkey` indexes; extra read-only collections are absent from the main
catalog. `rowid` maps to the primary key for explicit references but not `SELECT *`.
`last_insert_rowid()` returns the connection's last written key; `changes()` returns the last
write's affected-row count. Read-only PRAGMAs: `table_info`, `index_list`, `database_list`,
`table_xinfo`, `foreign_keys`, `journal_mode`, `synchronous`, `user_version`, `schema_version`,
`application_id`, `page_size`, `page_count`, `freelist_count`, `encoding`, `integrity_check`,
`compile_options`; `table_info`/`index_list` return no rows for a missing table. Write-side setters
cover `user_version`, `application_id`, `journal_mode`, `synchronous`, and `foreign_keys`; other
`PRAGMA` names fail closed with `0A000`.

SQ4 adds the D1-style HTTP surface in `mycelium_ext/connectors/http_api_server.py`. `POST /query`
and `POST /execute` always use SQLite grammar, accept `{"sql": "...", "params": [...]}`, and return
the D1 envelope `{"success", "errors", "messages", "result"}` with `results` objects and `meta`
(`changed_db`, `changes`, `last_row_id`, `rows_read`, `rows_written`, `size_after`, timing).
`/d1/query`, `/d1/execute`, `/v1/d1/query`, and `/v1/d1/execute` alias them. Endpoints reuse the
`Engine` and `Catalog` from `/v1/query`, reject transaction statements and `ATTACH`/`DETACH`, and
report `last_row_id` as the written key string. A JSON array body is a D1 batch of up to 100
statements: SQ7 runs it in one transaction (later statements see earlier writes), accepts DDL only
as a single statement (a DDL batch fails with HTTP `400` and code `22023`), and forks the server
engine while keeping connection-local PRAGMA settings. The D1 receipt is 16/16.

SQ5 adds SQLite dynamic type affinity in `mycelium_ext/adapters/sql/sqlite/affinity.py`: INTEGER,
REAL, TEXT, BLOB, and NUMERIC rules, lossless integer conversion, and text that stays text when not
numeric. The declared type persists in `<database>.schema.json` (so `VARCHAR(255)` and
`DECIMAL(10,2)` appear in `PRAGMA table_info`); comparisons apply affinity and order mixed storage
classes as SQLite does, and ordered range predicates fall back to an exact scan. `EXPLAIN QUERY
PLAN` returns the SQLite `id`, `parent`, `notused`, and `detail` columns; `RETURNING` covers
`INSERT`, `UPDATE`, and `DELETE`.

SQ8 adds read-only views. `CREATE VIEW [IF NOT EXISTS] name [(column, ...)] AS SELECT ...` stores
the query in the schema sidecar and supports nested views, set operations, and recursive CTEs. `DROP
VIEW [IF EXISTS]` removes it. A circular view fails closed and views cannot be write targets. SQLite
returns a `type = 'view'` row from `sqlite_master`/`sqlite_schema`, keeps `CREATE TEMP VIEW` in
memory, and rejects view DDL in a D1 batch. T230 extends the same view store to PostgreSQL and
MySQL, exposing views as `VIEW` rows in `information_schema.tables`.

SQ9 adds single-statement triggers: `CREATE TRIGGER [IF NOT EXISTS] name [BEFORE|AFTER]
{INSERT|UPDATE|DELETE} ON table [FOR EACH ROW] [WHEN ...] BEGIN <one INSERT, UPDATE, DELETE, or
SELECT>; END` stores the definition in the sidecar, returns a `type = 'trigger'` row from
`sqlite_master`, and supports `NEW`/`OLD` references. `DROP TRIGGER [IF EXISTS]` removes it.
Triggers do not recursively invoke themselves; a `CREATE TEMP TRIGGER` stays in memory. D1 accepts
trigger DDL as a single statement and rejects it in a batch.

SQ10 adds the in-process `sql.embedded` connector: it opens a `MyceliumDB`, builds the shared
`Catalog` and `Engine`, and exposes `execute`, `query`, `begin`, `commit`, `rollback`, and
`transaction()` without HTTP. It shares the schema, views, triggers, transactions, and one-writer
lock, and never reads or writes a SQLite file. `sqlite` aliases `sql.embedded`; `d1` remains the
HTTP surface.

```python
from mycelium_ext.connectors import get_connector
with get_connector("embedded").connect("vectors.npz", dim=8) as sql:
    sql.execute("CREATE TABLE documents (id TEXT PRIMARY KEY, embedding BLOB)")
    sql.execute("INSERT INTO documents (id, embedding) VALUES ('a', '[1,0,0,0,0,0,0,0]')")
    print(sql.query("SELECT id FROM documents").rows)
```

`connect()` requires `dim` only when creating a database. A read-only session uses `readonly=True`
and still rejects writes through the engine.

SQ11 adds `ATTACH DATABASE` over another Mycelium snapshot; SQ19 makes it writable.

```sql
ATTACH DATABASE 'other.npz' AS other;
SELECT d.id, o.name FROM documents AS d
JOIN other.documents AS o ON d.id = o.id;
PRAGMA database_list;
SELECT type, name FROM other.sqlite_master;
DETACH DATABASE other;
```

`PRAGMA table_info(other.documents)` and `other.sqlite_master` resolve in the attached schema. The
path must be a Mycelium snapshot; `.sqlite`/`.sqlite3` paths, the primary path, reserved schema
names, duplicate schema names, and missing or invalid files fail closed. D1 and the stateless HTTP
query endpoint reject `ATTACH`; use the in-process connector. Attached views and triggers are
rejected with `0A000` rather than resolved against the wrong catalog. Attached handles close on
`DETACH` and session close.

SQ12 adds durable documented `PRAGMA` setters:

```sql
PRAGMA user_version = 7;
PRAGMA application_id = 12345;
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA foreign_keys = ON;
```

`user_version`, `application_id`, and `journal_mode` persist in `<database>.pragma.json` across
reopen. Setters validate inputs, return the new `journal_mode` row, and reject read-only stores
(`25006`), transactions (`0A000`), and attached schemas (`0A000`). `synchronous` and `foreign_keys`
are connection-local, matching SQLite. `synchronous` is held per engine, but the underlying
`store.fsync` switch is shared per database, so two engines do not get independent fsync policies.
`schema_version` and other catalog PRAGMAs stay read-only. `PRAGMA legacy_alter_table` and `PRAGMA
recursive_triggers` are connection-local and accept `0`/`1` or `ON`/`OFF`: `legacy_alter_table=ON`
updates the table, foreign-key parents, and trigger `ON` targets on rename but leaves view and
trigger bodies unchanged (`OFF` rewrites them); `recursive_triggers` defaults to `0` (no re-entry)
and `1` allows recursive and cross-trigger re-entry up to the engine depth limit.

SQ13-SQ16 make the settings functional:

- `synchronous = OFF|NORMAL|FULL|EXTRA` maps to `store.fsync`. `OFF` requires
  `MYCELIUM_SQL_ALLOW_UNSAFE_FSYNC=1`; `NORMAL` is conservative because Mycelium
  has one durability switch.
- `journal_mode = wal` keeps the append/replay WAL and disables snapshot-on-
  write. `delete`, `memory`, and `off` flush and remove the WAL; `truncate` and
  `persist` flush and leave a zero-byte WAL marker. All non-`wal` modes use
  atomic snapshot-on-write.
- Foreign-key DDL is parsed, persisted, and enforced on `INSERT`, `UPDATE`, and
  `DELETE`. `PRAGMA foreign_key_list(table)` returns SQLite-shaped rows;
  `PRAGMA foreign_key_check[(table)]` reports orphan rows without writing.
- Multiple tables share one snapshot through per-table key prefixes, enabling
  cross-table foreign keys.

```sql
CREATE TABLE parents (id TEXT PRIMARY KEY, name TEXT);
CREATE TABLE children (id TEXT PRIMARY KEY,
    parent TEXT REFERENCES parents(id) ON DELETE CASCADE, name TEXT);
PRAGMA foreign_keys = ON;
INSERT INTO parents VALUES ('p', 'Parent');
INSERT INTO children VALUES ('c', 'p', 'Child');
DELETE FROM parents WHERE id = 'p';  -- cascades to children
PRAGMA foreign_key_check;
```

Supported actions are `NO ACTION`, `RESTRICT`, `CASCADE`, `SET NULL`, and `SET DEFAULT` (`SET
DEFAULT` uses the declared column default, or `NULL` when none exists); `ON UPDATE` actions run when
a parent primary key changes. `INSERT OR REPLACE` and `REPLACE INTO` run the parent-side `ON DELETE`
plan before reinserting: `CASCADE` deletes children, `SET NULL`/`SET DEFAULT` update them,
`RESTRICT` fails with `23503`, and `NO ACTION` succeeds on the same key. Child cascade triggers
fire; the replaced parent row does not fire a delete trigger. `DEFERRABLE INITIALLY DEFERRED`
constraints check at `COMMIT`; `INITIALLY IMMEDIATE` and `NOT DEFERRABLE` at statement end. A
foreign key must target the parent primary key; a missing parent table, self-referential `ON
UPDATE`, and unknown behavior fail closed; `MATCH` is parsed and ignored, like SQLite.

Composite keys use a structured storage key, not concatenated text: `\x1e` plus a compact JSON array
of typed components (`["s", ...]`, `["i", ...]`, `["f", ...]`, `["b", ...]`, `["x", ...]`, `["n"]`),
so a value containing the table separator cannot collide. Primary-key columns stay in the payload
and are projected back on read. `INSERT`, `UPDATE`, `DELETE`, `ON CONFLICT`, `rowid` display,
`PRAGMA table_info` ordinals, and `PRAGMA foreign_key_list` all understand the composite key:

```sql
CREATE TABLE parts (sku TEXT, region TEXT, name TEXT,
    PRIMARY KEY (sku, region));
CREATE TABLE shipments (id TEXT PRIMARY KEY, sku TEXT, region TEXT,
    FOREIGN KEY (sku, region) REFERENCES parts(sku, region)
        ON DELETE CASCADE ON UPDATE CASCADE);
```

Composite primary keys reject `AUTOINCREMENT` and missing key components with `23502`; duplicate
composite keys fail with `23505`. A composite foreign key must name every parent primary-key column
in the same order; a shorter, longer, or reordered target fails with `0A000`.

SQ19 makes `ATTACH DATABASE` open another Mycelium snapshot read-write. DML and DDL work through the
schema prefix under the transaction and commit limits above. Attached views and triggers fail
closed.

PostgreSQL and MySQL keep strict coercion and never read or write a `.sqlite`/`.sqlite3` file.
Reports are named `labs/reports/SQ*_*.md` and `labs/reports/C8_SQL_COMPLETION.md`; the durable
PRAGMA/FK contract is `labs/PRD_SQLITE_PRAGMAS.md`.

See [SQL dialects](/mycelium/sql-dialects), [SQL functions](/mycelium/sql-functions), [SQL error codes](/mycelium/sql-errors), and the [SQL overview](/mycelium/sql).
