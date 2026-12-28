---
permalink: findings
layout: default
title: "Findings: intersecting 4D duoprisms"
description: "Exploratory results from intersecting two {5}x{12} duoprisms (\"pitwadips\") in R^4, plus a scan across {p}x{q}."
---

# Findings: intersecting 4D duoprisms

Exploratory results from intersecting two `{5}x{12}` duoprisms ("pitwadips")
in R^4, plus a scan across `{p}x{q}`. Everything here is reproducible with the
scripts in `experiments/`. Receipts are in `labs/data/`. Where a current receipt
exists, the numbers below match it; earlier runs kept for comparison are marked
as historical receipts.

## Setup

A duoprism `{p}x{q}` is the Cartesian product of a regular p-gon and q-gon in
two orthogonal planes. `{5}x{12}` has:

- 60 vertices (`5*12`), 120 edges (`2*5*12`), 17 facets (12 pentagonal prisms +
  5 dodecagonal prisms)
- volume = area(p-gon) * area(q-gon) = 7.1329 (unit circumradii)

Intersect it with a rotated copy and analyze the convex intersection
polytope (vertices, facets, 4-volume, and whether all vertices share a radius).

## Result 1: self-alignments are the product symmetry group

The copy coincides with the original (`shared = 60`) exactly when the p-gon
plane is rotated by a multiple of `2*pi/p` and the q-gon plane by a multiple of
`2*pi/q`. That is `C_p x C_q`, order `p*q = 60` for `{5}x{12}`. No other
rotations produce shared vertices.

## Result 2: the half-step doubling theorem (verified on 120 cases)

Rotating one polygon plane by **half a step** (`pi/p`) makes the intersection a
duoprism with that polygon doubled:

| rotation | intersection | vertices | facets |
|---|---|---|---|
| `pi/p` in the p-plane | `{2p} x {q}` | `2pq` | `2p + q` |
| `pi/p` and `pi/q` | `{2p} x {2q}` | `4pq` | `2p + 2q` |

Reason: the intersection of a regular p-gon with its `pi/p` rotation is a
regular 2p-gon, and the other plane is untouched. Consequences, all confirmed
numerically:

- **Volume** = `area(2p-gon, R) * area(q-gon)` with `R = cos(pi/p)/cos(pi/(2p))`.
- **All vertices lie on a common 3-sphere**, because a duoprism's vertices are
  `(2p-gon vertex, q-gon vertex)` and each factor is regular. This explains the
  "isogonal" family seen in the rotation scan: it is just a duoprism, and
  duoprisms are vertex-transitive.
- `experiments/duoprism_family_scan.py` checks vertex count, facet count, volume, and spherical
  vertices across `p in 3..8`, `q in 3..12`, both modes: **120/120 for all four
  properties.**

## Result 3: generic rotations produce genuinely new polytopes

A generic rotation (not a half step) gives a 240-vertex, 34-facet polytope that
is **not** a duoprism. For `{5}x{12}` rotated by an isoclinic 6 degrees:

- 240 vertices, 34 facets, volume 6.8134 (95.5% of the original)
- radius CV 0.0397, so the vertices are *not* on a common sphere
- coordinate projections do not factor into two polygons

The combinatorics are strongly quantized. In a 60x60 grid over independent
`(a, b)` plane rotations, intersection vertex counts were only `{60, 120, 240}`
and facet counts only `{17, 22, 29, 34}`.

## Result 4 (negative): not the 600-cell, not a quaternion group

The half-step intersection has 120 vertices on `S^3`, the same count as the
600-cell / binary icosahedral group. It is tempting to identify them. It does
not hold:

- Quaternion multiplication is **not** closed on the normalized vertex set:
  all 14,400 products (over every choice of real axis, and up to sign) fall
  outside the set.
- The minimal angular separation is 22.7 degrees, versus 36 degrees for the
  600-cell, so it is not a comparable spherical code either.

The 120-count is a coincidence of `2pq` with 120, not an exceptional-group
identity.

## Result 5: Penrose tilings (exact, 2D)

The Penrose rhombus tiling is generated exactly as the dual of de Bruijn's
pentagrid: five families of equally spaced parallel lines. A pentagonal cell
with line indices `k` becomes a vertex at `P(k) = sum_j k_j xi_j`, where `xi_j`
are the five 5th roots of unity. Every edge has length 1, every rhombus has
acute angle 72 degrees (thick) or 36 degrees (thin), and the thick/thin ratio
converges to `phi`.

At radius 34: 4,465 vertices, 4,293 rhombi, thick/thin 1.6289 (phi 1.6180).
This is the "everything fits" property: the golden ratio is irrational, so the
pattern never repeats, yet the matching rules force a gap-free tiling.

## Result 6: what happens in 3D and 4D

A Penrose tiling is a 2D slice of a 5D cubic lattice. The dimension rule is
`n = d + (number of internal dimensions)`:

| physical | lattice | internal | object |
|---|---|---|---|
| 2D | 5D | 3D | Penrose tiling (5-fold, phi) |
| 3D | 6D | 3D | icosahedral quasicrystal |
| 4D | 8D | 4D | H4 / 600-cell analogue |

The cut-and-project engine (`mycelium.geometry.quasicrystal`) implements this
general recipe. The 2D case is exact via the pentagrid; the 3D and 4D
projections run but are **not yet validated** (the 3D point set's coordination
statistics look sparse, so the window or scaling still needs work).

The confirmed 4D objects are the regular polytopes:

- **600-cell**: 120 vertices, 720 edges. Its vertices are exactly the unit
  quaternions of the binary icosahedral group, and they are **closed under
  quaternion multiplication** (0 bad products out of 14,400). Edge length is
  `1/phi`. This is the strongest concrete "successor to vectors" result so far:
  in 4D, rotations are numbers you can multiply.
- **24-cell**: 24 vertices (the D4 roots), 96 edges. D4 is the densest lattice
  packing in 4D and the 24-cell is its Voronoi cell.

Contrast with Result 4: the 120-vertex duoprism intersection is *not* the
600-cell, even though both have 120 vertices on a sphere. Both are now viewable
side by side.

Geometry checks are covered by `tests/test_geometry.py`,
`tests/test_penrose.py`, `tests/test_polytopes.py`, and
`tests/test_public_geometry.py`; commands are E1-E4 in `labs/EXPERIMENTS.md`.

## Result 7: D4 vector quantization (the store thread)

`D4 = {x in Z^4 : sum(x) even}` is the densest lattice packing in 4D (kissing
number 24, Voronoi cell the 24-cell). `mycelium.lattice.d4` provides an exact
nearest-point decoder, the 24 minimal vectors, the Voronoi cell, and a bijective
integer encoding.

- **Exact decoder:** 0 mismatches against brute force on 300 random queries.
  Quantizing is O(1) per vector.
- **Scale-free error:** second moment `G` is 0.0767 for D4 versus 0.0839 for
  Z^4, an 8.6% reduction at equal point density (raw MSE is not comparable
  because D4 has covolume 2).
- **Integer keys:** 20,000 quantized vectors produced 19,967 unique keys
  (max bucket 2), with exact encode/decode round-trips.
- **ANN index:** quantize the query to a cell, search that cell plus its 24
  neighbours: 99% recall@1 while examining 36 candidates out of 20,000 (0.18%).
  Brute force is 0.52 ms/query.

This is the first concrete store primitive: integer keys, exact decoding, and a
bounded 25-cell search.

Command: `python -m experiments.d4_quantization`; tests: `tests/test_d4.py`.
The report is written to gitignored `experiments/out/d4_report.json`.

## Result 8: D4 index and product quantization

`mycelium.store` turns the quantizer into two indexes.

**D4Index (4D).** Quantize to a cell, probe the query cell plus nearby cells
(`cell_offsets`), then rerank candidates exactly. On 20k clustered 4D vectors:

| probes | recall@10 | candidates | fraction | ms/query |
| --- | --- | --- | --- | --- |
| 0.0 | 26.4% | 16 | 0.08% | 0.03 |
| 1.5 | 86.8% | 364 | 1.8% | 0.10 |
| 2.5 | 99.7% | 1,758 | 8.8% | 0.40 |

Brute force is 1.38 ms/query, so radius 2.5 is about 3.5x faster. The candidate
fraction stays near 10% as N grows from 20k to 400k: 11.2% at 20k and 10.1% at
400k. The receipt reports 2.9x at 20k, 3.8x at 100k, and 3.3x at 400k.
Receipt: `labs/data/d4_store_bench.json`.

**D4PQIndex (D = 4m).** Split a vector into 4D blocks, encode each block as one
D4 integer, and use ADC over decoded blocks plus exact rerank. On 64D data
(10k vectors, 16 blocks):

- 13.5x compression (151 bits versus 2048 bits for float32).
- 96.0% recall@10 at 300 candidates (3% of the data).
- Reconstruction MSE 9.7.
- Negative result: naive block voting shortlists 83.2% of the data and reaches
  only 30.9% recall; ADC is the right mode.
- Pure-Python ADC is not faster than numpy brute force; the win is memory.

## Result 9: Real embeddings and packed codes

**Real data.** 20 Newsgroups (11,314 documents) -> TF-IDF (20k features) ->
TruncatedSVD 64D. 8,000 train, 300 held-out queries, seed 7. Explained variance
8.6% across 64 components.

- 4D index on a PCA-4 projection (14.6% variance): 96.4% recall@10 at 21.5%
  candidates, 0.34 ms versus 0.54 ms brute force (~1.6x). Probes=0 gives 64.4%
  recall at 1.9% candidates and a 10x speedup; the real data is less clustered
  than the synthetic set, so the full-recall point costs more candidates.
- 64D D4-PQ with affine per-block normalization: 15.6x compression (131 bits
  versus 2048), reconstruction MSE 0.098, 97.1% recall@10 at 300 candidates.
- Fixed-width packed codes: 6 bits/coordinate gives 48 bytes/vector (5.3x),
  MSE 0.0025, 96.9% recall@10 at 300 candidates; 8 bits gives 64 bytes (4x),
  MSE 0.0001, 96.8% recall.

**Failure mode worth recording (historical ADR-8 receipt).** Raw D4-PQ (no
affine fit) collapsed on real embeddings: mean code 0.1 bits, 5% recall. LSA
coordinates sit inside a single lattice cell, so the code was nearly constant.
Per-block center/scale is required, not optional. The packed codec already did
this; the variable-length quantizer now does too. Receipt:
`labs/data/d4_real_report.json`.

**Tradeoff.** Variable-length keys compress more (15.6x) but use a coarser
unit-scale lattice (~2 bits/coordinate). Packed 6-bit codes are larger (5.3x)
but about 40x lower reconstruction MSE and O(1) random access. Pick by whether
memory or accuracy dominates.

## Result 10: IVF makes high-dimensional search sublinear

A k-means coarse quantizer (`nlist` cells) plus residual D4-PQ. Search probes
the `nprobe` nearest cells, runs ADC on their codes, then reranks exactly.

Synthetic 64D (10k, nlist=128), brute force 1.11 ms:

| nprobe | recall@10 | scanned | ms |
| --- | --- | --- | --- |
| 1 | 72.0% | 0.8% | 0.11 |
| 2 | 88.5% | 1.6% | 0.11 |
| 4 | 97.3% | 3.0% | 0.19 |
| 8 | 99.9% | 5.9% | 0.24 |

Scaling: 10k/128 -> 99.9% at 7.1% scanned (4.0x); 40k/256 -> 98.8% at 3.3%
scanned (8.8x). Receipts: `labs/data/d4_store_bench.json` (synthetic) and
`labs/data/d4_real_report.json` (real).

Real LSA (8k, nlist=64), brute 0.92 ms:

| nprobe | recall@10 | scanned | ms |
| --- | --- | --- | --- |
| 2 | 84.3% | 3.6% | 0.20 |
| 4 | 90.6% | 7.6% | 0.24 |
| 8 | 94.1% | 14.9% | 0.34 |
| 16 | 96.9% | 28.0% | 0.55 |

Flat ADC at 300 candidates gets 97.1% at 1.13 ms; IVF matches it at nprobe=16
in 0.55 ms (2.1x), and nprobe=4 is 4.6x faster at 90.6% recall.

**Design lesson (historical first IVF run).** Residual encoding is required.
The first IVF attempt encoded raw vectors with a global PQ, so every point
inside a coarse cell shared a code; recall was ~20% even with all cells probed.
Encoding `x - centroid` fixed it. The quantizer must see local variation, the
same lesson as the affine fit.

## Result 11: E8 beats D4 per dimension, but real recall is saturated

E8's normalized second moment is 0.0716 versus 0.0765 for D4 (6.4% lower),
matching theory. In 64D product quantization, E8 blocks (8D) cut reconstruction
MSE from 9.79 to 6.44 (-34%) at the same cell scale, or to 7.64 (-22%) at
matched density. On synthetic clusters E8 improves recall@10 at 300 candidates
from 96.8% to 99.1%, and at 100 from 83.1% to 89.0%. On real 20 Newsgroups LSA
the 300-candidate rerank already reaches 97.1% for both; E8 gains 0.4 points at
100 candidates. Code size needs a unified packed codec before any compression
claim: D4's Cantor key is 129-151 bits, E8's raw-coordinate code 79-93 bits,
and D4's coordinate sum 44-54 bits. Receipt: `labs/data/e8_report.json`.

## Result 12: A persistent KV store with pluggable indexes

`MyceliumKV` supports `put`/`get`/`delete`/`nearest`, bulk `put_many`, and
snapshots. On 10k synthetic 64D vectors (`labs/data/kv_report.json`): `get`
~0.5 us; flat search 1.25 ms (100%), D4-PQ 1.44 ms (96.8%), E8-PQ 1.43 ms
(99.1%), D4-IVF 0.28 ms (99.7%), E8-IVF 0.27 ms (99.7%). A flat snapshot is
2.27 MB (exact float32 vectors plus a JSON manifest); save ~113 ms, load ~28 ms,
first query ~6 ms. The initial snapshot design rebuilt the ANN index on the
first search after load (1.3-1.8 s, historical baseline); Result 14 records the
warm snapshot change. The snapshot keeps exact vectors for reranking; later
results add packed codes and persisted indexes.

## Open questions

1. **D4 lattice / 24-cell as a vector primitive.** Decoder, integer keys, a
   multi-probe 4D index, a D4-PQ index, real-embedding checks, and packed codes
   are implemented and tested (Results 7-10). IVF now makes high-D search
   sublinear. Next: compare against IVF-PQ/HNSW on recall, memory, build time,
   and packed-code throughput.
2. **Validate the 3D/4D cut-and-project.** Fix the window and density, then
   check the point set against known icosahedral diffraction peaks.
3. **Exceptional polytopes from deeper intersections.** Intersect three or more
   duoprisms, or use `{3}x{3}`, `{4}x{4}`, `{3}x{5}` etc., and look for the
   24-cell, 120-cell, or 600-cell.
4. **Algebraic field.** The intersection vertices of `{5}x{12}` should live in
   `Q(zeta_5, zeta_12)` (contains both `sqrt(5)` and `sqrt(3)`). Determine the
   exact ring and whether it supports a useful multiplication.
5. **Classify the generic 240-vertex polytopes.** Are any uniform? Compute
   f-vectors and compare against the uniform polychora tables.
6. **Parameter sweeps.** Vary p, q, radii, and rotations; score candidates on
   symmetry, volume ratio, vertex count, and computation cost.
7. **What operation is actually better than a vector?** The geometry is rich,
   but "successor to vectors" needs a concrete algebraic or algorithmic win.
   Candidates: quaternion multiplication (600-cell) and exact D4 decoding.

## Result 13: Packed E8 at matched bytes

Fixed-width E8 codes only win if the shared parity is stored once. A historical
probe in ADR-12 found that packing doubled coordinates at `bits` each wastes
one bit per coordinate and loses to D4 (6-bit MSE 0.167 vs 0.060). Storing the
D8 floor plus one parity bit per 8D block costs 49 bytes per 64D vector
(D4: 48) and lowers MSE 30% on synthetic 64D (0.0417 vs 0.0599) and 21% on real
LSA (0.0019 vs 0.0024); at 8 bits it is 65 vs 64 bytes, 31% lower on synthetic
and 27% lower on real LSA. Recall is unchanged (~97.5% real, 100% synthetic).
The lesson is to exploit the lattice's shared parity, not just its density.
Receipt: `labs/data/packed_e8_report.json`.

## Result 14: Warm KV snapshots

Persisting PQ centers, IVF centroids, codes, and labels in the snapshot raises
size 10-20% (2.27 -> 2.49-2.73 MB for 10k x 64D) and load to 0.23-0.59 s, but
the first query after load is 4-6 ms versus the 1.3-1.8 s historical cold
baseline. `nearest` stays about 0.27 ms for IVF/E8-IVF and `get` stays ~0.5 us.
Stale snapshots still rebuild lazily. At this step snapshots still kept exact
vectors; Result 16 later adds compact code-only snapshots. Receipt:
`labs/data/kv_report.json`.

## Result 15: Crash-safe writes with a WAL

Historical JSON-lines WAL receipt (`labs/EXPERIMENTS.md` E13; no current
receipt). `MyceliumKV` appended put/put_many/delete records to a JSON-lines WAL
before mutating memory, replayed them on load, and truncated the log only after
a durable snapshot replace. A truncated final line is ignored, so a crash loses
only the incomplete record. 5,000 32D puts: 77 us/put without fsync, 1.26 ms
with fsync, 3.4 MB log, 88 ms replay; flush compacts to a 0.61 MB snapshot.
The current framed WAL is Result 18 and `labs/data/wal_report.json`.

## Result 16: Code-only compact snapshots

A 6-bit E8 base plus a 5-bit packed residual stores 10k x 64D in a 0.953 MB
snapshot (95.3 bytes/vector), MSE 8.3e-05, and keeps 99.0% recall@10 versus
100% for exact float32 vectors; compact flat first query is 6.2 ms. Compact
E8-PQ is 0.953 MB at 98.0% but cold (1.3 s) because index state is skipped. A
4-bit residual reaches 98.8% at 0.863 MB, only 0.2 points below 5-bit. Earlier
historical comparisons put a 6-bit packed E8 base alone at 90.2%, an 8-bit base
(65 bytes) at 97.0%, and a 10-bit scalar code (80 bytes) at 99.2%. Those
comparisons are not in the current receipt, and the lattice advantage is in
the index. Receipt: `labs/data/compact_report.json`.

## Result 17: Incremental compact writes

After the first compact save, new vectors encode once against the fixed base and
land in the WAL as `put_code` records. A 1k batch on a 9k x 64D store takes
0.51 s plus a 35 ms flush, 9.2x faster than a 4.95 s full save; the code WAL is
0.165 MB, the snapshot is 0.953 MB, and crash replay restores 10k codes in
0.54 s at 99.4% recall. Receipt: `labs/data/incremental_compact_report.json`.

## Result 18: Binary WAL with group commit

Length-prefixed frames produce a 0.769 MB WAL for 5,000 32D puts and replay it
in 47.8 ms (historical JSON baseline: 3.4 MB and 88 ms, Result 15). A 5k batch
is one frame and one fsync: 65.1 ms versus about 7.3 s for 5k individual fsyncs
at the receipt's 1.46 ms/put. A 5k x 64D compact code WAL is 0.549 MB and parses
in 16.6 ms; decoding the codes dominates the 300.5 ms load. Legacy JSON WALs
still load and are appended in JSON until the next flush. Receipt:
`labs/data/wal_report.json`.

## Result 19: Vant sidecar

Vant's existing `VectorStorage` connector boundary carried a real workload
without changing Vant's storage. A stdlib HTTP Mycelium sidecar indexed 120
Markdown files from Vant's docs into 918 chunks at 384D in 287 ms (one batch
request). An earlier per-document `addBulk` run took 19.9 s (historical
receipt); the batch request at 287 ms is 69x faster. The compact snapshot is
0.746 MB, the exact-chunk self-hit passes, and average search is 26.6 ms (first
43 ms, warm 3 ms). Receipt: `labs/data/vant_sidecar_report.json`. The connector is async and refuses Vant's sync
surfaces instead of silently using local memory. The hash embedder is lexical,
so relevance is modest; T18 is a portable JS snapshot to remove the Python
process from reads.

## Result 20: Portable Node snapshot

Historical `MYCS1` receipt (`labs/EXPERIMENTS.md` E18; superseded by `MYCS2`):
a 918-chunk, 384D compact index exports to a 1.315 MB `MYCS1` file: 0.821 MB
manifest/payloads and 0.494 MB packed codes. Node decodes the E8 base plus
residual in 16.8 ms, returns the exact-chunk self-hit, and searches in 0.4 ms
on average (0-1 ms per query) with no sidecar. The export is a one-time Python
step; reads and searches are Python-free. The read-only connector refuses
writes instead of pretending a local map is the index. Payload text is 62% of
the file, which T19 targets.

## Result 21: Compressed portable snapshot

`MYCS2` compresses the 0.821 MB JSON manifest to 0.253 MB with zlib and keeps
the 0.494 MB code blob raw, cutting the portable file from 1.315 MB to
0.747 MB (43% smaller). Node loads 918 chunks at 384D in 21.5 ms, returns the
exact self-hit, and searches in 0.8 ms on average. `MYCS1` remains readable.
The code blob is the random-access floor; payload text is what compresses.
Receipt: `labs/data/vant_snapshot_report.json`.

## Result 22: Node-written portable snapshot

Node encodes the E8 base plus residual, appends one vector to a `MYCS2`
snapshot, and writes the file itself. Starting from 918 vectors: add (embed +
encode + save) 58 ms, save 30.5 ms, reload 14 ms, live and reloaded
self-hits true, count 919, file 0.748 MB. Python still reads the Node-written
manifest. No Python or sidecar is involved once the source snapshot exists.
`addBulk` currently saves once per document, which T21 targets. Receipt:
`labs/data/vant_writable_report.json`.

## Result 23: Node batch writes

Node appends 100 vectors in one connector batch and one `MYCS2` save. With
Vant's `VectorStorage.addBulk` delegating to the connector batch: 75 ms batch,
32.4 ms save, 0.75 ms per vector, 16.6 ms reload, 100/100 exact self-hits, and
a 0.803 MB file (918 -> 1018 vectors). The Vant default `addBulk` loops
`addAsync` per document and never calls a connector batch method; a local patch
adds the delegation and the finding is filed upstream:
https://github.com/dhaupin/vant/issues/708. Receipt:
`labs/data/vant_batch_report.json`.

## Result 24: Node deletion

The writable snapshot physically removes a vector: keep-list, code copy, matrix
copy, then one save. Deleting one of 918 vectors through Vant's
`VectorStorage.delete` took 55 ms including save (29.9 ms save), reloaded in
20.8 ms, and left 917 vectors. The deleted ID is absent from keys and search
results, and 50/50 sampled remaining vectors still self-hit. The nearest
surviving sibling answered the deleted vector's query. Receipt:
`labs/data/vant_delete_report.json`.

## Result 25: Batch Node deletion

One connector `deleteBulk` call removes 100 of 918 vectors with one rebuild and
one save: 30 ms batch, 27.5 ms save, 0.3 ms per ID, 15.1 ms reload, 818 vectors
left, file 0.664 MB. No deleted ID remains in keys, and no deleted ID appears in
the deleted vectors' top-5; 50/50 sampled survivors still self-hit. Vant has no
batch-delete surface, so the demo calls the connector directly. Receipt:
`labs/data/vant_batch_delete_report.json`.

## Result 26: Durable checksummed snapshots

`MYCS3` adds a SHA-256 over the length-prefixed manifest and raw codes. Saving
with fsync took 38.6 ms versus 31.9 ms without, a 6.7 ms durability cost; reload
took 12.4 ms. A one-byte truncation was rejected as truncated, and a one-byte
code flip was rejected as a checksum mismatch. `MYCS1`/`MYCS2` remain readable,
and Python and Node read each other's `MYCS3` files. Receipt:
`labs/data/durable_report.json`.

## Result 27: Vertical-slice database

`MyceliumDB` runs open -> batch put -> get -> search -> delete -> WAL replay ->
flush -> MYCS3 export -> Node read. On 500 64D vectors: batch put 16.95 ms, get
0.002 ms, search 0.338 ms, initial flush 262.5 ms. A 3.2 KB WAL replayed 25 adds
and 10 deletes on reopen in 28.8 ms and restored 515 vectors. Export took
40.7 ms to 0.051 MB; Node loaded in 10 ms, searched in 3 ms, and returned
`doc-500` as top-1. Receipt: `labs/data/vertical_slice_report.json`.

## Result 28: Codec lanes

`packed-residual-e8` and `packed-d4` are registered codecs. `MYCS3` carries the
codec id and parameters, and Node dispatches both decoders. At 256 x 64D, E8 is
93 bytes per code and 0.026 MB per file; D4 is 48 bytes and 0.015 MB. Both
Python and Node return `lane-000`; E8 builds/exports in 167 ms, D4 in 79 ms.
Unknown codec ids are rejected. E8 remains the default because it has the lower
reconstruction error. Receipt: `labs/data/lane_report.json`.

## Result 29: Delta journal

`MyceliumSnapshot.append()` stores `MYCD1` records beside the base snapshot and
avoids rewriting the full codes. Appending 100 vectors to the 918-vector corpus
took 30.3 ms and 0.160 MB; reload applied the delta to 1018 vectors in 35.9 ms
with 100/100 self-hits. A full save compacted to 0.802 MB in 40.1 ms and reloaded
in 18.0 ms. The demo also fixed a Node E8 residual offset bug: residual bits
started at 0 instead of `base_nbytes * 8`. Receipt: `labs/data/delta_report.json`.

## Result 30: Checksummed delta and auto-compaction

`MYCD2` adds a CRC32 trailer to every delta record. A flipped byte fails with
"checksum mismatch" and a truncated journal fails with "truncated". At a 64-record
threshold, appending 40 records to an existing 40-record delta triggered a full
compaction in 42.7 ms and left 998 vectors. A later manual save compacted 10 more
appends in 38.8 ms and left 1008 vectors. Legacy `MYCD1` journals still load, but
must be compacted before further appends. The current
`labs/data/delta_integrity_report.json` receipt runs `MYCD3` with the same CRC
rejection and compaction behavior.

## Result 31: Delta tombstones

`MYCD3` adds an operation byte: puts and tombstones share one checksummed
journal. `deleteBulk(file, ids)` writes tombstones and removes in memory. At 918
base vectors, 40 appends plus 20 deletes produced 60 records and 0.065 MB; reload
returned 938 vectors with every deleted ID absent and 20/20 survivor self-hits in
21.7 ms. Auto-compaction at 70 records took 38.1 ms and left 928 vectors; a
manual save took 37.3 ms and left 933. Receipt:
`labs/data/delta_delete_report.json`.

## Result 32: Batched delta replay

`_applyDelta()` replays a delta in one rebuild by tracking the last tombstone per
ID. On 200 records (100 puts, 100 tombstones) at 918 base vectors, batched load
took 26.3 ms versus 145.6 ms for the sequential path, a 5.5x saving, with
identical keys and a final count of 918. T27's reload fell from 127.6 ms to
35.9 ms; T29's tombstone reload fell from 75.1 ms to 21.7 ms. Manual save still
compacts in 38.6 ms. Receipt: `labs/data/delta_replay_report.json`.

## Result 33: Python reads Node deltas

`portable_reader.py` decodes a Node `MYCS3` snapshot, validates the `MYCD3`
sidecar CRC, and applies puts/tombstones in one rebuild. A fixture with 40 puts
and 20 tombstones loaded in Python with 938 keys, exactly matching Node; deleted
IDs were absent, and the surviving `py-39` self-hit. Python load took 409.9 ms,
full save 133.5 ms to 0.751 MB, and reload 334.5 ms. `MyceliumDB.open_portable`
also returned 938 rows. Receipt: `labs/data/python_delta_report.json`.

## Result 34: Python writes Node deltas

`append_delta()` and `PortableSnapshot.append()`/`delete_bulk()` write `MYCD3`
records from Python. A test wrote 20 puts and 20 tombstones to a Node `MYCS3`
base. Node loaded the result with 918 matching keys, the deleted IDs absent, and
all 10 appended survivors present. The journal was 0.033 MB; Node read it in
31.8 ms and compacted it in 38.8 ms. Python reloaded 918 rows with no delta.
Receipt: `labs/data/python_delta_write_report.json`.

## Result 35: First lane Pareto sweep

Versioned `LaneSpec` plus a conformance-first sweep produced 56 E8/D4 candidates;
all passed and 15 were Pareto non-dominated on the fixed 64D corpus. The frontier
runs from D4 q2 at 16 B/code and MSE 44.319 to E8 q8+r8 at 133 B/code and
MSE 7e-08. Mid-range E8 q6+r5 is 93 B and MSE 0.000081. The JSONL cache reused
56/56 rows on the second run. This is a harness baseline, not a universal
ranking: transform, layout, and permutation were not swept in this first pass.
Receipt: `labs/data/lane_sweep_report.json`.

## Result 36: Data-only lane leaderboard

The T33 frontier is published at `/lanes` with 15 Pareto lanes. A
data-only submission schema and validator were added; the reference frontier
submission validates as `reproduced`, tampered metrics remain `measured`, and
bad hashes or non-finite metrics are rejected. The validator never executes the
submitted command. Promotion remains a release action, documented in
`labs/LANE_DEFAULT.md`.

## Result 37: Worker + edge validator

`experiments/lane_worker.py` emits a data-only submission for one lane on the
fixed corpus. The default E8 6+5 lane reproduces at 93 B/code and
MSE 0.00008066 (`labs/data/lane_worker_submission.json`). The Pages Function at
`/api/lanes/validate` performs bounded schema/hash/metric validation and returns
`measured`; it never executes the command or requires a network.
`tests/lane_edge.test.mjs` (16 tests) covers the canonical hash, acceptance,
tampering, non-finite metrics, readiness, byte caps, and guard paths.

## Result 38: Free-tier edge guards

The edge validator is bounded for Cloudflare Pages free-tier limits: 64 KiB
body cap, JSON-only content type, 60s per-hashed-client cooldown, and a
10-minute denylist after three failed validations. `MYCELIUM_LANE_EDGE_KV` is the optional
cross-isolate binding; without it the limiter is isolate-local. No bodies are
stored, no commands run, and the heavy sweep stays in `experiments/lane_worker.py`.
The same Node test file covers the guard paths.

## Result 39: Local key shards, exact fanout

`ShardedDB` routes keys with SHA-256, writes one normal `MyceliumKV` per shard,
and keeps a checksummed manifest. On 512 x 64D with 4 shards, distribution is
[137, 117, 136, 122], global recall@10 is 1.0, reload is 3.89 ms, and the shard
set is 0.116 MB. Twenty deletes disappear after reload; 492 keys remain. The
first fanout with one worker costs 4.12 ms versus 2.30 ms flat, so this is a
boundary and durability win, not a latency win. Receipt:
`labs/data/shard_report.json`. T234 and T235 add bounded
parallel fanout for multi-core hosts; see `docs/SHARDING.md`.

## Result 40: Portable shards, Node fanout

T38 exports one `MYCS3` per shard plus a checksummed `mycelium-shard-portable@1`
manifest. On 512 x 64D with 4 compact shards: 93 B/code, 0.0506 MB, Node load
10.3 ms, Node search 8.8 ms for 24 queries. Top-1 matches the Python source on
all 24 queries; recall@10 is 0.9958 because the portable reader searches decoded
codes, not the original vectors. Node verifies every shard SHA-256 before load.
Receipt: `labs/data/shard_portable_report.json`.

## Result 41: Real-corpus holdout frontier

On 20 Newsgroups LSA (2000 fit, 300 held out), all 56 D4/E8 lane candidates
passed; 22 are Pareto. D4 6-bit reaches 92.9% recall@10 at 48 B, E8 6+5 reaches
96.8% at 93 B, and E8 7+5 reaches 97.4% at 101 B. Recall is against exact
source-vector brute force, not self-hit. The corpus hash and all rows are in
`labs/data/lane_real_report.json` and `lane_real_scores.jsonl`.

## Result 42: Real-corpus leaderboard

`/lanes` now renders both the synthetic T33 frontier and the real T39
holdout, including source, fit/holdout counts, corpus hash, per-lane metrics,
and links to the raw report and scores. The store page links the real holdout,
so the synthetic table is no longer the only promotion evidence.

## Result 43: Promotion dry run, not a mandate

T41 ran a 24-voter synthetic role panel on `e8 6+5 → e8 7+5`. The panel split
13 keep / 11 promote / 0 abstain, quorum met, recommendation keep 6+5. The
simulation is explicitly `binding: false`; the default is unchanged. Storage and
release roles opposed the +8 B (+8.6%) change; accuracy and agent roles supported
the +0.6 recall-point gain and lower MSE. Objections are recorded in
`labs/data/lane_promotion_vote.json`; the gate history is in `docs/PROMOTION.md`.

## Result 44: Local browser lab

`/lab` defaults to 56 E8/D4 lanes on a deterministic 192-vector local corpus
with 64 held-out queries; an opt-in adds six high-recall lanes for 62. The
historical single-run device receipt records 394 ms and 20 Pareto lanes. Current
receipts: the opt-in 62-lane run (`labs/data/browser_high_recall_t283_99zbk.json`)
takes 312.2 ms with 24 Pareto lanes and verifies 62/62 lanes; the five-run
56-lane example (`labs/data/browser_receipt_example.json`) takes 1,849 ms, and
`labs/data/browser_receipt_verification.json` recomputes 29 aggregate Pareto
appearances (the example carries 2 of them). Browser D4/E8 encoders match
Python golden bytes. The worker starts only after consent, stops when you leave
the page or close the tab, and has no upload path. A 100% synthetic recall is
possible and is not a real-corpus claim. This is a local lab, not a grid; T44
adds receipts only after the production KV binding and trusted recomputation.
Production receipts are live; the staging preview is degraded and optional.

## Result 45: Browser receipt and Node 7+5 gate

The first browser export was a legacy single-run payload (historical receipt;
`labs/data/browser_receipt_legacy_example.json` keeps the trimmed shape). The
T44a validator accepts it as `legacy-browser-job@0` (56 lanes, 20 Pareto,
verification false), and the new export schema is `mycelium-browser-job@1`.

T42a cleared the Node half of the 7+5 gate: a 256-vector E8 7+5 snapshot is
101 B/code; Node loads it, reports the same codec and checksum, and returns the
same top-1 as Python (`labs/data/lane_node_conformance.json`). T42b cleared the
second-corpus and larger-holdout gate on sklearn digits
(`labs/data/lane_second_corpus.json`: 168/168 evaluations passed, 1,197 fit and
600 queries). The remaining gates were real role votes with
conflict-of-interest disclosure and a migration note (draft at
`docs/MIGRATION.md`). Later, T225 recorded a single-maintainer decision to keep
6+5; no community vote was claimed (`labs/data/lane_gate.json`).

## Result 46: Package vertical slice

`from mycelium import MyceliumDB, MyceliumKV, LaneSpec` is now the public path.
A fresh process imports without `experiments` or `scipy`. On 512 x 64D: batch put
12.0 ms, search 0.092 ms, first compact flush 265.9 ms, export 37.3 ms, portable
0.051 MB, top-3 self-hit. The first flush is fitting + encoding; it is reported
separately from export. See `docs/PACKAGE.md`; receipt:
`labs/data/package_vslice_report.json`.

## Result 47: DB lifecycle and writer lock

`MyceliumDB` now acquires an exclusive `<path>.lock`, supports context-managed
close, exposes iteration/items, and rejects reads/writes after close. A second
writer gets `DatabaseLockedError`. Existing reopen experiments were corrected to
close the first handle. The contract is one writer per path; local transactions
(T109), one-way replication (T108), and read-only HTTP replicas (T142) were added
later, while multi-writer concurrency and automatic failover are still not
claimed. See `docs/DB.md`; tests: `tests/test_db_lifecycle.py`.

## Result 48: Fair-tuned external baselines on SIFT1M

S2's first slice compares Mycelium with FAISS 1.16.1, pgvector 1.0.0, and
Qdrant 1.20.3 on 1M x 128D SIFT1M. Approximate indexes tune `nprobe`,
`efSearch`, `probes`, or `hnsw_ef` on 200 test queries and are measured on a
disjoint 1,000-query slice. FAISS flat is 6.7x faster than the Mycelium flat
Python path at the same recall; the Mycelium snapshot is 3.4x smaller. FAISS
HNSW reaches 0.975 recall at 0.22 ms; Qdrant reaches 0.967 at 1.14 ms; pgvector
reaches 0.973-0.975 at 4.53-5.39 ms. Mycelium E8-IVF reaches 0.9962 recall but
p50 156 ms, a 224 s lazy first build, and 7.7 GB RSS. Chunked decoded storage
cut that RSS from 9.9 GB. Even the service baselines are 29-137x faster than
Mycelium E8-IVF. This is a historical baseline from that release era and a negative result
for competitor parity on that Python query path, not a codec result. Receipts:
`labs/data/s2_baselines.json` and `labs/data/s2_services.json`. Later runs are
noted in `labs/reports/S2_BASELINES.md`. See `/scale`.

## Result 49: Bounded reliability slice

The T121 S5 slice is a historical receipt in `labs/reports/S5_RELIABILITY.md`:
11 fault scenarios, 600 deterministic fuzz cases, and a 60 s soak. All 11
scenarios passed: crash replay, torn-WAL repair with `verify()` failing closed
until `acknowledge_repair()`, truncated and bit-flipped snapshots, MYCS3
truncation/checksum, MYCS4 section CRC, an injected atomic-replace failure, a
second writer, stale-WAL restore, and corrupt restore. The first slice rejected
200/200 MYCS3 and 199/200 MYCS4 cases with no non-`ValueError` outcome; the one
accepted MYCS4 mutation landed in reserved header padding. Since ADR-55, both
readers require those bytes to be zero; current receipts reject 100/100 MYCS3
and 100/100 MYCS4 cases. The WAL was the negative result at the time: 200/200
mutated `MYCW1` logs opened because frames had no checksum. T126 added the
`MYCW2` CRC-32 frame format, and T174 adds read-only deferred damage reporting
and failed-append rollback, so the current reader truncates at a damaged frame,
reports the repair, and does not replay altered frames. The historical 60 s soak
completed 546 cycles and 41,770 operations with 0 errors, `verify()` true,
p50 14.44 ms, p99 637.04 ms, and RSS 46.4 -> 77.6 MB. The slice found and fixed
a real break: a bit-flipped compressed `.npz` leaked `zlib.error` from
`MyceliumDB.open()`; `mycelium/store/kv.py` now wraps it as `ValueError`.
T191 later expanded the fault matrix to 17 scenarios. Current receipts:
`labs/data/t248_reliability.json` records 23 scenarios with 0 failed and 300
fuzz cases (100 each for MYCS3, MYCS4, WAL) with 0 non-`ValueError` outcomes;
`labs/data/s5_soak_600.json` records 600.035 s, 27,476 cycles, 2,649,435
operations, 0 errors, p50 6.55 ms, p99 81.63 ms, and max RSS 59.7 MB. T228
completed the 24 h soak gate (run `49800274737`, 86,400.048 s, 4,182,770
cycles, 403,635,305 operations, 0 errors, `verify_ok` true;
`labs/data/t228_soak_24h.json`). The bounded 1M SIGKILL/replay drill (T139)
passes 3/3 (`labs/data/t139_crash_matrix.json`). See
`labs/reports/S5_RELIABILITY.md`, `labs/reports/T191_RELIABILITY.md`, and
`labs/reports/T228_SOAK_24H.md`.

## Result 50: Precision shelf and near-exact residual E8

The T266/T272 sweeps locate the precision-recall shelf on real corpora. For
coordinate decimal rounding, recall is within `1e-3` of plateau at 3-4 decimal
places, while zero missed top-10 queries needs 4-6 places depending on corpus.
For squared-L2 score rounding, recall@10 is 0.9998-1.0 at 4 decimals; exact
ordered top-10 needs 4-6. High-bit residual E8 is the compact near-exact lever:
on the 1,000/600/1,142 held-out queries, 6+10 (133 B) had zero missed top-10
queries on digits and repository text and one miss on 20 Newsgroups; 6+14
(165 B) had zero misses on all three. On a 10,800-query multi-seed holdout,
6+14 (165 B scalar) still had zero missed top-10 queries but 6 exact-order
swaps (the 166 B E8 variant had 3); 6+16 (181 B scalar, 182 B E8 lattice)
matched exact ordered top-10 on all 10,800 queries. Orthogonal mixing (T270)
cut MSE by 20-93% at equal bytes, but no one basis won everywhere, so existing
opt-in Hadamard remains the shipped transform. Finite holdouts cannot prove a
one-in-a-trillion miss rate: zero misses over 10,800 queries bounds the rate
near `3.4e-4` at 95% confidence, not `1e-12`. Receipts:
`labs/data/precision_shelf_t266_m7wwc.json`,
`labs/data/near_exact_holdout_t272_ca4bf.json`, and
`labs/data/rotation_sweep_t270_zymf3.json`. Reports:
`labs/reports/T266_PRECISION_SHELF.md`,
`labs/reports/T272_NEAR_EXACT_HOLDOUT.md`, and
`labs/reports/T270_ROTATION_SWEEP.md`.

## Reproduce

```bash
python -m experiments.duoprism_intersection   # viewers + report.json
python -m experiments.duoprism_family_scan    # 120-case theorem check + CSV
python -m experiments.penrose_tiling          # Penrose viewer + stats
python -m experiments.regular_polytopes       # 600-cell / 24-cell viewers
python -m experiments.d4_quantization         # D4 decoder, keys, ANN index
python -m experiments.d4_store                # 4D index + D4-PQ benchmark
python -m experiments.build_web               # refresh web/public/data (legacy copier)
npm run build                                 # coreforge site in web/dist/
python -m experiments.baselines --data /workspace/data/sift-128-euclidean.hdf5
python -m experiments.reliability --soak-seconds 60 --fuzz-iterations 200
python -m pytest -q                           # full test suite
```
