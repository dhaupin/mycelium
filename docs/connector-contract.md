---
permalink: connectors
layout: default
title: "Connector contract"
description: "How to add a protocol or transport to mycelium: connector spec, principal, binding, session, registry, and matrix."
---

# Connector contract

A connector owns the door. It handles transport, handshake, authentication,
principal binding, session state, and protocol errors. It calls an adapter for
semantics and the store for data. It does not own SQL grammar or value coercion.

The base contract is `mycelium_ext.connectors.base.Connector`. The built-in
connectors are `sql.pgwire`, `sql.mysql_wire`, `sql.d1_http`, `sql.embedded`,
and `http.api`. Connectors live in the optional `mycelium_ext` package; the
core `mycelium` package never imports them.

## Manifest

```json
{
  "id": "demo.tcp",
  "version": 1,
  "family": "demo",
  "transport": "tcp",
  "default_port": 9999,
  "default_adapter": "demo.json",
  "description": "Demo connector"
}
```

| Field | Rule |
| --- | --- |
| `id` | `<family>.<name>`, lower case, at least one separator |
| `version` | integer >= 1 |
| `family` | lower-case name; must equal the id prefix |
| `transport` | lower-case transport name, such as `tcp` or `http` |
| `default_port` | `null` or 1..65535 |
| `default_adapter` | `null` or a namespaced adapter id |
| `description` | non-empty string |
| `supported_adapters` | optional `null` or list of unique namespaced adapter ids; `default_adapter` must be listed when both are set |
| `capabilities` | optional string-to-boolean map; omitted means empty |

The schema is [`schemas/connector.schema.json`](https://github.com/dhaupin/mycelium/blob/main/schemas/connector.schema.json).
No other manifest fields are allowed. Connector-specific options belong in the
session or binding, not in ad hoc manifest keys.

## Registration

```python
from mycelium_ext.connectors import Connector, ConnectorSpec, register_connector

class DemoConnector(Connector):
    spec = ConnectorSpec(
        "demo.tcp",
        1,
        "demo",
        "tcp",
        9999,
        "demo.json",
        "Demo connector",
    )

register_connector(DemoConnector())
```

`register_connector()` validates the spec and rejects a duplicate id unless
`replace=True`. `get_connector("demo.tcp")` resolves it.
`connector_manifest()` returns the sorted manifest list used by the schema gate.

## Principal, binding, and session

`Principal` is the authenticated caller. Roles are `read`, `write`, and
`admin`; an unknown role is rejected when checked. Trust-only connectors still
carry a principal, so the session shape does not change when real auth lands.

`Binding` maps a connector surface to an engine target. SQL adds
`SchemaBinding` for database, table, collection, key, vector, and payload
columns. A binding must expose `describe()` so session metadata stays JSON-safe.

`Session` is per-connection state. It records the connector, adapter, principal,
binding, transaction flag, and prepared names. It never stores raw secrets.

```python
from mycelium_ext.connectors import Binding, Principal, Session

session = Session(
    "demo.tcp",
    "demo.json",
    Principal("reader", ("read",), "token"),
    Binding("demo.collection", "notes", {"dim": 4}),
)
assert session.describe()["in_transaction"] is False
```

## Server and session hooks

`Connector.create_server(engine, host, port, **options)` is the server factory.
A connector that owns a listener overrides it; the base class stub raises
`NotImplementedError`. `D1Mixin` adds the `/query` and `/execute` routes to
`HttpApiServer`'s handler, and `sql.d1_http` creates that server.
`Connector.session(...)` is the default session factory and can be overridden
when a protocol needs more state.

## The matrix

`mycelium_ext.connectors.connector_matrix()` lists every connector x adapter pair.
A pair is `supported` when the connector lists the adapter in
`supported_adapters`, or, when that list is absent, when `default_adapter`
matches or is `null` (adapter-agnostic). `experiments/connector_matrix.py`
writes the receipt and `--check` gates it.

A connector may serve more than one adapter. An adapter may run over more than
one connector. Do not encode a 1:1 assumption in the registry.

## Validation rules

`validate_connector_spec()` rejects:

- an id or family that is not namespaced lower case;
- an id whose prefix does not equal the family;
- a version below 1 or a boolean version;
- a transport that is not a lower-case name;
- a default port outside 1..65535, including a boolean;
- a default adapter that is not `null` or a namespaced id;
- a `supported_adapters` list with a non-namespaced id, a duplicate, or a
  `default_adapter` not in the list;
- capability keys that are not strings or values that are not booleans;
- an empty description.

`register_connector()` additionally rejects a connector that does not define a
`ConnectorSpec` or a callable `create_server`.

## Adding a connector

1. Add `mycelium_ext/connectors/<family>/` with the family base and one module per
   connector.
2. Define a `ConnectorSpec` and a `Connector` subclass.
3. Implement `create_server()` when the connector owns a listener, or document
   why it is a route mixin.
4. Add a binding type when the surface needs more than the generic binding.
5. Call `register_connector()` from the family package.
6. Add a test for the manifest, duplicate rejection, one real request, and the
   matrix row.
7. Run `python scripts/check_extensions.py`.

## Do not

- Put SQL grammar or value coercion in a connector.
- Put a raw token or password in `Session.describe()`.
- Bind to a public interface by default. The built-in PostgreSQL and MySQL
  wire connectors bind to loopback and use trust auth.
- Add a connector without a receipt or a real-client test.
