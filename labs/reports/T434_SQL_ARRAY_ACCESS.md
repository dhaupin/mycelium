# T434-SQL (`arr[i]`, `ANY`/`ALL`, and `unnest(a, b)`)

The row-value PRD listed arrays as `later`: "Array types and array operators are
not in the corpus." Probing showed that gap had two halves. Array *values* already
worked (`ARRAY[...]`, `array_length`, `array_agg`, `array_to_json`, `@>`,
`'{1,2}'::int[]`, and `unnest` over a list), but nothing could *read* one: no
subscript, no `ANY`, no `||`, and `unnest` took exactly one argument. Those four
are what applications actually write.

## What ships

| form | behaviour |
| --- | --- |
| `arr[1]` | 1-based; `NULL` at 0, past either end, or on a `NULL` array |
| `arr[2][1]` | walks nested arrays left to right |
| `arr[1:2]`, `arr[:2]`, `arr[2:]`, `arr[:]` | sub-array, bounds clamped; `arr[3:1]` is `{}` |
| `x = ANY(arr)`, `x = ALL(arr)`, `SOME` | three-valued logic over the elements |
| `ARRAY[1] \|\| 2`, `0 \|\| ARRAY[1]` | array concatenation on either side |
| `unnest(a, b)` | zips arrays, padding the shorter with `NULL` |

Three-valued logic is the part worth stating precisely, because it is where a
naive implementation quietly differs from PostgreSQL: `3 = ANY(ARRAY[1, NULL])`
is `NULL`, not `FALSE`, because one comparison is unknown and none matched;
`3 = ALL(ARRAY[3, NULL])` is `NULL` for the same reason; an empty array makes
`ANY` false and `ALL` true; and a `NULL` array or a `NULL` left operand makes the
whole predicate `NULL`. `_any_all3` folds through `_compare3`, so collation,
numeric coercion, and affinity are the same as a plain `=`.

Subscripts and slices are unevaluated until the row is known, so
`WHERE scores[2] > 15` and `arr[dynamic_index]` both work. A value that is not a
list is `42804` (PostgreSQL's code for subscripting a non-array), and a
non-integral index is `42804` too.

`unnest(a, b)` needed the source-column path to know its arity without
evaluating: `_table_function_source_columns` now reports one column per argument
for `unnest`, so a derived table or CTE over it resolves. `ROWS FROM` deliberately
does *not* accept the multi-argument form (PostgreSQL does not either); it fails
closed with `42702`.

## Parser notes

A postfix `[` had to be added to `parse_unary` next to `::` and `.field`, and two
tokenizer quirks had to be handled:

1. `:` inside brackets is a slice delimiter, not a named parameter. The tokenizer
   now tracks `[`/`]` depth and emits `PUNCT ":"` inside a bracket instead of a
   `NAMED_PARAM`. `:name` outside brackets is unchanged.
2. `ANY`/`ALL` sit between a comparison operator and its parenthesised array, so
   the binary loop recognises `op ANY (expr)` and wraps the array in an `AnyAll`
   node. The node is *not* evaluated as a standalone expression: `_eval` refuses
   it, and the comparison branch unwraps it. Getting that order wrong produced
   `unsupported expression: AnyAll`, which is how the mistake was found.
`any_all` is a `Dialect` field, not a fresh `self.dialect.name == "postgres"`,
so the parser's dialect-branch ratchet stays at 48.

`ANY` over a subquery is rejected on purpose and recorded in
`unsupported.json` as `array-any-subquery` (`later`), together with
`array-lower-bounds` (`never`: arrays are JSON lists with a lower bound of 1).

## One thing I tried and backed out

`to_json_filter` returned `None` for a whole `AND` as soon as one conjunct was
untranslatable, so `WHERE tenant = 't1' AND 20 = ANY(scores)` lost the payload
index. Dropping the untranslatable conjunct is *logically* safe, since the exact
predicate still guards each row, and it worked: `EXPLAIN` went from
`where_not_pushable` to `where: {"tenant": "t1"}`, one candidate.

But six tests failed, and they were right to. The order/limit fast paths and the
aggregate counters treat an `exact` payload plan as *the* predicate: they skip the
compiled pass. A partially translated filter is exact for what it contains and
incomplete for the query, and `store.payload_plan()` has no way to say so. Doing
this properly means plumbing a "partial" bit from the planner into
`_index_counts`, `_fast_aggregates`, and the compiled page path. That is its own
task, not a rider on this one, so the change is reverted and the analysis is here
for whoever picks it up.

## Gates

PostgreSQL corpus 107/107 (`postgres-array-access`); MySQL 88/88, SQLite 56/56,
and shared conformance 15/15 unchanged, because `any_all`, `[`, and the array
branch of `||` are PostgreSQL-only. `tests/test_sql_postgres_arrays.py` is 19
tests and `tests/test_sql_table_functions.py` is 49. Unsupported manifests:
`arrays` replaced by `array-any-subquery` and `array-lower-bounds`.
