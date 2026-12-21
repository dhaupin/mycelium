# T325-SRV-TDDJ0: the `/srv` filter language past equality

**Status:** done
**Date:** 2026-12-21

## The gap

`mycelium/filters.py` has had the full predicate language since T56: field
equality, `$eq`, `$ne`, `$in`, `$nin`, `$gt`, `$gte`, `$lt`, `$lte`, `$exists`,
and top-level `$and`/`$or`, with typed comparison rules.

The Rust `/srv` runtime compared JSON values for equality and nothing else:

```rust
wanted.iter().all(|(key, value)| payload.get(key) == Some(value))
```

T319-SQL-S2FQQ turned the shared fixture into a SQL oracle for nine predicates,
which made the divergence visible: the Python door answered all nine, the Rust
sidecar answered one. A caller moving a query from Python to Rust silently got a
wider result set, which is the wrong direction for a filter.

## The port

`srv/rust/src/lib.rs` now evaluates the same language, with the same rules:

| Rule | Why it matters |
| --- | --- |
| `json_equal` compares structurally for arrays and objects | Python's `_json_equal` does; `Value::eq` mostly agrees but the explicit version states the contract |
| numbers compare across int and float, booleans never compare as numbers | Python's `_json_equal` and `_compile_equality` are typed; `1 == true` must not match |
| strings compare by code point | `$gt`/`$lt` on text, matching Python's `str` ordering |
| a missing field never matches a field operator | only `$exists: false` selects it |
| `$in`/`$nin` use structural equality | same as Python's fallback for non-scalar entries |
| an operator object may not mix operators and field names | Python raises; the sidecar matches nothing |
| an unknown top-level or field operator matches nothing | a malformed filter narrows instead of widening |

`matches()` keeps its signature, so `search` and `search_batch` are unchanged.

## Tests

- Six unit tests in `srv/rust/src/lib.rs` (`filter_tests`): the nine shared
  predicates, boolean-versus-number, missing fields, typed comparisons, nested
  combinators, empty filters, and malformed filters.
- `srv/rust/tests/filter.rs` drives the public `search` over the committed
  `srv/rust/tests/fixtures/corpus.mycs3` and pins the same nine candidate counts
  the SQL oracle pins (1, 7, 3, 3, 2, 2, 2, 2, 2). `search` returns indices, not
  keys, so the count is the oracle: `k` equal to the matching rows succeeds and
  one more must refuse. An absent filter searches all eight rows, and an
  unknown operator refuses at `k = 1`.

## Evidence

```bash
cargo test --workspace
python -m pytest -q tests/test_srv_fixture_sql.py
python scripts/check_extensions.py
```

Docs: `docs/SRV.md` (filter language table), `srv/CONTRACT.md` (runtimes must
agree, fixture is the oracle).

## Not done

- The Rust sidecar still does not persist a payload index; the filter is applied
  to decoded rows. That is a scale question, not a language question.
- `integrations/vant/srv/mycelium-sidecar` keeps its own filter implementation
  through `mycelium.filters`; no change was needed there.
