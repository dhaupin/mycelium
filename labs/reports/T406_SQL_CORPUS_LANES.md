# T406-SQL-CORPUS-LANES: `semantics` and `execution` corpus tags

## Why now, when there is one engine

The tag's eventual consumer is an engine-lane CI matrix: run every `semantics`
case against Python and against a future native lane and require identical rows,
error codes, and columns, while allowing an `execution` case to differ. Writing
the consumer today would be speculative; writing the producer and the validator
is not, because it costs one function and settles a question that otherwise gets
settled by accident.

## The rule

A case is `semantics` unless it says otherwise.

| tag | meaning | who must obey |
| --- | --- | --- |
| `semantics` (default) | The answer is part of the dialect contract. | Every engine lane, identically. |
| `execution` | The case pins a plan, scan shape, or cost. | Any lane may choose differently. |

`load_corpus` rejects any other value, so a typo cannot silently become a
permissive default.

## Tagged today

Eight cases, all of them `EXPLAIN`, five PostgreSQL, two MySQL, one SQLite. The
test enforces that an `execution` tag must be earned: the case must contain an
`EXPLAIN` step. A future engineer therefore cannot park a failing semantic case
in the permissive lane by adding a tag.

## Receipt

The corpus receipt now carries `lanes: {semantics, execution}`, so a downstream
gate reads counts instead of re-deriving them from the file.

## Gates

Corpora 93/93, 92/92, 60/60; shared conformance 15/15 on all three dialects.
`tests/test_sql_corpus.py` adds three cases: the default is `semantics`, only
plan cases are `execution`, and an unknown lane is rejected.

## Honest change of mind

The T405 report listed this as deferred. The user asked for both cheap moves in
the same pass, and on re-reading the cost (one validator, eight tags, three
tests) it was cheaper to land now than to leave a note that a later reader would
have to re-litigate. The structural part, dialect rules as fields, is T405.

## Gates

Full suite 4135 passed, 79 skipped. Receipts now read
`semantics: 88 / execution: 5` (PostgreSQL), `90 / 2` (MySQL), `59 / 1`
(SQLite). Docs 452 files, 0 missing; coreforge docs style passes.
