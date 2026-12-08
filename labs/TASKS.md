# TASKS

Last updated: 2026-12-08
Current focus: T12 (persist the ANN index and packed E8 codes).

Status values: `todo`, `in_progress`, `done`, `blocked`.

| ID | Task | Status | Notes |
| --- | --- | --- | --- |
| T1 | D4 quantizer: exact decoder, keys, 24-cell viewer | done | 0/300 decoder mismatches; 8.6% lower G than Z4 |
| T2 | Mobile support: burger nav, touch, collapsible HUD | done | deployed on CF Pages |
| T3 | D4 4D cell index with multi-probe + exact rerank | done | 99.7% recall@10 at 8.8% candidates |
| T4 | D4 product-quantized index for D=4m | done | 13.5x compression, 96.0% recall@10 |
| T5 | Real embeddings benchmark | done | 96.4% at 21.5% (4D); 97.1% at 3.75% (64D) |
| T6 | Packed fixed-width D4 codes | done | 48 bytes, 5.3x, MSE 0.0025, 96.9% |
| T7 | IVF coarse quantizer for high-D | done | 99.9% at 5.9% scanned (synth); 96.9% at 28% (real) |
| T8 | E8 (8D) vs D4 (4D) for product quantization | done | G 6.4% lower; MSE -34%; 99.1% vs 96.8% (synth) |
| T9 | KV API + persistence | done | 0.27 ms IVF at 99.7%; 2.27 MB snapshot |
| T10 | Validate the 3D/4D cut-and-project | todo | fork #2 |
| T11 | Duoprism sweeps / exceptional polytopes | todo | fork #3 |
| T12 | Persist ANN index + packed E8 codes | todo | cut cold start; real compression |

## T5 - Real embeddings benchmark

Acceptance criteria:

- Load a real corpus and build dense embeddings without synthetic generators.
  First target: 20 Newsgroups, TF-IDF (20k features), TruncatedSVD to 64D.
- Report the 4D index on a PCA-4 projection (recall@10, candidates, latency).
- Report D4-PQ on 64D (recall@10, candidates, reconstruction MSE, compression).
- Hold out queries from the same distribution; record seed and parameters.
- Save `labs/data/d4_real_report.json` and add a site section.

Fallback if the download fails: `sklearn.datasets.load_digits` (64D) and
`fetch_olivetti_faces` (4096D), both real data. Say which one was used.

## T6 - Packed fixed-width codes

Acceptance criteria:

- `PackedD4Codec`: fit per-block center and scale, encode 4 coordinates at
  `bits` bits each, fixed bytes per vector, exact decode.
- Handle clipping and parity after clipping (keep the point in D4).
- Report bytes/vector and compression versus float32 and versus the
  variable-length integer keys.
- `PackedD4PQIndex` uses the codec, stores packed codes, and searches with ADC
  over decoded vectors plus exact rerank.
- Tests: pack/unpack, clipping, parity, round-trip error, compression ratio,
  and exact search with full candidates.

## T8 - E8 vs D4 for 8D product quantization

Acceptance criteria:

- Exact E8 decoder (D8 plus half-coset), batch quantizer, bijective point key.
- `E8ProductQuantizer` with 8D blocks and affine per-block center/scale.
- `E8PQIndex`: flat ADC plus exact rerank, same interface as `D4PQIndex`.
- Compare at the same cell scale and at matched density (E8 scale `2**(1/8)`).
- Report MSE, code bits (key and raw-coordinate metrics), and recall@10.
- Tests: lattice validity, brute-force nearest check, key round-trip, G,
  round-trip MSE, exact search with full candidates.

Results: G 0.0716 vs 0.0765 (6.4% lower). Synthetic 64D: MSE 6.44 vs 9.79
(-34%), recall@10 99.1% vs 96.8% at 300 candidates. Real LSA: MSE 0.066 vs
0.097, but recall at 300 is 97.1% for both. Code size needs a packed E8 codec.

## T9 - KV API and persistence

Acceptance criteria:

- `MyceliumKV`: `put`/`get`/`delete`/`nearest`/`put_many`, string keys,
  vectors plus JSON-serializable payloads.
- Backends: flat, D4, D4-PQ, E8-PQ, IVF, E8-IVF; deletes/updates rebuild
  lazily.
- Snapshot: one compressed `.npz` with float32 vectors and a JSON manifest;
  `save`/`load`/`auto_flush`.
- Benchmark: build, get, nearest, recall, snapshot size, load, cold query.
- Tests: CRUD, updates, exact flat search, ANN recall, persistence round-trip,
  auto-flush, validation.

Results: `get` ~0.5 us; flat 1.21 ms (100%), D4-PQ 1.37 ms (96.8%), E8-PQ
1.41 ms (99.1%), IVF/E8-IVF 0.27 ms (99.7%). Snapshot 2.27 MB, save ~110 ms,
load ~20 ms; first ANN query after load 1.3-1.8 s.

## T12 - Persist the ANN index and packed E8 codes

The KV snapshot stores exact vectors and rebuilds the ANN index on the first
search. Persist centroids, codes, and per-block scales so load is warm, and add
a packed E8 codec to compare bytes at equal bits. Acceptance: cold query under
100 ms; snapshot smaller than float32 for the code-only path; tests for
round-trip and recall parity.

## Handoff checklist

- [x] `python -m pytest -q` passes (68 tests).
- [x] `python -m experiments.build_web` rebuilds `web/`.
- [x] `labs/data/d4_real_report.json` is committed.
- [x] `labs/data/e8_report.json` is committed.
- [x] `labs/data/kv_report.json` is committed.
- [x] `TASKS.md` statuses and "Next action" are current.
- [x] Pushed T8/T9 to `e8-vs-d4` (no PR, per request); CF Pages serves `main`,
      so the new sections deploy after merge. Pretty URLs strip `.html`.

## Next action

T9 is done. Results are in `LAWS.md` (L12-L13), `labs/data/kv_report.json`, and
`experiments/kv_bench.py`. Next: T12 (persist the ANN index and packed E8
codes) to cut the 1.3-1.8 s cold-start rebuild and make the compression claim
real. Geometry forks T10/T11 remain open. Carry forward: fit per-block
center/scale (L7), encode residuals inside IVF cells (L9), and compare lattices
at equal density or matched bits (L10).

## Session log

- 2026-12-08: T3/T4 committed (`0458e0f`); T5/T6 implemented with real 20
  Newsgroups embeddings and fixed-width packed codes; 48 tests pass. Site
  rebuilt with a real-data section. Cloudflare deploy verified (`/d4`,
  `/d4-store`; `.html` is stripped by pretty URLs).
- 2026-12-08: T7 IVF coarse quantizer. First version encoded raw vectors and
  failed on separated blobs (20% recall); residual encoding fixed it. Synthetic
  IVF: 99.9% recall@10 at 5.9% scanned (4.3x). Real IVF: 96.9% at 28% scanned
  (2.1x faster than flat ADC). 53 tests pass.
- 2026-12-08: T8 E8 vs D4. Exact E8 decoder (D8 + half-coset), E8-PQ, flat
  ADC index. G is 6.4% lower than D4; same-scale MSE -34%; synthetic recall
  99.1% vs 96.8% at 300. Real LSA recall saturates (97.1% both). 59 tests.
  Code size caveat: Cantor pairing is unusable for 8 coordinates (1856 bits),
  so E8 uses a raw doubled-coordinate code; a packed codec is next.
- 2026-12-08: T9 KV API + persistence. `MyceliumKV` with flat, D4, D4-PQ,
  E8-PQ, IVF, and E8-IVF backends; single-NPZ snapshots; lazy index rebuild.
  10k x 64D: get ~0.5 us, IVF 0.27 ms at 99.7%, E8-PQ 99.1% flat, snapshot
  2.27 MB, load ~20 ms. 68 tests pass.
