# PRD - SQL lanes: one dialect surface, several execution engines

**Version:** 0.1 draft
**Status:** proposed
**Owner:** main thread
**Updated:** 2026-12-20
**Related:** [PRD_COMPATIBILITY.md](PRD_COMPATIBILITY.md),
[PRD_CONNECTORS.md](PRD_CONNECTORS.md), [PRD_ENGINE.md](PRD_ENGINE.md),
[../docs/SQL.md](../docs/SQL.md), [TASKS.md](TASKS.md),
[reports/T405_SQL_DIALECT_FIELDS.md](reports/T405_SQL_DIALECT_FIELDS.md),
[reports/T406_SQL_CORPUS_LANES.md](reports/T406_SQL_CORPUS_LANES.md)

## Agent brief

- **Build:** a dialect surface that a second execution engine can obey without
  forking semantics, and the machinery that makes divergence impossible to
  merge.
- **Start here:** SL1, the allowlist coverage sweep. It is the only task on this
  list that finds unknown bugs.
- **Do not:** add a second parser or planner; make Rust a requirement for a
  normal install; change a dialect's answer for speed; ship a feature in one
  engine lane only.
- **Done when:** every dialect decision another engine must honour is a
  `Dialect` field or an adapter hook; no allowlisted function answers `42883`;
  the corpus carries `semantics`/`execution` tags; a shadow run over the
  `semantics` cases passes with identical rows, columns, and error codes.
- **Blocked by:** nothing for SL1-SL3. SL4 and SL5 need a decision to build a
  second engine; they are wasted work before that decision.
- **Read next:** `docs/SQL.md` sections "Dialect adapters" and "Compatibility
  corpus"; `tests/test_sql_dialect_census.py`; `mycelium/store/native.py` for the
  `auto|off|on|shadow` precedent this PRD copies.

## Problem

SQL in this repository is one surface with three dialect behaviours and one
execution engine. Two facts from the T404-T406 work show where that breaks down:

- `greatest` and `least` were in the PostgreSQL and MySQL function allowlists,
  so the engine accepted the syntax and then answered `function does not exist`.
  A claimed feature returning the wrong error is a class, not an incident: any
  allowlisted name the evaluator does not implement behaves the same way.
- Semantic decisions lived as branches. `self.dialect.name` appeared 40 times in
  `executor.py` and 40 times in `parser.py`. A branch cannot be shared by two
  engines, so every one of those is a line that a second lane copies and then
  drifts from.

The project has already solved this shape twice and has the evidence: the native
codec lane runs `MYCELIUM_NATIVE=auto|off|on|shadow` behind one Python API and
found a real parity bug in shadow mode (T124); three codec implementations
(Python, JavaScript, Rust) coexist because golden vectors and
`tests/test_format_freeze.py` pin the bytes.

## Goals

| Goal | Observable outcome |
| --- | --- |
| G1 | No allowlisted function answers `42883`; every claimed name evaluates for at least one documented argument shape. |
| G2 | Dialect decisions that another engine must honour are `Dialect` fields or adapter hooks, held by an exact-count ratchet. |
| G3 | Corpus cases declare `semantics` or `execution`, and a runner can require parity on the first set alone. |
| G4 | The boundary a second engine would replace is two named functions, not a file. |
| G5 | A second engine consumes the existing plan; the project never gains a second grammar. |

## Non-goals

These are the likely wrong turns, in order of temptation:

- **Moving SQL into Rust now.** There is better-paying work in the Python lane.
  PRD_ENGINE Phase 4 stays deferred.
- **A Rust toolchain requirement for normal installs.** Already on the index
  no-go list. An accelerator is optional and `auto` degrades to Python.
- **Two packages or two feature sets.** A dialect feature that exists in only
  one lane makes the pure-Python install a lie. One API, one semantics, speed as
  the only difference.
- **A second parser, planner, or catalog.** They would consume the same plan
  object or they would not exist.
- **Re-implementing SQLite's file format** or any storage change in the name of
  engine parity.
- **Per-engine dialect answers.** Performance may change the plan; it may never
  change the rows.
- **Wire-layer forks.** `pgwire`, MySQL wire, and D1 call `Engine.execute`; they
  do not learn about engines.

## Scope

First slice: SL1-SL3, all inside the Python lane, all cheap, all reversible.

Later, and gated on a decision: SL4 (the seam) and SL5 (shadow plus a CI
matrix). The boundary of this PRD is the SQL surface; the codec and store lanes
have their own contracts.

## Design

### Two kinds of lane, opposite tactics

| Lane kind | Example | Duplication is | Correct tactic |
| --- | --- | --- | --- |
| Compatibility | PostgreSQL vs MySQL vs SQLite | Desired, and must be visible | Keep behaviours in `Dialect` fields so they are named and tested, never shared by accident |
| Execution | Python executor vs a future native executor | Acceptable, under an oracle | Share the semantics table and the parser; duplicate only the row work |

Multiplying them (three dialects x two engines) is only survivable if semantics
are shared data and execution is the duplicated part.

### Three layers

| Layer | Lives today | May it duplicate? |
| --- | --- | --- |
| Semantics: names, null rules, collation, ordering, error codes | `dialect.py`, `SqlAdapter` hooks | Never |
| Execution: row loop, expression evaluation, join algorithms | `executor.py` | Yes, behind a differential harness |
| Contract: wire protocols, corpus expectations | `pgwire`, `mysql_wire`, D1/HTTP, `sql/corpus/*` | No; must stay engine-agnostic |

### Fields, not branches

A rule that two lanes must agree on becomes a `Dialect` field. T405 added
`length_counts_bytes`, `greatest_nulls`, `ceil_floor_returns_integer`,
`concat_nulls_propagate`, `pipe_operator`, and `pipe_requires_text`, and took the
executor from 40 name-sites to 33. `tests/test_sql_dialect_census.py` holds the
count exactly: lowering it is a win, raising it is a reviewed decision.

Behaviour that may legitimately differ per engine — join order, chunk sizes,
scan shape — stays a branch and is documented as such.

### Corpus tags as the parity contract

A case is `semantics` (default) unless it says otherwise. `execution` marks a
case that pins a plan or scan shape, and today that is the eight `EXPLAIN` cases.
A parity runner therefore has an exact target: run every `semantics` case against
each engine and compare rows, columns, error codes, and messages. An `execution`
case may differ.

### The seam a second engine would carry

```
parse(sql) -> plan            # one grammar, one planner, shared
execute(plan) -> rows         # the only part a second engine replaces
```

`expr -> value` is the second boundary inside it. Carving those two functions is
SL4. Building them before an engine exists is speculative; building them after
means carving a 17,900-line file under pressure.

### Selection and shadow

Mirror the codec lane: `MYCELIUM_SQL_ENGINE=auto|python|native`, with `auto`
falling back to Python and `shadow` running both and comparing. Shadow mode is
what turns "two sets of code" into a tested equivalence, and it is the mechanism
that makes divergence impossible to merge rather than merely discouraged.

## Work breakdown

| ID | Task | Depends on | Evidence |
| --- | --- | --- | --- |
| SL1 | Allowlist coverage sweep: every name in `Dialect.functions` evaluates for at least one argument shape, and skip-lists are explicit | - | new test; report lists every gap and fix |
| SL2 | Ratchet batch 2: numeric rules and string-aggregate capability checks become fields | SL1 | census count falls from 33; corpora unchanged |
| SL3 | Parser dialect fields: `RETURNING`, keyword and function tables, parameter style | SL2 | parser budget falls from 40; corpora unchanged |
| SL4 | Execution seam: `plan -> rows` and `expr -> value` named, typed, and unit-tested | engine decision | no behaviour change; full suite green |
| SL5 | Shadow engine lane plus a CI matrix over `semantics` cases | SL4 | parity receipt; no divergence on the corpus |
| SL6 | MySQL `INTERVAL` grammar and `DATE_ADD`/`DATE_SUB` (done, T413) | SL1 | `tests/test_sql_interval.py`; corpus case |
| SL7 | MySQL JSON mutators on a shared path walker (done, T415) | SL1 | `tests/test_sql_json_mutators.py`; MySQL gap set empty |
| SL8 | PostgreSQL scalar and array completeness (T416, in progress): `TO_DATE`, `AGE`, `POSITION`, `ARRAY[...]`, `ARRAY_AGG`, `STRING_TO_ARRAY`, `ARRAY_LENGTH`, `ARRAY_TO_JSON` are in; `INTERVAL` literals, date arithmetic, typed literals, `::` casts, and array casts are in (T417/T418); `ROW_TO_JSON` remains (it needs a row value), while `GENERATE_SERIES` already works in `FROM` and only the target-list call shape is open | SL7 | corpus per function; PostgreSQL gap set empty |

| SL9 | Row values and set-returning completion (T419, design): `ROW(...)`, field access, row comparison, `ROW_TO_JSON`, the comma join with a table function, `json_each`, and target-list SRFs. Contract: `labs/PRD_SQL_ROW_VALUES.md` | SL8 | corpus case per phase; format freeze untouched; a row value cannot be stored |
| SL10 | Lane follow-ups named by SL9's open questions (`json_build_object`/`json_agg`, `LATERAL`, `ROWS FROM`) | SL9 design accepted | decision recorded before code |
| SL11 | Grammar follow-ups after SL9h (T441-SQL-HB1TX .. T446-SQL-VM51H, done): named `WINDOW` clause, `GROUPING SETS`/`ROLLUP`/`CUBE` with `GROUPING()`, `SELECT` locking clauses, `CREATE TEMPORARY TABLE`, `DEFAULT` inside `INSERT ... VALUES`, and `VALUES` as an expression (`SELECT (VALUES (1))`, row `IN (VALUES ...)`). Contract: [PRD_SQL_ROW_VALUES.md](./PRD_SQL_ROW_VALUES.md) SL9i for the `VALUES` item | SL9h | corpus case per feature in all three dialects; `tests/test_sql_named_windows.py`, `test_sql_grouping_sets.py`, `test_sql_locking_clause.py`, `test_sql_temporary_table.py`, `test_sql_insert_default.py`, `test_sql_values_subquery.py`; report `labs/reports/T441_SQL_GRAMMAR_COMPLETION.md` |

SL1 is done (T407): the sweep found no allowlisted-but-undefined name, so the
T404 class is closed and held closed by a test. It also named the reverse gap,
client functions that are absent, and those are recorded in
`DOCUMENTED_MISSING` plus the follow-up task T412, which is now also done (T412 fills the
callable gaps, T413 adds the `INTERVAL` grammar). SL2 is next.

SL7 closes the MySQL gap list. SL8 is the PostgreSQL counterpart and is the
larger job, because the array family is a type change rather than a function:

- `ARRAY[1, 2]` and `'{1,2}'::text[]` produce a value the engine has no type for
  today. The plan is Python lists as the array value, with `ARRAY[...]` in the
  expression grammar and one element type per array.
- `STRING_TO_ARRAY`, `ARRAY_LENGTH`, `ARRAY_TO_JSON`, and `ROW_TO_JSON` read or
  convert those values.
- `ARRAY_AGG` is an aggregate and must join the existing aggregate path, which
  means the string-aggregate machinery (`DISTINCT`, `ORDER BY`, `FILTER`) is
  the model to follow, not a new mechanism.
- `GENERATE_SERIES` and `POSITION` are the odd two: `POSITION(x IN y)` needs the
  same parser special case as `EXTRACT`, and `GENERATE_SERIES` is set-returning
  in the FROM clause, which is out of scope until a second slice decides how
  set-returning functions become rows.

## Acceptance evidence

```bash
python -m pytest tests/test_sql_dialect_census.py -q
python -m pytest tests/test_sql_function_coverage.py -q     # SL1
python -m experiments.sql_corpus --dialect postgres|mysql|sqlite
python -m experiments.sql_conformance
MYCELIUM_SQL_ENGINE=shadow python -m experiments.sql_conformance   # SL5
```

Done means: the four corpora commands stay green, the census counts only fall,
the coverage test names every exception explicitly, and a shadow run is green on
each `semantics` case.

## Risks

| Risk | Mitigation |
| --- | --- |
| A second engine drifts from the field table | Shadow mode in CI, not on demand |
| Field-ification becomes churn with no payoff | Convert only rules a second lane must obey; execution shape stays a branch |
| The ratchet is edited casually | Exact counts, so raising one shows up in the diff with a reason |
| An `execution` tag hides a real bug | A test requires an `execution` case to contain an `EXPLAIN` step |
| Duplicating the grammar | SL4 shares the plan; a second parser is a no-go |
| Speed work changes answers | Each conformance/corpus comparison is exact; rebuild-from-commit is a non-goal |

## Open questions

| Question | Owner | Blocks |
| --- | --- | --- |
| Is the second engine Rust (PyO3, like the codec) or a C extension? | main thread | SL4, SL5 |
| Does `EXPLAIN` text need a per-engine `execution` corpus, or is a shape check enough? | main thread | SL5 |
| Should the shadow run cover the wire doors (`pgwire`, MySQL wire, D1) or only the engine? | main thread | SL5 scope |

## Handoff

- **What changed:** T405 moved six semantic rules into `Dialect` fields and added
  the census ratchet; T406 added corpus `semantics`/`execution` tags and receipt
  counts. Both merged; `staging` and `main` agree.
- **Next unblocked task:** SL1. It finds bugs of the T404 class without waiting
  for a report.
- **Do not touch:** `executor.py`'s join and aggregate internals, the wire
  servers, or `pyproject.toml` without a task; do not add a second parser.
- **Docs to update before stopping:** `docs/SQL.md` (dialect adapters,
  compatibility corpus), `labs/TASKS.md`, `AGENTS.md`, and this PRD's work
  breakdown.
