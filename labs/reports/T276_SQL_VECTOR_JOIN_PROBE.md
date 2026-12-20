# T276-SQL-XVY73: composite primary-key probes, a probed vector-join right side

## Question

Two gaps were left after T274:

1. `_primary_key_probe()` only mapped a *single* join column to storage keys, so
   a composite primary-key target could not be probed by key and fell back to a
   payload filter or a full scan.
2. A vector join materialized every row of the other side before it joined. On a
   large dimension table that is the whole cost of the query.

A third problem showed up while pinning the second: a plain vector `ORDER BY`
over a multi-table store returned rows that belong to another table.

## Result

All three are closed.

`_primary_key_probe(table, keys, tuples)` now accepts the full key list. When the
join keys cover the target's primary key as a set, each tuple is reordered into
primary-key order and converted to a storage key, so a composite-key target is
read by key and never scanned. A partial key (one column of a two-column
primary key) still falls back, because one column is not unique on the target.

`_join_index_probe()` was split into `_join_probe_values()` (distinct source key
tuples), `_join_probe()` (storage keys or chunked payload filters), and the
existing alias guards. The vector join uses the same builders: each deepening
round probes the right side with that round's driving keys and reads only the
matching rows. A right side of at most 10,000 rows still gets one indexed scan,
because one scan beats several probe rounds at that size, and anything the probe
cannot express falls back to the old materializing path.

The vector search path now filters matches with `_table_key_visible()`, which
covers an unprefixed table that shares its store with declared tables, and it
deepens the fetch until the table's own top-k is complete. Before this, a
`SELECT ... FROM documents ORDER BY embedding <-> ... LIMIT 20` over a store
that also held a declared `dims` table returned raw `dims\x1ft000000` storage
keys. The vector join already filtered by prefix after T274; it now uses the
same visibility check, so the unprefixed-table case is covered there too.

## Measurements

50,000 documents at 64D (`e8ivf`, `nlist` 32, `nprobe` 8, 200 candidates) over
2,000 join keys against a 200,000-row tenant table, `LIMIT 10`, best of 3. The
fallback arm raises `MAX_JOIN_INDEX_ROWS` above the target size, which restores
the materializing path in the same process and on the same data.

| Query | Materialized | Probed | Speedup |
| --- | ---: | ---: | ---: |
| `JOIN tenants` | 680.288 ms | 2.976 ms | 229x |
| `LEFT JOIN tenants` | 673.034 ms | 2.942 ms | 229x |
| `JOIN regions` (composite `ON`) | 120.816 ms | 3.113 ms | 39x |
| plain vector search, no join | | 2.626 ms | |

Every arm is row-for-row equivalent (`equivalence` in the receipt). The probed
join is 0.35 ms above the plain search it wraps, so the join itself is no longer
measurable at this size. Receipt: `labs/data/sql_vector_join_t276.json`.

Reproduce:

```bash
python -m experiments.sql_vector_join_probe --rows 50000 --dimension 200000 \
  --dim 64 --out labs/data/sql_vector_join_t276.json
```

## What changed

- `_primary_key_probe()` takes `(table, keys, tuples)`, reorders to primary-key
  order, and returns storage keys for a single or composite primary key.
- `_join_probe_values()` and `_join_probe()` are the shared builders behind
  `_join_index_probe()`; the fast join count passes one-element tuples.
- `_probe_relation_rows()` probes the vector join's right side per round.
- `_visible_search()` filters a store-wide search to the queried table and
  deepens the fetch so the result is not short.
- The vector join's driving matches use `_table_key_visible()`.

## Tests

`tests/test_sql_vector_join.py` (79) adds a 12,000-row declared dimension table
built once, checked against an independent primary-key oracle for `JOIN` and
`LEFT JOIN`, plus a probe-recording test, a composite-key arm, a table
visibility test, and a test that an unprefixed table does not pick up a declared
table's rows as driving rows. `tests/test_sql_join_wide.py` (13) pins the
composite storage-key probe and the partial-key fallback.

Full suite: 1,796 passed, 38 skipped. Corpora: PostgreSQL 88/88, MySQL 88/88,
SQLite 56/56; shared conformance 15/15 per dialect.

## Limits

- The probe is bounded by `MAX_JOIN_INDEX_VALUES * MAX_JOIN_INDEX_CHUNKS`
  distinct tuples; past that the join materializes the other side.
- Non-scalar, non-finite, and boolean join values, CTEs, views, virtual tables,
  right and full joins, and MySQL text collations still fall back.
- A vector join still requires the right side to be unique on its join keys.
- The measurement is one synthetic corpus on a 4-core host; the ratio grows with
  the right side's row count, because the fallback builds one dict per row.
