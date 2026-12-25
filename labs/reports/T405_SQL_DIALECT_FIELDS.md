# T405-SQL-408C1: semantic rules as fields, and a ratchet on the rest

## The problem, stated exactly

`self.dialect.name` appeared 40 times in `mycelium_ext/adapters/sql/executor.py`
and 40 times in `parser.py`. Each occurrence is a semantic decision written as a
branch inside the execution layer. While there is one executor that is merely
untidy; when a second lane (Rust, or a native extension) appears, every one of
those branches is copied verbatim and the two copies drift silently.

`Dialect` already carried the right shape for this: `like_case_insensitive`,
`nulls_first`, `question_params`, `backslash_escapes`, `like_default_escape`,
`functions`, `error_map`. The fix is to keep putting decisions there, because a
field can be shared by two lanes and a branch cannot.

## Converted in this task

Seven branches became six fields:

| field | postgres | mysql | sqlite |
| --- | --- | --- | --- |
| `length_counts_bytes` | false | true | false |
| `greatest_nulls` | `ignore` | `propagate` | `ignore` |
| `ceil_floor_returns_integer` | false | true | false |
| `concat_nulls_propagate` | false | true | false |
| `pipe_operator` | `concat` | `or` | `concat` |
| `pipe_requires_text` | true | false | false |

Behaviour is unchanged: PostgreSQL and MySQL corpora stay 93/93 and 92/92,
SQLite stays 60/60, shared conformance 15/15. `tests/test_sql_dialect_census.py`
pins both the field values per dialect and the branch counts
(executor 33, parser 40).

## What was deliberately left as a branch

Not every `dialect.name` check is a semantic rule that another lane must obey, so
converting all 40 would have been churn with a worse result:

- **Execution shape** (join algorithm choice, chunk sizes, scan order) is free to
  differ between lanes; a field would imply a promise the engine does not make.
- **Adapter territory**: the collation-name tables, affinity, MySQL variables, and
  DDL type mapping already belong to `SqlAdapter` subclasses (T195). Moving them
  into `Dialect` would duplicate the ownership, not remove it.
- **One-off shapes** such as `len(seen_classes) > 1 and dialect == "postgres"`
  answer a narrow question in one place; a field named after it would be noise.

## The ratchet, and why counts rather than line numbers

The new test asserts exact counts. Line numbers churn with every edit; counts do
not, and they express the intent directly: converting a site must lower the
number, and adding one must raise it in a diff a reviewer can see. A parser
budget is recorded at 40 without being converted yet, so the next pass starts
from a known number instead of a re-run of the census.

## Follow-up, not done here

Tagging corpus cases as `semantics` or `execution` so a future engine-lane CI
matrix can require semantic parity while allowing execution differences. The
eighteen `EXPLAIN` cases are the obvious first `execution` tags. Deferred until
a second lane exists, because until then the tag has no consumer and the
structure that matters (fields plus ratchet) is already in place.

## Gates

Full suite 4132 passed, 79 skipped (13 of them the new census file). Docs 450
files, 0 missing; the coreforge docs style gate passes after the new section was
kept out of an existing table.
