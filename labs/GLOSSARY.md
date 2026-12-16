# GLOSSARY

- **D4**: the 4D lattice `{x in Z^4 : sum(x) even}`; densest lattice packing in
  4D, kissing number 24.
- **24-cell**: the regular 4-polytope with 24 octahedral cells; the Voronoi cell
  of D4.
- **Kissing vectors**: the 24 minimal nonzero D4 vectors `+-e_i +- e_j`.
- **Voronoi cell**: points closer to a lattice point than to any other; for D4
  it is the 24-cell.
- **Normalized second moment (G)**: scale-free quantization error
  `MSE / (d * det^(2/d))`; compares lattices at equal density.
- **Quantization**: mapping a real vector to the nearest lattice point.
- **Encode/decode**: bijection between integer 4-vectors (hence D4 points) and
  integers via zigzag + Cantor pairing.
- **Multi-probe**: searching several cells around the query cell, not just one.
- **Cell offset**: a D4 vector added to the query cell to reach a nearby cell.
- **ADC**: asymmetric distance computation; distance from the query to the
  decoded code, not to the original vector.
- **PQ**: product quantization; split a vector into blocks and quantize each.
- **D4-PQ**: PQ with 4D blocks quantized to D4, one integer per block.
- **Packed code**: fixed-width bits per coordinate (with per-block center and
  scale), for O(1) random access and real memory savings.
- **IVF**: inverted file index; a coarse quantizer (k-means) selects cells to
  scan. Implemented in `mycelium/store/ivf.py`.
- **nprobe**: number of coarse cells scanned at search time.
- **Residual encoding**: storing `x - coarse_centroid` in the product
  quantizer instead of `x`, so the code captures variation inside a cell.
- **E8**: the densest lattice in 8D; implemented as an 8D block quantizer.
- **E8-PQ**: product quantization with 8D E8 blocks; code is a tuple of
  doubled coordinates.
- **Matched density**: comparing lattices after scaling cells to the same
  volume; E8 uses `2**(1/8)` relative to unit D4.
- **KV store**: string key to `(vector, payload)`, with nearest-neighbor lookup.
- **Snapshot**: one compressed `.npz` archive with its arrays (exact vectors,
  packed codes, or index state) and a JSON manifest.
- **Lazy rebuild**: deletes/updates mark the index stale; the next search
  rebuilds it.
- **Duoprism**: Cartesian product of two regular polygons; `{p}x{q}` lives in
  4D.
- **Duoprism intersection**: intersection of a duoprism and a rotated copy;
  origin of the "toroid donut with hard edges".
- **Cut-and-project**: build a tiling by slicing a higher-D lattice with an
  irrational plane; Penrose is 5D -> 2D.
- **Quasicrystal**: aperiodic, long-range ordered point set (e.g. Penrose).
- **600-cell**: regular 4-polytope with 120 vertices; its vertices are the unit
  quaternions.
- **Recall@k**: fraction of true top-k neighbours returned.
- **Candidate fraction**: share of the dataset examined before reranking.
- **Packed E8**: fixed-width E8 code storing the D8 floor at `bits` bits per
  coordinate plus one shared parity bit per 8D block (49 bytes per 64D vector
  at 6 bits).
- **Warm snapshot**: a snapshot that includes index state, so the first query
  after load does not rebuild the index.
- **WAL**: write-ahead log; append-only records replayed on load and truncated
  after a durable snapshot.
- **Compact snapshot**: a snapshot that stores packed codes instead of exact
  vectors; `get` and rerank use decoded vectors.
- **Residual code**: a few extra bits per coordinate refining a lattice base.
- **Code WAL**: a write-ahead log whose put records carry packed codes instead
  of raw vectors.
- **Incremental compaction**: encoding only vectors without a code and reusing
  existing codes when a compact snapshot is flushed.
- **Binary WAL**: magic-prefixed length-delimited frames carrying keys,
  payload JSON, and float32 vectors or packed codes.
- **Group commit**: writing a whole batch as one WAL frame and fsyncing once.
- **Connector boundary**: Vant's `VectorStorage` seam; a connector answers
  `addAsync`/`searchAsync` and owns the remote store.
- **Sidecar**: a long-lived localhost process beside the host runtime, here the
  Python Mycelium index behind Vant's connector.
- **Portable snapshot**: a checksummed snapshot (`MYCS3` or `MYCS4`) that a
  non-Python reader can decode and search.
- **MYCS2**: the legacy compressed portable snapshot format: zlib manifest plus
  raw E8 codes, no checksum.
- **MYCS3**: the frozen portable snapshot format: zlib manifest, raw codes, and
  a trailing SHA-256.
- **MYCS4**: the range-readable portable snapshot format with a section
  directory and per-section CRC-32; v1 is frozen.
- **Writable snapshot**: a `MYCS3` file that Node can append to and rewrite
  without Python.
- **Batch append**: adding many vectors with one code/matrix allocation and
  one snapshot save.
- **Physical delete**: removing a vector by rewriting the packed rows, with no
  tombstone left to filter.
- **Batch delete**: removing many vectors with one keep-list rebuild and one
  snapshot save.
- **Vertical slice**: one end-to-end DB path from open and put through WAL
  replay, compact flush, portable export, and a Node read.
- **Lane**: a codec plus its search identity and publication scope; the current
  data class is `LaneSpec`.
- **SearchSpec**: the search half of a lane (policy, candidate budget, nprobe,
  rerank); identity and validation metadata today, not a runtime planner.
- **Lane visibility**: `public` or `private`; private lanes stay local until an
  export is explicitly released. Publication control, not encryption.
- **Codec lane**: a lane whose identity is just the encode/decode implementation,
  such as `packed-residual-e8` or `packed-d4`; a shorthand, not the full lane.
- **Delta journal**: the `MYCD3` sidecar beside a snapshot that holds appended
  records until a full save compacts it.
- **MYCD3**: the current delta journal; each record carries an op byte (put or
tombstone) and CRC32. Earlier `MYCD1`/`MYCD2` journals load read-only.
- **Batched delta replay**: one rebuild that applies a delta's puts and
  tombstones while preserving their order.
- **PortableSnapshot**: the Python reader for a Node `MYCS3` file plus its
  `MYCD3` delta sidecar.
