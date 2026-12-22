# T330-SQL-PBVEG: index answers for filtered aggregates, and one cache that paid for itself

The 1-v-1 benchmark (T328) left four read shapes behind a real engine:
`range_count` 6.7 ms against PostgreSQL's 1.9 ms, `group_by` 130 ms against
11 ms, `filter_agg` 36 ms against 1.4 ms, and `join` 118 ms against 2 ms. This
pass takes the first three down and leaves the join where it was, with the
reason measured rather than guessed.

Host: 4 cores, 15.6 GB. Corpus: 100k rows, 200 queries, schema and queries from
`experiments/sql_1v1.py`. Every number below is a p50 from that harness, and
every read digest still matches sqlite3, PostgreSQL 17, and MySQL 8.4.

## What changed

**A range query asked the index the same question on every call.** Planning an
ordered comparison needs to know which value kinds a field holds, and
`PayloadIndex.field_kinds` answered that by walking every distinct value in the
field. On `price` with one value per row that walk is 100k dict keys, about
10 ms, on every query. The kinds are now computed once per write epoch and
cached; the cache is dropped by every public mutator, so a write cannot leave
a stale answer behind.

**A filtered `GROUP BY` scanned the store instead of its candidates.** When the
filter has an exact payload plan, `_fast_group_aggregate` now iterates that
plan's keys and skips the compiled predicate entirely, the same rule T253
applies to search. A conservative plan still checks each candidate.

**A declared table could not use posting counts.** `_index_counts` refused any
table with a key prefix, and every `CREATE TABLE` table has one, so
`count(*)`/`sum`/`avg`/`min`/`max` always took the row path. It now narrows the
exact candidate set to the table's prefix and counts postings inside it. A
guard keeps the row path when the column has more distinct values than four
times the candidates: counting walks one posting per value, which is worse than
reading the rows for a wide column. Counting *postings* instead of distinct
values was the first guard and it was wrong in the other direction: a small
table with ten distinct values and a hundred postings bailed for no reason.

**An aggregate re-resolved its column on every row.** `_eval_series` resolves a
plain `ColumnRef` to one row key, checks every row has it, and then reads the
key directly. An alias, a trigger or outer row, an ambiguous name, or a missing
key falls back to `_eval`.

## 100k rows, 200 queries, p50

| op | before | after | sqlite | postgres | mysql |
| --- | --- | --- | --- | --- | --- |
| range_count | 6.72 ms | 2.87 ms | 0.29 ms | 1.95 ms | 1.40 ms |
| order_limit | 2.92 ms | 0.17 ms | 0.02 ms | 0.23 ms | 16.36 ms |
| group_by | 135.94 ms | 93.92 ms | 65.30 ms | 11.75 ms | 73.22 ms |
| filter_agg | 35.78 ms | 11.82 ms | 3.21 ms | 1.40 ms | 4.21 ms |
| join | 118.89 ms | 114.15 ms | 3.71 ms | 2.05 ms | 4.95 ms |
| point_get | 0.06 ms | 0.06 ms | 0.01 ms | 0.17 ms | 0.25 ms |
| bulk_insert | 24,486 rows/s | 23,730 rows/s | 413,339 | 46,858 | 89,705 |
| update | 3,136 ops/s | 3,252 ops/s | 8,773 | 1,631 | 384 |
| delete | 2,676 ops/s | 2,808 ops/s | 16,724 | 1,818 | 452 |

The `filter_agg` row is 3x better than the change above accounts for on its
own: PR #222 landed the same day and added exact-key iteration to the
non-grouped aggregate path, so the two changes compose. Its own guard
(`_index_counts`) needed the loosening described above before it would engage
at all, which is why the first measurement of this branch showed no gain.

Mycelium now leads PostgreSQL on `order_limit` (0.17 ms against 0.23 ms),
`point_get` (0.06 against 0.17), `update` (3,252 against 1,631), and `delete`
(2,808 against 1,818). It trails on the aggregate shapes and the join.

The `order_limit` jump is the kind cache, not a new plan: `ORDER BY price DESC
LIMIT 10` was already answered from the ordered index, but it asked
`field_kinds` on the way in and paid 10 ms for the answer on a query that
returns ten rows.

## What is left, and why it is left

`join` (114 ms) is the generic pipeline: rows are
materialized as dicts, merged, then evaluated per row by `_eval`. A profile of
the join query shows 1.35M calls across `_eval`, the row builder,
`_merge_rows`, and the comparison helpers, with no single hot spot above 15%.
Closing that gap means a compiled join-aggregate path that never builds the
intermediate rows, which is a rewrite rather than a tune. It is the next task
if the join stays on the list.

`group_by` at 94 ms against SQLite's 65 ms is now the closest aggregate shape;
`_fast_group_aggregate` is already the fast path there, and what remains is the
per-row payload read plus the accumulator dispatch.

## Correctness

* `tests/test_sql_index_aggregates.py` compares every index answer with the row
  path it replaced, including a two-table store where the other table must not
  leak into counts, and pins `field_kinds` staying current across `put` and
  `delete`.
* Full Python suite before the merge: 3,453 passed, 10 skipped, 1 failed. The failure is
  `test_web_contract.py::test_lanes_page_prerenders_the_live_frame_and_ships_its_data`,
  which reads a generated `web/dist/data/live-frame.json` that this checkout has
  not built; it is unrelated to the SQL surface and is green in CI, which builds
  the site first.
* SQL corpora: PostgreSQL 90/90, MySQL 90/90, SQLite 59/59; shared conformance
  15/15. `tests/test_sql_filtered_aggregates.py` (PR #222) and
  `tests/test_sql_index_aggregates.py` both pass on the merged tree.
* All six read digests match across mycelium, sqlite3, PostgreSQL, and MySQL at
  100k rows.
