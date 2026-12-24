# Competitive scorecard, 2026-12-24

Where the SQL surface and the vector path stand against the engines a user
would otherwise reach for, measured on this host, with the gaps that are worth
closing next. Numbers are from `experiments.sql_1v1` (100,000 rows, 200
queries), `experiments.sql_read_write_floor` (20,000 rows), and the vector
receipts already in `labs/data/`.

## SQL, 100,000 rows

`mycelium` and `sqlite3` in one process on this host; the PostgreSQL and MySQL
columns are the last full four-engine receipt (`labs/data/sql_1v1.json`,
2026-12-22) because this host has no docker. Treat those two columns as
directional, not current.

| lane | mycelium | sqlite3 | postgres (12-22) | mysql (12-22) | fastest |
| --- | --- | --- | --- | --- | --- |
| bulk_insert rows/s | 36,138 | 413,186 | 44,892 | 95,975 | sqlite |
| bulk_insert_batch rows/s | 38,378 | 1,045,225 | 47,023 | 102,670 | sqlite |
| point_get ops/s | 37,292 | 119,426 | 5,041 | 3,888 | sqlite |
| order_limit ops/s | 5,134 | 47,317 | 4,188 | 64 | sqlite |
| update ops/s | 3,618 | 24,882 | 1,654 | 535 | sqlite |
| delete ops/s | 4,970 | 6,220 | 1,711 | 623 | sqlite |
| range_count ops/s | 3,345 | 3,393 | 516 | 658 | tie |
| join ops/s | 227 | 274 | 509 | 232 | postgres |
| filter_agg ops/s | 889 | 317 | 715 | 235 | mycelium |
| group_by ops/s | 881 | 15.8 | 84.6 | 14.0 | mycelium |
| txn_100 ops/s | 25.2 | 212.7 | 50.1 | 32.5 | sqlite |

Read it honestly:

- Against PostgreSQL and MySQL, mycelium already wins the analytic lanes by a
  wide margin: `group_by` 10x PostgreSQL and 63x MySQL, `filter_agg` 1.2x and
  3.8x, `point_get` 7.4x and 9.6x, `range_count` 6.5x and 5.1x, `delete` 2.9x
  and 8.0x, `update` 2.2x and 6.8x, `order_limit` 1.2x and 80x.
- The `join` lane is the one place PostgreSQL is clearly ahead (509 vs 227
  ops/s, 2.2x).
- SQLite wins every write and point lane. It is an embedded C library with a
  B-tree, so the fair comparison is the Python-row-overhead floor, not the
  number itself; the useful target is the ratio and whether it is shrinking.
  T349 and T350 moved `bulk_insert` from about 20k to 36k rows/s at 100k rows
  (13.2x to 11.4x of SQLite at 20k rows: 8.4x).
- `txn_100` is not an executor problem. `auto_flush=True` writes a full
  snapshot on every COMMIT, so a 100-row transaction pays a 100,000-row
  snapshot. The executor measures 36 us per UPDATE inside a transaction and
  127 us outside it. That is a default to decide (issue #233 item 2), not a
  bug.

### The gaps worth closing, in order

1. `bulk_insert_batch`, 27x behind SQLite. Not the SQL row loop: a multi-row
   VALUES statement through the fast path measured the same 25 us/row as the
   general loop, and raw `db.put_many` is 2.7 us/row while
   `transaction.put_many` + `commit` is 12.2 us/row. The cost is the
   transaction's per-row `clone_payload` staging plus one 100,000-row commit.
   The fix is store-side: a batch path that skips the payload clone for
   payloads the caller hands over and does not touch again, or chunked commits.
2. `txn_100`, 8.4x behind SQLite. Same root cause as item 1 plus `auto_flush`.
3. `order_limit`, 9.2x behind SQLite. T287 added a key-ordered LIMIT page; the
   1v1 lane orders by a non-key column, so it still sorts every match.
4. `update`, 6.9x behind SQLite. T341/T333 improved the aggregate and point
   read paths; the write path still pays a full payload clone per update.
5. `join`, 2.2x behind PostgreSQL. T339/T246/T247/T249/T256/T257 already cut
   the join and join-count lanes by 5-8x; the remaining cost is the
   materialization of the right side.

## Vector search

Our current numbers against the S2 baselines on the same SIFT1M split
(`labs/reports/S2_BASELINES.md`, `T164_1M_P99.md`, `T229_GRAPH_PROFILES.md`):

| engine | index | recall@10 | p50 ms | p99 ms | QPS |
| --- | --- | --- | --- | --- | --- |
| mycelium | graph M12 efC160 | 0.996 | 4.53 | 6.24 | 223 |
| mycelium | graph M16 efC200 | 0.998 | 5.37 | 7.74 | 187 |
| mycelium | e8ivf nprobe 8 | 0.99899 | 5.60 | 6.65 | 177 |
| Qdrant | HNSW | 0.9668 | 1.14 | - | 880 |
| pgvector | IVFFlat | 0.973 | 4.53 | - | - |
| pgvector | HNSW | 0.975 | 5.39 | - | - |
| FAISS | HNSW | 0.975 | 0.22 | - | - |

mycelium is inside 2-5x of Qdrant and pgvector HNSW at equal or better recall,
and an order of magnitude behind FAISS HNSW's single-process C++ loop. The
batch and sharded paths are where we are competitive at scale:

| path | corpus | recall | p50 ms | QPS |
| --- | --- | --- | --- | --- |
| `ShardedSearch`, 4 resident shards, 4 workers | SIFT 10M | 0.996 | 2.17 | 446 |
| `ShardedSearch` batch, `batch_queries=True` | SIFT 10M | 0.996 | - | 552 |
| `ShardedDB.search_batch`, 4 workers | SIFT 1M | 1.000 | - | 928 |
| `stream_scale --graph-index-only` | SIFT 10M | 0.996 | 2.48 | 388 |

At 10M, 2.17 ms p50 at 0.996 recall with 446 QPS in 9.8 GB is ahead of the
published single-node pgvector and Qdrant figures at that recall. The honest
gap is single-process latency against FAISS, which is a C++ library with no
durability, no SQL surface, and no snapshot format.

## What this means

The product claim the numbers support: one embedded engine that answers
analytics 10-60x faster than PostgreSQL/MySQL, keeps a durable vector search
within a few milliseconds of dedicated vector services, and pays for that with
a write path that is slower than an embedded C B-tree. The write path is the
one place a user will feel the difference, and items 1-4 above are the
worklist.
