---
permalink: adapters
layout: default
title: "Adapter contract"
description: "How to add a semantics family to mycelium: manifest, capabilities, validation, registration, and the SQL example."
---

# Adapter contract

An adapter owns the meaning of a surface. It answers how values are parsed,
coerced, compared, and reported, and which capabilities a connector may rely
on. It does not own a socket, a database path, credentials, or session state.

The base contract is `mycelium_ext.adapters.base.Adapter`. The SQL family is the
reference implementation in `mycelium_ext/adapters/sql/`. Adapters live in the
optional `mycelium_ext` package; the core `mycelium` package never imports them.

## Manifest

```json
{
  "id": "demo.json",
  "version": 1,
  "family": "demo",
  "capabilities": {"stream": true},
  "metadata": {"format": "json"}
}
```

| Field | Rule |
| --- | --- |
| `id` | `<family>.<name>`, lower case, at least one separator |
| `version` | integer >= 1 |
| `family` | lower-case name; must equal the id prefix |
| `capabilities` | string to boolean map; an omitted capability is false |
| `metadata` | JSON-safe descriptive data only |

Family-specific fields are allowed. SQL adds `dialect`, for example
`"dialect": "postgres"`.

The schema is [`schemas/adapter.schema.json`](https://github.com/dhaupin/mycelium/blob/main/schemas/adapter.schema.json).

## Registration

```python
from mycelium_ext.adapters import Adapter, register_adapter

demo = Adapter(
    "demo.json",
    1,
    "demo",
    {"stream": True},
    {"format": "json"},
)
register_adapter(demo)
```

`register_adapter()` validates the manifest and rejects a duplicate id unless
`replace=True`. `get_adapter("demo.json")` resolves it; `adapter_for()` is an
alias for `get_adapter()`. `adapter_manifest()` returns the sorted, JSON-safe
list used by the schema gate.

An adapter family may add a runtime subclass. SQL does this:

```python
from mycelium_ext.adapters.sql import get_sql_adapter

adapter = get_sql_adapter("postgres")
assert adapter.supports("returning")
assert adapter.describe()["dialect"] == "postgres"
```

The subclass keeps the generic manifest fields and adds its family runtime
object, such as a `Dialect`, plus behavior hooks.

`SqlAdapter` also owns dialect behavior hooks: named-parameter prefixes, grammar
gates, rowid and `sqlite_master`, coercion, comparison, IN/BETWEEN, system
variables, SHOW surfaces, and version text. The parser, planner, and executor
call those methods where they exist; some older parser and executor paths still
branch on `dialect.name`. `Engine(dialect=...)`, `parse()`,
`split_statements()`, `build_select_plan()`, and `to_json_filter()` accept a
dialect name, a `Dialect`, or a `SqlAdapter`; the engine passes its adapter
object to the parser and planner so subclass hooks apply on those paths.

## Validation rules

`validate_adapter()` rejects:

- an id or family that is not namespaced lower case;
- an id whose prefix does not equal the family;
- a version below 1 or a boolean version;
- capability keys that are not strings or values that are not booleans;
- metadata that is not JSON-safe, has non-string keys, or contains a non-finite
  float.

The constructor calls the same validator, so an invalid adapter cannot exist
long enough to be registered.

## Capability rules

Capabilities are stable, documented flags. A connector may branch on them, but
must fail closed when a capability is absent. Do not use capabilities to smuggle
runtime objects or version-specific behavior. If a capability changes meaning,
increment the adapter `version`.

SQL examples:

| Adapter | Capability examples |
| --- | --- |
| `sql.postgres` | `returning`, `transactions`, `savepoints`, `vector_order` |
| `sql.mysql` | `binary_results`, `prepared_statements`, `vector_order` |
| `sql.sqlite` | `type_affinity`, `returning`, `prepared_statements` |

## Adding a family

1. Add `mycelium_ext/adapters/<family>/` with the family base and one module per
   adapter.
2. Build the manifests with `Adapter` or a family subclass.
3. Call `register_adapter()` from the family package.
4. Add the family to the connector matrix only when a connector test and a
   behavior test exist.
5. Add tests for the manifest, duplicate rejection, alias lookup, and one real
   semantic operation.
6. Run `python scripts/check_extensions.py`.

## Do not

- Put a socket, principal, database handle, or open file in adapter metadata.
- Let an adapter import a connector. The dependency direction is adapter then
  connector.
- Fork the SQL parser per dialect. SQL dialects share
  `mycelium_ext/adapters/sql/parser.py` and `executor.py`.
- Change an existing adapter's capability meaning without a version bump.
