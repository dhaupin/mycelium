---
permalink: postgrest
layout: default
title: "PostgREST-style HTTP read slice"
description: "Read-only GET /rest/v1/{table}: select, filters, order, limit, offset, and PostgREST error shape over the shared SQL engine."
---

# PostgREST-style HTTP read slice

Status: stage-2 first slice. Read-only.

`HttpApiServer` serves any table in the configured SQL `Engine` catalog:

```http
GET /rest/v1/{table}?select=id,title&tenant=eq.t1&order=price.desc&limit=10
```

The route uses the same `Engine`, `Catalog`, parser, and result types as the
PostgreSQL wire, MySQL wire, D1, and `/v1/query` surfaces. It does not parse SQL
from the request and does not open a second storage path.

## Query parameters

| Parameter | Meaning |
| --- | --- |
| `select` | Comma-separated column list. `*` or omission returns every column. |
| `order` | Comma-separated `column`, `column.asc`, or `column.desc` list. |
| `limit` | Maximum rows, `0` to `1000`. |
| `offset` | Rows to skip. |
| `apikey` | Accepted and ignored; bearer auth uses `Authorization`. |
| `column=operator.value` | Filter. Repeated filters combine with `AND`. |

Supported operators:

- `eq`, `neq`, `gt`, `gte`, `lt`, `lte`
- `like`, `ilike` (the MySQL and SQLite adapters reject `ilike`)
- `in.(a,b,c)`
- `is.null`, `is.true`, `is.false`
- a `not.` prefix, for example `tenant=not.eq.t1` or `id=not.in.(a,b)`

Unknown parameters, unknown columns, unsupported operators, negative limits,
and limits above 1000 fail with `400`.

## Response

A successful request returns a JSON array of objects:

```json
[{"id": "a", "title": "alpha"}]
```

Errors use the PostgREST envelope:

```json
{"code": "PGRST100", "details": null, "hint": null, "message": "unknown column: missing"}
```

A missing table returns `404` with SQLSTATE `42P01`. Query errors return `400`.
Bearer tokens and scopes are the same as the rest of the HTTP API; the route is
read-only.

## Not in this slice

Embedded resources, column aliases, `or=` groups, full-text operators, row
counts and `Content-Range`, writes, upserts, `Prefer` handling, Supabase Auth,
RLS, Realtime, and Storage are deferred.
