# LAWS

Empirical regularities. Every entry names its data, parameters, and command.
Receipts are in `labs/data/` unless labeled historical. Where a current receipt
exists, the numbers below match it; earlier runs kept for comparison are marked
as historical receipts. These are observations, not theorems.

## L1 - D4 4D index: ~10% candidates at 99.7% recall

Data: synthetic clustered 4D, 20k vectors, 300 queries, `seed=7`.
Command: `python -m experiments.d4_store`.

| probes | recall@10 | candidates | fraction | ms/query |
| --- | --- | --- | --- | --- |
| 0.0 | 26.4% | 16 | 0.08% | 0.03 |
| 1.5 | 86.8% | 364 | 1.8% | 0.10 |
| 2.5 | 99.7% | 1,758 | 8.8% | 0.40 |

Brute force: 1.38 ms/query. The candidate fraction stays near 10% from 20k to
400k vectors (10.0-11.2%), and the receipt reports speedups of 2.9x at 20k,
3.8x at 100k, and 3.3x at 400k. Receipt: `labs/data/d4_store_bench.json`.

## L2 - ADC beats block voting

Data: synthetic clustered 64D, 10k vectors, 16 blocks, 200 queries.
Command: `python -m experiments.d4_store`.

| mode | recall@10 | candidates | fraction |
| --- | --- | --- | --- |
| ADC, 100 | 80.7% | 100 | 1.0% |
| ADC, 300 | 96.0% | 300 | 3.0% |
| block voting, 300 | 30.9% | 8,321 | 83.2% |

Voting shortlists most of the data and still loses recall. Use ADC + exact
rerank. Receipt: `labs/data/d4_store_bench.json`.

## L3 - Compression

- Variable-length affine D4 keys: 151 bits/vector versus 2048 bits for 64D
  float32, about 13.5x (synthetic); 131 bits and 15.6x on real LSA embeddings.
- Packed fixed-width 6-bit coordinates: 16 blocks x 4 coords x 6 bits = 384
  bits = 48 bytes, about 5.3x versus float32, with O(1) random access.
- Packed 8-bit: 64 bytes, 4.0x, reconstruction MSE 0.0001 on real data.

Variable-length keys compress more but are coarser and not fixed-width; packed
codes are larger but cache-friendly and more accurate at the same nominal bits.
Receipts: `labs/data/d4_store_bench.json`, `labs/data/d4_real_report.json`, and
`labs/data/e8_report.json`.

## L4 - D4 versus Z4

At equal point density, D4's normalized second moment is about 8.6% lower than
Z4's. Raw MSE is not comparable because D4 has covolume 2. See THEOREMS D4-5.
Command: `python -m experiments.d4_quantization`; tests: `tests/test_d4.py`.

## L5 - Quantization merge rate

20,000 quantized 4D vectors produced 19,967 unique integer keys (mean bucket
1.002, max bucket 2). Quantization merges few distinct cells at this density.
Command: `python -m experiments.d4_quantization`; tests: `tests/test_d4.py`;
code: `mycelium/lattice/d4.py`.

## L6 - Real embeddings (20 Newsgroups LSA)

Data: 11,314 documents, TF-IDF -> SVD 64D; 8,000 train, 300 queries, seed 7.
Command: `python -m experiments.d4_real`.

4D index on PCA-4 (14.6% variance), brute force 0.54 ms/query:

| probes | recall@10 | candidates | fraction | ms/query |
| --- | --- | --- | --- | --- |
| 0.0 | 64.4% | 150 | 1.9% | 0.05 |
| 1.5 | 96.4% | 1,716 | 21.5% | 0.34 |
| 2.5 | 96.5% | 4,450 | 55.6% | 0.81 |

64D D4-PQ (affine), brute force 0.92 ms/query:

| mode | recall@10 | candidates | fraction | ms/query |
| --- | --- | --- | --- | --- |
| ADC, 100 | 96.0% | 100 | 1.25% | 1.07 |
| ADC, 300 | 97.1% | 300 | 3.75% | 1.13 |

Real data is less clustered than the synthetic set: the 4D index needs ~21%
candidates for 96% recall, versus ~9% on synthetic clusters. Receipt:
`labs/data/d4_real_report.json`.

## L7 - Affine normalization is required on real embeddings

Historical raw D4-PQ probe (`labs/DECISIONS.md` ADR-8): on the real 64D
embeddings it produced a mean code length of 0.1 bits and 5% recall@10. The LSA
coordinates were small enough that every block quantized to the same lattice
cell. Fitting a per-block center and scalar scale before quantizing fixed it:
mean code 131 bits, 15.6x compression, 97.1% recall@10 at 300 candidates.

Packed 6-bit codes fit the same affine transform and reach MSE 0.0025 (versus
0.098 for the unit-scale variable-length code). The difference is scale: 6
bits/coordinate covers a finer lattice than the ~2 bits/coordinate that the
unit-scale code uses. Larger codes, lower error; choose by the memory budget.
Receipt: `labs/data/d4_real_report.json`.

## L8 - IVF makes high-D search sublinear

Data: synthetic clustered 64D, 10k vectors, 128 coarse cells, 200 queries.
Command: `python -m experiments.d4_store`.

| nprobe | recall@10 | scanned | fraction | ms/query |
| --- | --- | --- | --- | --- |
| 1 | 72.0% | 83 | 0.8% | 0.11 |
| 2 | 88.5% | 160 | 1.6% | 0.11 |
| 4 | 97.3% | 304 | 3.0% | 0.19 |
| 8 | 99.9% | 594 | 5.9% | 0.24 |

Brute force is 1.11 ms. Scaling: 10k/128 -> 99.9% at 7.1% scanned, 4.0x;
40k/256 -> 98.8% at 3.3% scanned, 8.8x.

Real LSA, 8k vectors, 64 coarse cells, 300 queries, brute 0.92 ms:

| nprobe | recall@10 | scanned | fraction | ms/query |
| --- | --- | --- | --- | --- |
| 2 | 84.3% | 291 | 3.6% | 0.20 |
| 4 | 90.6% | 604 | 7.6% | 0.24 |
| 8 | 94.1% | 1,194 | 14.9% | 0.34 |
| 16 | 96.9% | 2,243 | 28.0% | 0.55 |

Flat ADC at 300 candidates scans every code (1.13 ms) for 97.1%. IVF at
nprobe=16 matches it at 2.1x the speed; nprobe=4 is 4.6x faster at 90.6%.
Receipts: `labs/data/d4_store_bench.json` (synthetic) and
`labs/data/d4_real_report.json` (real).

## L9 - Encode residuals, not raw vectors

Historical first IVF attempt (no current receipt): it encoded raw vectors with
a global D4-PQ. On separated 4D blobs every point inside a coarse cell
quantized to the same code, so the candidate shortlist was arbitrary: 20%
recall even with all cells probed. Encoding `x - centroid` and fitting the PQ on
residuals fixed it: 98% recall@10 at nprobe=1 on the same data. Current
receipts in `labs/data/d4_store_bench.json` and
`labs/data/d4_real_report.json` cover the residual path.

Same lesson as L7 (affine normalization): the quantizer must see the local
variation it is asked to rank. A global code plus a coarse cell is not enough.

## L10 - E8 is 6.4% denser than D4 at equal density

E8 is the densest lattice in 8D. On 40k uniform points its normalized second
moment is 0.0716 versus 0.0765 for D4 (6.4% lower), matching the known values
(0.0717 and 0.0766). At the same cell scale E8's raw MSE is lower by much more
(~34%) because its unit cell has half the volume; compare at matched density
(E8 scale `2**(1/8)` = 1.0905) or use G. Receipt:
`labs/data/e8_report.json`; command: `python -m experiments.e8_vs_d4`.

## L11 - E8-PQ wins on synthetic recall, saturates on real LSA

64D synthetic clusters, 10k vectors, 300 candidates: D4-PQ 96.8% recall@10,
E8-PQ 99.1%; at 100 candidates 83.1% vs 89.0%. Reconstruction MSE at the same
cell scale is 9.79 vs 6.44 (-34%); at matched density 9.79 vs 7.64 (-22%).
Real 20 Newsgroups LSA (8k train, 300 queries): MSE 0.097 vs 0.066, but recall
at 300 candidates is 97.1% for both; E8 gains 0.4 points at 100 candidates.
The quantizer is better, but the rerank ceiling hides it on this corpus.
Receipt: `labs/data/e8_report.json`.

## L12 - Snapshot exact vectors, rebuild the ANN index lazily

The KV snapshot is one compressed `.npz`: float32 vectors plus a JSON manifest
(keys, payloads, index config). On 10k x 64D, the flat snapshot is 2.27 MB;
save ~113 ms, load ~28 ms, first query ~6 ms (`labs/data/kv_report.json`). In
the initial design the ANN index was not serialized, so the first search after
load paid the build: 1.3-1.8 s for PQ/IVF (historical baseline; current warm
snapshots are L15), ~10 ms for flat. `get` is a dict lookup plus a copy
(~0.5 us). Deletes and updates mark the index stale and rebuild it on the next
search. L15 later persists index state in warm snapshots (0.23-0.59 s load,
4-6 ms first query); L12 records the simpler baseline.

## L13 - IVF is the KV latency choice; E8-PQ is the accuracy choice

10k synthetic 64D, 200 queries (`labs/data/kv_report.json`): flat 1.25 ms
(100%), D4-PQ 1.44 ms (96.8%), E8-PQ 1.43 ms (99.1%), D4-IVF 0.28 ms (99.7%),
E8-IVF 0.27 ms (99.7%). IVF wins on latency; E8-PQ wins on flat-index recall.
E8-IVF builds faster than D4-IVF (1.73 s vs 2.04 s) at the same recall. Choose
IVF for the store, E8-PQ when the index is small or the candidate budget is
tight.

## Caveats

- All numbers are pure Python/numpy on one core; absolute timings are not
  competitive with a compiled index. Compare ratios, not milliseconds.
- Synthetic clustered data is friendly. L6 is the real-data check; use it for
  claims about embedding workloads, and treat synthetic numbers as an upper
  bound.
- LSA is a classic text embedding, not a modern neural embedding. Add a neural
  set before generalizing.

## L14 - Packed E8 must share the parity bit

Historical probe (`labs/DECISIONS.md` ADR-12): naive packing of doubled E8
coordinates spends one bit per coordinate on a parity that is shared across the
8D block; at 6 bits it loses to D4 (MSE 0.167 vs 0.060). The current
`labs/data/packed_e8_report.json` receipt tests shared-parity codes: storing
the D8 floor at `bits` bits plus one parity bit per block costs 49 bytes per
64D vector (D4: 48) and wins: 6-bit MSE 0.0417 vs 0.0599 synthetic (-30%),
0.0019 vs 0.0024 real LSA (-21%); 8-bit is 65 vs 64 bytes and 0.0025 vs 0.0036
synthetic (-31%; real LSA 0.00011 vs 0.00015, -27%). Recall is unchanged
(~97.5% real, 100% synthetic). The lattice advantage survives packing only when
the shared parity is exploited.

## L15 - Persist the index state to kill the cold start

Serializing PQ centers/scales, IVF centroids, codes, and labels in the KV
snapshot raises size 10-20% (2.27 -> 2.49-2.73 MB for 10k x 64D) and load to
0.23-0.59 s, but the first query after load is 4-6 ms versus the historical
1.3-1.8 s cold baseline (~300x). Save grows to 0.16-0.25 s. Flat stays 2.27 MB
and ~6 ms first query. Stale snapshots (saved before the index was built) still
rebuild lazily. This is the right trade for a read-mostly store; a WAL is the
next durability step. Receipt: `labs/data/kv_report.json`.

## L16 - WAL makes writes durable at a measurable cost

Historical JSON-lines WAL measurement (`labs/EXPERIMENTS.md` E13; no current
receipt; framed WAL is L19). Appending a JSON line per mutation and fsyncing it
cost 1.26 ms/put for 32D vectors; without fsync it was 77 us, versus ~8 us for
an in-memory put. 5,000 puts produced 3.4 MB of log and replayed in 88 ms;
flush compacted to a 0.61 MB snapshot and truncated the log to zero. Replay
stops at a truncated tail, so a crash mid-write loses only the incomplete
record. The log was JSON, so a binary format was the next size/replay win.

## L17 - Refine a lattice base with a packed residual

Current receipt `labs/data/compact_report.json` (10k x 64D, 200 queries): a
6-bit packed E8 base plus a 5-bit signed residual per coordinate, with a
per-vector scale, stores 0.953 MB (95.3 bytes/vector), MSE 8.3e-05, and 99.0%
recall@10 versus 100% for exact float32 vectors; compact flat first query is
6.2 ms. Four residual bits (86.3 bytes) reach 98.8%, only 0.2 points lower, so
five bits is a conservative default. Compact E8-PQ is 0.953 MB at 98.0% but
cold (1.3 s). Earlier historical comparisons put a 6-bit packed E8 base alone
at 90.2% (vs 100% on clustered 64D), an 8-bit base (65 bytes) at 97.0%, and a
10-bit scalar code (80 bytes) at 99.2%; those comparisons are not in the current
receipt. The lattice advantage is in the index, not in scalar code-only
storage.

## L18 - Encode new vectors against a fixed lattice base

A compact store keeps its fitted base codec and one code per vector. New puts
encode once, append a `put_code` record to the WAL, and store the code beside
the vector; flush encodes only missing codes. On a 9k x 64D store, a 1k batch
takes 0.51 s and a 35 ms flush versus 4.95 s for a full save (9.2x), with a
0.165 MB code WAL, 0.953 MB snapshot, and 99.4% recall after crash replay. The
base is fixed at first fit; distribution drift needs an explicit refit. Receipt:
`labs/data/incremental_compact_report.json`.

## L19 - Frame the WAL and commit in groups

Length-prefixed binary frames produce a 0.769 MB WAL for 5,000 32D puts and
replay it in 47.8 ms (historical JSON baseline: 3.4 MB and 88 ms). A 5k batch is
one frame and one fsync: 65.1 ms versus about 7.3 s for 5k individual fsyncs at
the receipt's 1.46 ms/put. Compact 5k x 64D codes fit in 0.549 MB; parsing the
frames takes 16.6 ms, while decoding the codes dominates the 300.5 ms load.
Legacy JSON WALs remain readable and are appended in JSON until the next flush.
Receipt: `labs/data/wal_report.json`.

## L20 - Cross the language boundary at the connector

Vant's `VectorStorage` connector boundary carried a real workload without
touching Vant's storage: 120 Markdown files became 918 chunks at 384D, with a
287 ms batch index, a 0.746 MB compact snapshot, an exact-chunk self-hit, and
26.6 ms average search. An earlier per-document `addBulk` run took 19.9 s
(historical receipt); one batch request at 287 ms is 69x faster. The connector
must be async: a Promise on a sync surface should refuse, not silently fall back
to local data. Receipt: `labs/data/vant_sidecar_report.json`.

## L21 - Keep the read side portable

Historical `MYCS1` receipt (`labs/EXPERIMENTS.md` E18; superseded by `MYCS2` in
L22): a 918-chunk, 384D compact index exports to a 1.315 MB `MYCS1` file:
0.821 MB manifest/payloads and 0.494 MB codes. Node decodes it in 16.8 ms and
searches in 0.4 ms without a sidecar, with an exact-chunk self-hit. The E8
base/residual layout ports directly: an LSB-first bit reader over per-block
6-bit units plus parity, a 5-bit residual, and a per-vector float scale. At
this `MYCS1` step the write side remained the Python sidecar; L23 adds Node
writes.

## L22 - Compress metadata, keep codes random-access

`MYCS2` zlib-compressed the 0.821 MB JSON manifest to 0.253 MB while leaving the
0.494 MB code blob raw. The portable file fell from 1.315 MB to 0.747 MB (43%
smaller); Node loaded it in 21.5 ms, searched in 0.8 ms, and kept the exact
self-hit. Codes must stay sliceable: they are the random-access floor. Payload
text is the compressible part. Synchronous file reads and a direct two-byte bit
reader avoid Vant's startup delay. Receipt:
`labs/data/vant_snapshot_report.json`.

## L23 - Node can write the same portable blob

Node encoded E8 base/residual, appended one vector, wrote a 0.748 MB `MYCS2`,
reloaded it in 14 ms, and returned an exact self-hit. The add, including the
hash embedding, took 58 ms; the save alone took 30.5 ms. The fitted base is
fixed, so appended vectors quantize against the existing center/scale. Writes
now need neither Python nor a sidecar. Bulk writes still save once per document.
Receipt: `labs/data/vant_writable_report.json`.

## L24 - Batch append pays one save

`MyceliumSnapshot.addMany` encodes every vector first, allocates the code blob
and matrices once, then appends all payloads. The connector embeds in parallel
and calls `save` once. One hundred vectors: 75 ms batch, 32.4 ms save, 0.75 ms
per vector, 16.6 ms reload, 100/100 self-hits, 0.803 MB file. Vant's
`VectorStorage.addBulk` looped `addAsync` and never offered connectors a batch
call; the local patch delegates to `connector.addBulk`
(https://github.com/dhaupin/vant/issues/708). Receipt:
`labs/data/vant_batch_report.json`.

## L25 - Deletion rewrites the packed rows

`deleteMany` builds a keep-list, then copies the surviving codes, matrix rows,
norms, keys, and payloads into new arrays. Deleting one of 918 vectors took 55 ms
including the save; the save alone was 29.9 ms. Reload took 20.8 ms, the deleted
ID vanished from keys and hits, and 50/50 remaining sample vectors still
self-hit. This is a physical delete and an O(n) rebuild; there is no tombstone
to filter later. Receipt: `labs/data/vant_delete_report.json`.

## L26 - Batch deletion is one rebuild and one save

`deleteBulk` builds the keep-list once, rewrites codes/matrix/norms/keys/
payloads once, and saves once. Removing 100 of 918 vectors took 30 ms including
the save (27.5 ms save), 0.3 ms per ID. Reload took 15.1 ms, zero deleted IDs
remained, zero appeared in the deleted vectors' top-5, and 50/50 sampled
survivors still self-hit. The file fell to 0.664 MB because the rows were
physically removed. Receipt: `labs/data/vant_batch_delete_report.json`.

## L27 - Checksum and fsync, not just temp+rename

`MYCS3` appends a SHA-256 over the length-prefixed compressed manifest and raw
codes. Save writes a temp file, fsyncs it, renames it, then fsyncs the directory.
The fsync save took 38.6 ms versus 31.9 ms without: 6.7 ms overhead. Reload took
12.4 ms. A one-byte truncation was rejected as truncated; a one-byte code flip
was rejected as a checksum mismatch. `MYCS1` and `MYCS2` still load, and Python
and Node verify each other's `MYCS3` files. Receipt:
`labs/data/durable_report.json`.

## L28 - The vertical slice works end to end

`MyceliumDB` wraps the KV, WAL, compact codec, and portable export. On 500 64D
vectors (`labs/data/vertical_slice_report.json`): batch put 16.95 ms, get
0.002 ms, search 0.338 ms, initial flush 262.5 ms. Twenty-five unsaved adds and
ten unsaved deletes sat in a 3.2 KB WAL; reopen replayed them in 28.8 ms and
restored 515 vectors. Flush plus export took 40.7 ms to a 0.051 MB `MYCS3`;
Node loaded it in 10 ms, searched in 3 ms, and returned `doc-500` as top-1.
Individual puts cost 2.02 ms because each appends and fsyncs the WAL; batch puts
amortize one append.

## L29 - Codec lanes are explicit and real

`mycelium/store/codecs.py` registers `packed-residual-e8` and `packed-d4`.
`MyceliumKV` accepts `compact_codec`; `MYCS3` manifests carry the codec id and
its parameters. Node reads and writes all six registered codecs and rejects
unknown codecs (T291).

At 256 x 64D:

| lane | code bytes | file | build + export | Node load | Node search | top |
| --- | --- | --- | --- | --- | --- | --- |
| E8 residual | 93 | 0.026 MB | 167.1 ms | 10 ms | 1 ms | `lane-000` |
| D4 | 48 | 0.015 MB | 78.6 ms | 3 ms | 0 ms | `lane-000` |

D4 halves the code size and is faster; E8 remains the default because it has the
lower reconstruction error. Unknown codec construction is rejected. Receipt:
`labs/data/lane_report.json`.

## L30 - The delta journal makes appends cheap

`MyceliumSnapshot.append()` writes `MYCD1` records beside the base snapshot:
raw float32 vectors plus payloads, fsynced, no rewrite of the base codes. Load
auto-applies the delta; full `save()` compacts it away.

918 -> 1018 at 384D:

| metric | value |
| --- | --- |
| append 100 | 30.3 ms |
| delta file | 0.160 MB |
| reload count | 1018 |
| reload with delta | 35.9 ms |
| self-hits | 100 / 100 |
| full save | 40.1 ms |
| compacted file | 0.802 MB |
| compacted reload | 18.0 ms |

The delta is about 5x smaller than the full snapshot (0.160 vs 0.802 MB), and
the reload with delta takes 35.9 ms versus 18.0 ms compacted. The demo also
exposed a Node E8 decoder bug: residual bits started at 0 instead of
`base_nbytes * 8`, so residuals were garbage; with the offset fixed, delta
self-hits are 100/100. Receipt: `labs/data/delta_report.json`.

## L31 - Delta records are checksummed and compact automatically

`MYCD2` added a CRC32 over every record; `MYCD3` keeps it (L32). Current
receipts use `MYCD3`. `MYCD1` journals still load, but appending to one is
refused until a full `save()` compacts it.

T28 at 918 base vectors, 384D:

| metric | value |
| --- | --- |
| 40 appends | 18.0 ms |
| delta | 0.064 MB |
| flipped delta byte | rejected: checksum mismatch |
| truncated delta | rejected: truncated |
| auto-compaction | 80 records, 42.7 ms |
| count after auto | 998 |
| manual save | 38.8 ms |
| final count | 1008 |

Auto-compaction defaults to 256 records or 1 MB; `append()` can override with
`compact_records`, `compact_bytes`, and `auto_compact`. Receipt:
`labs/data/delta_integrity_report.json` (current `MYCD3` run with the same CRC
and compaction behavior).

## L32 - Delta records can tombstone

`MYCD3` adds an operation byte: `1` put, `2` tombstone. `deleteBulk(file, ids)`
writes tombstones, removes in memory, and shares the same auto-compaction policy.
Legacy `MYCD2`/`MYCD1` journals load, but cannot be appended until compacted.

T29 at 918 base vectors, 384D:

| metric | value |
| --- | --- |
| append 40 | 17.2 ms |
| delete 20 | 5.3 ms |
| delta | 60 records, 0.065 MB |
| reload count | 938 |
| reload time | 21.7 ms |
| deleted absent | true |
| deleted search hits | 0 |
| survivor self-hits | 20 / 20 |
| auto-compaction | 70 records, 38.1 ms |
| count after auto | 928 |
| manual save | 37.3 ms |
| final count | 933 |

Receipt: `labs/data/delta_delete_report.json`.

## L33 - Batched delta replay is 5.5x faster

`_applyDelta()` computes the last tombstone per ID, keeps base rows with no
tombstone, keeps put rows after their last tombstone, and materializes the final
codes, matrix, norms, keys, and payloads once. It preserves the sequential
put/delete order.

T30 at 918 base vectors, 384D:

| metric | value |
| --- | --- |
| records | 200 (100 puts, 100 tombstones) |
| delta | 0.163 MB |
| count | 918 |
| same keys as sequential | true |
| batched load | 26.3 ms |
| sequential total | 145.6 ms |
| speedup | 5.5x |
| manual save | 38.6 ms |
| final count | 918 |

The same change dropped T27's 100-put reload from 127.6 ms to 35.9 ms and T29's
tombstone reload from 75.1 ms to 21.7 ms. Receipt:
`labs/data/delta_replay_report.json`.

## L34 - Python reads the Node delta journal

`mycelium/store/delta.py` parses `MYCD1`/`MYCD2`/`MYCD3`; `portable_reader.py`
decodes the `MYCS3` codec and applies puts/tombstones in one rebuild. APIs:
`load_portable()`, `MyceliumKV.from_portable()`, `MyceliumDB.open_portable()`.

T31 against a Node `MYCS3` fixture with 40 puts and 20 tombstones:

| metric | value |
| --- | --- |
| Node count | 938 |
| Python count | 938 |
| keys match | true |
| delta records | 60 (20 tombstones) |
| delta file | 0.065 MB |
| tombstone absent | true |
| Python load | 409.9 ms |
| Python full save | 133.5 ms |
| saved file | 0.751 MB |
| save reload | 334.5 ms |
| DB facade count | 938 |

Python's decode/encode is slower than Node's typed-array path, but the keys and
tombstone semantics match exactly. Receipt: `labs/data/python_delta_report.json`.

## L35 - Python can write the Node delta journal

`append_delta()` and `PortableSnapshot.append()`/`delete_bulk()` emit `MYCD3`
records with CRC32. Node reads the Python journal and compacts the base; Python
never rewrites the Node `MYCS3` base.

T32 at 918 base vectors, 384D:

| metric | value |
| --- | --- |
| append 20 | 74.8 ms |
| delete 20 | 5.2 ms |
| delta | 40 records, 0.033 MB |
| Python count | 918 |
| Node count | 918 |
| keys match | true |
| deleted absent | true |
| appended survivors | 10 / 10 |
| Node read | 31.8 ms |
| Node compaction | 38.8 ms |
| final count | 918 |
| Python reload | 918, 0 delta records |

Python append costs more because it encodes each vector in Python; the bytes and
keys match Node exactly. Receipt: `labs/data/python_delta_write_report.json`.

## L36 - The first lane frontier is 16 B to 133 B

`LaneSpec` + `experiments/lane_sweep.py` sweeps E8/D4 bit parameters on a fixed
64D corpus (128 samples, 8 clusters, seed 33). Every candidate passes the
conformance gate; only after that does it enter the frontier.

| metric | value |
| --- | --- |
| candidates | 56 |
| passed | 56 |
| failed | 0 |
| Pareto lanes | 15 |
| cache reuse | 56 / 56 |
| smallest frontier lane | D4 q2: 16 B, MSE 44.319 |
| mid frontier lane | E8 q6+r5: 93 B, MSE 0.000081 |
| lowest MSE | E8 q8+r8: 133 B, MSE 7e-08 |

`self_hit` was 1.000 for every frontier lane on this clustered corpus, so the
first ranking is bytes-vs-MSE. This is a harness result, not a universal lane
ranking: transform, layout, and permutation axes are deliberately excluded.
Receipt: `labs/data/lane_sweep_report.json`.

## L37 - Local key shards preserve global top-k exactly

`ShardedDB` routes keys by `sha256(key)[:8] % shard_count`, stores one normal
`MyceliumKV` per shard, and fans out top-k. On 512 x 64D with 4 shards:

| metric | value |
| --- | --- |
| distribution | [137, 117, 136, 122] |
| put | 20.55 ms |
| flush | 20.66 ms |
| reload | 3.89 ms |
| search (24 queries) | 4.12 ms vs 2.30 ms flat |
| recall@10 | 1.0 |
| size | 0.116 MB |
| delete/reload | 20 deleted, 492 remain, absent |

The fanout is about 1.8x flat at four shards; the win is the contract and
durability, not latency. Shards are storage routing, not IVF/search partitions.
Receipt: `labs/data/shard_report.json`.

## L38 - Portable shard fanout keeps top-1 exact

T38 exported 512 x 64D into 4 compact shards as per-shard `MYCS3` plus a
checksummed `mycelium-shard-portable@1` manifest.

| metric | value |
| --- | --- |
| code size | 93 B/code |
| portable size | 0.0506 MB |
| Node load | 10.3 ms |
| Node search, 24 queries | 8.8 ms |
| Python search | 4.2 ms |
| top-1 | exact, 24/24 |
| recall@10 | 0.9958 vs source |
| checksums | shard + manifest |

The recall gap is quantization/tie-breaking between source vectors and decoded
portable codes; top-1 is stable. No network shards. Receipt:
`labs/data/shard_portable_report.json`.

## L39 - Real holdout changes the lane story

20 Newsgroups LSA, 2000 fit vectors and 300 held-out queries; 56 lanes passed,
22 Pareto. Recall is against exact source-vector brute force.

| lane | bytes | MSE | recall@10 |
| --- | --- | --- | --- |
| D4 6-bit | 48 | 0.002319 | 92.9% |
| E8 6+5 | 93 | 5.1e-06 | 96.8% |
| E8 7+5 | 101 | 1.2e-06 | 97.4% |

The synthetic self-hit table overstated separation. On real text, E8 still
wins at equal-ish bytes, but the gap is smaller and 7+5 buys ~0.6 recall points
for 8 more bytes. Receipt: `labs/data/lane_real_report.json`.

## L40 - Two frontiers beat one synthetic table

The leaderboard now presents the T33 synthetic frontier and the T39 real holdout
side by side, with source, fit/holdout counts, corpus hash, and per-lane
bytes/MSE/recall/search. A synthetic-only page is no longer sufficient for a
promotion claim. Receipts: `labs/data/lane_sweep_report.json` and
`labs/data/lane_real_report.json`.

## L41 - A simulated vote is useful only when it is labeled advisory

T41 used 24 synthetic role voters on the 6+5 → 7+5 proposal. The ballot split
13 keep / 11 promote / 0 abstain, so the simulated recommendation was keep 6+5.
The role split was the useful output: storage and release roles kept 6+5;
accuracy and agent roles promoted 7+5. The vote is explicitly `binding: false`
and the default did not change.

The T41 objection set was one 300-query text corpus, unrecorded Node
conformance for 7+5, synthetic voters, and no migration note. Those became the
T42 gates; T42a cleared Node conformance, T42b added a second real corpus, and
T225 later recorded the maintainer decision to keep 6+5. A tally without those
boundaries would be theater. Receipts: `labs/data/lane_promotion_vote.json`
(advisory tally) and `labs/data/lane_gate.json` (maintainer decision).

## L43 - Browser compute is useful only when it is visible, local, and bounded

The browser lab defaults to 56 E8/D4 lanes on a deterministic 192-vector local
corpus with 64 held-out queries; an opt-in adds six high-recall lanes for 62.
The historical single-run device receipt records 394 ms and 20 Pareto lanes.
Current receipts: the opt-in 62-lane
`labs/data/browser_high_recall_t283_99zbk.json` run takes 312.2 ms with 24
Pareto lanes and verifies 62/62 lanes; the five-run 56-lane
`labs/data/browser_receipt_example.json` takes 1,849 ms and
`labs/data/browser_receipt_verification.json` recomputes 29 aggregate Pareto
appearances (the example carries 2 of them). Browser D4 and E8 bytes match Python
golden vectors. There is no fetch, form, submission endpoint, service worker, or
hidden worker. The user checks an opt-in box; Stop terminates the worker, and
leaving the page or closing the tab stops it. A 100% synthetic recall is not a
real-corpus result.

This is enough to dogfood a lab. It is not enough to call it a grid. A grid
needs task manifests, receipts, trusted recomputation, and a kill switch.

## L44 - A browser receipt is evidence only after a trusted recompute

T44a makes the browser export self-describing: schema, task id, codec version,
run count, aggregate Pareto appearances, `network: false`, `verification:
false`. It also accepts the first device export's legacy `{type: "done"}` shape
as a one-run receipt (historical;
`labs/data/browser_receipt_legacy_example.json`).

Structural validity is not metric validity. The first device export validated
as 56 lanes / 20 Pareto / one run (historical), but it remained unverified until
a trusted job recomputed it. Current receipts:
`labs/data/browser_receipt_verification.json` records the trusted recompute for
the five-run 56-lane example (29 Pareto expected; the example carries 2 of
them), and `labs/data/browser_high_recall_verification_t283_99zbk.json` verifies
all 62/62 high-recall lanes. Never let a client's own `verification` flag become
authority.

## L45 - The package is the product

T45 exposed `MyceliumDB`, `MyceliumKV`, and `LaneSpec` from `mycelium`, kept the
runtime free of `experiments`, `web`, `functions`, and optional extras, and ran a
base-install vertical slice on 512 x 64D (`labs/data/package_vslice_report.json`):
12.03 ms batch put, 0.092 ms search, 265.89 ms first compact flush, 37.34 ms
export, 0.051 MB.

The separate flush/export numbers matter. A fast export after a prior flush is
not a fast first write. A frontier lane or browser lab does not excuse either.

## L46 - A database has one local writer

Opening `MyceliumDB` acquires an exclusive `<path>.lock`; a second writer raises
`DatabaseLockedError`. The context manager closes and flushes; reads/writes after
close raise. Existing experiments that reopened the same path while the first
handle lived were updated to close first.

This is a one-local-writer contract, not a distributed lock. It prevents the
common local failure: two processes appending to the same WAL. Tests:
`tests/test_db_lifecycle.py`.
