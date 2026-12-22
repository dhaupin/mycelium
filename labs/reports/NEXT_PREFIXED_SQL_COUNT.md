# Prefixed SQL tables count from bounds without building a key set

Date: 2026-12-22
Base: `staging` `f2743a2`
Branch: `hypha/range-count-next`

## Gap

`Engine._exact_payload_count()` skipped `payload_exact_count()` whenever a SQL
table had a key prefix. Every declared table has a prefix such as `items\x1f`,
so counts on real SQL tables always fell through to `payload_plan()`, built the
exact candidate key set, and counted the matching keys with `_visible_count()`.

The store already supports key-bounded exact counts through
`exact_candidate_count_in_range()`. A table prefix is one contiguous key range:
`table.prefix <= key < _key_prefix_upper(table.prefix)`.

## Change

`mycelium_ext/adapters/sql/executor.py`:
- adds `_key_prefix_upper(prefix)` to compute the half-open end of a table key
  prefix;
- when `table.prefix` is set, `_exact_payload_count()` calls
  `store.payload_exact_count_in_range(where, table.prefix, upper)` before
  falling back to `plan(where)` and `_visible_count()`.

The bounded count covers single-field exact plans, same-field `$and` range
clauses (including `$ne` exclusions), and same-field `$ne` chains. Unsupported
compound filters still return `None` and keep the old exact-candidate fallback.
Unprefixed tables, mixed stores without a table prefix, transaction overlays,
and visibility rules are unchanged.

## Tests

`tests/test_sql_count_plan.py::test_prefixed_sql_range_count_uses_bounded_index_count`
declares two prefixed tables (`items` and `other`) with overlapping values,
builds the payload index, and makes `payload_plan()` and
`PayloadIndex.ordered()` fail. It checks:
- `price BETWEEN 10 AND 20` counts only the requested table;
- `price >= 10 AND price < 20` counts from bounds;
- `price BETWEEN 10 AND 20 AND price <> 15` subtracts the excluded value;
- equality counts work for both tables;
- `payload_exact_count_in_range()` was called with each table's exact prefix
  bounds (`items\x1f`/`items ` and `other\x1f`/`other `).

The final focused run of `test_payload_index.py`, `test_sql_count_plan.py`,
`test_sql_range_pushdown.py`, and `test_count_delete_where.py` passed 72 tests.

## Benchmark

New script `experiments/sql_prefixed_count_speed.py` declares a PostgreSQL SQL
table `items` with a key prefix, inserts 50,000 rows, builds the payload index,
and times SQL counts. Baseline is `staging` `f2743a2`; candidate is this branch.
Each case is warmed once and timed over 7 CPU trials. All result digests match.
Receipt: `labs/data/sql_prefixed_count_50k.json`.

| Case | Baseline median | Candidate median | Speedup |
| --- | ---: | ---: | ---: |
| `prefixed_range_between` (`price BETWEEN 100 AND 200`) | 1.7244 ms | 0.6668 ms | 2.6x |
| `prefixed_range_and` (`price >= 100 AND price < 200`) | 1.8354 ms | 0.6353 ms | 2.9x |
| `prefixed_range_between_ne` (same + `AND price <> 150`) | 6.1220 ms | 0.9148 ms | 6.7x |
| `prefixed_equality` (`bucket = 'b1'`) | 0.7179 ms | 0.3951 ms | 1.8x |

The range cases still walk the matching ordered slice to test the table prefix
bounds, so they avoid set construction and intersection but do not become
constant time. The `BETWEEN ... AND price <> 150` case benefits most because
the old path built the range set and then intersected the `$ne` set.

Reproduce:

```bash
rm -rf /tmp/prefixed-count-base && mkdir -p /tmp/prefixed-count-base
git archive f2743a2 mycelium mycelium_ext | tar -x -C /tmp/prefixed-count-base

PYTHONPATH=/tmp/prefixed-count-base python3 experiments/sql_prefixed_count_speed.py \
  --count 50000 --repeats 7 --out /tmp/prefixed-count-base.json
PYTHONPATH=. python3 experiments/sql_prefixed_count_speed.py \
  --count 50000 --repeats 7 --out /tmp/prefixed-count-candidate.json
```

## Limits

- Measurements use one shared host and the pure-Python/NumPy fallback. One
  paired run had a noisy candidate median; the receipt is the rerun and both
  runs showed the candidate best and equality count below baseline.
- Cross-field `$and` counts on prefixed tables still use the exact candidate
  set, because exact candidate counting does not intersect different fields
  without building keys.
- The prefix upper helper handles the full Unicode range; normal table
  prefixes end with `\x1f`.
- No snapshot, WAL, SQL, or JSON format changed.

🤖 Generated with Freebuff

Co-Authored-By: Freebuff <noreply@freebuff.com>
