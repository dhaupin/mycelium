# Extension schemas

These schemas define the JSON manifests returned by the extension surfaces
and the data-only algorithm proposal shape. They are the machine-readable half
of the contracts in [`docs/EXTENSIONS.md`](../docs/EXTENSIONS.md) and
[`docs/ALGORITHMS.md`](../docs/ALGORITHMS.md).

| Schema | Validates | Python producer |
| --- | --- | --- |
| `adapter.schema.json` | `Adapter.describe()` | `adapter_manifest()` |
| `connector.schema.json` | `Connector.describe()` | `connector_manifest()` |
| `srv.schema.json` | `/health` function manifest | `SrvRegistry.manifest()` |
| `algo_submission.schema.json` | data-only codec algorithm proposal | `mycelium/store/algo_registry.py` |
| `world.schema.json` | world meta, tick and action records (PRD_GAMES G2) | `mycelium/world.py` |

Run the gate from the repository root:

```bash
python scripts/check_extensions.py
```

The gate checks every registered adapter and connector plus the built-in EFI
manifest. It rejects a bad namespaced id, a family mismatch, a non-JSON value, a
bad port, a missing field, and an unexpected connector field.

## Guides

- [Adapter contract](../docs/ADAPTERS.md)
- [Connector contract](../docs/connector-contract.md)
- [`/srv` and EFI](../docs/SRV.md)
- [Algorithm arena](../docs/ALGORITHMS.md)
