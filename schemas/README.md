# Extension schemas

These schemas define the JSON manifests returned by the three extension
surfaces. They are the machine-readable half of the contracts in
[`docs/EXTENSIONS.md`](../docs/EXTENSIONS.md).

| Schema | Validates | Python producer |
| --- | --- | --- |
| `adapter.schema.json` | `Adapter.describe()` | `adapter_manifest()` |
| `connector.schema.json` | `Connector.describe()` | `connector_manifest()` |
| `srv.schema.json` | `/health` function manifest | `SrvRegistry.manifest()` |

Run the gate from the repository root:

```bash
python scripts/check_extensions.py
```

The gate checks every registered adapter and connector plus the built-in EFI
manifest. It rejects a bad namespaced id, a family mismatch, a non-JSON value, a
bad port, a missing field, and an unexpected connector field.

## Guides

- [Adapter contract](../docs/ADAPTERS.md)
- [Connector contract](../docs/CONNECTORS.md)
- [`/srv` and EFI](../docs/SRV.md)
