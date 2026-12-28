---
permalink: sql-dialects
layout: default
title: "SQL dialects and wire servers"
description: "Dialect adapters, MySQL and PostgreSQL wire behavior, transaction handling, catalog types, and the SQL connectors and /srv boundary."
---

# SQL dialects and wire servers

The shared grammar runs on three dialect adapters (`postgres`, `mysql`, `sqlite`) and their wire doors. The [SQL grammar](/mycelium/sql-grammar) page covers statement syntax, [SQLite/D1](/mycelium/sql-sqlite) covers the SQLite lane, and [SQL error codes](/mycelium/sql-errors) lists SQLSTATE mappings.

## Dialect adapters

A dialect is a `Dialect` record plus a `SqlAdapter` subclass. Decisions two execution lanes must
agree on belong to the record: identifier quoting, parameter style, collation flags, null ordering,
function allowlists, error maps, and the T405 rules - `length_counts_bytes`, `greatest_nulls`,
`ceil_floor_returns_integer`, `concat_nulls_propagate`, `pipe_operator`, `pipe_requires_text`. The
executor reads the field, not the dialect name. `tests/test_sql_dialect_census.py` pins remaining
name branches as an exact ratchet (executor 33, parser 48), so a new branch is a visible decision,
not drift. Behaviour that legitimately differs per engine, such as join order, chunk sizes, or scan
shape, stays a branch.

A dialect changes grammar, not storage. `Engine(dialect=...)`, the `python -m
mycelium_ext.connectors.sql --dialect` flag, and `mycelium serve-http --sql-dialect` select one. The
default is `postgres`.

| Dialect | Grammar |
| --- | --- |
| `postgres` | The grammar above. `$1` parameters, `"quoted"` identifiers, `--` and `/* */` comments, `LIMIT n OFFSET m`, `LIMIT ALL`, `OFFSET n [ROW|ROWS]`, and `FETCH FIRST|NEXT [n|ALL] ROW|ROWS ONLY`; `TO_CHAR`/`TO_TIMESTAMP`, `PG_TYPEOF`, `CLOCK_TIMESTAMP`, `GEN_RANDOM_UUID`, `JSONB_EXTRACT_PATH`/`JSONB_EXTRACT_PATH_TEXT`, `TO_DATE`, `AGE`, `POSITION(x IN y)`, `ARRAY[...]` values with `ARRAY_LENGTH`/`ARRAY_TO_JSON`/`STRING_TO_ARRAY`, `ARRAY_AGG` (ordered and `DISTINCT`), `INTERVAL` literals (`'1 day'`, `'1' DAY`, `'1-2'`, signed components such as `'1 day -2 hours'`, which normalizes to `22:00:00`; a bare number is seconds, so `'90'` is `00:01:30` and `'1 day 3'` is `1 day 00:00:03`), `date`/`timestamp` `+`/`-` interval arithmetic with month-end clamping, typed literals (`DATE '...'`, `TIMESTAMP '...'`), `::` casts to `date`/`timestamp`/`int`/`boolean`/`json[b]`, array casts (`'{1,2}'::int[]`, `ARRAY[...]::text[]`), and `date`/`timestamp` subtraction to an interval. |
| `mysql` | Backtick or ANSI double-quoted identifiers, `?` parameters, `#` comments, backslash string escapes, `LIMIT offset, count`, `SHOW TABLES`, `CONCAT`, `IFNULL`, `NULLIF`, `ON DUPLICATE KEY UPDATE`, `REPLACE INTO`, `INSERT IGNORE`, `GROUP_CONCAT`, `CAST(... AS SIGNED|UNSIGNED)`, `DATE_FORMAT`, `STR_TO_DATE`, `DATEDIFF`, `TIMESTAMPDIFF`, `UNIX_TIMESTAMP`, `FROM_UNIXTIME`, `YEAR`/`MONTH`/`DAY`/`HOUR`/`MINUTE`/`SECOND` extractors, and the `SUBSTRING_INDEX`, `FIND_IN_SET`, `ISNULL`, `TRUNCATE`, `BIN`, and `CONV` string helpers, plus `DATE_ADD`/`DATE_SUB`/`ADDDATE`/`SUBDATE` with `INTERVAL <expr> <unit>` (month arithmetic clamps to the month end), and the `JSON_SET`/`JSON_REMOVE`/`JSON_KEYS` mutators on one shared path walker. String comparison, grouping, `DISTINCT`, set operations, joins, `IN`, `BETWEEN`, `min`/`max`, and ordering use a case- and accent-insensitive PAD SPACE collation; `LIKE` folds case and accents but keeps trailing spaces significant. Ascending order puts NULL first and descending order puts NULL last; `NULLS FIRST`/`NULLS LAST` is rejected. |
| `sqlite` | `?`, `?NNN`, `:name`, `@name`, and `$name` parameters; ANSI or backtick identifiers; `--` and `/* */` comments; `LIMIT offset, count`; ASCII case-insensitive `LIKE`; case-sensitive `GLOB` with `*`, `?`, and `[...]` classes; `CASE`; `typeof`; `INSERT OR REPLACE`/`IGNORE`; `ON CONFLICT`; JSON1 operators; `WITHOUT ROWID`; `AUTOINCREMENT`; savepoints; window functions; and the documented `PRAGMA` set. |

`GREATEST` and `LEAST` follow the dialect's null rule:

| Dialect | `GREATEST(1, NULL, 3)` | Rule |
| --- | --- | --- |
| `postgres` | `3` | Null arguments are ignored; the result is null only when every argument is null. |
| `mysql` | `NULL` | A null in any argument makes the result null. |
| `sqlite` | `42883` | SQLite has no such function. |

```bash
python -m mycelium_ext.connectors.sql --db ./vectors.npz --dialect mysql
```

```sql
SELECT `id`, CONCAT(`title`, '-', `id`) AS label
FROM `documents`
WHERE `tenant` = ?
ORDER BY `id`
LIMIT 1, 2;
```

The MySQL grammar adapter is SQL-text compatibility. It can run over either wire door, but only
`--wire mysql` speaks the MySQL protocol. `ON DUPLICATE KEY UPDATE`, `REPLACE INTO`, and `INSERT
IGNORE` are implemented. `INSERT ... SELECT`, recursive CTEs, and set operations are implemented
through the shared engine. MySQL-specific vector functions remain unsupported; use the native API or
the shared `ORDER BY embedding <-> ...` / `vector_distance(...)` vector ordering.

## MySQL wire

`--wire mysql` starts `mycelium_ext/connectors/sql/mysql_wire_server.py` on port 3306 with MySQL
protocol 4.1, `mysql_native_password`, and trust authentication: any username/password is accepted;
keep the connection on localhost or a trusted network. The door does not advertise or terminate TLS;
use a trusted TLS proxy or a TLS-disabled client on a trusted network. A `CLIENT_SSL` request fails
closed with SQLSTATE `08S01`.

The wire implements:

- handshake v10 and auth switch; `COM_QUERY` text result sets, column
  definitions, EOF, and OK packets; `COM_FIELD_LIST` with `%`/`_` wildcards.
- `COM_STMT_PREPARE`, `COM_STMT_EXECUTE`, `COM_STMT_CLOSE`, `COM_STMT_RESET` with
  typed integer, float, decimal, string, blob, bit, and null parameters and
  binary result rows.
- `COM_PING`, `COM_INIT_DB`, `COM_STATISTICS`, `COM_RESET_CONNECTION`,
  `COM_SET_OPTION`, `COM_QUIT`; multi-statement queries with
  `SERVER_MORE_RESULTS_EXISTS`; MySQL error numbers for shared SQLSTATEs (e.g.
  `42703` -> `1054`).
- `SET NAMES ... [COLLATE ...]`, `SET CHARACTER SET`, `SET @@session.variable`,
  `SET SESSION TRANSACTION ...`, and `SET SESSION/GLOBAL` no-ops for client
  startup probes.
- `SHOW VARIABLES [LIKE ...]`, `SHOW COLUMNS|FIELDS FROM table [LIKE ...]`,
  `SHOW WARNINGS|ERRORS`, `@@variable` reads, `information_schema.schemata`.

```bash
python -m mycelium_ext.connectors.sql --db ./vectors.npz --wire mysql --port 3306
python -m experiments.mysql_wire_receipt
# mysql wire: 9/9 passed, 0 failed
python -m experiments.mysql_prepared_receipt
# mysql prepared: 6/6 passed, 0 failed
```

`tests/test_mysql_pymysql.py` certifies the real PyMySQL client: startup, `SELECT VERSION()`,
parameterized reads and writes, `SHOW TABLES`, transactions, `ping()`, and the unknown-column error
code. `tests/test_mysql_connector.py` certifies MySQL Connector/Python with `prepared=True`:
prepared reads, writes, metadata, and system variables. `tests/test_mysql_wire.py` checks the raw
packet sequence, field list, prepared packets, binary rows, error packets, and `RETURNING`
rejection.

Not implemented: compression, cursors (`COM_STMT_FETCH`), `COM_STMT_SEND_LONG_DATA`, full
`information_schema`/`SHOW VARIABLES` compatibility, and the `mysql` CLI startup probe. Prepared
statements are certified by MySQL Connector/Python; PyMySQL does not use them.

## Transactions

Transactions are per wire connection. `BEGIN` (`START TRANSACTION`) opens one; `COMMIT` applies each
staged write as one `write_batch` WAL frame; `ROLLBACK` discards it. Reads on the same connection
see staged writes, including `INSERT`, `UPDATE`, `DELETE`, aggregates, and vector ordering. Vector
search in a transaction scans exact staged vectors, not an approximate lane.

`SAVEPOINT name`, `RELEASE [SAVEPOINT] name`, and `ROLLBACK TO [SAVEPOINT] name` savepoints work
inside the block. An error aborts; later statements fail with SQLSTATE `25P02` until `ROLLBACK` or
`ROLLBACK TO SAVEPOINT` recovers. `COMMIT` in an aborted transaction rolls back and returns
`ROLLBACK`.

HTTP `/v1/query` is stateless and rejects transaction statements with 400. Use
`/v1/collections/{name}/transaction` for one bounded write batch, or pgwire for multi-statement
transactions.

## Wire behavior

`mycelium_ext/connectors/sql/pgwire_server.py` implements:

- startup, `SSLRequest` refusal (`N`), trust authentication, parameter status, backend key data,
  and `ReadyForQuery`; simple query (`Q`); extended query (`Parse`, `Bind`, `Describe`, `Execute`,
  `Close`, `Sync`, `Flush`, `Terminate`); text-format parameters and results, while binary formats
  fail closed; `RowDescription`, `DataRow`, `CommandComplete`, `EmptyQueryResponse`,
  `PortalSuspended`, `ParseComplete`, `BindComplete`, `CloseComplete`, `ParameterDescription`,
  `NoData`, and `ErrorResponse`.

`Execute` with a positive row limit returns `PortalSuspended` and resumes on the next `Execute`, so
a client can page a portal.

## Catalog and types

The key is `text`; the vector column is reported as `vector` in `information_schema` and sent as
JSON text on the wire. Payload scalars map to `boolean`, `bigint`, `double precision`, `json`, and
`text`. The catalog is a snapshot at server start: without `<database>.schema.json`,
`Catalog.from_store()` samples up to 200 rows and infers payload column types (add a field and
restart to refresh). Declared DDL (`CREATE TABLE`, `ALTER TABLE ... ADD COLUMN`) updates the running
catalog and writes `<database>.schema.json`, which `Catalog.from_store()` reads next even when the
collection is empty; a malformed sidecar or one naming another table fails closed.

A declared column the payload never carried reads as `NULL`, like explicit `null`, wherever named:
bare, alias-qualified (`x.n`), on a join, in a `DELETE`/`UPDATE` predicate, and in `RETURNING`. A
write stores only the fields the row had plus assignments, so `UPDATE` never materializes a `NULL`
the row never held. An undeclared name still fails with `42703`.

## Connectors, adapters, and `/srv`

SQL is one family inside the explicit engine-side boundary. The old `mycelium/sql/` package is
retired (`python -m mycelium.sql` is now `python -m mycelium_ext.connectors.sql`). Core `mycelium`
never imports `mycelium_ext`; SQL is optional at runtime.

- `mycelium_ext/adapters/` owns the generic `Adapter` contract, registry, and family
  registration. `adapters/sql/` owns PostgreSQL, MySQL, and SQLite semantics plus the
  shared SQL family: `dialect.py`, `types.py`, `parser.py`, `planner.py`, `catalog.py`,
  `executor.py`; SQLite affinity lives in `adapters/sql/sqlite/affinity.py`.
- `mycelium_ext/connectors/` owns the generic `Connector`, `Principal`, `Binding`,
  `Session`, and `ConnectorSpec` contracts. `connectors/sql/` owns `sql.pgwire`,
  `sql.mysql_wire`, `sql.d1_http`, and `sql.embedded`; packet code lives in
  `pgwire_server.py` and `mysql_wire_server.py`, `embedded.py` owns the in-process
  connector, and `__main__.py` is the SQL runner. `connectors/http_api.py` is the
  adapter-agnostic `http.api` surface; D1 `/query` and `/execute` handlers live in
  `connectors/sql/d1_http.py` and mix into the HTTP handler.
- Adapter ids are `sql.postgres`, `sql.mysql`, `sql.sqlite`, with aliases `postgres`,
  `postgresql`, `pg`, `mysql`, `mariadb`, `sqlite`, `sqlite3`. Connector ids are
  `sql.pgwire`, `sql.mysql_wire`, `sql.d1_http`, `sql.embedded`, `http.api`, with aliases
  `pgwire`, `postgres`, `postgresql`, `mysql`, `mysql_wire`, `d1`, `d1_http`, `embedded`,
  `local`, `sqlite`, `sqlite_embedded`, `http`, `http_api`.
- `mycelium_ext/srv/` owns the typed sidecar contract. `SrvRegistry` is closed;
  `builtin_registry()` exposes `echo`, `l2_topk`, and store-bound `count`/`store_stats`.
  Reserved names `eval`, `exec`, `system`, `run`, `include`, and `require` are never
  callable.
- `srv/` is the process contract and language implementations. The Python Vant sidecar
  stays the compatibility path and serves `/call`; the Vant connector adds `callAsync()`.
  `srv/julia/` and `srv/rust/` are optional runtimes with the same golden vector: Julia
  implements `echo` and `l2_topk`, and Rust adds `snapshot_stats`, `search`, and
  `search_batch`.

The registry receipt is `labs/data/connector_matrix.json`:

```bash
python -m experiments.connector_matrix
python -m experiments.connector_matrix --check
```

Supported pairs: `sql.pgwire` x `sql.postgres`, `sql.mysql_wire` x `sql.mysql`, `sql.d1_http` x
`sql.sqlite`, `sql.embedded` x `sql.sqlite`, and `http.api` x all three adapters. `sqlite_file`
remains out of scope; `sql.embedded` is the in-process SQLite dialect over Mycelium snapshots. See
`labs/PRD_CONNECTORS.md`, `srv/CONTRACT.md`, and the extension contracts: [Extension
contracts](/mycelium/extensions), [Adapters](/mycelium/adapters),
[Connectors](/mycelium/connectors), and [`/srv` and EFI](/mycelium/srv).
