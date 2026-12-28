---
permalink: sql-errors
layout: default
title: "SQL error codes"
description: "SQLSTATE codes, MySQL wire error numbers, HTTP status mappings, and failure behavior for the Mycelium SQL engine and connectors."
---

# SQL error codes

`SQLError` carries a message and a SQLSTATE code; `SQLSyntaxError` is a `SQLError` with default code `42601`. The parser rejects unknown syntax instead of guessing, and unknown tables, columns, functions, and codecs fail closed. `SQLError` defaults to `42000` when a call site gives no more specific code. The MySQL wire door maps shared SQLSTATEs to MySQL error numbers, and the HTTP API maps authorization, timeout, admission, and internal failures to HTTP status plus a code.

## SQLSTATE codes

| Code | Meaning | Typical cause |
| --- | --- | --- |
| `02000` | no data | HTTP record lookup misses a key (`404`). |
| `08003` | connection does not exist | Operation on a closed embedded SQL session. |
| `08P01` | protocol violation | Unsupported or malformed PostgreSQL frontend message, invalid message length, or unknown parameter/result format code. |
| `08S01` | communication link failure | MySQL packet exceeds 16 MiB, truncated length-encoded integer, or a `CLIENT_SSL` request refused by the MySQL door. |
| `0A000` | feature not supported | Read-only or attached table writes, attached writes in a transaction, DDL in a transaction, read-only PRAGMA setters, unsupported views/triggers on attached schemas, `FETCH ... WITH TIES`, SRF placement or window use, and dialect-unsupported forms. |
| `21000` | cardinality violation | Scalar subquery or `VALUES` expression returns more than one row. |
| `22000` | data exception | Vector parameter has wrong dimensions or is non-finite, or vector distance operands differ in dimension. |
| `22003` | numeric value out of range | Non-finite JSON conversion, numeric overflow, percentile fraction outside `[0, 1]`, or MySQL power overflow. |
| `22004` | null value not allowed | `NULL` object key in JSON construction or row JSON. |
| `22007` | invalid datetime format | Invalid timestamp/date/time input, malformed temporal formatting, or invalid `SUBSTRING_INDEX` count. |
| `22011` | substring error | Negative substring length on PostgreSQL. |
| `22012` | division by zero | Division by zero on PostgreSQL. |
| `2201F` | invalid argument for power function | Square root of a negative number or invalid `power` argument. |
| `22023` | invalid parameter value | Zero `generate_series` step, invalid JSON path or nesting depth, reserved table-separator key, invalid DDL batch, invalid numeric input, or bounds/limits that fail closed. |
| `22025` | invalid escape sequence | `ESCAPE` is not one character or a PostgreSQL `LIKE` pattern ends with the escape character. |
| `22032` | invalid JSON text | Malformed JSON document in a JSON function. |
| `22P02` | invalid text representation | Vector parameter is not a list or JSON array, or malformed array literal. |
| `23502` | not null violation | Missing primary-key component, `INSERT` missing a key value, or `UPDATE` assigning `NULL` to a `NOT NULL` column. |
| `23503` | foreign key violation | Child row references a missing parent primary key, or `ON DELETE RESTRICT` blocks a parent delete. |
| `23505` | unique violation | Duplicate single or composite primary key or unique key. |
| `25001` | active SQL transaction | `BEGIN` while a transaction is already open. |
| `25006` | read only SQL transaction | Write, DDL, PRAGMA setter, or portable-snapshot write on a read-only server, transaction, or catalog (`--read-only`, `--portable`). |
| `25P01` | no active SQL transaction | `SAVEPOINT` outside a transaction block. |
| `25P02` | in failed SQL transaction | Statement issued after an error aborted the transaction, until `ROLLBACK` or `ROLLBACK TO SAVEPOINT`. |
| `26000` | invalid SQL statement name | Prepared statement or named statement does not exist. |
| `2BP01` | dependent objects still exist | Dropping the primary-key index or primary-key column. |
| `34000` | invalid cursor name | Portal does not exist. |
| `3B001` | invalid savepoint specification | `ROLLBACK TO` or `RELEASE` names a missing savepoint. |
| `42000` | syntax error or access rule violation | Default `SQLError` code; wildcards in a JSON mutator path. |
| `42501` | insufficient privilege | Read-only HTTP request rejected by the HTTP API with `403`. |
| `42601` | syntax error | Parser rejection, unsupported grammar, dialect-unsupported clause, bad trigger/DDL shape, or a row-assignment source that is not a row. |
| `42701` | duplicate column | Duplicate column definition or duplicate index column. |
| `42702` | ambiguous column | Duplicate column name across joined relations, duplicate same-name functions in `ROWS FROM`, or ambiguous index name. |
| `42703` | undefined column | Unknown column, unknown field, or undeclared payload field. |
| `42704` | undefined object | Unknown PostgreSQL or MySQL system variable. |
| `42710` | duplicate object | Duplicate named window. |
| `42712` | duplicate alias | A CTE name is declared more than once in `WITH`. |
| `42803` | grouping error | Non-aggregate column missing from `GROUP BY`, `GROUPING()` argument not grouped, column direct argument to an ordered-set aggregate, or SRF inside an aggregate argument. |
| `42804` | datatype mismatch | Row value used as a key/column/type, scalar or composite mismatch, array subscript not an integer, or PostgreSQL/MySQL coercion mismatch. |
| `42809` | wrong object type | Field access on a scalar, `WITHIN GROUP` on another aggregate, or object-type mismatch. |
| `42883` | undefined function | Unknown function for the dialect, missing `WITHIN GROUP`, bad ordered-set ordering expressions, or PostgreSQL-only function called on MySQL/SQLite. |
| `42P01` | undefined table | Missing relation or unknown table alias expansion. |
| `42P02` | undefined parameter | Positional parameter needs a parameter list. |
| `42P07` | duplicate table | `CREATE TABLE` target already exists. |
| `42P10` | invalid column reference | Derived-table or CTE column-count mismatch, `VALUES` positional order past row width, too many alias columns, or invalid grouping reference. |
| `42P19` | invalid recursion | Recursive CTE reference outside the recursive term or a recursive CTE without one `UNION`/`UNION ALL`. |
| `42P20` | windowerror | Window function outside a SELECT list or `ORDER BY`, unknown/forward/self window name, or a named window overriding a base clause. |
| `53300` | too many connections | HTTP admission control rejects excess concurrent requests (`503` with `Retry-After: 1`). |
| `54000` | program limit exceeded | Join, row, result, string, JSON-path, series, or `UPDATE ... FROM`/`DELETE ... USING` pair limit; also a result cap on table functions. |
| `54001` | statement too complex | Regular expression complexity/backtracking, statement nesting or trigger recursion limit. |
| `57014` | query canceled | HTTP request body read timed out (`408`). |
| `58030` | io error | Database path cannot be opened. |
| `XX000` | internal error | Unhandled HTTP API failure (`500`, exception type and message). |

## MySQL wire error numbers

`MYSQL_ERROR_CODES` maps shared SQLSTATEs to MySQL error numbers on the MySQL wire. The default is `1105` when no mapping applies.

| SQLSTATE | MySQL error |
| --- | --- |
| `42601` | `1064` |
| `42703` | `1054` |
| `42P01` | `1146` |
| `42P02` | `1064` |
| `23505` | `1062` |
| `42883` | `1305` |
| `42704` | `1193` |
| `0A000` | `1235` |
| `25006` | `1290` (`ER_OPTION_PREVENTS_STATEMENT`) |
| `25P02` | `1105` |
| `22023` | `1366` |
| `54000` | `1105` |

A portable snapshot read-only refusal maps to `1290` (`ER_OPTION_PREVENTS_STATEMENT`), not `1105`. The MySQL door also reports MySQL error numbers for packet/protocol failures under `08S01`.

## HTTP mappings

The JSON HTTP API and D1 endpoints report the SQLSTATE alongside the HTTP status: read-only writes return `403` with `42501`; a timed-out request body returns `408` with `57014`; admission refusal returns `503` with `53300` and `Retry-After: 1`; an unhandled error returns `500` with `XX000`; and a missing record lookup returns `404` with `02000`. `GET /rest/v1/{table}` uses the PostgREST error envelope; the D1 endpoints use the D1 envelope. See [SQL dialects and wire servers](/mycelium/sql-dialects) and the [JSON HTTP API](/mycelium/http-api) page for the protocol details.
