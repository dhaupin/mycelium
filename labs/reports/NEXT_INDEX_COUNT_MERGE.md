# Next wins: payload-index bulk merge and exact `<>` count

Date: 2026-12-22
Base: `hypha/next-wins` (`8ef2fce`, the branch for PR #215)

## Changes

### Faster `replace_many_delta` / `_apply_flat`

`PayloadIndex.replace_many_delta` canonicalized each changed value before
comparison and then canonicalized it again in `_apply_flat`. The merge now
computes the canonical value and the ordered kind once per value with
`_canonical_and_kind`, passes them to `_apply_flat_prepared`, and updates each
posting container once per consecutive field.

Ordered additions sort the changed batch once and merge the two sorted runs in
C through Timsort instead of calling `sorted(list(current) + changed)`. Ordered
removals use a two-pointer merge over sorted entries instead of building
`set(changed)` and scanning a list comprehension. The resulting postings,
ordered lists, duplicate behavior, types, and errors are unchanged.

### Exact count for SQL `<>` filters

The SQL planner emits a top-level same-field `$and` of `$ne` tests for `<>`,
for example:

```python
{"$and": [{"bucket": {"$ne": None}}, {"bucket": {"$ne": "b1"}}]}
```

`exact_candidate_count` rejected that shape, so SQL count built a 49,000-key
candidate set. It now falls back to the existing `_exact_and_ne_count` helper
and counts the same-field `$and` `$ne` chain from posting lengths without
materializing keys. Unsupported `$and`/`$or`, mixed fields, non-scalar operands,
prefixes, ranges, and visibility rules keep their existing paths.

## Benchmarks

`experiments/payload_index_wins_speed.py` compares the baseline tree `8ef2fce`
and this branch in alternating subprocesses. Each worker uses `process_time`,
7 trials per case, 5 alternating rounds. Every round compares digests.

| Case | Baseline median (ms) | Candidate median (ms) | Median speedup | Baseline best/7 median (ms) | Candidate best/7 median (ms) | Digest |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `sql_count_ne`: 50k rows, `SELECT count(*) ... WHERE bucket <> 'b1'` | 3.6605 | 0.0601 | 60.9x | 3.6211 | 0.0557 | match |
| `delta_merge`: one 5,000-row `replace_many_delta` call | 11.7848 | 9.5067 | 1.24x | 11.6264 | 9.0420 | match |
| `bulk_update`: 5,000-row SQL `UPDATE notes SET n = n + 1` | 68.7639 | 65.8995 | 1.04x | 68.2930 | 65.2024 | match |

Round ranges for the raw medians:

- `sql_count_ne`: baseline 3.6402-3.9956 ms; candidate 0.0594-0.0620 ms.
- `delta_merge`: baseline 11.6380-12.2731 ms; candidate 9.4501-10.0076 ms.
- `bulk_update`: baseline 68.5418-71.9949 ms; candidate 65.1938-66.2970 ms.

The full SQL UPDATE includes WAL encoding, row evaluation, JSON cloning, and
store updates, so the index merge's 1.24x delta win moves the whole statement
by about 4-5%.

## Reproduce

```bash
mkdir -p /tmp/index-wins-base
git archive 8ef2fce mycelium mycelium_ext | tar -x -C /tmp/index-wins-base
python3 -m experiments.payload_index_wins_speed --trials 7 --rounds 5 \
  --baseline-source /tmp/index-wins-base --candidate-source . \
  --out /tmp/index_wins_speed.json
```

## Tests

- `tests/test_payload_index.py`: new parity tests for `replace_many_delta`
  against a full rebuild after additions, removals, replacements, multi-field
  changes, equal canonical values, duplicate ordered values, and ordered
  string/number lists; new exact-count tests for same-field `$and` `$ne`
  chains, deduplicated canonical operands, and unsupported fallbacks.
- `tests/test_sql_count_plan.py`: `body <>` and chained `<>` counts, prefix
  visibility for two tables, mixed prefixed-key stores, and a fallback check
  that still uses `payload_plan` for a compound filter.
- Wider suite: `1702 passed, 6 skipped, 1 warning` across `tests/test_sql*.py`,
  `tests/test_payload_index*.py`, and `tests/test_count_delete_where.py`.
  `compileall`, `scripts/check_docs.py` (364 markdown files, 0 missing links),
  and `git diff --check` passed.

## Limits

- Measurements are from one shared host. Individual trials had occasional
  scheduling spikes; the table reports both raw medians and best-of-7 medians
  with round ranges.
- `delta_merge` measures one fresh 5,000-row delta call, not the whole SQL
  statement.
- `bulk_update` uses a 5,000-row, three-column SQLite table with a freshly
  built payload index. It is not a general write benchmark.
- No snapshot, WAL, SQL, or JSON format changed.
