# T303-SQL-5S37M: the differential fuzz covers the min/max shortcuts

## Why

T302-SQL-5APA3 answers `min(col)`/`max(col)` from the sorted key list or the
payload index. The fuzz harness compared the fast paths with the row path, but
it could not see this one:

- `variants()` toggled the key-range read, the exact payload count, `count`,
  and `payload_plan`. `_fast_extreme` stayed on for both databases, so the two
  sides took the same shortcut and the comparison proved nothing.
- `build()` never built a payload index, so `payload_extreme` always refused
  and the indexed payload extremes never ran at all.
- The generated projections had `min(n)` and `max(n)` only. The key column, the
  text column, and the boolean column were never an argument.

## The change

- `variants()` saves and toggles `engine._fast_extreme` alongside the other
  shortcuts, so the row-path database answers with the general aggregate path.
- `build()` calls `db.build_payload_index()` after `put_many`, so indexed
  scans, exact counts, and payload extremes are exercised. Both databases are
  built from the same seed and get the same index.
- `PROJECTIONS` adds `min(id)`, `max(id)`, `min(s)`, `max(s)`, `max(b)`,
  `min(n) + 1`, and `max(n) AS top`.

## Evidence

- `python -m experiments.sql_path_fuzz --seeds 1,2,3,4,5,6 --statements 200
  --rows 60 --out labs/data/sql_path_fuzz_t303.json`: 3,600 statements, 0
  differences across PostgreSQL, MySQL, and SQLite.
- A mutation check proves the harness now sees the shortcut: replacing every
  fast extreme answer with `0` makes seed 1 report 2 differences on PostgreSQL.
  The check is not committed; the receipt above is the clean run.

The receipt format is unchanged (`mycelium-sql-path-fuzz@1`), so existing
receipts stay comparable. The larger comparison cost (an index build per
database) is why the default seed count is unchanged.
