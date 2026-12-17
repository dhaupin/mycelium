# LAWS

Empirical regularities. Every entry names its data, parameters, and command.
These are observations, not theorems.

## L1 - D4 4D index: ~10% candidates at 99.7% recall

Data: synthetic clustered 4D, 20k vectors, 300 queries, `seed=7`.
Command: `python -m experiments.d4_store`.

| probes | recall@10 | candidates | fraction | ms/query |
| --- | --- | --- | --- | --- |
| 0.0 | 26.4% | 16 | 0.08% | 0.04 |
| 1.5 | 86.8% | 364 | 1.8% | 0.16 |
| 2.5 | 99.7% | 1,758 | 8.8% | 0.47 |

Brute force: 1.47 ms/query. The candidate fraction stays near 10% from 20k to
400k vectors, and the speedup stays 2-3x.

## L2 - ADC beats block voting

Data: synthetic clustered 64D, 10k vectors, 16 blocks, 200 queries.
Command: `python -m experiments.d4_store`.

| mode | recall@10 | candidates | fraction |
| --- | --- | --- | --- |
| ADC, 100 | 80.7% | 100 | 1.0% |
| ADC, 300 | 96.0% | 300 | 3.0% |
| block voting, 300 | 30.9% | 8,321 | 83.2% |

Voting shortlists most of the data and still loses recall. Use ADC + exact
rerank.

## L3 - Compression

- Variable-length affine D4 keys: 151 bits/vector versus 2048 bits for 64D
  float32, about 13.5x (synthetic); 131 bits and 15.6x on real LSA embeddings.
- Packed fixed-width 6-bit coordinates: 16 blocks x 4 coords x 6 bits = 384
  bits = 48 bytes, about 5.3x versus float32, with O(1) random access.
- Packed 8-bit: 64 bytes, 4.0x, reconstruction MSE 0.0001 on real data.

Variable-length keys compress more but are coarser and not fixed-width; packed
codes are larger but cache-friendly and more accurate at the same nominal bits.

## L4 - D4 versus Z4

At equal point density, D4's normalized second moment is about 8.6% lower than
Z4's. Raw MSE is not comparable because D4 has covolume 2. See THEOREMS D4-5.

## L5 - Quantization merge rate

20,000 quantized 4D vectors produced 19,967 unique integer keys (mean bucket
1.002, max bucket 2). Quantization merges few distinct cells at this density.

## L6 - Real embeddings (20 Newsgroups LSA)

Data: 11,314 documents, TF-IDF -> SVD 64D; 8,000 train, 300 queries, seed 7.
Command: `python -m experiments.d4_real`.

4D index on PCA-4 (14.6% variance), brute force 0.54 ms/query:

| probes | recall@10 | candidates | fraction | ms/query |
| --- | --- | --- | --- | --- |
| 0.0 | 64.4% | 150 | 1.9% | 0.05 |
| 1.5 | 96.4% | 1,716 | 21.5% | 0.31 |
| 2.5 | 96.5% | 4,450 | 55.6% | 0.78 |

64D D4-PQ (affine), brute force 0.92 ms/query:

| mode | recall@10 | candidates | fraction | ms/query |
| --- | --- | --- | --- | --- |
| ADC, 100 | 96.0% | 100 | 1.25% | 1.02 |
| ADC, 300 | 97.1% | 300 | 3.75% | 1.13 |

Real data is less clustered than the synthetic set: the 4D index needs ~21%
candidates for 96% recall, versus ~9% on synthetic clusters.

## L7 - Affine normalization is required on real embeddings

Raw D4-PQ on the real 64D embeddings produced a mean code length of 0.1 bits
and 5% recall@10. The LSA coordinates were small enough that every block
quantized to the same lattice cell. Fitting a per-block center and scalar
scale before quantizing fixed it: mean code 131 bits, 15.6x compression, 97.1%
recall@10 at 300 candidates.

Packed 6-bit codes fit the same affine transform and reach MSE 0.0025 (versus
0.098 for the unit-scale variable-length code). The difference is scale: 6
bits/coordinate covers a finer lattice than the ~2 bits/coordinate that the
unit-scale code uses. Larger codes, lower error; choose by the memory budget.

## L8 - IVF makes high-D search sublinear

Data: synthetic clustered 64D, 10k vectors, 128 coarse cells, 200 queries.
Command: `python -m experiments.d4_store`.

| nprobe | recall@10 | scanned | fraction | ms/query |
| --- | --- | --- | --- | --- |
| 1 | 72.0% | 83 | 0.8% | 0.10 |
| 2 | 88.5% | 160 | 1.6% | 0.12 |
| 4 | 97.3% | 304 | 3.0% | 0.18 |
| 8 | 99.9% | 594 | 5.9% | 0.27 |

Brute force is 1.14 ms. Scaling: 10k/128 -> 99.9% at 7.1% scanned, 3.6x;
40k/256 -> 98.8% at 3.3% scanned, 8.0x.

Real LSA, 8k vectors, 64 coarse cells, 300 queries, brute 0.92 ms:

| nprobe | recall@10 | scanned | fraction | ms/query |
| --- | --- | --- | --- | --- |
| 2 | 84.3% | 291 | 3.6% | 0.20 |
| 4 | 90.6% | 604 | 7.6% | 0.24 |
| 8 | 94.1% | 1,194 | 14.9% | 0.34 |
| 16 | 96.9% | 2,243 | 28.0% | 0.55 |

Flat ADC at 300 candidates scans every code (1.13 ms) for 97.1%. IVF at
nprobe=16 matches it at 2.1x the speed; nprobe=4 is 4.6x faster at 90.6%.

## L9 - Encode residuals, not raw vectors

The first IVF attempt encoded raw vectors with a global D4-PQ. On separated 4D
blobs every point inside a coarse cell quantized to the same code, so the
candidate shortlist was arbitrary: 20% recall even with all cells probed.
Encoding `x - centroid` and fitting the PQ on residuals fixed it: 98% recall@10
at nprobe=1 on the same data.

Same lesson as L7 (affine normalization): the quantizer must see the local
variation it is asked to rank. A global code plus a coarse cell is not enough.

## L10 - E8 is 6.4% denser than D4 at equal density

E8 is the densest lattice in 8D. On 40k uniform points its normalized second
moment is 0.0716 versus 0.0765 for D4 (6.4% lower), matching the known values
(0.0717 and 0.0766). At the same cell scale E8's raw MSE is lower by much more
(~34%) because its unit cell has half the volume; compare at matched density
(E8 scale `2**(1/8)` = 1.0905) or use G.

## L11 - E8-PQ wins on synthetic recall, saturates on real LSA

64D synthetic clusters, 10k vectors, 300 candidates: D4-PQ 96.8% recall@10,
E8-PQ 99.1%; at 100 candidates 83.1% vs 88.9%. Reconstruction MSE at the same
cell scale is 9.79 vs 6.44 (-34%); at matched density 9.79 vs 7.64 (-23%).
Real 20 Newsgroups LSA (8k train, 300 queries): MSE 0.097 vs 0.066, but recall
at 300 candidates is 97.1% for both; E8 gains 0.4 points at 100 candidates.
The quantizer is better, but the rerank ceiling hides it on this corpus.

## L12 - Snapshot exact vectors, rebuild the ANN index lazily

The KV snapshot is one compressed `.npz`: float32 vectors plus a JSON manifest
(keys, payloads, index config). 10k x 64D is 2.27 MB; save ~110 ms, load ~20 ms.
In the initial design the ANN index was not serialized, so the first search
after load paid the build: 1.3-1.8 s for PQ/IVF, ~10 ms for flat. `get` is a
dict lookup plus a copy (~0.5 us). Deletes and updates mark the index stale and
rebuild it on the next search. L15 later persists index state in warm snapshots
(0.23-0.59 s load, 4-6 ms first query); L12 records the simpler baseline.

## L13 - IVF is the KV latency choice; E8-PQ is the accuracy choice

10k synthetic 64D, 200 queries: flat 1.21 ms (100%), D4-PQ 1.37 ms (96.8%),
E8-PQ 1.41 ms (99.1%), D4-IVF 0.27 ms (99.7%), E8-IVF 0.27 ms (99.7%). IVF
wins on latency; E8-PQ wins on flat-index recall. E8-IVF builds slightly faster
than D4-IVF (1.68 s vs 1.76 s) at the same recall. Choose IVF for the store,
E8-PQ when the index is small or the candidate budget is tight.

## Caveats

- All numbers are pure Python/numpy on one core; absolute timings are not
  competitive with a compiled index. Compare ratios, not milliseconds.
- Synthetic clustered data is friendly. L6 is the real-data check; use it for
  claims about embedding workloads, and treat synthetic numbers as an upper
  bound.
- LSA is a classic text embedding, not a modern neural embedding. Add a neural
  set before generalizing.

## L14 - Packed E8 must share the parity bit

Naive packing of doubled E8 coordinates spends one bit per coordinate on a
parity that is shared across the 8D block; at 6 bits it loses to D4 (MSE 0.167
vs 0.060). Storing the D8 floor at `bits` bits plus one parity bit per block
costs 49 bytes per 64D vector (D4: 48) and wins: 6-bit MSE 0.0417 vs 0.0599
synthetic (-30%), 0.0019 vs 0.0024 real LSA (-21%); 8-bit is 65 vs 64 bytes and
0.0025 vs 0.0036 (-31%). Recall is unchanged (~97.5% real, 100% synthetic).
The lattice advantage survives packing only when the shared parity is exploited.

## L15 - Persist the index state to kill the cold start

Serializing PQ centers/scales, IVF centroids, codes, and labels in the KV
snapshot raises size 10-20% (2.27 -> 2.49-2.73 MB for 10k x 64D) and load to
0.23-0.59 s, but the first query after load drops from 1.3-1.8 s to 4-6 ms
(~300x). Save grows to 0.16-0.25 s. Flat stays 2.27 MB and ~6 ms. Stale
snapshots (saved before the index was built) still rebuild lazily. This is the
right trade for a read-mostly store; a WAL is the next durability step.

## L16 - WAL makes writes durable at a measurable cost

Appending a JSON line per mutation and fsyncing it costs ~1.26 ms/put for 32D
vectors; without fsync it is ~77 us, versus ~8 us for an in-memory put. 5,000
puts produce 3.4 MB of log and replay in 88 ms; flush compacts to a 0.61 MB
snapshot and truncates the log to zero. Replay stops at a truncated tail, so a
crash mid-write loses only the incomplete record. The log is JSON, so a binary
format is the next size/replay win.

## L17 - Refine a lattice base with a packed residual

A 6-bit packed E8 code alone loses ~10 points of code-only recall@10 (90.2% vs
100% on clustered 64D). Adding a 5-bit signed residual per coordinate, with a
per-vector scale, restores 99.0% at 95.3 bytes/vector (0.953 MB snapshot for
10k). Four residual bits (86.3 bytes) reach 98.8%, only 0.2 points lower, so
five bits is a conservative default. Raising the base code to 8 bits (65 bytes)
reaches 97.0%, so the residual is the cheaper accuracy lever. A 10-bit scalar
code is 80 bytes and 99.2%, slightly better than the lattice residual at the
same size; the lattice advantage is in the index, not in scalar code-only
storage.

## L18 - Encode new vectors against a fixed lattice base

A compact store keeps its fitted base codec and one code per vector. New puts
encode once, append a `put_code` record to the WAL, and store the code beside
the vector; flush encodes only missing codes. On a 9k x 64D store, a 1k batch
takes 0.51 s and a 35 ms flush versus 4.95 s for a full save (9.2x), with a
0.165 MB code WAL, 0.953 MB snapshot, and 99.4% recall after crash replay. The
base is fixed at first fit; distribution drift needs an explicit refit.

## L19 - Frame the WAL and commit in groups

Length-prefixed binary frames cut a 5k x 32D WAL from 3.4 MB to 0.75 MB and
replay from 88 ms to 43 ms. A 5k batch is one frame and one fsync: 62 ms versus
about 6.6 s for 5k fsyncs. Compact 5k x 64D codes fit in 0.549 MB; parsing the
frames takes 15.6 ms, while decoding the codes adds ~0.26 s. Legacy JSON WALs
remain readable and are appended in JSON until the next flush.

## L20 - Cross the language boundary at the connector

Vant's `VectorStorage` connector boundary carried a real workload without
touching Vant's storage: 120 Markdown files became 918 chunks at 384D, with a
287 ms batch index, a 0.746 MB compact snapshot, an exact-chunk self-hit, and
26.6 ms average search. Vant's per-document `addBulk` path took 19.9 s; one
batch request is 69x faster. The connector must be async: a Promise on a sync
surface should refuse, not silently fall back to local data.

## L21 - Keep the read side portable

A 918-chunk, 384D compact index exports to a 1.315 MB `MYCS1` file: 0.821 MB
manifest/payloads and 0.494 MB codes. Node decodes it in 16.8 ms and searches
in 0.4 ms without a sidecar, with an exact-chunk self-hit. The E8 base/residual
layout ports directly: an LSB-first bit reader over per-block 6-bit units plus
parity, a 5-bit residual, and a per-vector float scale. The write side remains
the Python sidecar.

## L22 - Compress metadata, keep codes random-access

`MYCS2` zlib-compressed the 0.821 MB JSON manifest to 0.253 MB while leaving the
0.494 MB code blob raw. The portable file fell from 1.315 MB to 0.747 MB (43%
smaller); Node loaded it in 21.5 ms, searched in 0.8 ms, and kept the exact
self-hit. Codes must stay sliceable: they are the random-access floor. Payload
text is the compressible part. Synchronous file reads and a direct two-byte bit
reader avoid Vant's startup delay.

## L23 - Node can write the same portable blob

Node encoded E8 base/residual, appended one vector, wrote a 0.748 MB `MYCS2`,
reloaded it in 14 ms, and returned an exact self-hit. The add, including the
hash embedding, took 58 ms; the save alone took 30.5 ms. The fitted base is
fixed, so appended vectors quantize against the existing center/scale. Writes
now need neither Python nor a sidecar. Bulk writes still save once per document.

## L24 - Batch append pays one save

`MyceliumSnapshot.addMany` encodes every vector first, allocates the code blob
and matrices once, then appends all payloads. The connector embeds in parallel
and calls `save` once. One hundred vectors: 75 ms batch, 32.4 ms save, 0.75 ms
per vector, 16.6 ms reload, 100/100 self-hits, 0.803 MB file. Vant's
`VectorStorage.addBulk` looped `addAsync` and never offered connectors a batch
call; the local patch delegates to `connector.addBulk`
(https://github.com/dhaupin/vant/issues/708).

## L25 - Deletion rewrites the packed rows

`deleteMany` builds a keep-list, then copies the surviving codes, matrix rows,
norms, keys, and payloads into new arrays. Deleting one of 918 vectors took 55 ms
including the save; the save alone was 29.9 ms. Reload took 20.8 ms, the deleted
ID vanished from keys and hits, and 50/50 remaining sample vectors still
self-hit. This is a physical delete and an O(n) rebuild; there is no tombstone
to filter later.

## L26 - Batch deletion is one rebuild and one save

`deleteBulk` builds the keep-list once, rewrites codes/matrix/norms/keys/
payloads once, and saves once. Removing 100 of 918 vectors took 30 ms including
the save (27.5 ms save), 0.3 ms per ID. Reload took 15.1 ms, zero deleted IDs
remained, zero appeared in the deleted vectors' top-5, and 50/50 sampled
survivors still self-hit. The file fell to 0.664 MB because the rows were
physically removed.

## L27 - Checksum and fsync, not just temp+rename

`MYCS3` appends a SHA-256 over the length-prefixed compressed manifest and raw
codes. Save writes a temp file, fsyncs it, renames it, then fsyncs the directory.
The fsync save took 38.6 ms versus 31.9 ms without: 6.7 ms overhead. Reload took
12.4 ms. A one-byte truncation was rejected as truncated; a one-byte code flip
was rejected as a checksum mismatch. `MYCS1` and `MYCS2` still load, and Python
and Node verify each other's `MYCS3` files.

## L28 - The vertical slice works end to end

`MyceliumDB` wraps the KV, WAL, compact codec, and portable export. On 500 64D
vectors: batch put 14.6 ms, get 0.004 ms, search 0.557 ms, initial flush 253 ms.
Twenty-five unsaved adds and ten unsaved deletes sat in a 3.2 KB WAL; reopen
replayed them in 30.0 ms and restored 515 vectors. Flush plus export took 37.6 ms
to a 0.051 MB `MYCS3`; Node loaded it in 10 ms, searched in 2 ms, and returned
`doc-500` as top-1. Individual puts cost 2.02 ms because each appends and fsyncs
the WAL; batch puts amortize one append.

## L29 - Codec lanes are explicit and real

`mycelium/store/codecs.py` registers `packed-residual-e8` and `packed-d4`.
`MyceliumKV` accepts `compact_codec`; `MYCS3` manifests carry the codec id and
its parameters. Node dispatches both decoders and rejects unknown codecs; Node
writes only E8.

At 256 x 64D:

| lane | code bytes | file | build + export | Node load | Node search | top |
| --- | --- | --- | --- | --- | --- | --- |
| E8 residual | 93 | 0.026 MB | 180.4 ms | 9 ms | 2 ms | `lane-000` |
| D4 | 48 | 0.015 MB | 85.5 ms | 2 ms | 0 ms | `lane-000` |

D4 halves the code size and is faster; E8 remains the default because it has the
lower reconstruction error. Unknown codec construction is rejected.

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

The delta is 5x smaller than the full snapshot and 24% faster than the full save
in this run. The demo also exposed a Node E8 decoder bug: residual bits started
at 0 instead of `base_nbytes * 8`, so residuals were garbage; with the offset
fixed, delta self-hits are 100/100.

## L31 - Delta records are checksummed and compact automatically

`MYCD2` adds a CRC32 over every record. `MYCD1` journals still load, but appending
to one is refused until a full `save()` compacts it.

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
`compact_records`, `compact_bytes`, and `auto_compact`.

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
tombstone reload from 75.1 ms to 21.7 ms.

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
tombstone semantics match exactly.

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
keys match Node exactly.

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
portable codes; top-1 is stable. No network shards.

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
for 8 more bytes.

## L40 - Two frontiers beat one synthetic table

The leaderboard now presents the T33 synthetic frontier and the T39 real holdout
side by side, with source, fit/holdout counts, corpus hash, and per-lane
bytes/MSE/recall/search. A synthetic-only page is no longer sufficient for a
promotion claim.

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
boundaries would be theater.

## L43 - Browser compute is useful only when it is visible, local, and bounded

The browser lab runs 56 E8/D4 lanes in 394 ms on a deterministic local corpus,
yielding 20 Pareto lanes. A five-run job takes 1.85 s and yields 29 aggregate
Pareto appearances. Browser D4 and E8 bytes match Python golden vectors. There is
no fetch, form, submission endpoint, service worker, or hidden worker. The user
checks an opt-in box; Stop terminates the worker, and leaving the page or
closing the tab stops it. A 100% synthetic recall is not a real-corpus result.

This is enough to dogfood a lab. It is not enough to call it a grid. A grid
needs task manifests, receipts, trusted recomputation, and a kill switch.

## L44 - A browser receipt is evidence only after a trusted recompute

T44a makes the browser export self-describing: schema, task id, codec version,
run count, aggregate Pareto appearances, `network: false`, `verification:
false`. It also accepts the first device export's legacy `{type: "done"}` shape
as a one-run receipt.

Structural validity is not metric validity. The first device export validated
as 56 lanes / 20 Pareto / one run, but it remains unverified until a trusted job
recomputes it. Never let a client's own `verification` flag become authority.

## L45 - The package is the product

T45 exposed `MyceliumDB`, `MyceliumKV`, and `LaneSpec` from `mycelium`, kept the
runtime free of `experiments`, `web`, `functions`, and optional extras, and ran a
base-install vertical slice on 512 x 64D: 11.8 ms batch put, 0.086 ms search,
261.5 ms first compact flush, 40.1 ms export, 0.051 MB.

The separate flush/export numbers matter. A fast export after a prior flush is
not a fast first write. A frontier lane or browser lab does not excuse either.

## L46 - A database has one local writer

Opening `MyceliumDB` acquires an exclusive `<path>.lock`; a second writer raises
`DatabaseLockedError`. The context manager closes and flushes; reads/writes after
close raise. Existing experiments that reopened the same path while the first
handle lived were updated to close first.

This is a one-local-writer contract, not a distributed lock. It prevents the
common local failure: two processes appending to the same WAL.
