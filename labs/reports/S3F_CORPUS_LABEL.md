# S3F: explicit 10M corpus label and HDF5 preflight

Date: 2026-12-12. Status: implemented. No 10M execution.

## Problem

`experiments/stream_scale.py` decided the receipt corpus name from the row
count:

```python
"name": "sift1m" if count == full else "sift1m-subset"
```

Any full HDF5 therefore produced a `sift1m` receipt. A SIFT10M file would have
been labeled `sift1m`, which is false and would poison the scale contract. The
runner also accepted an HDF5 with a mismatched query dimension or too few test
rows and failed later with an unclear NumPy error.

## Fix

- `--corpus` now accepts `synthetic`, `sift1m`, and `sift10m`.
- The HDF5 receipt name comes from `--corpus`: `sift10m` for a full file and
  `sift10m-subset` when `--count` is smaller. `sift1m` behavior is unchanged.
- `_preflight_hdf5()` validates before any shard is built:
  - `train` and `test` exist and are 2D;
  - `test` has the same dimension as `train`;
  - `--count` is within `train`;
  - `--queries` is within `test`;
  - `neighbors` covers `--queries` and `--k` when the exact truth is reused.
- `run_shard_worker()` uses the same preflight, so a worker cannot start on a
  malformed corpus.
- `docs/BENCHMARK.md` now shows the SIFT10M command with
  `--corpus sift10m`.

## Tests

`tests/test_stream_scale.py` adds:

- `test_hdf5_corpus_name_is_explicit`: full and subset names for `sift10m`.
- `test_hdf5_preflight_rejects_query_dim_mismatch`.
- `test_hdf5_preflight_rejects_short_train`.
- `test_hdf5_preflight_rejects_too_many_queries`.
- `test_hdf5_preflight_rejects_short_neighbors`.

The tests use small HDF5 files and do not need the SIFT10M corpus.

## Verification

- `python -m pytest -q tests/test_stream_scale.py`
- `python -m pytest -q`
- `python scripts/check_docs.py`
- `git diff --check`

CI installs `h5py` in the `python` and `native-python` jobs so the HDF5 tests
run instead of skipping. The `experiments` extra does not include `h5py` yet;
the integration lane can add it if the extra should cover the HDF5 runner.

## Next

Obtain the SIFT10M HDF5, record its SHA-256 and license in
`experiments/corpora.json`, and run the 10M gate on a durable 16-24 GB host.
T211/T213/T226/T229 later measured true SIFT 10M on a 4-core sandbox; a
durable-host repeat remains open. The Linux aarch64 wheel shipped in the 0.3.0
release, so Arm hosts can install `mycelium-db-native`; use the source build
only for older releases or an unsupported platform.
