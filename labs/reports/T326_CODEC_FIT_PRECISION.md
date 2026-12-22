# T326-CODEC: one declared fit precision

Task key: `T326-SQL-0XRCN` (reserved in `labs/TASKS.md`; the lane suffix is SQL
because the row was opened from the T324 export work).

## The defect

A compact store kept two versions of its own fit. `MyceliumKV` wrote
`compact_center`/`compact_scale` into the `.myc` snapshot as `float32`, but the
live codec encoded with the `float64` fit it computed in `fit()`. So:

- a codec reloaded from its snapshot was a *different* codec: it produced
  different code bytes for the same vector, and `fit_sha256` moved on reload;
- `describe()` and the `MYCS3`/`MYCS4` manifests declared the `float64` fit, so
  the two artifacts of one store disagreed about the fit they declare;
- the JavaScript codecs declared `float64` while the Python snapshot declared
  `float32`, so `experiments.conformance` had to compare manifests "within
  float32" instead of exactly.

`docs/FORMAT.md` already said the compact fit arrays are `float32`. The codec
did not honour that.

## The rule

A fit is declared at `float32` and encoding uses the declared fit.

- `declared_center(center)` rounds a center to `float32`.
- `declared_scale(scale)` rounds a scale to `float32` and steps one float32 up
  when rounding would shrink it, so the fit still covers every training vector
  and nothing clips.
- `declared_fit(center, scale)` is the pair, and it is idempotent.
- `fit()` rounds the center first and then measures `max_abs` from the rounded
  center, so the scale it derives is a scale for the center that is actually
  used.
- `fit_arrays()` and `describe()` report the stored fit unchanged. A fitted
  codec therefore reports its declared float32 fit, and a codec loaded from a
  manifest reports exactly what that artifact declares. That second half
  matters: an artifact already on disk was written with its own fit, and
  Python, the browser, and the native bridge all have to read it the same way.
  Rounding in `describe()` instead made the native codec decode with a rounded
  copy of a legacy float64 manifest and broke the last bit against the Python
  path; `tests/test_native_bridge.py` caught it in CI.

Applied to `PackedD4Codec`, `PackedE8Codec`, `PackedResidualE8Codec`, the
high-recall residual bases (`packed-residual-e8-hp`, `packed-residual-e8-e8`),
and `ScalarInt8Codec`, in Python and in `shared/codec-core.js`
(`declareCenter`/`declareScale`, used by `fitCommon`, `fitD4`, `fitE8`,
`fitE8HP`, `fitE8E8`, `fitScalarInt8`) and in the inline E8 fit of
`integrations/vant/lib/mycelium-snapshot.js`. `web/public/js/codec-core.js` is
the generated copy of the shared core and was regenerated.

This is the option `docs/HIGH_RECALL.md` measured in T279: rounding the fit to
float32 added no missed queries and no exact-order failures on the 14-16 bit
high-recall lanes.

## Cost and result

Codes, manifests, digests, and receipts that pin codec bytes moved, as they must
when the encoder's fit precision changes. Every moved value was regenerated from
the same fixtures, not edited by hand:

| Artifact | Change |
| --- | --- |
| `experiments/conformance/golden/` | regenerated with `python -m experiments.conformance.generate`; the harness then reports 185/185 parity across Python, Node, browser, and WASM |
| `labs/reports/conformance_phase0.json/.md` | regenerated; `product_writer` is exact now, not "within float32" |
| `labs/data/packed_e8_node/` (6 + 6 artifacts, `fixture.json`) | regenerated; only decoded bits moved, `codes_sha256` is unchanged |
| `labs/data/packed_e8_node_write_receipt.json` | unchanged |
| `labs/data/update_range_receipt.json` | `import.vector_drift` 0.0005376415 -> 0.0005376171, still far under the 1e-2 gate |
| `labs/data/node_init_receipt.json` | regenerated |
| `tests/lane_lab.test.mjs` | the browser E8 golden code moved one byte and matches the Python codec again |

Two fixtures needed attention rather than a regeneration:

- `experiments/node_init_receipt.py` seeded four one-hot vectors. `b`, `c`, and
  `d` are all at distance 2 from the query, so the second search hit was a tie
  that any codec change can reorder. `b` is now `[0.5, 0.5, 0, ...]`, which is
  closer than the other two, so the receipt tests a ranking instead of a
  coin flip.
- `tests/test_vector_fanout.py` compared chunked and whole range reads for
  bit-equal distances. `RemoteSnapshot.search()` computes
  `norms + query_norm - 2 * (vectors @ query)`, and a BLAS gemv can round the
  dot product differently for 7 rows than for 120, so that equality was never a
  contract. The test now pins the ranking exactly and the distances within
  1e-12 relative.

## Export without a reload

T324 tried `export_portable()` writing the open store and reverted it because
the two paths disagreed on the declared fit. With one declared precision they
agree, so `MyceliumDB.export_portable()` always writes from the open store;
`tests/test_portable_reexport.py` fails the test if the export reloads the
snapshot and compares the two artifacts byte for byte.

`python -m experiments.export_cost` measures the cost of the reload the old path
paid:

| Rows x dim | Reload path | Direct path | Speedup | Same bytes / codes / fit |
| --- | --- | --- | --- | --- |
| 200k x 64 | 1.721 s | 1.072 s | 1.60x | yes / yes / yes |
| 1M x 64 | 9.402 s | 5.445 s | 1.73x | yes / yes / yes |

Receipt: `labs/data/export_cost.json` (200k); the 1M row is the same harness at
`--count 1000000`.

## Tests

- `tests/test_fit_precision.py` (new, 6): the rounding helpers are float32-exact
  and idempotent, a scale never shrinks, a declared fit still covers its
  training vectors, a fitted codec's `fit_arrays()`/`describe()` are
  float32-exact, a loaded manifest keeps the fit it declares, and JavaScript
  declares the same fit as Python for 64 random centers and scales.
- `tests/test_fit_lifecycle.py` keeps its invariant that a refit on the original
  vectors clips nothing (`saturation.coordinates == 0`).
- `tests/test_codec_contract.py`, `tests/test_portable_reexport.py`,
  `tests/test_0_5_codec_hp_node.py`, `tests/test_codec_shared.py` cover the
  descriptor round trip, the snapshot round trip, and the browser fit parity.
- `tests/test_fit_precision_core.py` now expects the float32 row of the T279
  simulation to be a no-op, because the product fit is already declared there.

Full suite on this tree, pure Python: 3,296 passed, 56 skipped. With the native
wheel built: 3,337 passed, 16 skipped at `MYCELIUM_NATIVE=auto` and again at
`MYCELIUM_NATIVE=shadow`, so the native bridge produces the same bytes as the
Python codec. Node: 304 passed, 1 skipped. Sidecar: 36 passed. Conformance:
185/185 parity. Docs check: 351 files, 0 missing. Extension check: 3 adapters,
5 connectors, 1 srv manifest. Release check: 0.4.0.
