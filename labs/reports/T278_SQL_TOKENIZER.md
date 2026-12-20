# T278-SQL-4VB1D - tokenizer and token-cursor fast paths

A 1,000-row `INSERT ... VALUES` statement holds 6,000 punctuation characters,
5,000 literals, and 15,000 tokens. After T277 removed the per-row `IN` scan, the
tokenizer was the largest single cost of a bulk load: 193.4 ms of a 331.1 ms
parse for twelve 1,000-row statements (58%). Two of its branches ran per
character and one ran per token position.

## What changed

`tokenize()` in `mycelium_ext/adapters/sql/parser.py`:

- **Comment prefixes are gated.** `sql.startswith("/*", index)` and
  `sql.startswith("--", index)` ran at every token position. They now run only
  for a character in `COMMENT_STARTS` (`/`, `*`, `-`, `#`), and the `#` case
  still requires `dialect.hash_comments`.
- **Operators are dispatched by first character.** The twelve-way
  `startswith` ladder (`#>>`, `#>`, `<->`, `->>`, `<=>`, `<=`, `>=`, `<>`, `!=`,
  `@>`, `<@`, `->`, `||`) ran for every character that was not a string,
  identifier, or number, which is most of `(`, `)`, `,`. `MULTI_CHAR_OPERATORS`
  maps a first character to its candidates, longest first, so `<=>` still wins
  over `<=` and `->>` over `->`. A character that matches no candidate falls
  through to `PUNCTUATION` and then to the existing
  `unexpected character` error; it must not fall through to the loop head,
  because that would not advance `index`.
- **Identifiers and numbers are scanned with a regex.** `IDENT_RUN` (`[\w$]+`)
  and `NUMBER_RUN` (`[\d.]+`) replace per-character `isalnum()`/`isdigit()`
  loops. The match is optional: `str.isdigit()` is true for characters such as
  `²` that `\d` does not match, so a missing match advances one character and
  keeps the previous token spelling.
- **A plain string literal uses `str.find`.** When the dialect has no backslash
  escapes and the literal contains no `''`, the value is
  `sql[start:close]`. A doubled quote falls back to the existing loop so `a''b`
  still becomes `a'b`.
- **Dialect flags are hoisted.** `hash_comments`, `question_params`,
  `identifier_quotes`, `backslash_escapes`, and the three
  `supports_named_parameter()` answers are read once per statement instead of
  per character, and the keyword set is a local.

`Parser.peek()` and `Parser.match()`:

- `peek()` dropped the `min()` call per token read (492,552 reads on this
  workload).
- `match()` compares `token.value` before falling back to a case-folded
  comparison, and advances `self.index` directly instead of calling
  `advance()` (168,288 calls).

Nothing else in the parser changed; `parse_expression`, `parse_primary`, and
`_bare_literal` from T277 are untouched.

## Measurements

`python -m experiments.sql_bulk_insert --rows 12000 --chunk 1000`, SQLite
dialect, best of 3, same host:

| Query | T277 | T278 | Change | Pre-T277 baseline |
| --- | ---: | ---: | ---: | ---: |
| `parse_only`, 12 statements | 336.662 ms | 227.395 ms | 1.48x | 473.968 ms |
| bulk `INSERT`, 12,000 rows | 694.007 ms | 594.220 ms | 1.17x | 860.653 ms |
| 1,000 single-row inserts | 1,316.546 ms | 1,231.878 ms | 1.07x | 1,380.206 ms |
| `WHERE id IN (1,000 keys)` | 5.863 ms | 5.993 ms | flat | 41,993 ms |

Tokenizer only, over the same twelve statements: 193.426 -> 113.502 ms (1.70x),
measured directly with `tokenize()` in the same process. Parsing those
statements end to end: 331.137 -> 239.374 ms (1.38x) on the same measurement.

The `IN` row is unchanged because T277 removed that scan; the remaining 6 ms is
`get_many()` over 1,000 keys plus row building.

## Correctness

The change is behavior-preserving by construction: every fast path produces the
same `Token` stream, and the dialect gates that decide which branch runs are
unchanged. Verification:

- `tests/test_sql_tokenizer.py` (24) pins the stream for operators, punctuation,
  numbers, strings, quoted identifiers, comments, parameters, keyword folding,
  and the three dialect differences, plus the `unexpected character` error, a
  deadline-guarded test that an unconsumed character never spins, `peek()`
  clamping, and `match()` case rules.
- Full Python suite: 1,861 passed, 28 skipped.
- Corpora: PostgreSQL 88/88, MySQL 88/88, SQLite 56/56; shared conformance
  15/15 per dialect.
- `python scripts/check_docs.py`: 280 files, 0 missing.

## Not done

- The dispatch chain is still a sequence of character comparisons; a single
  master regex per statement would be faster but changes the tokenizer's
  structure, so it is a separate task with its own differential test.
- `_bare_literal` calls `parse_primary()` through the full primary ladder; a
  direct `Literal` construction would save another branch per literal.

## Reproduce

```bash
python -m experiments.sql_bulk_insert --rows 12000 --chunk 1000 --out labs/data/sql_bulk_insert_t278.json
python -m pytest tests/test_sql_tokenizer.py -q
python -m experiments.sql_corpus
python -m experiments.sql_corpus --dialect mysql
python -m experiments.sql_corpus --dialect sqlite
python -m experiments.sql_conformance
```
