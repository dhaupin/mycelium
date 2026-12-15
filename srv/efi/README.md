# EFI: typed external functions

EFI is the sidecar function surface, not arbitrary code execution. A caller
sends a function name and a JSON object. The sidecar looks the name up in a
closed registry, validates the arguments, and returns JSON.

The Python implementation is `mycelium_ext.srv.efi.builtin_registry()`:

- `echo`
- `l2_topk`
- `store_stats` when a backend is supplied
- `count` when a backend is supplied

`mycelium_ext.srv.contract.SrvRegistry` rejects duplicate names, invalid names, and
the reserved names `eval`, `exec`, `system`, `run`, `include`, and `require`.
It validates `args` against `input_schema` and the handler result against
`output_schema`. The Julia sidecar mirrors `echo` and `l2_topk`.

The full contract is [docs/SRV.md](../../docs/SRV.md); the manifest schema is
[schemas/srv.schema.json](../../schemas/srv.schema.json).

## Example

```bash
curl -s -H 'Content-Type: application/json' \
  -d '{"function":"l2_topk","args":{"query":[0,0],"rows":[[1,0],[0,2]],"k":2}}' \
  http://127.0.0.1:8765/call
```

Expected result: indices `[0, 1]` and squared distances `[1.0, 4.0]`.
