# T391-PERF-9KQ3W: write lanes and the 0.5.0 release

Date: 2026-12-25. Tag `v0.5.0` at `9fbcb59`. Publish run `51585980578`.

## What shipped

Single-row `INSERT` and `UPDATE` now stage through the owned write door instead
of paying the payload clone, the vector copy, and a second validation per row.
The WAL packs vectors up to 64 components with a cached `struct.Struct` and
writes flat payloads with a compiled encoder that reproduces
`json.dumps(..., sort_keys=True, separators=(",", ":"))` byte for byte and
defers to `json.dumps` for anything it cannot reproduce exactly. A compiled
multi-row insert plan used to share one zero vector across staged rows; each row
gets its own array now.

## Board

100k rows, two engines, `labs/data/sql_1v1_t391_2eng.json`. Every lane digest is
unchanged, so this is throughput without a semantics change.

| lane | before | after | gap to sqlite |
| --- | --- | --- | --- |
| `bulk_insert` | 48,373 rows/s | 64,493 rows/s | 7.91x -> 5.93x |
| `bulk_insert_batch` | 81,324 rows/s | 94,530 rows/s | 13.00x -> 11.18x |
| `txn_100` | 9.26 ms | 8.37 ms | 2.21x -> 1.99x |
| `delete` | 10,641 ops/s | 11,747 ops/s | flat |

Micro: single insert 18.6 -> 12.4 us, batch row 19.9 -> 9.1 us, update
58 -> 52 us, point get 12 -> 9.6 us.

`order_limit` (5.44x) and `point_get` (1.5x) are untouched. The top-k index walk
for two-key ordering plus tiebreak is the next write-lane step; `point_get` has
no single hotspot and stays deferred.

## Release

All four registries serve 0.5.0: npm `mycelium-db`, PyPI `mycelium-db`, PyPI
`mycelium-db-native` with four wheels (manylinux x86_64, manylinux aarch64,
macOS arm64, Windows x86_64), crates.io `mycelium-db`. The GitHub Release
carries the wheel, sdist, npm tarball, crate, four native wheels, and both PyPI
attestations. `python scripts/check_published.py` reports all four at 0.5.0.

The `macos-latest` native wheel lost its runner on the first attempt ("not
acquired by Runner of type hosted", no steps ran), which blocked `release` and
`verify`; `gh run rerun --failed` published it in 1m09s and the rest of the lane
went green. That is the documented capacity flake, not a tree failure.

A clean install of the published wheel reports `0.5.0`, pulls none of
`experiments`, `web`, `functions`, `mycelium_ext` extras at import, and its
bundled `mycelium_ext` batches 10,000 rows at ~70k rows/s on this host.

## Three fixes after the tag

The tag points at `9fbcb59`; these landed on `staging` and `main` afterwards.
None of them changes behaviour a user can reach.

1. `labs/data/lane_sweep_report_timing_free.json` pins `code_version`, so the
   version bump drifted the timing-free gate. Regenerated with the command the
   gate prints. Pareto lanes, metrics, and spec hashes are identical; only the
   version stamp and the `cache_key` that embeds it moved.
2. `tests/test_bench_web.py` pins every run's `code_version` in
   `labs/data/browser_bench_example.json` to the packaged version. Regenerated
   with `node experiments/bench_example.mjs` rather than editing the stamp.
3. `encode_record` raised `KeyError` on a zero-width vector: the `struct` fast
   path covers 0-64 components but the packer table started at one. The DB
   refuses `dim=0` at open, so no public caller reaches it; `test_wal_native`
   drives the encoder directly and the native job caught it. The table starts at
   zero now. Verified against the released native wheel:
   `tests/test_wal_native.py` and `tests/test_native_bridge.py`, 62 passed,
   including all 16 parity cases.

## Gates

`test` on `main` at `51593849580`: success, every job green (python 3.11 and
3.12, windows, node, npm-pack, web, capi, rust, rust-srv, sql-dialects,
python-wheel, native-python on x86_64 and aarch64, native-wheel-matrix on
ubuntu, aarch64, and windows). Local: 4051 passed, 79 skipped; Node 343 pass;
`npm run doctor` 0 fails; docs 425 files, 0 missing; release versions agree at
0.5.0 for tag `v0.5.0`.

Lesson for the next cut: run the full suite after the version bump, not before
it. Three of the four red gates were version stamps, and the native job is the
only place the empty-vector path is exercised.
