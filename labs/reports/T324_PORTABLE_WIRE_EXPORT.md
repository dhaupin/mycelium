# T324-SQL-0MMY0: portable artifact over both wire doors, export without a reload

**Status:** done
**Date:** 2026-12-21
**Receipts:** `labs/data/export_cost.json`, `labs/data/export_cost_1m.json`

## What was already there

T318-SQL-45K78 gave `python -m mycelium_ext.connectors.sql` a `--portable` flag
that opens the artifact with `MyceliumDB.open_portable` and forces
`readonly=True`. The engine side was covered by `tests/test_sql_portable.py`
(SQLSTATE `25006` on a write).

Two gaps were left:

1. Nothing proved the flag over an actual wire protocol, so a regression in
   either server's error path would have shipped silently.
2. The MySQL door had no mapping for `25006`, so a refused write arrived as
   `1105` (`ER_UNKNOWN_ERROR`) instead of the code a read-only MySQL server
   sends.

## What changed

- `tests/test_sql_portable_wire.py` runs both doors against a real `MYCS3`
  artifact with the real drivers. For pgwire (`pg8000`) and MySQL (`pymysql`):
  `SELECT`, `SHOW`, and the catalog read the snapshot; `INSERT` and
  `CREATE TABLE` are refused; the artifact's SHA-256 is unchanged afterwards;
  and no `.wal`, `.lock`, or delta file appears beside the artifact. The last
  check is the "read-only by construction" claim: nothing was created to serve
  it.
- `MYSQL_ERROR_CODES` maps `25006 -> 1290` (`ER_OPTION_PREVENTS_STATEMENT`,
  the code a server started with `--read-only` sends).
- `MyceliumDB.export_portable()` now writes `self.store` directly. Before, a
  local handle flushed, then `export_snapshot(self.path)` loaded the whole
  snapshot again before writing the artifact. The handle already holds the
  store, so the reload was pure waste. `export_snapshot(path)` stays for
  callers that hold only a path (shard export, experiments, tests).
- `tests/test_portable_reexport.py` pins the behaviour: the export path is
  called with `mycelium.portable.MyceliumKV.load` patched to raise, so a
  regression that reintroduces the reload fails the test rather than getting
  slower.

## Export without a reload: measured, not shipped

`export_portable()` flushed and then called `export_snapshot(self.path)`, which
loaded the whole snapshot from disk before writing the artifact. The handle
already holds the store, so that load looked like pure waste. It is not: the
two paths declare different codec fit parameters, so the artifact bytes differ.

Writing `self.store` instead is faster and produces **the same codes**:

| Store | Reload path | Direct path | Speedup | Same bytes | Same codes | Same fit |
| --- | --- | --- | --- | --- | --- | --- |
| 200k x 64D | 1.732 s | 1.058 s | 1.64x | no | yes | no |
| 1M x 64D | 9.310 s | 5.311 s | 1.75x | no | yes | no |

The cause is the fit precision. A store that has just written its data holds
the codec's `base_center`/`base_scale` at full precision; the snapshot stores
them as `float32`, so a reload hands back the rounded values. Codes are encoded
with the full-precision fit and are byte-identical either way, but the exported
manifest declares whichever fit the exporting store holds, and `content_hash`
follows the manifest.

`tests/test_vector_fanout.py` caught the consequence: `RemoteSnapshot.search`
with and without `chunk` disagreed in the last bit of one distance on the
directly exported artifact. That is a real invariant, so the change was
reverted. `MyceliumDB.export_portable()` keeps the reload until the format
decides which fit precision an artifact declares; the follow-up is
T326-SQL-0XRCN.

`experiments/export_cost.py` keeps the measurement: it builds a store with
`float64` input, exports it both ways, and reports the timings plus
`same_bytes`/`same_codes`/`same_fit`. An earlier version of this harness
measured the direct path against a *reloaded* store, which reported
`same_bytes: true` and hid the divergence; measuring from the handle that wrote
the data is the honest comparison.

## Evidence

```bash
python -m pytest -q tests/test_sql_portable_wire.py tests/test_portable_reexport.py
python -m experiments.export_cost --count 200000 --dim 64
python -m experiments.export_cost --count 1000000 --dim 64 --root .agent_tmp/export-cost-1m --out labs/data/export_cost_1m.json
```

## Not done

- The D1/HTTP door already had `--portable`; no change.
- The wire doors still refuse `--workers`/`--warm-index`, because a replica
  cluster needs a writable snapshot and a portable index is rebuilt on open.
- Serving a *sealed* (`MYCE1`) artifact is the encryption PRD's v1.1 door work,
  not this task.
- Export without a reload waits on the fit-precision decision (T326-SQL-0XRCN).
