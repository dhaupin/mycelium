---
permalink: extensions
layout: default
title: "Extension contracts"
description: "Adapters, connectors, and /srv: the three extension surfaces, their schemas, and the gates a new family must pass."
---

# Extension contracts

Mycelium keeps the runtime small by putting optional semantics, protocols, and
process bridges behind three extension surfaces. A new SQL dialect, payload
format, wire protocol, or sidecar function should not edit the store or the
public `MyceliumDB` surface. It should register through one of these folders.

| Surface | Owns | Does not own | Schema | Guide |
| --- | --- | --- | --- | --- |
| `mycelium/adapters/` | Grammar, value semantics, coercion, comparison, error mapping, capability flags | Sockets, auth, sessions, process lifecycle | [`schemas/adapter.schema.json`](../schemas/adapter.schema.json) | [Adapters](/mycelium/adapters) |
| `mycelium/connectors/` | Handshake, transport, principals, bindings, sessions, prepared state | SQL grammar, storage, value coercion | [`schemas/connector.schema.json`](../schemas/connector.schema.json) | [Connectors](/mycelium/connectors) |
| `mycelium/srv/` | Typed sidecar functions and the process bridge | Storage ownership, arbitrary code, SQL grammar | [`schemas/srv.schema.json`](../schemas/srv.schema.json) | [/srv and EFI](/mycelium/srv) |

The three surfaces are peers. SQL is one adapter family and one connector
family, not the parent of either. `mycelium/sql/` is retired; its engine lives
under `mycelium/adapters/sql/` and its wire doors live under
`mycelium/connectors/sql/`.

## Golden rules

1. **Namespaced ids.** Every adapter and connector id is
   `<family>.<name>` in lower case, for example `sql.postgres` or `http.api`.
   The id prefix must equal the declared family.
2. **JSON-safe manifests.** `describe()` and `manifest()` return JSON-safe data:
   string keys, finite numbers, no callables, paths, sockets, or runtime
   objects.
3. **No core edits.** A new family registers through `register_adapter()`,
   `register_connector()`, or `SrvRegistry.register()`. It does not edit
   `mycelium/store/`, `mycelium/db.py`, or the default lane.
4. **Fail closed.** Unknown ids, malformed manifests, duplicate names, and
   unsupported capabilities are rejected at registration, not at request time.
5. **Version the contract.** Increment the manifest `version` when a field
   changes meaning. Additive optional fields can stay on the same version.
6. **Prove it.** A family lands with a test for its manifest, its registry
   lookup, and its actual behavior. The connector x adapter matrix must agree.

## Machine gate

The built-in manifests are validated against the committed schemas:

```bash
python scripts/check_extensions.py
```

The command checks every registered adapter and connector plus the built-in
EFI manifest. It rejects a bad id, a family mismatch, a non-JSON value, a bad
port, a missing field, and an unexpected connector field. The same checks run
in `tests/test_extension_contracts.py`, so CI fails before a bad extension can
ship.

## What lives where

```text
mycelium/
  adapters/
    base.py          # Adapter + validate_adapter
    sql/             # built-in SQL family
  connectors/
    base.py          # Connector, Principal, Binding, Session, ConnectorSpec
    sql/             # built-in pgwire, MySQL wire, D1, runner
  srv/
    contract.py      # SrvFunction, SrvRegistry, typed validation
    efi.py           # built-in echo, l2_topk, store_stats, count
schemas/
  adapter.schema.json
  connector.schema.json
  srv.schema.json
```

The runtime imports only the built-in families it ships. A third-party package
registers its own adapter or connector at import time and keeps its optional
dependencies out of the base install.

## Next

- [Adapter contract](/mycelium/adapters)
- [Connector contract](/mycelium/connectors)
- [/srv and EFI](/mycelium/srv)
