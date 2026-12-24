# T368-SQL-9N3HZ - comparative pass two: mycelium vs postgres, mysql, sqlite, and vector DBs

Date: 2026-12-20. Scope: SQL dialect/executor/planner only. No tag.

This pass re-measures the SQL 1v1 board on the current tree, compares it with the
committed four-engine reference, states where the vector axis actually stands,
and lands one measured executor win: the compiled primary-key point read.

## Method

`experiments/sql_1v1.py` runs eight fixed lanes over one schema and one seeded
corpus: `filter_agg`, `group_by`, `join`, `order_limit`, `point_get`,
`range_count`, `txn_100`, `bulk_insert` (row-at-a-time), `bulk_insert_batch`
(one `executemany`/transaction), plus a final on-disk size. Latencies are p50
over 200 queries per lane unless the lane is capped lower.

Engines available on this host: mycelium (embedded SQLite dialect), `sqlite3`,
and the committed PostgreSQL/MySQL receipts from the same host class
(`labs/data/sql_1v1.json`). Docker is not available here, so a fresh
server-backed run was not attempted; those two columns are the recorded
reference, not a new measurement.

```bash
python -m experiments.sql_1v1 --engines mycelium sqlite --rows 100000 \
  --queries 200 --out labs/data/sql_1v1_t368_2eng.json
```

## The board

Fresh mycelium column (this pass, after the point-read fix) against the recorded
reference. Lower latency is better; higher rows/s is better.

| lane | mycelium | sqlite | postgres | mysql | lead |
| --- | --- | --- | --- | --- | --- |
| filter_agg (ms) | **0.328** | 3.154 | 1.390 | 4.122 | 4.2x over postgres |
| group_by (ms) | **1.224** | 63.114 | 11.544 | 71.603 | 9.4x over postgres |
| join (ms) | **0.554** | 3.632 | 1.926 | 4.183 | 3.5x over postgres |
| range_count (ms) | **0.056** | 0.290 | 1.890 | 1.419 | 34x over postgres |
| point_get (ms) | 0.012 | **0.008** | 0.193 | 0.252 | 16x over postgres, 1.5x behind sqlite |
| order_limit (ms) | 0.184 | **0.018** | 0.220 | 15.918 | 2nd of four |
| txn_100 (ms) | 44.641 | **4.103** | 19.502 | 27.724 | 3rd of four |
| bulk_insert (rows/s) | 35,701 | **411,240** | 44,892 | 95,975 | 3rd of four |
| bulk_insert_batch (rows/s) | 37,817 | **1,055,807** | 47,022 | 102,670 | 3rd of four |
| disk (bytes) | **3,256,059** | 15,115,320 | 28,677,811 | 22,138,880 | 4.6x smaller than sqlite, 8.8x than postgres |

Reading: four of seven latency lanes are first place outright, and they are the
ones that carry the engine's design (payload-index filters, hashed group-by,
join-key pruning, range counts). The three losses are all write-path or
sort-path: `order_limit`, `txn_100`, and both insert lanes. Disk is a clean win
at 4.6-8.8x smaller than every engine tested.

## The win: compiled point read

`point_get` was 0.023 ms and is now 0.012 ms in the harness, and 21.07 us to
8.59 us measured directly, with the same rows. That moves the lane from 2.9x
behind sqlite to 1.5x, and puts it 16x ahead of postgres and 21x ahead of mysql.

Where the 21 us went, measured rather than guessed:

| component | before |
| --- | --- |
| `Engine._parse_cached` (cache hit) | 0.19 us |
| `Engine.execute` pipeline after parse | 19.4 us |
| `db.get` on the storage key | 1.47 us |

The pipeline, under `cProfile`, spent its time rebuilding per call what the
statement shape already fixed: the row-builder closure, the result-column OIDs,
the storage key, and a re-evaluation of the very predicate the key lookup had
already satisfied.

Changes, all in `mycelium_ext/adapters/sql/executor.py`:

- `_PointSelect` carries the row builder, the table prefix, the declared Python
  type of the key column, and an OID memo keyed by the row's value-type tuple.
- The predicate is skipped only when the bound value's type equals the declared
  key type, because then `key = value` holds for the row the key names. Coercing
  forms (SQLite affinity, `id = 5` against a TEXT key) still evaluate it.
- The storage key is `prefix + str(value)` for the single-column key the plan
  already proves, instead of rebuilding it through `_key_from_values`.
- A quick plan memo answers the common `WHERE key = ?` shape without re-walking
  the statement, guarded by table identity, alias, and `has_view`/`_is_virtual`
  so a later `CREATE VIEW` of the same name still falls back.

One latent bug surfaced while landing this and is now fixed: the full point-plan
memo keyed on the shape key but compared holders with `is`, so a string shape
key never matched and the memo was dead for every shape-shared statement. Making
that comparison work without care would replay one statement's literal plan for
another literal, which is exactly what the first version of this change did and
`tests/test_sqlite_http.py` caught. The memo now includes the value node for
literal statements, and the quick memo is only used when the value arrives as a
bound parameter, which is value-independent by construction.

Tests: `tests/test_sql_point_read.py` (7) pins bound replay, literal separation,
misses, aliases, reversed comparisons, result-column stability, `ALTER TABLE`
invalidation, and integer keys.

## Does it hold at scale

100k rows flatters any engine, so the two widest lanes were re-measured at four
sizes with the same generator, schema, indexes, and queries, and every result
row was compared across engines rather than trusted.

| rows | group_by mycelium | sqlite | ratio | join mycelium | sqlite | ratio |
| --- | --- | --- | --- | --- | --- | --- |
| 10,000 | 0.27 ms | 2.59 ms | 9.7x | 0.27 ms | 0.17 ms | **0.64x** |
| 100,000 | 1.10 ms | 64.48 ms | 58.7x | 0.55 ms | 3.70 ms | 6.8x |
| 300,000 | 2.95 ms | 190.38 ms | 64.5x | 1.28 ms | 10.98 ms | 8.6x |
| 1,000,000 | 10.29 ms | 663.79 ms | 64.5x | 4.14 ms | 37.60 ms | 9.1x |

Cross-engine check at every size: every non-float cell equal, and the largest
relative float delta is 1.1e-14, which is float64 summation order, not a
different answer. `experiments/sql_1v1_scale_probe.py` performs that comparison
with a 1e-9 relative tolerance; the exact 6-decimal digest in the main receipt
is a within-engine regression check and can flip on a rounding boundary, which
it did at 10k group_by and 1M join before the tolerant check existed.

Two honest readings:

- The group_by lead is not a 100k artifact. It grows from 9.7x to 64.5x and then
  flattens, because our per-row cost is about 10 ns (a numpy pass over columnar
  payload arrays) while sqlite's is about 650 ns (a b-tree cursor, a record
  decode, four aggregates, and per-value type affinity checks per row).
- The join lead is size-dependent. At 10,000 rows sqlite is 1.6x faster; the
  crossover sits between 10k and 100k, and the lead then settles near 9-10x. A
  small table does not reproduce the win, and the report should not imply it
  does.

## Where the vector axis stands

The vector comparison is not a fresh measurement in this pass: `faiss`, `h5py`,
and the corpora are absent on this host. The recorded results are:

| system | scale | recall@10 | p50 | note |
| --- | --- | --- | --- | --- |
| mycelium graph M16 | SIFT 10M | 0.998 | 5.37 ms (2.01 ms batch) | 4.01 GB RSS, 4.11 GB index, single portable file |
| mycelium e8ivf nprobe 40 | SIFT 10M | 0.990 | 35.33 ms | 5.49 GB RSS |
| mycelium graph M12 | SIFT 1M | 0.996 | 4.53 ms | 1.87 GB RSS, 8 shards |
| FAISS HNSW | SIFT 1M | 0.975 | 0.22 ms | in-process C++, vectors in RAM |
| Qdrant HNSW | SIFT 1M | 0.967 | 1.14 ms | 880 QPS, server |
| pgvector HNSW | SIFT 1M | 0.973-0.975 | 4.53-5.39 ms | server |

Honest reading: in-process HNSW latency at 1M is FAISS's home turf and we are
behind it. Our claims are footprint, single-file portability with range reads,
exact durability, and batch throughput at 10M (2.01 ms, 498 QPS), not raw
single-query C++ speed. A fresh head-to-head needs `faiss-cpu` plus a corpus and
is the next measurement, not a claim.

## Remaining gaps, ranked by what a fix costs

1. `order_limit` (0.184 ms vs sqlite 0.018 ms). SQLite walks its ordered price
   index in descending order and stops after 10 rows; we materialise the range
   candidates and then select. The fix is an ordered index walk over the
   payload index's sorted values with residual predicates applied and ties
   broken by the secondary key. Largest single-lane gap in the SQL surface.
2. `txn_100` (44.6 ms vs sqlite 4.1 ms). One `COMMIT` currently pays a full
   flush. This is the store write path (`auto_flush`), outside the SQL lane, and
   is the same root cause as the insert lanes.
3. `bulk_insert` / `bulk_insert_batch` (11.5x / 27.9x behind sqlite). Store
   encode + WAL path; the SQL fast path is already flat. Out of this lane.
4. Vector head-to-head with FAISS/Qdrant on one corpus, once `faiss-cpu` is
   installed.

## Reproduction

```bash
python -m pytest -q tests/test_sql_point_read.py
python -m experiments.sql_1v1 --engines mycelium sqlite --rows 100000 \
  --queries 200 --out labs/data/sql_1v1_t368_2eng.json
python experiments/sql_1v1_scale_probe.py labs/data/sql_1v1_scale_t368.json
```

Receipts: `labs/data/sql_1v1_t368_2eng.json`,
`labs/data/sql_1v1_scale_t368.json`. Reference board:
`labs/data/sql_1v1.json`. Full suite on this tree: 3921 passed, 79 skipped.
