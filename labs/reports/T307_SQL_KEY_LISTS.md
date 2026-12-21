# T307-SQL-K3Q7B: key IN and NOT IN lists measured, both closed

## Why this pass

Two items were open on the SQL list: a key `NOT IN` complement walk (the list
would need to exclude most of the table to pay) and key `IN` lists above the
probe crossover. This pass measures both and settles them.

## Key `IN`: the existing rule is right

`_primary_key_rows` probes the named keys while the list covers at most a
quarter of the table and scans otherwise. 50,000 text keys, `SELECT id`, the
statement parsed once so the literal list does not hide the execution cost,
best of three:

| Coverage | Probe | Scan | Speedup |
| --- | --- | --- | --- |
| 5% | 23.416 ms | 148.402 ms | 6.34x |
| 10% | 46.357 ms | 156.765 ms | 3.38x |
| 25% | 115.007 ms | 188.870 ms | 1.64x |
| 33% | 207.004 ms | 214.833 ms | 1.04x |
| 50% | 252.608 ms | 244.751 ms | 0.97x |
| 75% | 303.044 ms | 290.477 ms | 0.96x |

The crossover is near 30% and `MAX_KEY_PROBE_FRACTION = 4` (decline above 25%)
sits just below it, so the rule leaves at most about 3% on the table at 25-33%
coverage and never probes on the losing side. No change.

## Key `NOT IN`: a measured no-go

The complement walk was implemented and reverted. It resolves every value in
the list into a storage key and then walks the ordered key list, so it pays an
O(list) setup the scan also pays, and the row work it saves is small:

| Coverage | Probe | Scan | Speedup |
| --- | --- | --- | --- |
| 30% | 214.043 ms | 214.716 ms | 1.00x |
| 50% | 243.314 ms | 245.215 ms | 1.01x |
| 70% | 273.609 ms | 274.275 ms | 1.00x |
| 90% | 302.410 ms | 316.020 ms | 1.05x |
| 97% | 312.439 ms | 310.126 ms | 0.99x |

The times grow with the list, not with the rows the walk saves: a 48,500-value
list costs about 250 ms to resolve, which is the whole budget. A `SELECT *`
control is the same (1.03-1.04x), so a wider projection does not change the
answer. The scan stays, and `test_not_in_list_over_most_of_the_table` pins the
complement so a future attempt has to beat these numbers rather than re-derive
them.

## The MySQL text-key prefix: still refused, on purpose

`_pattern_key_column` returns `False` when the dialect folds `LIKE` case, so
MySQL and SQLite keep the scan for `id LIKE 'ab%'`. A case-insensitive match is
not a contiguous byte range: `'ab%'` must also match `'AB...'`, and MySQL's
`utf8mb4_0900_ai_ci` also folds accents, so `'e%'` must match `'é...'`. The
bounded case-variant expansion (2 variants per letter) would be correct for
ASCII only and silently wrong for accented data, which is the failure mode a
storage engine cannot afford. A correct fast path needs a folded key column in
the schema, which is a format change rather than a planner change. Recorded as
a no-go with the reason.

## Evidence

- `experiments/sql_key_lists.py`; receipt `labs/data/sql_key_lists_t307.json`.
  Reproduce with `python -m experiments.sql_key_lists --count 50000 --out labs/data/sql_key_lists_t307.json`.
- `tests/test_sql_in_list.py` gains `test_not_in_list_over_most_of_the_table`,
  `test_a_narrow_key_in_list_probes`, and `test_a_wide_key_in_list_keeps_the_scan`
  (the last one sizes the list past the 1,000-row floor so the coverage rule
  actually runs).
- No production code changed: the `NOT IN` walk was added, measured, and
  removed. Full suite: 2,748 passed, 53 skipped.
