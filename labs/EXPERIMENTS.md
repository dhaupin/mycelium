# EXPERIMENTS

Run everything from the repo root. Reports land in `experiments/out/`
(gitignored) unless noted.

| ID | Experiment | Command | Data | Key result |
| --- | --- | --- | --- | --- |
| E1 | Duoprism intersections | `python -m experiments.duoprism_intersection` | `{5}x{12}` rotations | 120/240-vertex families; viewers |
| E2 | Duoprism family scan | `python -m experiments.duoprism_family_scan` | 120 cases | doubling theorem check |
| E3 | Penrose tiling | `python -m experiments.penrose_tiling` | pentagrid | thick/thin -> phi |
| E4 | Regular polytopes | `python -m experiments.regular_polytopes` | 600-cell, 24-cell | viewers, quaternion closure |
| E5 | D4 quantization | `python -m experiments.d4_quantization` | synthetic | 0/300 decoder mismatches; 8.6% gain |
| E6 | D4 store | `python -m experiments.d4_store` | synthetic 4D/64D | 99.7% recall@10 at 8.8%; 13.5x |
| E7 | Real embeddings | `python -m experiments.d4_real` | 20 Newsgroups LSA 64D | 96.4% at 21.5% (4D); 97.1% at 3.75% (64D) |
| E8 | Packed codes | `python -m experiments.d4_real` | real 64D | 48 bytes, 5.3x, MSE 0.0025, 96.9% |
| E9 | IVF coarse quantizer | `python -m experiments.d4_store` / `d4_real` | synthetic + real 64D | 99.9% at 5.9% scanned; 96.9% at 28% |
| E10 | E8 vs D4 quantizer | `python -m experiments.e8_vs_d4` | synthetic + real 64D | G 6.4% lower; MSE -34%; 99.1% vs 96.8% |
| E11 | KV store benchmark | `python -m experiments.kv_bench` | synthetic 64D | 0.27 ms IVF at 99.7%; warm query 4-6 ms; 2.5-2.7 MB |
| E12 | Packed E8 at matched bytes | `python -m experiments.packed_e8` | synthetic + real 64D | 49 B vs 48 B; MSE -30% synth / -21% real |
| E13 | WAL overhead | `python -m experiments.wal_bench` | 5k 32D puts | 77 us/put (1.26 ms fsync); 88 ms replay |
| E14 | Code-only compact snapshot | `python -m experiments.compact_snapshot` | 10k x 64D | 0.953 MB, recall 99.0% (exact 100%) |
| E15 | Incremental compact writes | `python -m experiments.incremental_compact` | 9k + 1k x 64D | 0.51 s put, 35 ms flush, 9.2x |
| E16 | Binary WAL + group commit | `python -m experiments.wal_bench` | 5k x 32D / 64D | 0.749 MB, 43 ms replay, 62 ms batch fsync |
| E17 | Vant sidecar end-to-end | `node integrations/vant/demo/index-vant.js` | 120 docs / 918 chunks x 384D | 287 ms index, 0.746 MB, self-hit true |
| E18 | Portable Node snapshot | `node integrations/vant/demo/search-snapshot.js` | 918 chunks x 384D | 1.315 MB, 16.8 ms load, 0.4 ms search |
| E19 | Compressed snapshot | `node integrations/vant/demo/search-snapshot.js` | 918 chunks x 384D | 0.747 MB, 21.5 ms load, 0.8 ms search |
| E20 | Node-written snapshot | `node integrations/vant/demo/write-snapshot.js` | 918 -> 919 chunks x 384D | 58 ms add, 30.5 ms save, self-hit true |
| E21 | Node batch write | `node integrations/vant/demo/batch-write.js` | 918 -> 1018 chunks x 384D | 75 ms batch, 32.4 ms save, 100/100 self-hits |
| E22 | Node delete | `node integrations/vant/demo/delete-snapshot.js` | 918 -> 917 chunks x 384D | 55 ms delete, 29.9 ms save, no ghost hit |
| E23 | Node batch delete | `node integrations/vant/demo/batch-delete.js` | 918 -> 818 chunks x 384D | 30 ms batch, 27.5 ms save, 0 ghost hits |
| E24 | Durable snapshot | `node integrations/vant/demo/durable-save.js` | 918 chunks x 384D | 38.6 ms fsync save, +6.7 ms, corrupt rejected |
| E25 | Vertical slice | `python -m experiments.vertical_slice` | 500-515 vectors x 64D | 14.6 ms batch put, 0.557 ms search, 30.0 ms replay |
| E26 | Codec lanes | `python -m experiments.lane_registry` | 256 vectors x 64D | E8 93 B, D4 48 B; both Node top-1 |
| E27 | Delta journal | `node integrations/vant/demo/delta-write.js` | 918 -> 1018 x 384D | 30.3 ms append, 0.160 MB, 100/100 self-hits |
| E28 | Delta integrity | `node integrations/vant/demo/delta-integrity.js` | 918 -> 1008 x 384D | CRC reject, auto-compact 42.7 ms |
| E29 | Delta tombstones | `node integrations/vant/demo/delta-delete.js` | 918 -> 933 x 384D | 20 deletes 5.3 ms, reload 21.7 ms, 20/20 survivors |
| E30 | Batched replay | `node integrations/vant/demo/delta-replay.js` | 200 records, 100 tombstones | 26.3 ms vs 145.6 ms sequential (5.5x) |
| E31 | Python delta replay | `python -m experiments.python_delta` | 938 x 384D | 938 keys match, 60 records, 20 tombstones |
| E32 | Python delta write | `python -m experiments.python_delta_write` | 918 x 384D | 40 records, Node 918 keys, compaction |
| E33 | Lane Pareto sweep | `python -m experiments.lane_sweep` | 56 lanes, 128 x 64D | 56 passed, 15 frontier, cache 56/56 |
| E34 | Lane submission validation | `python -m experiments.lane_submit --result labs/data/lane_submission_example.json` | reference lane | valid, reproduced; no execution |
| E35 | Community worker + edge validator | `python -m experiments.lane_worker --lane e8.v1.d64.b8.q6.r5`; `node --test tests/lane_edge.test.mjs` | fixed 128 x 64D | E8 6+5 reproduced; 6 edge tests |
| E36 | Free-tier edge guards | `node --test tests/lane_edge.test.mjs` | edge routes | 64 KiB, cooldown, denylist, JSON-only |
| E37 | Local shard contract | `python -m experiments.sharded_db` | 512 x 64D, 4 shards | recall 1.0; reload 3.89 ms; 0.116 MB |
| E38 | Portable shard fanout | `python -m experiments.sharded_portable` | 512 x 64D, 4 compact shards | 0.0506 MB; Node top-1 exact; recall 0.9958 |
| E39 | Real-corpus lane sweep | `python -m experiments.lane_real` | 20 Newsgroups LSA, 2000 fit / 300 holdout | 56/56; 22 Pareto; E8 6+5 96.8% |
| E40 | Real-corpus leaderboard | `python -m experiments.build_web` | generated lanes page | both frontiers + report links |
| E41 | Promotion dry run | `python -m experiments.lane_promotion` | 24 synthetic role voters | 13 keep / 11 promote; advisory |
| E42a | Node 7+5 | `python -m experiments.lane_node_conformance` | 256 x 64D | 101 B/code; Node top-1 matches Python |
| E43 | Local browser lab | open `/lab` in the built site and opt in | 56 lanes x 1-1000 runs, 192 fit / 64 queries | 1 run 394 ms; 5 runs 1.85 s; no upload |
| E44a | Browser receipt | `python -m experiments.browser_receipt ...` | legacy + current JSON | structure valid; verification false |
| E45 | Package vertical slice | `python -m experiments.package_vslice` | 512 x 64D base install | put 11.8 ms; search 0.086 ms; export 40.1 ms |
| E46 | DB contract | `pytest tests/test_db_contract.py` | local writer lifecycle | lock, context close, iteration, closed errors |
| E47 | Duoprism exceptional sweep | `python -m experiments.duoprism_exceptional` | 6,441 cases, `{3}x{3}` / `{4}x{4}` / `{3}x{5}` | 0 exceptional matches; plane-preserving cases are duoprisms (1,728/1,728); max V 71 |

## Scale and reliability

| ID | Experiment | Command | Data | Key result |
| --- | --- | --- | --- | --- |
| S0 | Benchmark contract | `python experiments/scale_contract.py manifest` | corpus manifest + schema | result validator |
| S1 | 1M SIFT1M flat | `python -m experiments.scale_run ...` | 1M x 128D | 0.998 recall, p50 336.9 ms, 2.9 QPS |
| S2 | External baselines | `python -m experiments.baselines ...` | SIFT1M | FAISS, pgvector, Qdrant comparison |
| S3 | 200k shard slice | `python -m experiments.scale_shards ...` | 200k x 128D, 4 shards | recall 1.0; bytes/query = full snapshot |
| S3a | Streaming loader | `python -m experiments.stream_scale ...` | 20k SIFT subset | 0.997 recall, 127.1 MB RSS; 10M synthetic build recorded in S3c/T206 |
| S3b | MYCS4 vector fanout | `python -m experiments.vector_fanout_receipt` | 2k x 64D, 4 shards | 18.1/36.1/71.9% bytes at nprobe 1/2/4 |
| S3c | 10M native streaming build | `MYCELIUM_NATIVE=on python -m experiments.stream_scale ... --isolate-shards` | 10M x 128D, 8 shards | 0.994 recall, p50 1005 ms, 4.6 GB RSS, 832.7 s build |
| T233 - Routing | 32-shard vector routing | `python -m experiments.vector_stream_scale --corpus sift10m ... --index e8ivf --nlist 32 --index-nprobe 8 --nprobe-sweep 1,2,4,8,16,32` | true SIFT 1M, 32 shards | nlist 256 caps 0.830; nlist 32 route 16 / index 16 reaches 0.993 at 19.73 ms; rejected for 10M |
| T234 | Bounded parallel shard fanout | `python -m experiments.stream_scale ... --search-workers 4` | true SIFT 1M/10M, 8 compact graph shards | 1M p50 3.67 -> 1.80 ms; 10M 4.56 -> 2.86 ms; index-only 8.76 GB |
| T236 | Product shard fanout | `python -m experiments.product_fanout --root ... --workers 1,2,4,8` | true SIFT 1M/10M via `ShardedDB` | 1M p50 3.70 -> 2.13 ms; 10M index-only 4.99 -> 2.68 ms |
| S5 | Reliability slice | `python -m experiments.reliability ...` | fault/fuzz/soak | 17/17 faults, 200/200 MYCS4 fuzz, 60 s soak |
| T121 | 1M warm/reopen | `python -m experiments.scale_run ... --warm-index --reopen` | 1M x 128D | 0.99799 recall, p50 87.87 ms, 10.4 GB peak |

Reports: `labs/reports/T72_SCALE.md`, `S2_BASELINES.md`, `S3_SHARDS.md`,
`S3_STREAM.md`, `S3_10M_NATIVE.md`, `T233_VECTOR_SHARD_ROUTING.md`,
`T234_PARALLEL_FANOUT.md`, `T236_PRODUCT_FANOUT.md`, `S5_RELIABILITY.md`,
`T121_MEMORY.md`.

## SQL dialect probes

```bash
python -m experiments.sql_corpus --dialect postgres --no-write
python -m experiments.sql_corpus --dialect mysql --no-write
python -m experiments.sql_corpus --dialect sqlite --no-write
python -m experiments.sql_conformance
python -m experiments.sql_bench --rows 50000 --repeats 3 --out labs/data/sql_bench_t233.json
```

Reports: `labs/reports/T232_DIALECT_PARITY.md` and
`labs/reports/T233_SQL_EDGE_PERF.md`. The 50k-row `sql_bench` numbers are a
local directional probe, not a scale claim.

## Reproduce

```bash
python -m pytest -q
python -m experiments.d4_quantization
python -m experiments.d4_store
python -m experiments.d4_real
python -m experiments.e8_vs_d4
python -m experiments.kv_bench
python -m experiments.packed_e8
python -m experiments.wal_bench
python -m experiments.compact_snapshot
python -m experiments.incremental_compact
python -m experiments.build_web
python -m experiments.write_batch_receipt
python -m experiments.count_delete_where_receipt
python -m experiments.update_where_receipt
python -m experiments.node_init_receipt
python -m experiments.compact_receipt
python -m experiments.range_receipt
python -m experiments.update_range_receipt
python -m experiments.count_bounds_receipt
python -m experiments.sharded_count_receipt
```

## Notes

- `experiments/out/` is gitignored. Small reports meant for the site go in
  `labs/data/`.
- `build_web` runs the synthetic store benchmark for `d4-store.html`. Real-data
  numbers are read from `labs/data/d4_real_report.json` when present.
- Downloads: 20 Newsgroups is about 13 MB and is cached by scikit-learn under
  `~/scikit_learn_data`.

## T54 storage succession

```bash
python -m experiments.succession_proof
python -m experiments.succession_real
python -m pytest -q tests/test_succession.py
```

`succession_proof` writes `labs/data/succession_report.json` on seeded Gaussian
vectors. `succession_real` repeats the transitions on sklearn's bundled digits
and, when cached, 20 Newsgroups LSA; it writes
`labs/data/succession_real_report.json`. Use `--datasets digits` offline or
`--fetch-news` once to populate the scikit-learn cache. See
`docs/SUCCESSION.md` and `labs/reports/T54_REAL_CORPUS.md`.

## E1 Rust spike

```bash
cargo test --workspace
cargo clippy --workspace --all-targets -- -D warnings
cargo build --release --features python
PYTHONPATH=/tmp/mycelium_py python -m experiments.rust_binding_check
cargo build --target wasm32-unknown-unknown --release --features wasm
wasm-bindgen --target nodejs --out-dir /tmp/mycelium_wasm_full \
  target/wasm32-unknown-unknown/release/mycelium_core.wasm
wasm-opt -Oz /tmp/mycelium_wasm_full/mycelium_core_bg.wasm \
  -o /tmp/mycelium_wasm_full/mycelium_core_bg.wasm
node experiments/rust_wasm_check.mjs /tmp/mycelium_wasm_full
python -m experiments.rust_bench --iterations 500 --wasm-dir /tmp/mycelium_wasm_full
```

Phase 3 native bridge:

```bash
cargo build --release --features python
mkdir -p /tmp/mycelium_py
cp target/release/libmycelium_core.so /tmp/mycelium_py/mycelium_core.so
PYTHONPATH=/tmp/mycelium_py MYCELIUM_NATIVE=on python -m pytest -q tests/test_native_bridge.py
PYTHONPATH=/tmp/mycelium_py MYCELIUM_NATIVE=shadow python -m pytest -q
PYTHONPATH=/tmp/mycelium_py python -m experiments.native_bench --iterations 3 --write
```

The PyO3 module is built into `target/release/libmycelium_core.so`; copy it to
`/tmp/mycelium_py/mycelium_core.so` for the smoke check. The codec-only WASM
build uses `--no-default-features --features wasm`. Results and the go/no-go
decision are in `labs/reports/e1-rust-spike.md`.
