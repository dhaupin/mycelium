# Mycelium C ABI v2 (read side)

A `cdylib` that exposes the snapshot reader to any engine. Build it, link
`include/myc.h`, and call the symbols below.

| Symbol | Purpose |
| --- | --- |
| `myc_open(root)` | open a data root; returns an opaque handle or null |
| `myc_stats(db, name, &json)` | the snapshot manifest summary |
| `myc_search(db, name, query, dim, k, where_json, &json)` | exact squared-L2 top-k |
| `myc_verify(db, name, &json)` | decode every row (a checksum failure surfaces here) |
| `myc_tick(...)`, `myc_put_many(...)` | the write door; answers `MYC_E_UNSUPPORTED` |
| `myc_close(db)`, `myc_free(text)`, `myc_last_error()` | lifecycle |

Rules:

- Snapshots are named relative to the root (`world.mycs`), never absolute.
- Status codes: `0` ok, `1` handle, `2` argument, `3` io, `4` unsupported,
  `5` internal. On a non-zero code, `myc_last_error()` names the reason.
- JSON results are allocated by the library and released with `myc_free`.
- Panics never cross the boundary: every entry point is wrapped in
  `catch_unwind` and reports `MYC_E_INTERNAL`.
- Engine recipes (Unity P/Invoke, Unreal `Build.cs`) are in
  [`docs/ENGINES.md`](../docs/ENGINES.md).
- The write door belongs to the authoritative Python store
  (`mycelium.world.World`); this runtime names that boundary instead of
  pretending to own a writer.

```bash
cd capi
cargo build --release
python tests/abi_smoke.py     # ctypes: stats, search, verify, write-door refusal
```

The surface is the G8 slice of [`labs/PRD_GAMES.md`](../labs/PRD_GAMES.md).
