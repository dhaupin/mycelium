# T415-SQL-B8DG9 (SL7): MySQL JSON mutators, and a second JSON bug

## What closed

`JSON_SET`, `JSON_REMOVE`, and `JSON_KEYS` complete the MySQL gap list: the
`DOCUMENTED_MISSING` set for MySQL is now empty, and the coverage test skips that
check with an explicit reason instead of passing vacuously.

## The path walker

`mycelium_ext/adapters/sql/jsonpath.py` parses `$.a[0]."b c"` into tokens and
provides get/set/remove/keys over them. It is deliberately dialect-neutral: MySQL
spells the path as one string and PostgreSQL passes one argument per step, so the
tokens are the shared representation and the next PostgreSQL setter adds a
spelling, not a second implementation.

Two rules are pinned because they are easy to get wrong:

- a mutator only touches paths that already exist, so
  `JSON_SET('{"a": 1}', '$.b.c', 3)` leaves the document alone rather than
  inventing a `b`. MySQL does the same.
- a wildcard is refused with `42000`. The first implementation accepted `$.*` as
  a literal key named `*` and silently created it, which is exactly the kind of
  wrong answer this project keeps finding by writing the test first.

Inputs are deep-copied, so setting a key cannot alias a document that came from
a Python payload.

## The bug the tests found

`JSON_LENGTH('{"a": 1, "b": 2}')` returned `NULL`. The branch passed the optional
path through `_json_extract(..., None)`, and a `None` path yields `None`. One
argument now reads the document directly; two arguments keep the path form.
`JSON_LENGTH('[1, 2, 3]')` is `3` and `JSON_LENGTH('{"a": [1, 2]}', '$.a')` is
`2`.

## Gates

MySQL corpus 96 -> 97 cases (`mysql-json-mutators`, five steps including the
wildcard error). `tests/test_sql_json_mutators.py` adds 14 tests covering the
parser, the mutators, null propagation, aliasing, and the dialect rejection.
Full suite 4172 passed, 80 skipped (the MySQL gap check now skips with a
reason); docs 461 files, 0 missing; docs style passes.
