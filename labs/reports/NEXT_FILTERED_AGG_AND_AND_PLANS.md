# Filtered single-table aggregates, prefixed group-bys, and narrow range scopes

Date: 2026-12-22
Base: `staging` `2509bac`
Branch: `hypha/engine-wins-2`

## Win 1: Cross-field `$and` with a small equality posting

### Gap

An `$and` combining a small equality posting with a wide range on another
field built the wide range set first, then intersected the two sets. For
`category = 'cat-01' AND qty >= 0`, the range set held every key in the
ordered slice even though the equality posting held only a small slice of
them.

### Change

`mycelium/payload_index.py`:
- `_range_candidates(index, field, bounds, within=None)` filters an optional
  existing key set while walking the range slice. It never builds the full
  range set when `within` is present.
- If the range covers more than half of the field's ordered keys and every
  existing key has an ordered value, it scans the small outside slice and
  removes those keys from `within` instead of walking the wide inside slice.
- `_exact_field_candidates()` and `_exact_node_candidates()` build the
  non-range checks first and pass the smallest resulting set as `within`.
  Multiple range groups are applied narrowest slice first, and the walk stops
  as soon as the scope is empty.

### Tests

`tests/test_payload_index.py::test_cross_field_and_filters_wide_range_with_small_posting`
checks exact keys against brute-force `matches()` for numeric and string wide
ranges, complement-sized ranges, narrow ranges, combined same-field range
mappings, and nested `$and`. It spies `_range_candidates()` to confirm the
small equality posting is passed as `within`, and repeats the checks on a
mixed index with null, missing, string, and boolean values.

### Benchmark

`experiments/payload_cross_field_and_speed.py` builds a 50,000-row payload
index with 20 equal groups and unique ordered values. Baseline is `staging`
`2509bac`; candidate is this branch. Each case is warmed once and timed over
7 CPU trials. All results match brute force and all digests match.
Receipt: `labs/data/payload_cross_field_and_50k.json`.

| Case | Matches | Baseline median | Candidate median | Speedup |
| --- | ---: | ---: | ---: | ---: |
| equality + wide `n >= 0` range | 2,500 | 2.8709 ms | 0.0945 ms | 30.4x |
| equality + wide `n >= 5000` range | 2,250 | 2.8136 ms | 0.4777 ms | 5.9x |
| equality + wide `n < 45000` range | 2,250 | 2.5218 ms | 0.5048 ms | 5.0x |
| equality + middle `n` range | 1,000 | 1.1709 ms | 0.6057 ms | 1.9x |
| equality + wide string range | 2,250 | 2.5816 ms | 0.4782 ms | 5.4x |
| equality + narrow range | 50 | 0.0937 ms | 0.0780 ms | 1.2x |
| range only (control) | 45,000 | 2.4288 ms | 2.4300 ms | 1.00x |
| same-field range only (control) | 40,000 | 2.1602 ms | 2.0167 ms | 1.07x |

## Win 2: Filtered single-table aggregates and prefixed group-bys

### Gap

`Engine._fast_aggregates()` and `Engine._fast_group_counts()` refused every
declared SQL table because declared tables have a key prefix. Filtered
aggregates without `GROUP BY` (for example `count(*), sum(qty), avg(price)`)
had no payload fast path at all, so they used the row path. Group-bys with
`HAVING` on prefixed tables also fell back to the row path, and the payload
group aggregate walked every store key instead of the exact matching keys.

### Change

`mycelium_ext/adapters/sql/executor.py`:
- `_fast_group_aggregate()` now handles plain aggregate queries without
  `GROUP BY` when there is no `HAVING`, `DISTINCT`, `ORDER BY`, `LIMIT`, or
  `OFFSET`. It starts one group state, so empty input returns count `0` and
  null sums instead of zero rows. It also uses the exact `payload_plan()`
  matching keys when available, keeping key order by sorting small sets or
  filtering `ordered_keys()` for larger sets.
- `_fast_aggregates()` and `_fast_group_counts()` allow prefixed tables by
  scoping index postings to keys that start with the table prefix. Filtered
  prefixed tables filter the small exact set by prefix instead of scanning
  all index keys to build a table set.
- `_fast_aggregates()` rejects float `sum`/`avg` specs before reading index
  counts, so the payload aggregate path handles them immediately.
- `_fast_group_counts()` now supports prefixed tables for integer
  `sum`/`avg`/`min`/`max`, `count`, `count(DISTINCT)`, and `HAVING`.
- `_fast_group_aggregate()` includes the same `count` guard as the other fast
  paths, so a transaction overlay still uses the row path and sees staged
  rows.

### Tests

New `tests/test_sql_filtered_aggregates.py`:
- compares prefixed filtered aggregates against the row path, including empty
  results, float `sum`/`avg`/`min`/`max`, `count(DISTINCT)`, and a second table
  with matching values;
- compares prefixed grouped aggregates against the row path, including
  integer aggregates, `HAVING`, `count(DISTINCT)`, float averages, and a
  multi-column group;
- makes `_scan_rows` fail for a prefixed filtered float aggregate to confirm
  the payload aggregate path answers it;
- makes `_fast_group_aggregate` fail for an integer aggregate and an integer
  group-by to confirm the index paths answer them;
- checks that a filtered aggregate sees a staged transaction row.

### Benchmark

`experiments/sql_filtered_agg_speed.py` uses an embedded SQLite-dialect
session with a prefixed `items` table and 50,000 deterministic rows. Baseline
is `staging` `2509bac`; candidate is this branch. Each case is warmed once and
timed over 7 CPU trials; answers are normalized to six decimals for the digest.
All digest pairs match. Receipt: `labs/data/sql_filtered_agg_50k.json`.

| Case | Baseline median | Candidate median | Speedup |
| --- | ---: | ---: | ---: |
| cross-field range count | 2.6503 ms | 1.8504 ms | 1.43x |
| filtered float aggregate (`qty > 50`) | 11.1082 ms | 3.4678 ms | 3.2x |
| filtered float aggregate (`qty > 10`) | 20.0445 ms | 3.2619 ms | 6.2x |
| filtered integer aggregate | 12.9338 ms | 6.3713 ms | 2.0x |
| filtered aggregate, empty result | 0.1118 ms | 0.1843 ms | 0.61x |
| group-by with float average (`qty > 50`) | 47.2508 ms | 32.4746 ms | 1.46x |
| group-by with float average (`qty > 10`) | 58.7958 ms | 51.0745 ms | 1.15x |
| group-by with integer average | 45.2660 ms | 16.7857 ms | 2.7x |
| group-by with integer average and `HAVING` | 128.2472 ms | 16.8154 ms | 7.6x |

The empty-result case is an absolute 0.07 ms overhead for initializing the
single aggregate group state; it stayed below 0.2 ms.

A supplementary check with `experiments/sql_1v1.py --engines mycelium --rows
30000 --queries 30` changed `filter_agg` p50 from 9.791 to 2.306 ms and
`group_by` p50 from 35.153 to 19.741 ms. Digests and samples matched the
baseline.

## Checks

- `python3 -m pytest -q tests/test_sql*.py tests/test_scan.py ...` (combined
  SQL, payload, transaction, store, WAL suite): **2008 passed, 7 skipped**,
  1 existing warning.
- Sidecar suite: **36 passed**.
- `compileall`, `scripts/check_docs.py` (380 markdown files),
  `scripts/task_ids.py check` (226 rows), and `git diff --check`: passed.

Reproduce:

```bash
rm -rf /tmp/engine-wins-base && mkdir -p /tmp/engine-wins-base
git archive 2509bac mycelium mycelium_ext | tar -x -C /tmp/engine-wins-base

PYTHONPATH=/tmp/engine-wins-base python3 experiments/payload_cross_field_and_speed.py \
  --count 50000 --repeats 7 --out /tmp/payload-and-base.json
PYTHONPATH=. python3 experiments/payload_cross_field_and_speed.py \
  --count 50000 --repeats 7 --out /tmp/payload-and-candidate.json

PYTHONPATH=/tmp/engine-wins-base python3 experiments/sql_filtered_agg_speed.py \
  --count 50000 --repeats 7 --out /tmp/sql-agg-base.json
PYTHONPATH=. python3 experiments/sql_filtered_agg_speed.py \
  --count 50000 --repeats 7 --out /tmp/sql-agg-candidate.json
```

## Limits

- Measurements use one shared host and synthetic 50k corpora. The empty
  aggregate case has a small fixed setup cost, and wide-filter group-by float
  gains are modest.
- Filtered group-bys with float sums/averages still evaluate payload rows in
  key order inside `_fast_group_aggregate`; only counts, integer aggregates,
  and index-counted shapes avoid per-row payload work. Multi-column float
  groups and aggregate expressions outside the simple spec list still use the
  row path.
- Cross-field `$and` still builds the range set when no other small check set
  exists. Mixed value kinds or missing keys disable the complement shortcut
  but still filter the existing scope instead of building a wide set.
- No snapshot, WAL, SQL, or JSON format changed.

🤖 Generated with Freebuff

Co-Authored-By: Freebuff <noreply@freebuff.com>
