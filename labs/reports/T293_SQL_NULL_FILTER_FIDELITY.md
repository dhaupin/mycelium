# T293-SQL-PPM6T: a pushed filter now answers exactly what the SQL predicate answers

## The gap

The executor turns a `WHERE` conjunct into a JSON payload filter and lets the
store narrow the scan with it. T290 and T291 then read that filtered key set
directly: `count(*)` takes its length, and a key-range page trusts `limit` to
count matches. Both are only sound while the filter and the SQL predicate agree
row for row.

They did not agree. Two shapes were wrong, in opposite directions.

**Narrower: `IS NULL` lost rows.** `to_json_filter` mapped `x IS NULL` to
`{"x": null}`. The payload filter documents that a missing field never matches a
field operator, so a row whose payload never carried `x` was dropped before the
predicate ran, even though SQL reads that row's `x` as `NULL`. On a three-row
table (`{"s": null}`, `{"other": 1}`, `{"s": "a"}`):

```sql
SELECT id FROM t WHERE s IS NULL;                 -- returned k0, should be k0 and k1
SELECT count(*) FROM t WHERE s IS NULL;           -- returned 1, should be 2
SELECT id FROM t WHERE s IS NULL OR s IS NOT NULL; -- returned k0, k2, should be all three
```

This one is older than the shortcuts: it is data loss on the plain row path, and
it is the reason the projection (`SELECT s IS NULL`) and the filter disagreed
about the same row.

**Wider: `<>`, `NOT IN`, and a `NULL` operand overcounted.** `x <> 1` became
`{"x": {"$ne": 1}}`, and `$ne` matches a *present* null because the JSON filter
treats null as a value. SQL's `<>` yields unknown for `NULL`, so the row is
excluded. `x = NULL` became `{"x": null}`, which matches every present null
where SQL matches nothing, and `x IN (1, null)` became `{"x": {"$in": [1, null]}}`,
which again matched the nulls. The row path re-checked the predicate and stayed
correct, so only the new count and page paths were wrong. On 60 rows:

```sql
SELECT count(*) FROM t WHERE id > 'k0013' AND s <> '';  -- 34, true answer 27
SELECT id FROM t WHERE id > 'k0013' AND s <> '' ORDER BY id LIMIT 1;
-- no rows; the first match is k0019, and the page stopped on a null row
```

## How it was found

`experiments/sql_path_fuzz.py` is a differential fuzz. It builds a table with
null values, absent payload fields, duplicates, and empty strings, generates
statements (predicates, aggregates, `DISTINCT`, ordering, `LIMIT`/`OFFSET`,
`GROUP BY`/`HAVING`, joins), and runs each statement twice: once with every
shortcut enabled, once on the plain row path with the probe, the range read, the
range count, the payload count, and the payload plan all disabled. Any
disagreement is a bug in a shortcut.

The first run, before the fix, reported differences in all three dialects. The
same run now reports none.

## The fix

`planner.to_json_filter` keeps the translation **exact** instead of merely
narrow. Each shape is either equal to the SQL predicate or not pushed at all:

| SQL | Filter | Why it is exact |
| --- | --- | --- |
| `x = 1` | `{"x": 1}` | present and equal |
| `x <> 1` | `{"$and": [{"x": {"$ne": null}}, {"x": {"$ne": 1}}]}` | the first leg removes the nulls SQL removes |
| `x IN (1, null)` | `{"x": {"$in": [1]}}` | a null list entry matches nothing and makes the rest unknown, so it is dropped |
| `x IS NULL` | `{"$or": [{"x": null}, {"x": {"$exists": false}}]}` | present null plus absent, which is how SQL reads a missing field |
| `x IS NOT NULL` | `{"x": {"$ne": null}}` | present and non-null |
| `x = null`, `x <> null` | no pushdown | the predicate matches nothing; the row path answers |

Everything the translation cannot express exactly still returns `None`, so the
row path answers and the answer stays right.

`SQLSyntaxError` moved into `errors.py` as an `SQLError` subclass with SQLSTATE
`42601`. It used to be a bare `ValueError` with no code, so every door that
reports a SQLSTATE had to guess: the HTTP API and the D1 envelope reported a
syntax error as `22023` (invalid parameter value). They now report `42601`, and
the pgwire and MySQL doors keep their existing default.

## Measurements

Three-row fixture, before to after:

| Statement | Before | After |
| --- | --- | --- |
| `SELECT id ... WHERE s IS NULL` | `k0` | `k0`, `k1` |
| `SELECT count(*) ... WHERE s IS NULL` | 1 | 2 |
| `SELECT count(*) ... WHERE s = NULL` | 1 | 0 |
| `SELECT count(*) ... WHERE s <> 'a'` | 1 | 0 |
| `SELECT count(*) ... WHERE s IN ('a', NULL)` | 2 | 1 |

60-row fixture with 8 null and 15 empty `s` values, before to after:

| Statement | Before | After |
| --- | --- | --- |
| `count(*) WHERE id > 'k0013' AND s <> ''` | 34 | 27 (true) |
| `SELECT id ... WHERE id > 'k0013' AND s <> '' ORDER BY id LIMIT 1` | no rows | `k0019` |

`python -m experiments.sql_path_fuzz --seeds 1,2,3 --statements 300`: 2,700
statements compared, 0 differences. Receipt: `labs/data/sql_path_fuzz.json`.

Corpora: PostgreSQL 89/89, MySQL 89/89, SQLite 58/58 at that point (T294
adds a case to each), including a new
`null-comparison-semantics` case in each that fails on the old translation
(`expected 1, got 2`).

## What is pinned

- `tests/test_sql_path_fuzz.py` runs the differential fuzz for three seeds on
  each dialect, pins the exact filter shapes, pins the null truth table for both
  pages and counts, pins the absent-field key-range page, and runs 39 edge
  statements on each dialect to prove that a rejected statement raises
  `SQLError` or `SQLSyntaxError` and never an escaping Python error or a hang.
- `sql/corpus/{postgres,mysql,sqlite}/corpus.json` gain
  `null-comparison-semantics`.
- `tests/test_sql_engine.py` pins `42601`, `42P01`, and `22012`;
  `tests/test_http_api.py` and `tests/test_sqlite_http.py` pin the same codes on
  the doors. SQLite dividing by zero to `NULL` instead of raising is pinned
  alongside, because it is the dialect difference that made the door test wrong
  the first time.

## Not changed

The public JSON payload filter keeps its own documented semantics: a missing
field never matches a field operator, and `$ne` matches a present null. That is
a storage-level filter, not SQL, and changing it would move the meaning of
`MyceliumDB.search(where=...)` for existing callers. The SQL layer adapts to it
instead.

`docs/SQL.md` records the rule in a "Filter fidelity" section, and the T291
report's claim that the pushed filter is "a narrowing hint, never the final
answer" is corrected there: the count and page paths read the filtered key set
directly, so the filter has to be exact.
