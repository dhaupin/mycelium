# Memory-mapped MYCS4 reads and lazy graph vectors

## The gap

Opening a snapshot copied and decoded data that a read-only handle did not
need yet:

- `load_portable` parsed a `MYCS4` file into Python payload objects, a list of
  code bytes, and a decoded vector matrix before returning.
- `MyceliumKV.load` decoded every compact code into a full vector matrix even
  when a persisted graph index already answered nearest-neighbor queries and
  `get()` could decode a single row.
- The larger the corpus, the longer the open and the higher the peak RSS; the
  graph snapshot case also kept both the decoded vectors and the HNSW graph.

## The change

`mycelium/portable4.py` adds a read-only `MMapRangeSource` and an
`inspect_snapshot(source)` helper. Open validates the header, manifest content
hash, section CRCs, record ranges, key uniqueness, and strict JSON payloads
without keeping payloads, code bytes, or vectors. `parse_snapshot` is
unchanged.

`mycelium/portable_reader.py` adds `MappedPortableSnapshot`, selected by
`load_portable` for local `MYCS4` files only. Keys stay eager; payloads and
codes come from the mmap per record, `get()` decodes one vector, and `items()`
and `nearest()` decode bounded 8,192-row chunks. `.vectors` decodes on first
use. Delta replay and mutations materialize the eager state, and `close()` or
the context manager releases the mapping. `MYCS1`-`MYCS3` and non-local
sources keep the eager path.

`mycelium/store/kv.py` adds `_LazyDecodedVectors` for a compact graph snapshot
that has a persisted graph index blob and an empty WAL. Row access and `get()`
decode one code; `to_list()` and iteration decode in 8,192-row chunks.
`put`, `delete`, `flush` to a new target, filtered `nearest(keys=...)`, and
other operations that need the full vector matrix materialize it first. An
unmodified flush to the same path returns without materializing, and
`load_vectors=False` still raises on flush as before.

## Results

Three fresh processes per side, same snapshot files, Python 3.12.3. "Before"
is staging `f64a387`; "After" is this branch. Peak RSS is
`resource.getrusage(...).ru_maxrss` of the process and includes the Python and
NumPy baseline.

| Snapshot | Open before | Open after | Peak RSS before | Peak RSS after |
| --- | ---: | ---: | ---: | ---: |
| `MYCS4` 100,000 x 64D, 16,072,120 B | 2.053 s | 0.921 s | 256,048 KB | 79,712 KB |
| Compact graph HNSW 50,000 x 64D, 20,010,068 B | 0.718 s | 0.389 s | 171,596 KB | 151,532 KB |

- `MYCS4`: median open is 2.2x faster and peak RSS is 3.2x lower (-69%).
  Before and after return count 100000, first code `e147`, and first vector
  value `0.125059`.
- Graph: median open is 1.8x faster and peak RSS is 12% lower. Before and
  after return the same top-3 keys (`k17`, `k48697`, `k14532`), `get("k123")`
  value `-0.023380`, and payload `123`. The 50k x 64D snapshot holds only
  about 13 MB of decoded `float32` rows, so the RSS gain grows with corpus
  size and dimension; the decoded row matrix is no longer built at open.

Receipt: `labs/data/snapshot_mmap_100k.json`. The measurements use the same
branch and staging source trees in fresh subprocesses.

## What is pinned

- `tests/test_portable4.py`: MMap source read/view/close, snapshot validation,
  lazy vs eager parity for keys, payloads, codes, vectors, `get`, `items`,
  `nearest`, `to_store`, append, delete bulk, delta replay, and closed-handle
  errors.
- `tests/test_kv.py`: `_LazyDecodedVectors` row, slice, chunk, iteration,
  dtype, and missing-code behavior, plus a fake persisted graph snapshot that
  proves lazy load, row get, filtered-search materialization, mutation
  materialization, and unmodified-flush behavior without requiring faiss.
- `tests/test_graph_index.py`: real faiss graph snapshot loads lazily, answers
  search, materializes for filtered search and mutation, and stays lazy on a
  writable reopen.
- Focused snapshot/store tests: 101 passed; graph and graph/faiss tests with
  `faiss-cpu` in a local venv: 21 passed; remote, shard, snapshot-server,
  store, release, and succession tests: 100 passed. One existing
  `FitSaturationWarning` is emitted by the tiny fake graph fixture.
