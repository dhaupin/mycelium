# Bulk UPDATE and put_many fast path

Date: 2026-12-22
Base: `staging` `c5560be`

## Change

The bulk SQL `UPDATE` path still built a full row image and re-derived the
primary key for every row, even when the statement did not need either. The
vectorless path also read and copied one vector per row. The store then built
an intermediate dict and scanned the batch again when the payload index applied
the `changed=` hint.

- `mycelium_ext/adapters/sql/executor.py`:
  - `_update` builds the `new_row` image, applies the key, checks foreign keys,
    and plans child updates only when the statement needs a row image
    (`RETURNING`, primary-key assignment, foreign keys, or triggers).
  - A plain `UPDATE` reuses `old_key` instead of rebuilding the unchanged
    primary key, skips duplicate-key tracking when no key is assigned, and
    precomputes excluded columns, non-key columns, and the vectorless zero
    vector.
  - `_primary_key_rows` and `_collection_rows` are asked for vectors only when
    the table has a vector column.
  - `_scalar_key`, `_key_values`, `_key_from_values`, `_row_key`, and
    `_apply_key` use one small `_primary_columns()` helper instead of calling
    `Table.primary_key()` repeatedly.
- `mycelium/jsonutil.py`: moved the recursive clone body to module-level
  `_clone_json()`. `clone_payload()` no longer creates a closure and `seen` set
  on every call. Validation, error messages, cycle checks, subclass handling,
  and ownership are unchanged.
- `mycelium/store/kv.py`: `_capture_old_payloads()` no longer builds a temporary
  `set(keys)`, and `_apply_payload_index_batch()` uses `dict(prepared_payloads)`
  and skips the new-key scan when every key was replaced.

No WAL, snapshot, SQL, or JSON format changed. Durability, fsync behavior,
error codes, public APIs, and payload ownership are unchanged.

## Results

`python3 -m experiments.sql_bulk_update --rows 5000 --statements 5`, 5
alternating rounds between baseline `c5560be` and this branch, fresh database
per run. Values are median ms per statement (round range).

| Case | Baseline | Candidate | Speedup |
| --- | ---: | ---: | ---: |
| bulk `UPDATE`, payload index loaded | 130.95 (119.5-138.8) | 88.24 (84.6-99.2) | 1.48x |
| single-row `UPDATE` | 0.36 (0.32-0.49) | 0.29 (0.27-0.31) | 1.22x |
| bulk `UPDATE`, payload index held out | 105.22 (101.9-117.1) | 67.98 (67.1-70.9) | 1.55x |

A cProfile of one 5,000-row indexed update now attributes most remaining time
to `wal.encode_record` (5,000 per-row payload and vector encodes) and
`PayloadIndex.replace_many_delta` / `_apply_flat`; the executor's own `_update`
and row-building time dropped sharply. Standalone `clone_payload()` over 5,000
three-field payloads dropped from about 4.5 ms to 2.6 ms.

## Verification

- `tests/test_sql_update_bulk_path.py` (4 new tests): vectorless bulk update
  WAL replay and payload-index verify, `RETURNING` and trigger row images,
  composite-key changes, and mixed replaced/new/duplicate keys through
  `put_many(..., changed=...)`.
- `tests/test_sql*.py`, `tests/test_payload_index*.py`,
  `tests/test_transactions.py`, `tests/test_0_4_core_safety.py`, and
  `tests/test_wal*.py`: **1724 passed, 6 skipped, 1 warning**.
- A baseline-vs-candidate SQL parity script compared `RETURNING`, triggers,
  `PRAGMA foreign_keys = ON`, composite-key updates, and WAL replay; outputs
  and verify results matched exactly.

## Reproduce

```bash
# Baseline source c5560be in /tmp/bulk-baseline, candidate in this worktree.
python3 -m experiments.sql_bulk_update --rows 5000 --statements 5 \
  --root /tmp/bulk-root --out /tmp/bulk.json
```

Run each tree from its own root with `PYTHONPATH` pointing at that tree and a
fresh `--root` directory. The experiment also prints a cProfile summary.

## Limits

- One shared host; per-round host load moved both trees, so the tables include
  medians and round ranges. The candidate won every alternating round.
- The corpus is 5,000 rows x 4D, vectorless, 3 columns, with a freshly built
  payload index. It is not a general SQL write benchmark.
- This does not remove the per-row WAL payload/vector encoding or the payload
  index batch diff/merge; those are separate remaining costs.
