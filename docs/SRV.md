---
permalink: srv
layout: default
title: "/srv and EFI"
description: "The typed sidecar process contract, function manifest, argument validation, error codes, and the Python, Julia, and Rust implementations."
---

# /srv and EFI

`/srv` is the optional out-of-process bridge. It is for runtimes that should not
be linked into the main Python process: a sidecar, a Julia kernel, or a future
language runtime. It is not a second database and it never evaluates source
text. The Python contract lives in `mycelium_ext.srv`; the core `mycelium`
package never imports it.

EFI means typed external functions. The sidecar exposes a closed registry of
named functions. A caller sends a function name and a JSON object. The sidecar
validates the arguments, calls the handler, validates the result, and returns
JSON.

## Process contract

- Bind to loopback by default.
- Require a token before reading a request body when a token is configured.
- Cap request bodies and result sizes.
- Expose a closed set of typed functions. Never evaluate source text.
- Leave `/health` readable without a token; the reference Python sidecar checks tokens before every `POST`. The Julia spike requires a configured token on every route.
- Report `srv_contract` and the function manifest in `/health`.
- Use stable error codes and JSON bodies.
- A sidecar failure must not corrupt the store or the caller.

| Route | Method | Purpose |
| --- | --- | --- |
| `/health` | GET | liveness, contract version, function manifest |
| `/call` | POST | `{ "function": "name", "args": {...} }` |
| `/stop` | POST | graceful shutdown; admin token |

The shared process text is in [`srv/CONTRACT.md`](https://github.com/dhaupin/mycelium/blob/main/srv/CONTRACT.md).

## Function manifest

```json
{
  "name": "l2_topk",
  "description": "Return stable top-k squared L2 matches for a query and rows.",
  "input_schema": {
    "type": "object",
    "required": ["query", "rows"],
    "properties": {
      "query": {"type": "array", "items": {"type": "number"}},
      "rows": {"type": "array", "items": {"type": "array"}},
      "k": {"type": "integer", "minimum": 1}
    }
  },
  "output_schema": {"type": "object", "properties": {
    "indices": {"type": "array", "items": {"type": "integer"}},
    "distances": {"type": "array", "items": {"type": "number"}}
  }}
}
```

The `/health` body includes `"srv_contract": 1` and `"functions": [...]`; the
Python sidecar also reports its own connector `"contract": 2`.
The schema is [`schemas/srv.schema.json`](https://github.com/dhaupin/mycelium/blob/main/schemas/srv.schema.json).

## Registration

```python
from mycelium_ext.srv import SrvFunction, SrvRegistry

schema = {"type": "object", "required": ["a", "b"],
          "properties": {"a": {"type": "number"}, "b": {"type": "number"}}}
out = {"type": "object", "required": ["sum"],
       "properties": {"sum": {"type": "number"}}}
registry = SrvRegistry()
registry.register(SrvFunction(
    "add", "Add two numbers.", lambda args: {"sum": args["a"] + args["b"]}, schema, out
))
assert registry.call("add", {"a": 2, "b": 3}) == {"sum": 5}
```

`SrvRegistry.register()` validates the function and rejects a duplicate name.
`SrvRegistry.call()` validates `args` against `input_schema` before the handler
runs, and validates the handler result against `output_schema` after it runs.
A bad input is `EFI_BAD_ARGUMENT` (400). A bad result is `EFI_BAD_OUTPUT` (500).

## Typed validation

The runtime validator supports the JSON Schema subset used by the built-ins:
`type` (`object`, `array`, `string`, `integer`, `number`, `boolean`, `null`, or
a list), `required`, `properties`, `additionalProperties` (`false` or a schema),
`items`, `enum`, and `minimum`/`maximum`/`minLength`. A malformed schema is
`EFI_BAD_SCHEMA` (500); booleans are not integers.

## Error codes

| Code | Status | Meaning |
| --- | --- | --- |
| `EFI_FORBIDDEN` | 403 | a reserved name was called |
| `EFI_NOT_FOUND` | 404 | the name is not registered |
| `EFI_BAD_ARGUMENT` | 400 | args are not an object or do not match the schema |
| `EFI_BAD_SCHEMA` | 500 | the function schema is malformed |
| `EFI_BAD_OUTPUT` | 500 | the handler result does not match the schema |

Reserved names are `eval`, `exec`, `system`, `run`, `include`, and `require`.
They are rejected at registration and at call time. No public endpoint accepts
source text.

## Built-in functions

`mycelium_ext.srv.builtin_registry()` registers:

| Name | Input | Output |
| --- | --- | --- |
| `echo` | any object | the same object |
| `l2_topk` | `query`, `rows`, optional `k` | stable indices and squared distances |
| `store_stats` | object | backend stats, when a backend is bound |
| `count` | optional filters | `{count}`, when a backend is bound |

## Environment variables

The Julia and Rust runtimes read the same process environment; command-line defaults apply when a variable is unset.

| Variable | Default | Purpose |
| --- | --- | --- |
| `MYCELIUM_SRV_HOST` | `127.0.0.1` | Bind address. |
| `MYCELIUM_SRV_PORT` | `8767` for Rust, `8766` for Julia | Listen port. |
| `MYCELIUM_SRV_TOKEN` | empty | When set, required on every route in the `X-Mycelium-Token` header. |
| `MYCELIUM_SRV_DATA` | `.` | Snapshot root directory; snapshot names stay relative to it. |

## Python, Julia, and Rust

The reference Python sidecar lives at
`integrations/vant/srv/mycelium-sidecar/`. It serves `/call`, reports
`srv_contract`, and exposes the manifest. `srv/python/` documents the launch
path.

`srv/julia/` is the optional second runtime spike. It mirrors `echo` and
`l2_topk` and the same golden vector. Julia is not a base dependency and is not
in CI.

The committed fixture `srv/rust/tests/fixtures/corpus.mycs3` is the shared
contract: the Rust sidecar and `tests/test_srv_fixture.py` both assert
`expected.json`, and `tests/test_srv_fixture_sql.py` pins the same bytes to the
SQL surface. A `WHERE` clause and the JSON `where` filter must select the same
keys for `=`, `<>`, `>`, `>=`, `<`, `<=`, `IN`, `AND`, and `OR`
(T319-SQL-S2FQQ), so a runtime adopting an operator has an oracle.

`srv/rust/` is the optional third runtime. It mirrors `echo` and `l2_topk`
with the same golden vector, and adds `snapshot_stats`, `search`, and
`search_batch` over a `MYCS3` snapshot decoded by `mycelium-core`. Rust is not
a base dependency; the optional `rust-srv` CI job runs its format, clippy, and
tests.

## Filter language

`search` and `search_batch` take a `where` object that is the same language as
`mycelium/filters.py`, not a subset (T325-SRV-TDDJ0):

| Form | Meaning |
| --- | --- |
| `{"field": value}` | equality; arrays and objects compare structurally |
| `{"field": {"$eq": v}}` | equality |
| `{"field": {"$ne": v}}` | inequality |
| `{"field": {"$in": [...]}}` / `$nin` | membership |
| `{"field": {"$gt": v}}`, plus `$gte`, `$lt`, `$lte` | typed range: numbers compare numerically, strings by code point |
| `{"field": {"$exists": true}}` (or `false`) | presence, the explicit way to select a missing field |
| `{"$and": [...]}` / `{"$or": [...]}` | combinators, nestable |

A missing field never matches a field operator, a boolean is never a number, and
an unknown or malformed operator matches nothing so a bad request narrows
instead of widening. The Rust tests in `srv/rust/src/lib.rs` and
`srv/rust/tests/filter.rs` pin the nine predicates the SQL oracle uses on
`corpus.mycs3`, so the two surfaces stay on one language.

## Gate

```bash
python -m pytest -q tests/test_srv_efi.py tests/test_extension_contracts.py
python scripts/check_extensions.py
```

The schema gate checks the built-in manifest. The tests check reserved names,
duplicate rejection, unknown functions, bad arguments, and bad output.

## Do not

- Add an `eval`, shell, or dynamic import endpoint.
- Return a raw exception object, a callable, or a non-finite number.
- Put storage ownership in a sidecar. It may call a backend; it does not become
  the database.
- Require Julia, Rust, or any optional runtime for the base install. Julia is not
  in CI; Rust runs in its own `rust-srv` job.
