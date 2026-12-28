# T449-PERF-H3P8P: a compiled point-UPDATE plan

Task: `T449-PERF-H3P8P`. Branch: `hypha/engine-wins-6`, base `056a52fc`.
Date 2026-12-28.

## What changed

`UPDATE items SET price = price + 1.0 WHERE id = ?` still built a bare and a
qualified row dict, copied the payload out of it, and walked the generic
expression evaluator on every execution, even after T394 resolved the row
directly from its storage key. The new `Engine._point_update_plan()` compiles
that statement shape once per exact statement object and memoizes it with
`_schema_generation`; DDL, trigger changes, and pragma changes clear it.

The compiled plan (`_PointUpdate`) holds the table, primary-key column, key
Python type, key expression, storage prefix, assignment operands, excluded
payload names, declared NOT NULL columns, and vector dimension.
`_run_point_update()` then:

1. Reads the literal or bound key value and requires the exact declared key
   type, matching T394's guard. A miss or stale key returns `UPDATE 0`.
2. Reads the stored or transaction-staged payload via `_get_ref()`.
3. Copies the payload without the primary key, vector, rowid, and qualified
   names, exactly like the general path.
4. Evaluates each assignment against the **old** payload (so simultaneous
   assignments cannot see each other's new values), calls the same
   `adapter.coerce_value()`, and applies `_column_default()` for `DEFAULT`.
5. Checks declared `NOT NULL` columns, calls `_reject_row_values()`, and stages
   through `target._stage_owned()` when the target is a transaction (otherwise
   `target.put()`) with a zero vector for the vectorless table.

Simple assignment operands are literals, bound parameters, lowercase declared
columns, arithmetic (`+ - * / %`) on those operands, and unary minus. Every
other shape falls back to the existing general UPDATE path: `FROM`,
`RETURNING`, triggers, outer/trigger rows, vector-column tables, tables with
foreign keys, composite keys, key assignments, unknown or duplicate columns,
uppercase column names, coercion-needed key values, missing key parameters,
and function/case/cast expressions. Errors and command tags therefore stay
the general path's answers.

## Tests and checks

- `tests/test_sql_point_update.py`: **51 passed**. New coverage includes
  parameterized arithmetic/literal/text assignments, `NULL` and `NOT NULL`
  errors, string arithmetic fallback, flipped key equality, misses, `DEFAULT`
  values on declared tables, transactional staged reads with rollback and
  commit, prefixed tables, bigint keys, omitted-column payload preservation,
  schema-change cache invalidation, a spy proving the generic row builder is
  skipped, and agreement between the compiled path and the fully disabled
  general path.
- `python -m pytest -q tests/test_sql*.py`: **2384 passed, 9 skipped**, 1
  existing warning.

## Measured

Receipt: `labs/data/sql_point_update_t449_h3p8p.json` (paired two-copy run in
one process, 100,000 rows, 1,000 updates per block, 5 blocks, interleaved
order). Disabling `_point_update_plan` keeps T394's fast key lookup and the
general UPDATE machinery, so this isolates the compiled plan.

| per update | general path | compiled plan | speedup |
| --- | ---: | ---: | ---: |
| execute + stage (median) | 39.46 us | 12.93 us | **3.05x** |
| whole transaction, including commit (median) | 70.73 us | 43.54 us | **1.62x** |

Final table digests agree. The commit is dominated by payload-index ordered
replacement and WAL fsync, which is outside this executor task.

`experiments.sql_1v1 --engines mycelium sqlite --rows 100000 --queries 200`
also ran with every lane digest equal; receipt
`labs/data/sql_1v1_t449_h3p8p.json`. Wall times on this shared host were noisy
and are not used as the win claim; the paired receipt above is.

Reproduce:

```bash
python -m experiments.sql_update_plan_speed --rows 100000 --ops 1000 --blocks 5 \
  --out labs/data/sql_point_update_t449_h3p8p.json
python -m pytest -q tests/test_sql_point_update.py tests/test_sql*.py
```

## Integration follow-up

After merging with T448, the compiled point-UPDATE stage call passes
`changed=plan.changed_names` to `_stage_owned`, so the commit does not diff
untouched payload fields. The paired integrated receipt
`labs/data/sql_update_plan_integrated_151.json` measured execute 30.89 -> 12.14
us/op (2.54x) and total including commit 54.85 -> 32.51 us/op (1.69x), with
matching digests. In the 100k-row `sql_1v1` board, `txn_100` p50 moved from
17.381 to 12.264 ms and every lane digest stayed equal
(`labs/data/sql_1v1_integrated_151.json`).
