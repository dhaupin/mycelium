# AUTOINCREMENT next-key cache and transactional insert benchmark

Follow-up to the limit noted in `NEXT_JOIN_MATERIALIZE_BULK_INSERT.md`: a
transactional single-row `INSERT` without an explicit id called `_next_key` on
every row. `_next_key` walked every key visible through the transaction and
`Transaction._records()` cloned every staged payload, so N inserts did
quadratic work.

## Change

- `mycelium/transactions.py`: `Transaction.revision` counts staged overlay
  changes (`put`, `put_many`, `delete`, `delete_many`, savepoint rollback,
  commit, rollback). It is the cheap change token used by the SQL executor.
- `mycelium_ext/adapters/sql/executor.py`:
  - `Engine` remembers the largest numeric key per `(table, source)`, keyed to
    the source revision token (`MyceliumKV.revision`, plus
    `Transaction.revision` for a transaction overlay). A matching token reuses
    the cached floor with O(1) work; any write, delete, external write from
    another engine, or savepoint/transaction rollback changes the token and
    triggers one scan.
  - The initial scan reads keys only. It uses `keys()` for a database and
    `Transaction._records_refs()` for an overlay, so it never clones payloads
    and never calls `Transaction._records()`.
  - `_insert` tracks the numeric high-water mark across a multi-row statement
    locally (including explicit ids and skipping conflict-ignored rows) and
    refreshes the cached floor after the write succeeds. Trigger and FK-cascade
    paths skip the refresh so the next insert rescans once.
  - The allocated id is still `max(visible numeric key) + 1`, including across
    explicit ids, deletes, savepoint rollbacks, and transaction rollbacks.

## Focused tests

- `tests/test_sql_completion.py`:
  - `test_autoincrement_transactional_inserts_scan_once` counts
    `Transaction._records_refs` calls across 250 single-row auto-id inserts
    inside `BEGIN`/`COMMIT` (exactly one scan), fails if `Transaction._records`
    is called, and checks ids 1..250 plus the next autocommit id.
  - `test_autoincrement_ids_follow_explicit_ids_deletes_and_savepoints` checks
    explicit ids, deleted highest ids, savepoint rollback, transaction rollback,
    and a direct staged delete through the transaction object.
- `tests/test_transactions.py`: `test_transaction_revision_tracks_staged_changes`
  covers the new revision counter.

## Benchmark (2,000 rows, 3 trials, paired staging baseline)

Command on the staging snapshot and on this branch:

```bash
python3 -m experiments.sql_autoincrement_insert \
  --rows 2000 --repeats 3 \
  --out labs/data/sql_autoincrement_insert.json
```

| Case | Baseline median | Candidate median | Speedup | Median rows/s |
| --- | ---: | ---: | ---: | ---: |
| `txn_autoincrement_insert` | 3461.37 ms | 93.51 ms | 37.02x | 578 -> 21,389 |
| `txn_explicit_id_insert` (control) | 89.53 ms | 94.31 ms | noise | 22,340 -> 21,207 |

Best times: `txn_autoincrement_insert` 3329.03 ms -> 91.77 ms (36.28x, best
rows/s 601 -> 21,793). All four runs report the same row digest
(`67c184ced1cf5491`) and ids `1..2000`; the explicit-id control is unchanged
within host noise.

Receipts: `labs/data/sql_autoincrement_insert_base.json`,
`labs/data/sql_autoincrement_insert.json`.

## Verification

- `tests/test_sql*.py`: 1665 passed, 6 skipped, 1 warning.
- `tests/test_sql_completion.py tests/test_transactions.py`: 18 passed.
- `compileall`, `scripts/check_docs.py` (380 markdown files, 0 missing links),
  `scripts/task_ids.py check` (228 rows, max T330), `git diff --check`: passed.

## Limits

- The first auto-id insert for a table/source still scans existing keys once.
  The scan reads keys only and avoids payload clones, but it is O(existing
  keys).
- External writes, deletes, savepoint rollback, and other writes that change
  the source revision invalidate the cache and cause one rescan on the next
  auto-id insert; the cache does not add a persistent sequence counter.
- Trigger and FK-cascade inserts skip the cache refresh; their next auto-id
  insert rescans once.
- Allocation stays `max(visible numeric key) + 1`, so deleting the highest id
  lets the next insert reuse it. That matches the previous behavior here, not
  SQLite's persistent `sqlite_sequence` guarantee.
- Measurements are from one shared CPU host with the pure-Python/NumPy backend
  and three trials; absolute times vary, so compare the paired receipts.
