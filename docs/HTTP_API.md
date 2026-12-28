---
permalink: http-api
layout: default
title: "JSON HTTP API (stage 2)"
description: "mycelium_ext/connectors/http_api_server.py is the stage-2 HTTP surface from the SQL decision record."
---

# JSON HTTP API (stage 2)

`mycelium_ext/connectors/http_api_server.py` is the stage-2 HTTP surface from the SQL decision record.
It reuses the `Engine`, `Catalog`, `SearchBudget`, and result objects of the PostgreSQL wire server; it
is not a second SQL parser. The optional `mycelium_ext` package owns it, and core `mycelium` never
imports it. It serves one Mycelium database over standard-library HTTP with JSON endpoints, Prometheus
text metrics, and optional bearer-token auth (read, write, admin scopes). Bind it to localhost or put it
behind a trusted proxy.

## Run it

```bash
mycelium serve-http ./corpus.npz \
  --table documents \
  --key id \
  --vector embedding \
  --host 127.0.0.1 \
  --port 8080 \
  --max-concurrent 8 \
  --request-timeout 5 \
  --native-threads 1 \
  --token "$HTTP_TOKEN"
```

Set `HTTP_TOKEN` to a bearer token, or omit `--token` for an unauthenticated loopback
server.

For a read-only replica set over one flushed snapshot:

```bash
mycelium serve-http ./corpus.npz --read-only --workers 4 --warm-index --port 8080
```

`--read-only` rejects writes with HTTP `403` and code `42501`. `--portable` serves the positional `PATH`
snapshot in place; it is read-only by construction, `/health` reports `portable: true`, and writes answer
`403` / `42501` (T318-SQL-45K78). `--workers` above 1 and `--warm-index` are refused with `--portable`
because the replica cluster reads a saved snapshot and a portable index is rebuilt on open. `--sql-dialect
postgres|mysql|sqlite` selects the `/v1/query` grammar; the default is `postgres` (see
[SQL.md](/mycelium/sql)). `--cors` sets `Access-Control-Allow-Origin` (default `*`); `--max-body` caps
request bodies (default 1 MiB); `--max-concurrent` caps in-flight requests (excess gets `503` / `53300`
with `Retry-After: 1`); and `--request-timeout` bounds socket reads (a timed-out body gets `408` /
`57014`). See [SERVICE.md](/mycelium/service).

`--native-threads N` sets the native Rayon scan pool before the first search (use `1` when one request
runs per worker thread to avoid oversubscribing; `MYCELIUM_NATIVE=off` uses the Python path). `--nprobe`
and `--candidates` override the stored IVF settings at startup.

`--workers N` starts N read-only processes on one `SO_REUSEPORT` port; it needs `--read-only` and a
flushed snapshot, and is POSIX-only. The parent opens the snapshot (and warms the index with
`--warm-index`) before forking so workers share arrays copy-on-write; `--no-preload` opens a separate
database per worker. Forked workers disable the native Rayon pool unless `--native-in-workers` opts back
in; each has its own metrics and `worker_id`.

## Endpoints

| Method | Path | Body fields | Query fields | Purpose |
| --- | --- | --- | --- | --- |
| `GET` | `/health` | - | - | Version, count, dimension, `readonly` and `portable` flags, `concurrent_reads`, `max_concurrent`, `request_timeout`, `worker_id`, the caller `scope`, `d1` health, `calibration`, and the loaded index (`name`, `nlist`, `nprobe`, `candidates`) or null. |
| `GET` | `/` | - | - | Alias of `/health`. |
| `GET` | `/v1/metrics` | - | - | Per-process Prometheus text counters and gauges for connections, requests, admission, errors, durations, response statuses, and database gauges. |
| `GET` | `/v1/tables` | - | - | Collection and column metadata; each column includes `name`, `type`, `declared_type`, and `nullable`. |
| `GET` | `/rest/v1/{table}` | - | `select`, `order`, `limit`, `offset`, `apikey` | Read-only PostgREST-style table slice with column filters (`eq`, `neq`, `gt`, `gte`, `lt`, `lte`, `like`, `ilike`, `is`, `in`, and `not.`); `apikey` is accepted and ignored. See [POSTGREST.md](/mycelium/postgrest). |
| `POST` | `/v1/query` | `sql`, `params`, `max_rows` | - | Execute one SQL statement; `params` is optional and `max_rows` defaults to 1000 (maximum 1000). |
| `POST` | `/query` | `sql`, `params`, `max_rows` | - | D1-style SQLite query: one object or a batch of up to 100 objects, with D1 result objects and metadata. |
| `POST` | `/execute` | `sql`, `params`, `max_rows` | - | D1-style SQLite write or query endpoint with the same body and response shape. |
| `POST` | `/d1/query` | `sql`, `params`, `max_rows` | - | Alias of `/query`. |
| `POST` | `/d1/execute` | `sql`, `params`, `max_rows` | - | Alias of `/execute`. |
| `POST` | `/v1/d1/query` | `sql`, `params`, `max_rows` | - | Alias of `/query`. |
| `POST` | `/v1/d1/execute` | `sql`, `params`, `max_rows` | - | Alias of `/execute`. |
| `POST` | `/v1/collections/{name}/search` | `vector`, `k`, `where`, `budget`, `source` | - | Vector search; returns `matches` and `explain`. |
| `POST` | `/v1/collections/{name}/search-batch` | `vectors`, `k`, `where` | - | Up to 64 vectors in `vectors`, with optional `k` and `where`; returns `results`, one list per vector. |
| `GET` | `/v1/collections/{name}/stats` | - | - | Database stats (`db.stats()`) with `count` scoped to the collection. |
| `GET` | `/v1/collections/{name}/records` | - | `limit`, `after`, `before`, `prefix`, `vectors` | Key-ordered page; returns `records`, `next_after`, and `has_more`. |
| `GET` | `/v1/collections/{name}/records/{key}` | - | - | One record as `key`, `vector`, and `payload`. |
| `PUT` | `/v1/collections/{name}/records/{key}` | `vector`, `payload` | - | Upsert one record; `payload` is optional. |
| `POST` | `/v1/collections/{name}/records/{key}` | `vector`, `payload` | - | Upsert one record; `payload` is optional. |
| `POST` | `/v1/collections/{name}/records` | `records` (`key`, `vector`, `payload`) | - | Upsert up to 1000 records; `payload` is optional. |
| `POST` | `/v1/collections/{name}/transaction` | `operations` (`op`, `key`, `vector`, `payload`) | - | Apply up to 1000 put/delete operations as one `write_batch` frame; `put` uses `vector` and optional `payload`, `delete` uses `key`. |
| `DELETE` | `/v1/collections/{name}/records/{key}` | - | - | Delete one record. |

### Query

```bash
curl -s http://127.0.0.1:8080/v1/query \
  -H 'Content-Type: application/json' \
  -d '{
    "sql": "SELECT id, title FROM documents WHERE tenant = $1 ORDER BY id",
    "params": ["acme"],
    "max_rows": 100
  }'
```

With `--sql-dialect mysql`, the same endpoint accepts backticks, `?` parameters, and `LIMIT offset,
count`:

```bash
curl -s http://127.0.0.1:8080/v1/query \
  -H 'Content-Type: application/json' \
  -d '{"sql": "SELECT `id` FROM `documents` LIMIT 1, 2"}'
```

Response:

```json
{
  "columns": [{"name": "id", "oid": 25, "size": -1}],
  "rows": [["doc-1"]],
  "tag": "SELECT 1"
}
```

`EXPLAIN` and `EXPLAIN ANALYZE` work through the same endpoint. The single `QUERY PLAN` value is a JSON
string, exactly as on the PostgreSQL wire.

### D1-style SQLite endpoints

`POST /query` and `POST /execute` are the D1-shaped door. They always use the `sqlite` grammar, even when
`--sql-dialect postgres` or `--sql-dialect mysql` is set for `/v1/query`. `/d1/query`, `/d1/execute`,
`/v1/d1/query`, and `/v1/d1/execute` are aliases.

```bash
curl -s http://127.0.0.1:8080/query \
  -H 'Content-Type: application/json' \
  -d '{
    "sql": "SELECT id, title FROM documents WHERE tenant = ? ORDER BY id",
    "params": ["acme"]
  }'
```

```json
{"success": true, "errors": [], "messages": [], "result": [
  {"success": true,
   "results": [{"id": "doc-1", "title": "Example"}],
   "meta": {"changed_db": false, "changes": 0, "duration": 0.0004,
            "last_row_id": 0, "rows_read": 1, "rows_written": 0,
            "size_after": 4096, "timings": {"sql_duration_ms": 0.4}}}
]}
```

`/execute` uses the same body and response. A write returns its affected-row count in `changes` and
`rows_written`, and sets `changed_db` when it changes rows or runs DDL or a pragma write; an insert
returns the last primary key in `last_row_id`. Mycelium keys are text, so `last_row_id` is a string for
an insert and `0` when none was inserted. `rows_read` counts returned rows, not index reads; `size_after`
is snapshot plus WAL bytes; `duration` is seconds and `timings.sql_duration_ms` repeats it in
milliseconds.

`/query` and `/execute` accept one object or a JSON array of up to 100 objects (`sql`, `params`,
`max_rows`); `result` has one page per entry. SQ7 runs the whole batch in one transaction: all statements
commit together or roll back on the first failure, and later statements see earlier writes. DDL is
accepted only as a single statement; a batch with DDL fails HTTP `400` / code `22023`. `CREATE VIEW`,
`DROP VIEW`, `CREATE TRIGGER`, and `DROP TRIGGER` follow that rule. `BEGIN`, `COMMIT`, `ROLLBACK`,
`SAVEPOINT`, `ATTACH`, `DETACH`, `SHOW`, `SET`, `DISCARD`, and `EXPLAIN` are rejected with the D1 error
shape. Writes need `write` or `admin` scope and a writable database; a read-only server answers `403` with
`success: false`.

### Search

```bash
curl -s http://127.0.0.1:8080/v1/collections/documents/search \
  -H 'Content-Type: application/json' \
  -d '{
    "vector": [0.1, 0.2, 0.3, 0.4],
    "k": 10,
    "where": {"tenant": "acme"},
    "budget": {"max_candidates": 256, "recall_target": 0.95}
  }'
```

The response contains `matches` (`key`, `distance`, `payload`) and the `SearchExplain` record from
`search_with_budget()`. Start with a measured receipt so `budget.recall_target` chooses a fixed plan:

```bash
python -m mycelium serve-http ./vectors.npz --calibration labs/data/search_perf_1m.json
```

The server validates the receipt against the open index and dimension at startup and fails closed on a
mismatch; `/health` reports `calibration: {index, dim, lane, rows}` or `null`.

### Records

```bash
curl -s 'http://127.0.0.1:8080/v1/collections/documents/records?limit=50&vectors=1'
curl -s http://127.0.0.1:8080/v1/collections/documents/records/doc-1
curl -s -X PUT http://127.0.0.1:8080/v1/collections/documents/records/doc-2 \
  -H 'Content-Type: application/json' \
  -d '{"vector":[0,1,0,0],"payload":{"title":"new"}}'
```

### Atomic transaction

```bash
curl -s -X POST http://127.0.0.1:8080/v1/collections/documents/transaction \
  -H 'Content-Type: application/json' \
  -d '{
    "operations": [
      {"op": "put", "key": "doc-2", "vector": [0,1,0,0], "payload": {"title": "new"}},
      {"op": "delete", "key": "doc-old"}
    ]
  }'
```

The response is `{"written": 1, "deleted": 1, "count": 3}`. All operations are validated before
`write_batch` is called, and the whole list is one WAL frame. A read-only database answers HTTP `403` with
code `42501`. Record pages return `next_after` and `has_more`; `next_after` is an exclusive keyset cursor
stable for one page sequence, not a snapshot transaction across writes.

## Errors

Most endpoints use one envelope:

```json
{"error": {"message": "collection not found: nope", "code": "42P01"}}
```

`/rest/v1/{table}` uses `{"code": ..., "details": ..., "hint": ..., "message": ...}`. D1 `/query` and
`/execute` use `success: false`, `errors` entries with `code` and `message`, `messages: []`, and
`result: null`. `SQLError` keeps its SQLSTATE code. Validation is `22023`; numeric overflow `22003`; auth
`401`; read-only writes `403` / `42501`; missing records `404` / `02000`; timeout `408` / `57014`;
unexpected errors `XX000`, with no traceback.

## Security and limits

The site threat model, authorization matrix, and residual risks are in
[SITE_SECURITY.md](/mycelium/site-security).

- Authentication is optional bearer tokens with read/write/admin scopes. There are no users, sessions,
  per-row policies, or token expiry.
- There is no TLS: use a reverse proxy for transport encryption. There is no streaming response or
  compression. `--request-timeout` bounds socket reads for one request; an idle keep-alive or header
  timeout closes the connection, while a timed-out body returns `408`/`57014`.
- One database is served per process: `/v1/collections/{name}` checks `name` in the SQL catalog and
  operates on the served database, while SQLite schemas can hold multiple tables for `/v1/query`,
  `/v1/tables`, and `/rest/v1/{table}`. `--workers N` runs N read-only processes over one snapshot; each
  has its own counters, the default preload shares warmed arrays copy-on-write, and `--no-preload` trades
  memory for isolation.
- Writes take the normal Mycelium writer lock. A writable database serializes reads and writes inside the
  process. A read-only database allows concurrent searches and record reads; `GET /health` reports
  `concurrent_reads: true`.
- `--max-concurrent` caps in-flight request handling. A full server returns `503` with code `53300` and
  `Retry-After: 1`; it does not queue without bound.
- `/v1/metrics` exposes per-process connection, in-flight, admission, error, duration, and response-status
  counters. `admission_queue_depth` is always zero because admission is fail-fast;
  `admission_rejections_total` counts the `503` path.
- A rejection before the body is read (`401`, `403` for a missing write scope, `405` for an unknown
  method, `503` from a full admission queue) still drains it: length is validated, capped at `--max-body`,
  and read under `drain_timeout` (1 s default) before the connection closes. Closing with unread bytes
  sends an RST that destroys the caller's response (Windows reports `WinError 10053` instead of `403`);
  closing either way prevents keep-alive desynchronization.
- `--max-body` defaults to 1 MiB. A negative, non-integer, oversized, or truncated `Content-Length` is
  `400`. Non-D1 endpoints require a JSON object (`400` otherwise); D1 `/query` and `/execute` also accept
  a JSON array batch. `NaN` and `Infinity` are rejected.
- `k`, page `limit`, `max_rows`, and transaction operation counts cap at `1000`, and a search batch
  accepts up to 64 vectors. Values above a cap are a `400`.
- Boolean query parameters (`vectors`) accept `1`/`true`/`yes`/`on` or `0`/`false`/`no`/`off`; any other
  value is a `400`.
- The API is not a replacement for the PostgreSQL wire path. Use `pgwire` for clients that already speak
  SQL.

## Tests

```bash
python -m pytest -q tests/test_http_api.py tests/test_http_replicas.py \
  tests/test_sqlite_http.py
python -m experiments.sqlite_http_receipt
```

The tests start a real `ThreadingHTTPServer` and exercise health, catalog, SQL, `EXPLAIN`, search, record
CRUD, pagination, auth, read-only rejection, CORS, malformed JSON, bad `Content-Length`, oversized bodies,
transaction caps, scoped-key write rejection, the `max_concurrent` `503` path, request timeouts, metrics,
a two-worker read-only replica set, and the D1 `/query` and `/execute` surface. The receipt is
`labs/data/sqlite_http_receipt.json`.

## Authentication

Configure the optional bearer token with `--token` (admin scope), or pass
`--api-key TOKEN:read|write|admin` one or more times. `read` allows GET/query/search; `write` and `admin`
also allow puts, deletes, transactions, and D1 writes. If any token or key is set, every route (including
`/health`) needs `Authorization: Bearer ...`; with none set, the server is open as admin.

Portable `MYCS4` snapshots use the separate read-only `python -m mycelium serve-snapshots`, with the same
scopes plus an optional per-token snapshot allow list. See [REMOTE.md](/mycelium/remote).
