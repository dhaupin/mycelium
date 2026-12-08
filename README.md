# mycelium

Explorations in 4D geometry, toward a new kind of store.

**0.1.0 research preview** · [PRD](labs/PRD.md) · [Changelog](CHANGELOG.md) ·
[Codec search](labs/CODEC_SEARCH.md) · [Deploy](DEPLOY.md) · [Agents](AGENTS.md)

The current line of inquiry: **duoprisms in R^4** (Cartesian products of two
regular polygons) and what happens when two of them are intersected at
different 4D orientations. The premise is that 4D geometry may offer a richer
computational primitive than the ordinary vector.

## What is here

```
mycelium/geometry/   polytopes, duoprisms, Penrose tilings, cut-and-project
                     quasicrystals, regular 4-polytopes, SO(4) + quaternions,
                     projections, convex intersection analysis
mycelium/lattice/    D4 quantization, integer keys, and cell offsets
mycelium/store/      D4/E8 indexes, deltas, LaneSpec, local sharding
mycelium/viz/        self-contained interactive 2D/4D viewers (HTML canvas)
experiments/         reproducible experiments and the static site builder
web/                 static site (Cloudflare Pages ready)
functions/           bounded Pages Function edge validator
tests/               correctness tests
docs/FINDINGS.md     results so far (including negative results)
docs/LANES.md        geometry/model lanes and how to add another codec
docs/SHARDING.md     local shard contract, manifest, and fanout
labs/                task log, PRD, theorems, empirical laws, decisions,
                     codec-search framework, lane default
DEPLOY.md            Pages deploy, release, coreforge adoption notes
AGENTS.md            agent conventions and persistent repo memory
```

## Quick start

```bash
pip install -e ".[dev,plot,experiments]"

python -m experiments.duoprism_intersection   # 4D duoprism viewers
python -m experiments.duoprism_family_scan    # verify the doubling theorem
python -m experiments.penrose_tiling          # Penrose tiling viewer
python -m experiments.regular_polytopes       # 600-cell / 24-cell viewers
python -m experiments.d4_quantization         # D4 decoder, keys, ANN index
python -m experiments.d4_store                # 4D index + D4-PQ benchmark
python -m experiments.d4_real                 # real 20 Newsgroups embeddings
python -m experiments.build_web               # static site in web/
python -m experiments.lane_sweep              # E8/D4 Pareto sweep
python -m experiments.sharded_db                     # local 4-shard fanout
python -m experiments.lane_worker --lane e8.v1.d64.b8.q6.r5
python -m experiments.lane_submit --result labs/data/lane_submission_example.json
node --test tests/lane_edge.test.mjs
python -m pytest -q
```

Then serve `web/` (for example `python -m http.server -d web 8000`) and open
the index. Drag to orbit, scroll to zoom, and slide the plane controls to rotate
the 4D objects.

## Headline results

- For a duoprism `{p}x{q}`, intersecting it with a copy rotated by half a
  polygon step (`pi/p`) in one plane yields the duoprism `{2p}x{q}`; half steps
  in both planes yield `{2p}x{2q}`. Verified on 120 cases.
- Generic rotations produce new 240-vertex polytopes that are not duoprisms.
- Penrose tilings are generated exactly from the pentagrid; thick/thin tends to
  `phi`.
- The 600-cell's 120 vertices are the unit quaternions and are closed under
  quaternion multiplication. The 24-cell is the D4 lattice cell.
- D4 quantization is exact (0/300 mismatches), beats Z^4 by 8.6% at equal
  density, and supports a 25-cell ANN search at 99% recall@1.
- D4 indexing keeps 99.7% recall@10 while touching 8.8% of 20k vectors (~3x
  faster than brute force); D4-PQ compresses 64D vectors 13.5x at 96.0%
  recall@10.
- On real 20 Newsgroups embeddings, D4-PQ reaches 97.1% recall@10 at 3.75%
  candidates (15.6x compression); packed 6-bit codes use 48 bytes/vector
  (5.3x) at MSE 0.0025. See `labs/` for the task log, PRD, theorems, and laws.
- IVF + residual D4-PQ makes 64D search sublinear: 99.9% recall@10 while
  scanning 5.9% of 10k synthetic vectors (4.3x), and 96.9% on real embeddings
  at 28% scanned (2.1x faster than flat ADC).
- E8 (8D) product quantization: 6.4% denser than D4 at equal density; cuts
  reconstruction MSE by a third at the same scale and lifts synthetic 64D
  recall@10 from 96.8% to 99.1%. Real-data recall is already saturated.
- Persistent KV store: `put`/`get`/`delete`/`nearest` over flat, D4-PQ, E8-PQ,
  IVF, or E8-IVF indexes; 0.27 ms IVF search at 99.7% recall@10 and a 2.27 MB
  snapshot for 10k 64D vectors.
- Packed E8 at matched bytes: 49 bytes/vector vs D4's 48, with 30% lower MSE on
  synthetic 64D and 21% lower on real LSA. The win comes from storing the D8
  floor plus one shared parity bit per 8D block, not from packing doubled
  coordinates.
- Warm KV snapshots persist PQ centers, IVF centroids, codes, and labels, so the
  first query after load drops from 1.3-1.8 s to 4-6 ms for a 10-20% size
  increase.
- Crash-safe writes: a binary WAL with length-prefixed frames appends
  put/put_many/delete records, replays on load, and truncates only after a
  durable snapshot. 5k x 32D puts make a 0.75 MB log and replay in 43 ms; a 5k
  batch is one frame and one fsync (62 ms). Legacy JSON WALs still load.
- Code-only compact snapshots: `compact=True` stores a 6-bit E8 base plus a
  5-bit residual at 95 bytes/vector; 10k x 64D fits in 0.95 MB at 99.0% recall
  (exact vectors: 2.38 MB, 100%).
- Incremental compact writes: after the first save, new vectors encode once into
  a code WAL. A 1k batch on 9k vectors takes 0.51 s and a 35 ms flush, 9.2x
  faster than a full save.
- Vant sidecar: a local HTTP index behind Vant's `VectorStorage` connector.
  120 Vant docs became 918 chunks at 384D: 287 ms batch index, 0.746 MB compact
  snapshot, 26.6 ms average search. See `integrations/vant/`.
- Portable snapshot: `MYCS3` compresses the manifest to 0.253 MB, keeps codes
  raw, and appends a SHA-256. The 0.747 MB file loads 918 chunks at 384D in
  21.5 ms and searches in 0.8 ms without the sidecar.
- Writable snapshot: Node encodes E8 and saves `MYCS3` itself. One vector:
  918 -> 919, 58 ms add, 30.5 ms save, reload 14 ms, exact self-hit.
- Batch write: 100 vectors in one save, 75 ms batch, 32.4 ms save,
  0.75 ms/vector, 100/100 self-hits.
- Delete: 918 -> 917, 55 ms including save, deleted ID absent, 50/50 remaining
  self-hits.
- Batch delete: 100 IDs in one save, 30 ms batch, 27.5 ms save, zero ghost
  hits, 50/50 remaining self-hits.
- Durable save: fsync costs 6.7 ms; `MYCS3` rejects truncation and bit-flips.
- Vertical slice: 500 batch puts, delete, WAL replay to 515, export, and Node
  top-1 read; 0.557 ms search at 64D.
- Codec lanes: E8 residual (93 B/code) and D4 (48 B/code); both export and read
  in Node, with unknown codecs rejected.
- Delta journal: 100 appends cost 30.3 ms and 0.160 MB, then compact with a full
  save; reload sees all 1018 vectors.
- Delta integrity: `MYCD3` CRC32 rejects corrupt/truncated records, supports
  tombstones, and auto-compacts at 256 records or 1 MB.
- Batched replay: 200 delta records, 100 tombstones; 26.3 ms vs 145.6 ms
  sequential, identical keys.
- Python reader: 938 keys match Node; 60 delta records, 20 tombstones.
- Python writer: 40 records / 0.033 MB; Node 918 keys match and compacts.
- Lane sweep: 56 E8/D4 candidates, 15 Pareto lanes, 56/56 cache reuse.
- Lane leaderboard: 15 frontier rows; data-only validator reproduces a reference
  submission; default lane is documented.
- Community worker: one command emits a submission; E8 6+5 reproduces at 93 B.
- Edge validator: `/api/lanes/validate` bounded at 64 KiB, 60s cooldown, denylist;
  6 Node tests.
- Shard contract: 4 local shards, 512 x 64D, recall@10 **1.0**, reload 3.89 ms,
  delete/reload clean, 0.116 MB.

See `docs/FINDINGS.md` for details, formulas, and the open questions.

## Deploy and release

The site is generated into `web/` and served by Cloudflare Pages from `main`.
See [DEPLOY.md](DEPLOY.md) for the Pages settings, branch flow, Pages Functions
constraints, and release ritual. Agent working rules live in [AGENTS.md](AGENTS.md).
The static site rig reference is [coreforge](https://github.com/dhaupin/coreforge),
made at [Creadev.org](https://creadev.org).

## Status

Early research, working end to end. The geometry core, durable KV, WAL replay,
checksummed `MYCS3` snapshots, vertical-slice DB, E8/D4 codec lanes, tombstone
journal, Python/Node delta round-trip, and a 15-lane Pareto leaderboard are
tested. The community worker emits reproducible submissions, a bounded Pages
Function edge validator is in place, and local shards have a checksummed
manifest. T36 deploy is blocked on Cloudflare access; next is shard-aware
portable export (T38).

Built in the open at [Creadev.org](https://creadev.org).
