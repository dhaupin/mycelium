---
permalink: sql
layout: default
title: "SQL surface (PostgreSQL, MySQL, and SQLite)"
description: "The SQL surface overview: entry points to the grammar, function list, dialect and wire detail, SQLite/D1 lane, error codes, planner, portable snapshots, and corpus."
---

# SQL surface (PostgreSQL, MySQL, and SQLite)

Status: L2 read slice, L1 write slice, aggregates, planner v1, PostgreSQL, MySQL, and SQLite grammar adapters, a hardened MySQL wire server with prepared statements, and SQLite/D1 support with in-process `sql.embedded` and writable `ATTACH DATABASE`. The server speaks PostgreSQL protocol v3 and MySQL protocol 4.1 over a bounded SELECT surface: joins, derived tables, recursive CTEs, set operations, views, and scalar/IN/EXISTS subqueries. Writes target one table per statement; SQLite snapshots hold multiple tables. It is not a general PostgreSQL or MySQL server and claims no compatibility beyond the messages, grammar, and queries listed on these pages.

The decision record is [labs/PRD_COMPATIBILITY.md](https://github.com/dhaupin/mycelium/blob/main/labs/PRD_COMPATIBILITY.md): PostgreSQL plus `pgwire` is stage 1; a read-only PostgREST-style HTTP slice is stage 2; Supabase parity is deferred; SQLite/D1 is an active lane with no file-format compatibility claim. All three corpora run in one CI pipeline.

## SQL pages

- [SQL grammar](/mycelium/sql-grammar): supported statements, expressions, joins, CTEs, set operations, views, locking clauses, grouping sets, row values, `RETURNING`, `EXPLAIN`, execution notes, and safety.
- [SQL functions](/mycelium/sql-functions): complete PostgreSQL, MySQL, and SQLite allowlists plus aggregate, scalar, window, JSON, table, and set-returning function semantics.
- [SQL dialects and wire servers](/mycelium/sql-dialects): dialect adapters, MySQL wire protocol, transactions, PostgreSQL wire behavior, catalog/types, and the connector/`/srv` boundary.
- [SQLite and D1 SQL lane](/mycelium/sql-sqlite): SQLite affinity, PRAGMA setters, foreign keys, views, triggers, composite keys, `ATTACH DATABASE`, D1 HTTP, and `sql.embedded`.
- [SQL error codes](/mycelium/sql-errors): SQLSTATE code table, MySQL wire error numbers, HTTP status mappings, and error behavior.
- [SQL planner and performance](/mycelium/sql-planner): planner strategies, payload-filter fidelity, key ranges, count shortcuts, write plans, grouped views, and measured performance paths.
- [Serving a portable SQL snapshot](/mycelium/sql-serving): read-only `MYCS3`/`MYCS4` snapshots over wire and HTTP doors, budgets, calibration, and measured read paths.
- [SQL compatibility corpus and tests](/mycelium/sql-corpus): corpus counts and runners, shared conformance cases, wire tests, test commands, and the stage-2 PostgREST-style HTTP slice.

## Run it

```bash
python -m mycelium_ext.connectors.sql \
  --db ./vectors.npz \
  --table documents \
  --key id \
  --vector embedding \
  --host 127.0.0.1 \
  --port 5432 \
  --wire postgres \
  --budget '{"max_candidates":256,"latency_budget_ms":25}'

python -m mycelium_ext.connectors.sql \
  --db ./vectors.npz \
  --host 127.0.0.1 \
  --port 3306 \
  --wire mysql
```

The database must already exist. The server opens it writable unless `--read-only` is passed; `--wire` selects the protocol door and `--dialect` defaults to that wire (`--wire mysql` uses the MySQL grammar; see [SQL dialects](/mycelium/sql-dialects)). It maps `id` to the Mycelium key, `embedding` to the stored vector, and other payload fields to columns.

Connect with a PostgreSQL client or the certified PyMySQL client:

```bash
psql "host=127.0.0.1 port=5432 user=test dbname=test"
```

```python
import pymysql

connection = pymysql.connect(host="127.0.0.1", port=3306, user="test", database="mycelium")
```

```sql
SELECT id, title
FROM documents
WHERE tenant = 'acme'
ORDER BY embedding <-> '[0.1, 0.2, 0.3, 0.4]'
LIMIT 10;
```

The `'[...]'` form is a JSON array. A client that binds a vector parameter can send the same JSON text through `$1`.

See [SQL error codes](/mycelium/sql-errors) for failure codes and [SQL compatibility corpus and tests](/mycelium/sql-corpus) for the test commands and stage-2 PostgREST slice.
