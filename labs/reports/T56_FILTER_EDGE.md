# T56 filter break-hunt

Date: 2026-12-09. Scope: `mycelium/filters.py`, `MyceliumDB.search(where=...)`,
the Python CLI, and the Node read-only CLI.

## Cases tried

- Scalar equality, `$eq`, `$ne`, `$in`, `$nin`, `$gt`, `$gte`, `$lt`, `$lte`,
  `$exists`, `$and`, `$or`, empty predicates, and empty combinators.
- Missing fields for every operator; non-object payloads (`None`, lists,
  strings); empty payload objects.
- Mixed field/operator objects, non-list `$in`/`$nin`, non-boolean `$exists`,
  unknown field and top-level operators, non-object `$and` children.
- `k` zero, negative, larger than the collection, and larger than the filtered
  result; empty database with a valid and an invalid predicate.
- Delete then reopen, read-only reopen, closed handle, portable handle, and an
  `e8ivf` approximate index.
- Node single snapshot, Node portable shards, filtered low-ranked matches,
  invalid JSON/operator, and no-filter compatibility.

## Defects found and fixed

1. Filtered search on an empty database called `nearest(k=0)` and raised
   `ValueError`. It now returns `[]` after validating the predicate.
   Regression: `test_filtered_search_on_empty_database_returns_empty`.
2. Node equality used object identity for JSON values. It now deep-equals
   arrays and plain objects for equality, `$in`, `$nin`, and field literals.
   Regression: `filter module deep-equals JSON values and fails missing fields
   closed`.
3. Python `==` treated `True` as `1`, so Python and Node could disagree on
   boolean/number payloads. Python now uses JSON-aware equality and ordered
   comparison for booleans, numbers, and strings, matching Node.
   Regression: `test_json_scalar_equality_does_not_confuse_bool_and_int`.

## Remaining risks at T56

- Filtered search is a post-filter over the index candidate set. Flat search is
  exact; approximate indexes are only as exact as their candidate budget. At
  T56, no filter pushdown or secondary payload index existed; T57/T59 add an
  in-memory payload index.
- The scan asks for `len(self)` candidates. That is correct for flat search but
  can be expensive on large collections; a future task should add an explicit
  candidate budget or filter-aware index.
- Python and Node now use JSON-aware equality; nested non-JSON Python objects
  still fall back to Python `==`.
- Payloads are not schema-validated. A filter can only test fields that exist;
  nested paths are not supported.

> **Update 2026-12-16:** T57/T59 add an in-memory payload index for equality,
> range, and negative operators; T127/T128 persist it in snapshots and keep it
> current on writes; `MyceliumDB.plan_filter` and `search --explain` expose the
> planner, and T98 adds explicit search budgets. The post-filter and
> candidate-budget risks above describe the T56 baseline. Nested paths remain
> unsupported.
