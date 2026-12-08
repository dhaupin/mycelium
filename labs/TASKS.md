# TASKS

Last updated: 2026-12-08
Current focus: T17 (Vant sidecar prototype).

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
| T12 | Persist ANN index + packed E8 codes | done | warm query 4-6 ms; packed E8 -30% MSE at +1 byte |
| T13 | WAL + incremental persistence | done | 77 us/put (1.26 ms fsync); 88 ms replay |
| T14 | Code-only snapshot | done | 0.953 MB, recall 99.0% vs 100% flat |
| T15 | Incremental compact persistence | done | 1k batch 0.51 s; 9.2x faster |
| T16 | Binary WAL + group commit | done | 0.749 MB, 43 ms replay, one batch fsync |
| T17 | Vant sidecar prototype | in_progress | HTTP index/search; connector + demo |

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

Acceptance criteria:

- Persist PQ centers/scales, IVF centroids, codes, and labels in the KV
  snapshot; restore them without refitting or re-encoding.
- Keep stale snapshots correct: if the index was never built, load rebuilds.
- Add a fixed-width packed E8 codec and compare with packed D4 at matched bytes.
- Tests: packed layout, round-trip, MSE versus D4, full-candidate rerank,
  warm-snapshot restore, stale-snapshot rebuild.

Results: warm snapshots cut the first query after load from 1.3-1.8 s to
4-6 ms, for a 10-20% size increase (2.27 -> 2.49-2.73 MB for 10k x 64D) and
0.23-0.59 s load. Packed E8 at 6 bits is 49 bytes versus D4's 48 and lowers MSE
30% on synthetic 64D (0.0417 vs 0.0599) and 21% on real LSA (0.0019 vs 0.0024);
at 8 bits it is 65 versus 64 bytes and 31% lower MSE. Naive packing of doubled
coordinates loses to D4; sharing one parity bit per 8D block is what makes E8
win. Not done: a code-only snapshot that drops exact vectors.

## T13 - WAL and incremental persistence

Acceptance criteria:

- Append put/put_many/delete records before mutating memory.
- Replay the log on load; stop at a truncated final line.
- Truncate the log only after a durable snapshot replace.
- Tests: unflushed replay, batch replay, truncated tail, compaction, disabled
  log, and WAL replay invalidating a warm index.

Results: 5,000 32D puts cost 77 us/put without fsync and 1.26 ms with fsync
(versus 8 us in memory), produce a 3.4 MB log, and replay in 88 ms. Flush
compacts to a 0.61 MB snapshot and truncates the log to zero. A truncated tail
loses only the incomplete record. Not done: a binary log format and group
commit; JSON lines are simple and inspectable but 3.4 MB is larger than needed.

## T14 - Code-only snapshot

Acceptance criteria:

- Snapshot below 1 MB for 10k x 64D at 6 bits.
- Recall@10 within 1 point of the exact-vector snapshot.
- A clear note on the accuracy and cold-start trade.

Design: a 6-bit E8 base plus a 5-bit packed residual per coordinate, with a
per-vector residual scale. The code is 93 bytes per 64D vector (0.953 MB
snapshot for 10k), MSE 8.3e-05, and code-only recall 99.0% on clustered 64D.

Results (10k x 64D, 200 queries):

| mode | MB | B/vec | recall@10 | first query | save |
| --- | --- | --- | --- | --- | --- |
| exact flat | 2.378 | 237.8 | 100.0% | 5.2 ms | 0.11 s |
| exact E8-PQ | 2.759 | 275.9 | 99.1% | 4.1 ms | 0.23 s |
| compact flat, 6+5 | 0.953 | 95.3 | 99.0% | 6.2 ms | 4.98 s |
| compact E8-PQ, 6+5 | 0.953 | 95.3 | 98.1% | 1345 ms | 4.98 s |
| compact flat, 6+4 | 0.863 | 86.3 | 98.8% | 6.4 ms | 4.95 s |

Compact flat is the sweet spot: 2.5x smaller than exact flat, recall 1.0
point lower, and the same first-query latency. Compact E8-PQ is cold because
compact snapshots skip index state. Per-vector residual scales improved 4-bit
too: 0.863 MB at 98.8%, only 0.2 points below 5-bit, but 5 bits stays the
default for the 1-point target. Saving 10k takes ~5 s because encoding is
per-vector; T15 makes it incremental, and compact mode disables auto-flush when
a path is set.

## T15 - Incremental compact persistence

Acceptance criteria:

- A 1k-put batch on a 9k store encodes only 1k vectors.
- Crash replay restores the codes without a full re-encode.
- The snapshot stays below 1 MB.

Design: keep the fitted base codec and one code per vector. After the first
compact save, `put`/`put_many` encode once, append `put_code` /
`put_many_code` records to the WAL, and `flush` encodes only missing codes.
`wal_limit_bytes` compacts when the log grows. The residual scale is per-vector,
so new vectors do not depend on the original fit.

Results (9k initial + 1k new = 10k x 64D):

| operation | time |
| --- | --- |
| initial 9k save | 4.58 s |
| full 10k save | 4.95 s |
| 1k incremental put | 0.51 s |
| incremental flush | 35 ms |
| crash replay (1k codes) | 0.54 s |

The batch encoded 1,000 vectors on put and 0 on flush; existing codes were
reused. WAL 0.165 MB, snapshot 0.953 MB, recall 99.4% after incremental load
and after crash replay. Speedup 9.2x versus a full save. Not done: refitting
the base after drift; a `recompact()` operation would rebuild all codes.

## T16 - Binary WAL and group commit

Acceptance criteria:

- 5k 64D compact code WAL below 1 MB.
- Framing parse/replay under 100 ms.
- A batch fsync cheaper than per-record fsync.

Design: magic `MYCW1\n`, uint32 length-prefixed frames, one frame per
`put_many` batch, one write and one fsync per append call. Legacy JSON WALs are
detected, read, and appended in JSON until the next flush.

Results (5k vectors):

| metric | value |
| --- | --- |
| 32D raw WAL | 0.749 MB (was 3.4 MB JSON) |
| 32D replay | 43 ms (was 88 ms) |
| 32D parse only | 18.6 ms |
| 64D compact code WAL | 0.549 MB |
| 64D code parse | 15.6 ms |
| 64D code load (decode) | 277 ms |
| 5k batch, one fsync | 62-64 ms |
| 5k individual fsync | ~6.6 s |

Per-put framing costs ~98 us; batch `put_many` is 12.5 us/vector. Codec decode,
not framing, dominates compact replay. 98 tests pass.

## T17 - Vant sidecar prototype

Vant is a Node/JS memory-first agent OS with git-backed brain files, a WAL-backed
memory store, semantic retrieval, and geometric addressing. Prototype Mycelium
as a sidecar index rather than a replacement store. Acceptance: a Python HTTP
sidecar with `/health`, `/index`, `/search`; a Vant connector/adapter that
indexes brain chunks and searches them; an end-to-end demo over the cloned Vant
corpus; and a documented sidecar contract for `/srv`, `/connectors`,
`/adapters`.

## Handoff checklist

- [x] `python -m pytest -q` passes (98 tests).
- [x] `python -m experiments.build_web` rebuilds `web/`.
- [x] `labs/data/d4_real_report.json` is committed.
- [x] `labs/data/e8_report.json` is committed.
- [x] `labs/data/kv_report.json` is committed.
- [x] `labs/data/packed_e8_report.json` is committed.
- [x] `labs/data/wal_report.json` is committed (binary WAL).
- [x] `labs/data/compact_report.json` is committed.
- [x] `labs/data/incremental_compact_report.json` is committed.
- [x] `TASKS.md` statuses and "Next action" are current.
- [x] Pushed T8/T9/T12/T13/T14/T15/T16 to `staging`; `main` is fast-forwarded to match, so CF
      Pages serves the new sections. Pretty URLs strip `.html`.

## Next action

T16 is done. Results are in `LAWS.md` (L19), `labs/data/wal_report.json`, and
`experiments/wal_bench.py`. Next: T17 (Vant sidecar prototype) to test a real
consumer. Geometry forks T10/T11 remain open. Carry forward: fit per-block
center/scale (L7), encode residuals inside IVF cells (L9), compare at equal
density or matched bits (L10), share the E8 parity bit across the block (L14),
keep writes replayable (L16), refine a lattice base with a packed residual
(L17), encode new vectors against a fixed base (L18), and frame/group WAL
commits (L19).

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
- 2026-12-08: T12 index state + packed E8. PQ/IVF snapshots now include
  centers, centroids, codes, and labels; first query after load 4-6 ms (was
  1.3-1.8 s), snapshot 2.49-2.73 MB. Packed E8 stores the D8 floor plus one
  parity bit: 49 bytes vs D4's 48 at 6 bits, MSE -30% synthetic and -21% real.
  Naive doubled-coordinate packing loses to D4. 75 tests pass.
- 2026-12-08: T13 WAL. Put/put_many/delete append JSON lines before mutating;
  load replays and stops at a truncated tail; flush fsyncs the snapshot then
  truncates the log. 5k 32D puts: 77 us/put (1.26 ms fsync), 3.4 MB log,
  88 ms replay, 0.61 MB compacted snapshot. 81 tests pass.
- 2026-12-08: T14 compact snapshot. E8 6-bit base + 5-bit packed residual = 93
  bytes/vector. 10k x 64D: 0.953 MB vs 2.378 MB exact flat, recall 99.0% vs
  100%, first query 6.2 ms. Compact E8-PQ is 98.1% but cold (1.35 s) because
  index state is skipped. Per-vector residual scales lift 4-bit to 98.8%.
  93 tests pass.
- 2026-12-08: T15 incremental compact. Fitted codec and per-vector codes stay
  in memory; new puts log base64 codes. 9k + 1k x 64D: 1k put 0.51 s, flush
  35 ms, 9.2x faster than a 4.95 s full save; 0.165 MB WAL, 0.953 MB snapshot,
  99.4% recall after crash replay. 94 tests pass.
- 2026-12-08: T16 binary WAL. Magic + length-prefixed frames, one frame per
  batch, one fsync per call. 5k 32D WAL 0.749 MB (was 3.4 MB), replay 43 ms
  (was 88 ms); 5k 64D codes 0.549 MB, parse 15.6 ms, load 277 ms. Group
  commit 62-64 ms vs ~6.6 s for 5k fsyncs. 98 tests pass.
