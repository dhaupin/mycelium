---
permalink: sql-serving
layout: default
title: "Serving a portable SQL snapshot"
description: "Serving portable MYCS3/MYCS4 snapshots over SQL wire and HTTP doors, plus budgets, calibration, and measured read paths."
---

# Serving a portable SQL snapshot

## Serving a portable snapshot

`python -m mycelium_ext.connectors.sql --portable --db SNAPSHOT.myc` serves a portable
`MYCS3`/`MYCS4` snapshot in place. `--portable` implies `--read-only`, so writes and DDL answer
`25006`. `mycelium serve-http SNAPSHOT.myc --portable` is the same door over the JSON API, and
`/health` reports `portable: true` (T318-SQL-45K78). `--workers` and `--warm-index` are refused with
`--portable`: the replica cluster needs a writable snapshot, and a portable index is rebuilt on
open.

Both wire doors serve the artifact read-only by construction (T324-SQL-0MMY0). `pg8000` and
`pymysql` run the same checks in `tests/test_sql_portable_wire.py`: `SELECT`, `SHOW`, and the
catalog read the snapshot; writes and DDL are refused; SHA-256 is unchanged; no `.wal`, `.lock`, or
delta appears beside it. pgwire answers `25006`; the MySQL door maps it to `1290`
(`ER_OPTION_PREVENTS_STATEMENT`, the `--read-only` code it previously reported as `1105`).

The shared `/srv` fixture `srv/rust/tests/fixtures/corpus.mycs3` is also a SQL oracle:
`tests/test_srv_fixture_sql.py` requires a `WHERE` clause and the JSON filter language the sidecar
`search` takes to select the same keys on those bytes, for `=`, `<>`, `>`, `>=`, `<`, `<=`, `IN`,
`AND`, and `OR` (T319-SQL-S2FQQ).

`ATTACH DATABASE '<path>' AS <schema>` also accepts a portable `MYCS3`/`MYCS4` artifact. The
attached schema is read-only, so a write answers `0A000`, and the artifact is never modified; one
session can join local rows with a shipped snapshot (T320-SQL-3TGG5). A prefix range costs a seek
per value tuple, about a dozen scanned rows, so it declines past a sixteenth of the table
(`MAX_KEY_PREFIX_FRACTION`). On 36,000 rows a composite equality falls from 167 ms to 0.26 ms, a
leading equality from 161 ms to 0.29 ms, and a list covering the table stays at the scan's own cost.
On a 12,000-row single text key an 8% range falls from 40 ms to 4.2 ms, a 100-row page from 52 ms to
0.7 ms, a 25% range from 40 ms to 12.3 ms, and a half or full range stays at the scan's own cost.

Parsing a literal-heavy statement is a measurable share of a bulk load, so the tokenizer and cursor
have fast paths: comment prefixes are checked only for a character that can start one;
multi-character operators dispatch by first character; identifiers, numbers, and string literals
with no `''` escape scan with one regex or `str.find`, not a per-character loop; a literal followed
by `,` or `)` skips the expression precedence ladder; a constant `IN` list folds once. The token
stream, dialect differences (MySQL backslash escapes and `#` comments, SQLite `?` parameters), and
the unconsumed-character error are pinned by `tests/test_sql_tokenizer.py`.

Unsupported vector forms fail over to an exact scan and the plan records why: `metric_not_indexed`,
`descending_vector_order`, `no_limit`, or `zero_limit`. A predicate that cannot be translated
records `where_not_pushable`. MySQL text comparisons use a case-insensitive collation, so the
adapter evaluates string predicates after the scan instead of using the byte-ordered payload index.
The planner never silently returns an approximate answer.

A predicate that does not translate whole still narrows the scan: the planner splits the top-level
`AND` tree, translates each conjunct, and keeps the translating ones as `where_partial`, so `WHERE
tenant = 't1' AND lower(title) = 'alpha'` reads `tenant` candidates then applies the whole predicate
to every row. Partial is a separate plan field, not a flag on `where`: `where` is the only field
that stands in for the predicate, so a reader ignoring `where_partial` falls back to a correct full
scan instead of trusting a superset. `OR` is one conjunct and is never split; dropping a branch
would be wrong. Candidates must at least halve the scan, else the plain ordered scan is cheaper and
the plan keeps the full scan. Counts, aggregates, `DISTINCT` stops, and index fast paths are left
off a partial plan because they treat a filter as the predicate and a superset would over-count. A
join side predicate takes the same split in its collection scan, where each row is still checked.

`EXPLAIN` shows the chosen strategy, index, source, pushed filter, `k`, limit, offset, estimated
candidates, budget, and fallback. A join plan reports a `nested_loop` node, or `vector_join` with
driving table, other alias, join kind, and `k` when the vector index applies; `EXPLAIN QUERY PLAN`
renders the latter as `SEARCH <table> USING INDEX <index>`. `EXPLAIN ANALYZE` adds actual rows,
latency, command tag, and the `SearchExplain` record from the budgeted search. Translatable
join-side predicates use the payload index before the join while the SQL predicate stays an exact
guard; unsupported ones fall back to scan. A bounded equi-join also uses distinct filtered-side
values as an `$in` candidate filter on the other payload index; full joins, composite keys, and
unsupported key types still materialize the side.

The `--budget` server flag accepts the same JSON as the Python `SearchBudget`. For example:

```bash
python -m mycelium_ext.connectors.sql --db ./vectors.npz \
  --budget '{"max_candidates":256,"bytes_budget":4096,"recall_target":0.95}'
```

The `--calibration` server flag accepts a `mycelium-search-perf@1` receipt from
`experiments/search_perf.py`. A vector `ORDER BY` query then uses the measured `nprobe` and
candidate count instead of the index defaults, and `EXPLAIN ANALYZE` reports the estimated recall.
`Engine(calibration=...)` and `sql.embedded` accept the same receipt, and `Engine.fork()` keeps it.
A receipt whose index or dimension does not match a database is ignored for that database, so one
catalog may mix calibrated and uncalibrated stores; the HTTP server still validates its receipt
against the primary database at startup.

A calibrated plan needs the vector index, so it does not apply to a search that runs on the
payload-index key path, and it does not apply inside a transaction: a transaction reads its staged
rows through an exact overlay scan, which reports `fallback: "transaction_scan"` and recall `1.0`. A
client that opens a transaction per statement, which most DBAPI drivers do by default, therefore
sees exact scans until it commits or turns autocommit on.

`labs/data/sql_calibration_t275_60jf7.json` is a measured receipt for a 20k x 64D clustered
synthetic corpus (32 clusters, noise 0.35, `nlist` 32, 71 plans, chosen `nprobe` 2 at recall 1.0 for
a 0.99 target). It was produced by:

```bash
python -m experiments.search_perf --corpus synthetic --count 20000 --dim 64 \
  --queries 100 --index e8ivf --recall-target 0.99 \
  --out labs/data/sql_calibration_t275_60jf7.json
```

The executor (T231) caches table key order until the next write, builds scan rows from payloads,
skips vector copies on join sides, and uses hash-bucket join counts plus fast count, group, and join
aggregate paths. Qualified columns resolve across joins and CTE joins; duplicate bare columns raise
`42702`. In the T231 probe on 50k rows at d8, a 25M-match join measured about 182 ms, its count
about 194 ms, an aggregate about 60 ms, and an ordered top-10 about 43 ms. T249 extends the join-key
filter to a filtered right side: on 50k rows at d8, `WHERE b.n = 123` falls from 46.26 to 6.94 ms
and its count from 28.47 to 5.50 ms. T274 probes a primary-key join column by storage key and chunks
a payload join column, so a wide filtered side no longer materializes the other side: 50k rows
against 200k tenant rows, `WHERE d.n < 25000`, a materializing join falls from 1,758 to 226 ms and
its count from 703 to 128 ms; a 100-row filter falls from 1,548 to 1.85 ms and its count from 571 to
0.74 ms.

Flat scans still materialize matching rows; ANN indexes avoid that for a bounded top-k vector query.
The vector join extends that to a two-table join: on 50k x 64D with 100 tenants, inner and left join
top-10 measure about 1.0 ms where the scan join exceeds the 1M-row join cap (`54000`). At runnable
sizes, 2k/5k/10k rows measure 0.63/0.68/0.97 ms against 33.44/83.86/171.34 ms (53x/123x/177x), with
identical rows. Open SQL work is narrower: `NOT IN` over a key and lists over `MAX_IN_KEY_VALUES`
still scan, and the MySQL text-key prefix path waits behind collation folding. `min(col)` and
`max(col)` answer from key order or a loaded payload index (T302-SQL-5APA3): on 100k rows `min(n)`
falls from 353.8 ms to 0.035 ms and `min(n) WHERE s = 's7'` from 12.7 ms to 0.107 ms, with identical
answers. `GROUP BY` counts and `count(DISTINCT col)` read the payload index's posting lengths
(T305-SQL-WXK5N), in the same row order; a filtered group, another aggregate, `HAVING`, or `ORDER
BY` keeps the row path. `sum`, `avg`, `min`, and `max` share one index pass (T306-SQL-Z8E5X). The
live SQL frame in [Mycelium docs live measurements](/mycelium/#live-measurements) carries current
100k-row timings from `labs/data/sql_index_counts_t305.json`. Sums and averages need integer values,
and MySQL's four-decimal integer average is preserved. A float column keeps the row path on purpose:
`sum` over floats depends on row order, PostgreSQL and MySQL accumulate naively, and the index can
only offer `value x count`, a different expression. A correctly rounded sum would be
order-independent and about 25x faster, but would move every float total by an ulp or two away from
the target engines. That is a compatibility decision, not a performance patch.

Grouped aggregates over one table read column views of the payloads (T333-SQL-ENYQ0). The store
keeps, per revision, a mask per table prefix, a float64 view and coded int32 view per field, and the
id-to-key-order rank map, all filled in one pass and dropped by the next write. One table, `GROUP
BY` over plain columns, `count`/`sum`/`avg`/`min`/`max` over one column, a pushed payload filter,
`ORDER BY` a select position, and `LIMIT`/`OFFSET` then answer from a mask and array reductions, in
the same group order and `NULL` rules as the row path. `HAVING`, `DISTINCT` aggregates, CTEs, set
operations, windows, a MySQL text group key, a payload key spelled two ways, a non-scalar value, and
a store over 4,000,000 rows keep the row path; a transaction has no views, so staged rows stay
exact. Float sums accumulate in store id order, the grouped row path's order, so answers are
identical rather than merely close, and stay naive accumulation rather than a correctly rounded sum.
On 100,000 rows and 20 groups, `sum(n)` falls from 38.1 to 1.18 ms, `min`/`max` from 46.5 to 1.75
ms, the five-aggregate shape from 44.2 to 2.82 ms, a group count from 6.1 to 0.93 ms, and `count(*)
WHERE n > 500 GROUP BY s ORDER BY s LIMIT 5` from 17.0 to 0.39 ms; on a 50,000-row declared SQLite
table the float group-by falls from 46.1 to 0.54 ms. Receipts:
`labs/data/sql_group_index_100k_t333.json`, `labs/data/sql_filtered_agg_50k_t333.json`. A descending
key-ordered `LIMIT` reads one page (T296-SQL-MYVJM), and `DISTINCT ... LIMIT` stops once full
(T297-SQL-PHASF); both followed T294.

A grouped *join* aggregate reads the same views (T339-SQL-71BJ3). When both sides are declared
tables in one store, the join is an `ON a.x = b.y` equality, the right side is unique on that key,
and every select item is a group column or `count`/`sum`/`avg`/`min`/`max` over columns, literals,
and `+ - *`, the answer is a mask per side, a match array from right key codes into left key codes,
and the same array reductions. A join key that is a table's primary key reads from storage keys,
because a declared table keeps that column out of the payload. `LEFT`/`RIGHT` joins, `HAVING`,
`DISTINCT`, windows, extra `ON` predicates, a duplicate right key, a filter spanning both sides, and
MySQL text group keys keep the row path. On 100,000 rows and 20 categories the filtered grouped join
falls from 91.6 to 0.71 ms, the unfiltered one from 1,086.5 to 2.06 ms, and a `sum(a.price *
b.weight)` from 1,476.6 to 2.47 ms. A float total here accumulates in store id order while the row
join uses scan order, so totals can differ in the last digits; counts, `min`, `max`, and integer
sums are exact. The row cap now counts matched rows, not pairs, so a fact table joined to a small
dimension table no longer fails at `54000` while keyed output is small. Receipt:
`labs/data/sql_join_columns_t339.json`.
