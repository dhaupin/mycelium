# T404-SQL-D5ABJ: GREATEST and LEAST are dialect rules, not one function

## Why these two

The names were already in the PostgreSQL and MySQL function allowlists
(`mycelium_ext/adapters/sql/dialect.py`), so both dialects accepted the syntax and then failed at
evaluation with `function does not exist: greatest`. Framework query builders
emit `GREATEST`/`LEAST` for coalescing ordered values, so the gap was a wrong
error on a name the engine already claimed to support.

## The rule each dialect owns

| dialect | `GREATEST(1, NULL, 3)` | rule |
| --- | --- | --- |
| PostgreSQL | `3` | nulls are ignored; null only when every argument is null |
| MySQL | `NULL` | a null in any argument propagates |
| SQLite | `42883` | there is no such function |

These are not interchangeable, which is the point: the same expression has three
different answers and one rejection. The rule lives in the evaluator branch under
`self.dialect.name`, next to `length` (bytes for MySQL, characters otherwise) and
`concat` (`_sql_concat(..., mysql)`), so the dialect object stays a table of
capabilities and the semantics sit where the values are.

Mixed-type arguments have no ordering in Python, so a `TypeError` falls back to
comparing text forms. That keeps `GREATEST(text_column, 5)` answering instead of
raising, and the fallback is documented rather than silent.

## Corpus

| dialect | before | after |
| --- | --- | --- |
| PostgreSQL | 90/90 | 93/93 |
| MySQL | 90/90 | 92/92 |
| SQLite | 59/59 | 60/60 |

Shared conformance stays 15/15 on all three. The new cases are
`greatest-least-scalars`, `greatest-ignores-nulls`, and
`greatest-all-null-is-null` for PostgreSQL, the first two for MySQL with
`greatest-propagates-null` instead of the all-null case, and
`greatest-is-not-a-sqlite-function` for the rejection.

## The architectural point, for the Rust question

This task is the smallest honest example of the problem behind the lane
discussion. `GREATEST` needs three behaviours. If a Rust executor later
implements it, the risk is not that Rust is slow; it is that the null rule gets
written down twice and drifts, and then a client on the native lane and a client
on the pure-Python lane get different answers for the same query.

The structure that avoids that is already in the repository:
`SqlAdapter`/`Dialect` carries the *decision* (which names, which collation,
which null ordering, which error code) and the executor carries the *execution*.
A second execution lane must call the same dialect objects rather than restate
them. Written up in the session notes; the corpus is what proves agreement.

## Gates

Full suite 4119 passed, 79 skipped. Adding corpus cases moved the pins that
guard them (`tests/test_sql_corpus.py` MySQL 90 -> 92,
`tests/test_sqlite_corpus.py` 59 -> 60 cases and 177 -> 178 steps), which is the
intended cost of the pinned-count discipline.
