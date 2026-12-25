# T403-SQL-YEF66: one vector conversion per statement

## Where the vector lane stood

`python -m experiments.sql_write_lanes --rows 100000 --batch 1000 --vector-dim 64`
inserts rows with a 64-dimensional `embedding BLOB`. Before this task the batch
lane ran at 67,254 rows/s, and the profile was dominated by the per-row vector
parser:

| frame | share |
| --- | --- |
| `numpy.asarray` | 21% |
| `_as_vector` own body | 19% |
| `np.isfinite(...).all()` | 14% |

`_as_vector` accepts a JSON string, a list, a tuple, or an array, then converts,
checks the dimension, and checks finiteness. For a 1000-row statement that ran
1000 times over values that were already plain lists of numbers.

## What changed

A multi-row insert now converts the whole vector column once: one
`np.asarray(raw_vectors, dtype=float)` for the statement, one shape check, one
finiteness pass. Each row takes its own row of that matrix, which is a
contiguous view, so rows still do not share an object.

The fast path is guarded, not assumed. It applies only when every row's value is
a `list`, `tuple`, or `ndarray`; the conversion must not raise; and the result
must be exactly `(row_count, dim)`. Anything else, including a JSON string, a
ragged list, or a nested list, falls through to the per-row `_as_vector`, so the
error code and message a single row would give are unchanged. A non-finite value
anywhere in the matrix raises the same `22000` the per-row check raises.

## Measured

100k rows, 64 dims, batch 1000, three runs per side:

| lane | before | after | change |
| --- | --- | --- | --- |
| `bulk_insert` (row at a time) | 53,457 rows/s | 53,598 rows/s | flat |
| `bulk_insert_batch` (multi-row) | 67,254 rows/s | 73,656 rows/s | +9.5% |

At 20k rows the same change reads as +18%, because the fixed per-statement cost
is a larger share of a shorter run; the 100k number is the one to quote.

What remains in the profiled batch is `_insert_fast` own body (30%), the matrix
conversion itself (21%, now one call and real work: 6.4M doubles), and
`_stage_owned_many` (21%).

## On the Rust question

The repository does have a Rust core, `crates/mycelium-core`, and it is not the
SQL engine. It owns the codec (D4/E8 encode and decode), packed formats, CRC-32,
`MYCS3`/`MYCS4`/`MYCD3`, the WAL, manifests, `quantize_i8_f32`, and the
`nearest_l2*` kernels with AVX2 and NEON paths, exposed to Python through PyO3
(`python.rs`, 28 bindings) and to the browser through a codec-only WASM build.
There is no SQL parser, planner, executor, or row loop in Rust; `grep -r sql
crates/` returns nothing, and `labs/PRD_REPO.md` records a `mycelium-sql` crate as
deferred rather than missing, because it would be a second parser and planner
rather than a wrapper.

That is why this task is a Python change. The insert lane's cost was Python-side
value conversion, not encoding: with the native wheel installed the store encodes
through the PyO3 codec, and `PackedE8Codec.encode_batch` already batches it
(T204). This sandbox has no Rust toolchain and no `mycelium_core` module, so
every number in this report is the pure-Python path.

## Gates

`tests/test_sql_insert_batch.py` (13), `test_sqlite_ddl.py`, `test_sql_engine.py`:
64 passed. Full suite in the PR. Receipt: `labs/data/sql_write_lanes_t403.json`.
