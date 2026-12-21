# SQL internal payload reads without boundary copies

Date: 2026-12-21
Base: `staging` `42d2d28e6f45f74df60ad9e49d38d24759d608c2`

## Ranking of remaining safe code-level candidates

| Rank | Candidate | Evidence | Safety and scope | Decision |
| ---: | --- | --- | --- | --- |
| 1 | SQL executor internal payload reads without boundary copies | On 50k x 8D, `payload_for_key()` / `iter_payloads()` deep-copied the whole payload in scans, fast counts, join counts, and group aggregates. One 4-field payload copy measured 55.02 ms for 50,000 calls. Baseline query times were 89-212 ms for the scan, join, group, and string-aggregate shapes. | Result payloads stay owned because nested containers are copied at the projection boundary; API, formats, and default paths do not change; four tests pin result ownership and six pin internal reads. | **Implemented.** 1.22-2.74x faster across eight shapes with matching digests. |
| 2 | Ordered-index and filtered page probes (`db.get_many` pages) | `ORDER BY n LIMIT 10` and a 100-row page already cost 0.20-0.26 ms; they copy only the page, not every scanned row. | Bounded page size gives a small ceiling; larger savings show up first in full-scan queries. | Follow-up only. |
| 3 | `$or` candidate key set (T317 leftover) | T317 measured a 13.4 ms 100k-row `$or` query against 0.23 ms for a two-range window; the executor still builds the union set as keys. | One filter shape; needs an executor candidate-set or union-membership rework; higher regression surface. | Lower priority. |
| 4 | `LIKE 'literal%'` count or scan from the payload index | `count(*) WHERE s LIKE 'name1%'` measured 88.77 ms baseline and 48.98 ms after this change. A prefix key-range count could reduce it further. | Needs exact collation and wildcard rules plus a count path; touches more semantics than internal reads. | Lower priority; this change already gives 1.81x on the shape. |
| 5 | Tokenizer parse cost | T278 already cut parse 336.662 -> 227.395 ms (1.48x) and tokenize 193.426 -> 113.502 ms (1.70x). | Remaining parse work only affects statement parsing, not per-row execution. | Lower priority. |
| 6 | Order-independent float `sum` from the payload index | `docs/SQL.md` records about 25x, with a documented compatibility cost. | Moves float totals by an ulp or two away from PostgreSQL and MySQL; changes results. | Rejected as unsafe. |

Previously blocked items still block: snapshot-format IVF list locality (format
freeze), one-step native install (main-owned packaging and docs), and
durable-host evidence (no durable host here).

## Change

`mycelium_ext/adapters/sql/executor.py` now reads payloads through the store's
internal read-only helpers where the executor only inspects them:

- `_payload_reader()` and `_payload_rows()` use `_payload_ref()` and
  `_iter_payload_refs()`; a store without them falls back to
  `payload_for_key()` and `iter_payloads()`.
- Scan rows, collection rows, fast count, probe entries, join-count entries,
  and the fast group aggregate use these helpers.
- `_row_builder()` still makes one shallow row per record. `_result_value()`
  copies any nested dict/list/tuple at the result boundary (normal projection,
  `DISTINCT`, grouped projection, fast group aggregate, and `RETURNING` through
  `_project_with()`), keeping the Python container type, so callers still own
  every value they receive. Scalar results are untouched.

`tests/test_sql_payload_refs.py` adds six tests: four projection shapes
(needed columns, `*`, qualified alias, self join) mutate returned nested values
and prove stored payloads do not change; one guard fails if SQL internal reads
call the public copy methods; one checks fallback helpers for a store without
internal reads.

`experiments/sql_payload_read_speed.py` builds the deterministic 50k x 8D SQL
corpus, times eight shapes, and compares baseline and candidate source trees
in alternating subprocesses. Every round records a SHA-256 digest of all result
columns and rows.

## Results

50,000 rows, d8, 6 alternating rounds, best of 3 per round, CPU 0. Values are
the median across rounds; speedup is the median of per-round baseline/candidate
ratios. All digests matched.

| Case | Baseline median (ms) | Candidate median (ms) | Speedup | Range |
| --- | ---: | ---: | ---: | --- |
| `scan_rows`: `SELECT id, n FROM docs` | 90.93 | 59.14 | 1.55x | 1.52-1.56x |
| `expression_count`: `count(*) WHERE n * 2 + 1 > 1000` | 135.27 | 95.91 | 1.42x | 1.41-1.43x |
| `like_prefix_count`: `count(*) WHERE s LIKE 'name1%'` | 88.77 | 48.98 | 1.81x | 1.79-1.86x |
| `join_count`: `count(*) FROM docs a JOIN docs b ON a.tenant = b.tenant` | 120.60 | 43.94 | 2.74x | 2.70-2.77x |
| `group_avg`: `GROUP BY tenant` with `count(*)`, `avg(n)` | 70.21 | 32.82 | 2.14x | 2.12-2.20x |
| `concat_unordered`: `string_agg(s, ',')` | 141.79 | 102.31 | 1.39x | 1.37-1.40x |
| `concat_ordered`: `string_agg(s, ',' ORDER BY score DESC)` | 212.34 | 174.12 | 1.22x | 1.21-1.23x |
| `project_page`: `SELECT id, n, s FROM docs LIMIT 100` | 0.25 | 0.20 | 1.26x | 1.25-1.38x |

Receipt: `labs/data/sql_payload_read_50k.json`.

Reproduce:

```bash
python3 experiments/sql_payload_read_speed.py --count 50000 --trials 3 --cpu 0 \
  --alternating-median --rounds 6 --baseline-source ../perf-base \
  --candidate-source . --out labs/data/sql_payload_read_50k.json
```

## Verification

- `tests/test_sql_payload_refs.py`: 6 passed.
- SQL suite plus core safety: 1605 passed, 5 skipped.
- `scripts/check_docs.py`, `scripts/check_release.py`,
  `scripts/check_extensions.py`, `scripts/task_ids.py check`, and
  `git diff --check`: passed.
- `experiments/sql_conformance.py`: passed (see output below).

## Limits

- Measurements are one shared sandbox host. The alternating harness disables GC
  during each timed trial to reduce allocator noise; the gains come from fewer
  payload copies, not from a new index or format.
- The SQL executor still calls the public `db.scan()` API for pushed filters,
  which copies each returned page item at that API boundary. Removing that copy
  would need a new internal scan contract and is not part of this change.
- This is not a full-suite local run; CI runs the full Python matrix.
