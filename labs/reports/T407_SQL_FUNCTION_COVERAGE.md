# T407-SQL-6NXZT (SL1): the allowlist must not claim what the engine lacks

## The question

`greatest` and `least` were allowlisted and unimplemented, so the engine parsed
the call and answered `function does not exist` (T404). Is that a one-off, or a
class?

## The sweep

`tests/test_sql_function_coverage.py` calls every name in
`POSTGRES.functions` (77) and `MYSQL.functions` (78) with seven argument shapes
and records the error codes. A name is *covered* when any shape returns a result;
it is *undefined* when every shape answers `42883`.

Result: **zero undefined names** in both dialects after T404. The allowlist and
the evaluator agree today, and the test keeps them agreeing.

## What the sweep did find: the reverse direction

Being honest about the answer meant asking the other question: which names real
clients emit are *absent*. `DATE_FORMAT` is the clearest case, a MySQL function
in constant use, answering `42883`.

Seven names flagged as "some shapes answer 42883" were checked against their
documented overloads and all behave correctly (`current_setting('search_path')`,
`date_trunc('day', now())`, `encode`/`decode` with a valid format,
`EXTRACT(x FROM y)`, `sha2(text, 256)`). Those codes are authentic PostgreSQL
unsupported-overload answers, not gaps.

## Implemented

| function | behaviour |
| --- | --- |
| `DATE_FORMAT(value, pattern)` | MySQL token table translated to strftime; `%i` is minutes, `%s` seconds, `%c`/`%e`/`%k`/`%l` unpadded, `%D` ordinal, `%%` literal; unknown specifier raises `22007` |
| `DATEDIFF(a, b)` | calendar-day difference, signed, null when either side is unparseable |
| `YEAR` `MONTH` `DAY` `DAYOFMONTH` `HOUR` `MINUTE` `SECOND` | one argument, null for null or unparseable text |

These sit on the existing `_parse_temporal` helper, so they inherit its formats
rather than adding a second date parser. The evaluator branch does not ask the
dialect's name: capability lives in the allowlist, so an unreachable branch would
be dead code. The T405 ratchet therefore stays at 33.

## Recorded gaps, not hidden

`DOCUMENTED_MISSING` names 19 MySQL and 16 PostgreSQL client functions that are
absent, and the test asserts each one still answers `42883` so the absence is
honest. Removing a name from that set without implementing it fails the test.

## Gates

Full suite green; MySQL corpus 92 -> 93 cases (`mysql-date-functions`, five
steps). Shared conformance unaffected.

## Gates (measured)

Full suite 4146 passed, 79 skipped (11 of them the new coverage file). Docs 455
files, 0 missing; the coreforge docs style gate passes.
