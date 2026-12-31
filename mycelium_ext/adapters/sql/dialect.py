"""SQL dialect capabilities shared by the parser, executor, and wire doors.

The engine keeps one logical plan and one storage format. A dialect changes
only what a client may send and how a wire door presents the shared result:
identifier quoting, escapes, comments, parameter markers, statement forms,
function names, catalog surfaces, and error-code mapping.
"""

from __future__ import annotations

from dataclasses import dataclass, field


POSTGRES_FUNCTIONS = frozenset(
    {
        "version",
        "pg_version",
        "current_schema",
        "current_database",
        "current_setting",
        "set_config",
        "pg_backend_pid",
        "pg_postmaster_start_time",
        "pg_is_in_recovery",
        "pg_get_userbyid",
        "pg_table_is_visible",
        "format_type",
        "has_table_privilege",
        "current_schemas",
        "vector_distance",
        "now",
        "current_date",
        "current_time",
        "current_timestamp",
        "localtime",
        "localtimestamp",
        "date_trunc",
        "extract",
        "date_part",
        "format",
        "split_part",
        "regexp_replace",
        "translate",
        "initcap",
        "md5",
        "to_hex",
        "encode",
        "decode",
        "quote_ident",
        "quote_literal",
        "lower",
        "upper",
        "length",
        "coalesce",
        "concat",
        "concat_ws",
        "nullif",
        "string_agg",
        "abs",
        "ceil",
        "ceiling",
        "floor",
        "round",
        "sqrt",
        "power",
        "pow",
        "mod",
        "sign",
        "greatest",
        "least",
        "substr",
        "substring",
        "left",
        "right",
        "lpad",
        "rpad",
        "repeat",
        "reverse",
        "char_length",
        "character_length",
        "octet_length",
        "trim",
        "btrim",
        "ltrim",
        "rtrim",
        "replace",
        "strpos",
        "json_extract_path",
        "json_extract_path_text",
        "jsonb_extract_path",
        "jsonb_extract_path_text",
        "to_char",
        "array",
        "interval",
        "to_date",
        "age",
        "string_to_array",
        "array_length",
        "array_to_json",
        "array_agg",
        "to_timestamp",
        "pg_typeof",
        "gen_random_uuid",
        "clock_timestamp",
        "jsonb_typeof",
        "jsonb_array_length",
        "jsonb_valid",
        "json_build_object",
        "jsonb_build_object",
        "json_build_array",
        "jsonb_build_array",
        "row_to_json",
        "to_json",
        "to_jsonb",
        "json_agg",
        "jsonb_agg",
        "json_object",
        "jsonb_object",
        "json_to_record",
        "jsonb_to_record",
        "json_to_recordset",
        "jsonb_to_recordset",
    }
)

MYSQL_FUNCTIONS = frozenset(
    {
        "date_add",
        "date_sub",
        "adddate",
        "subdate",
        "date_format",
        "datediff",
        "str_to_date",
        "timestampdiff",
        "unix_timestamp",
        "from_unixtime",
        "substring_index",
        "find_in_set",
        "isnull",
        "truncate",
        "bit_length",
        "bin",
        "conv",
        "dayofweek",
        "dayofyear",
        "last_day",
        "year",
        "month",
        "day",
        "dayofmonth",
        "hour",
        "minute",
        "second",
        "version",
        "current_database",
        "database",
        "user",
        "current_user",
        "connection_id",
        "vector_distance",
        "now",
        "current_date",
        "current_time",
        "current_timestamp",
        "curdate",
        "curtime",
        "sysdate",
        "extract",
        "format",
        "printf",
        "regexp_replace",
        "md5",
        "sha1",
        "sha2",
        "hex",
        "unhex",
        "to_base64",
        "from_base64",
        "quote",
        "locate",
        "field",
        "elt",
        "lower",
        "upper",
        "length",
        "coalesce",
        "concat",
        "concat_ws",
        "ifnull",
        "nullif",
        "group_concat",
        "if",
        "abs",
        "ceil",
        "ceiling",
        "floor",
        "round",
        "sqrt",
        "power",
        "pow",
        "mod",
        "sign",
        "greatest",
        "least",
        "substr",
        "substring",
        "left",
        "right",
        "lpad",
        "rpad",
        "repeat",
        "reverse",
        "space",
        "ascii",
        "char",
        "char_length",
        "character_length",
        "octet_length",
        "trim",
        "ltrim",
        "rtrim",
        "replace",
        "instr",
        "json_extract",
        "json_set",
        "json_remove",
        "json_keys",
        "json_unquote",
        "json_type",
        "json_valid",
        "json_array_length",
        "json_length",
        "json_object",
        "json_array",
    }
)

SQLITE_FUNCTIONS = frozenset(
    {
        "typeof",
        "sqlite_version",
        "last_insert_rowid",
        "changes",
        "vector_distance",
        "date",
        "time",
        "datetime",
        "julianday",
        "unixepoch",
        "strftime",
        "printf",
        "format",
        "unicode",
        "char",
        "hex",
        "unhex",
        "quote",
        "zeroblob",
        "iif",
        "likely",
        "unlikely",
        "current_date",
        "current_time",
        "current_timestamp",
        "lower",
        "upper",
        "length",
        "coalesce",
        "concat",
        "concat_ws",
        "ifnull",
        "nullif",
        "group_concat",
        "abs",
        "ceil",
        "ceiling",
        "floor",
        "round",
        "sqrt",
        "power",
        "pow",
        "mod",
        "sign",
        "substr",
        "substring",
        "octet_length",
        "trim",
        "ltrim",
        "rtrim",
        "replace",
        "instr",
        "json_extract",
        "json_type",
        "json_valid",
        "json_array_length",
        "json_quote",
        "json_object",
        "json_array",
        "json_group_array",
        "json_group_object",
    }
)

MYSQL_ERROR_CODES = (
    ("42601", 1064),
    ("42703", 1054),
    ("42P01", 1146),
    ("42P02", 1064),
    ("23505", 1062),
    ("42883", 1305),
    ("42704", 1193),
    ("0A000", 1235),
    # ER_OPTION_PREVENTS_STATEMENT: the server runs with --read-only.
    ("25006", 1290),
    ("25P02", 1105),
    ("22023", 1366),
    ("54000", 1105),
)


@dataclass(frozen=True)
class Dialect:
    name: str
    identifier_quotes: tuple[str, ...] = ('"',)
    backslash_escapes: bool = False
    hash_comments: bool = False
    like_case_insensitive: bool = False
    like_default_escape: str | None = None
    like_trailing_escape_error: bool = False
    nulls_first: bool = False
    question_params: bool = False
    limit_offset_comma: bool = False
    show_tables: bool = False
    returning: bool = True
    identifier_case: str = "lower"
    functions: frozenset[str] = field(default_factory=lambda: POSTGRES_FUNCTIONS)
    # Semantic rules as fields, so a second execution lane reads the decision
    # instead of restating it as its own branch.
    length_counts_bytes: bool = False
    greatest_nulls: str = "ignore"
    ceil_floor_returns_integer: bool = False
    concat_nulls_propagate: bool = False
    pipe_operator: str = "concat"
    pipe_requires_text: bool = False
    # A set-returning function may expand a SELECT list into more rows. FROM
    # table functions are shared grammar; this is the target-list form.
    select_srf: bool = False
    # `ROWS FROM (...)` is PostgreSQL's lockstep multi-function FROM form.
    rows_from: bool = False
    # `x op ANY (array)` / `x op ALL (array)`, including `SOME`.
    any_all: bool = False
    # A subquery that returns more than one column is a row value, so
    # `(a, b) = (SELECT x, y ...)` compares whole rows. PostgreSQL only: MySQL
    # and SQLite answer `42601` for the shape.
    row_subquery: bool = False
    # `UPDATE t SET (a, b) = <row>` assigns several columns from one row value.
    # PostgreSQL only: MySQL and SQLite answer `42601` for the shape.
    row_assignment: bool = False
    # `LIMIT ALL` means no limit. PostgreSQL only: MySQL and SQLite answer
    # `42601` for the shape.
    limit_all: bool = False
    # The SQL-standard paging clauses `OFFSET n ROWS` and
    # `FETCH FIRST|NEXT [n] ROW|ROWS ONLY`. PostgreSQL only.
    fetch_clause: bool = False
    # Ordered-set aggregates: `percentile_cont`, `percentile_disc`, and `mode`
    # take their input through `WITHIN GROUP (ORDER BY ...)`. PostgreSQL only:
    # MySQL and SQLite answer `42601` for the shape.
    within_group: bool = False
    # `json_object` takes its pairs as one alternating array or two parallel
    # arrays on PostgreSQL; MySQL and SQLite take variadic key/value arguments.
    json_object_form: str = "variadic"
    # A `VALUES` row is written bare `(1, 2)` or, in MySQL 8.0.19+, `ROW(1, 2)`,
    # and the generated column names differ (`column1` vs `column_0`).
    values_rows: str = "bare"
    values_columns: str = "column{}"
    # PostgreSQL and SQLite number the generated names from 1; MySQL numbers
    # them from 0 (`column_0`).
    values_column_base: int = 1
    catalog_views: tuple[str, ...] = ("pg_catalog", "information_schema")
    error_map: tuple[tuple[str, int], ...] = ()

    def supports_function(self, name: str) -> bool:
        return name.lower() in self.functions

    def error_code(self, sqlstate: str, default: int = 1105) -> int:
        for code, value in self.error_map:
            if code == sqlstate:
                return value
        return default


# `INTERVAL '2' DAY` takes a unit keyword; the parser only consumes one of
# these, so a following `AS` or `FROM` is never mistaken for a qualifier.
INTERVAL_UNITS = frozenset(
    {
        "year", "years", "yr", "yrs", "y",
        "mon", "mons", "month", "months",
        "week", "weeks",
        "day", "days", "d",
        "hour", "hours", "hr", "hrs", "h",
        "min", "mins", "minute", "minutes", "m",
        "sec", "secs", "second", "seconds", "s",
    }
)

POSTGRES = Dialect(
    "postgres",
    like_default_escape="\\",
    like_trailing_escape_error=True,
    pipe_requires_text=True,
    select_srf=True,
    rows_from=True,
    any_all=True,
    row_subquery=True,
    row_assignment=True,
    limit_all=True,
    fetch_clause=True,
    within_group=True,
    json_object_form="array",
)
MYSQL = Dialect(
    "mysql",
    identifier_quotes=("`", '"'),
    length_counts_bytes=True,
    greatest_nulls="propagate",
    ceil_floor_returns_integer=True,
    concat_nulls_propagate=True,
    pipe_operator="or",
    backslash_escapes=True,
    hash_comments=True,
    like_case_insensitive=True,
    like_default_escape="\\",
    nulls_first=True,
    question_params=True,
    limit_offset_comma=True,
    show_tables=True,
    returning=False,
    identifier_case="preserve",
    functions=MYSQL_FUNCTIONS,
    values_rows="row",
    values_columns="column_{}",
    values_column_base=0,
    catalog_views=("information_schema",),
    error_map=MYSQL_ERROR_CODES,
)

SQLITE = Dialect(
    "sqlite",
    identifier_quotes=('"', "`"),
    like_case_insensitive=True,
    nulls_first=True,
    question_params=True,
    limit_offset_comma=True,
    returning=True,
    identifier_case="preserve",
    functions=SQLITE_FUNCTIONS,
    catalog_views=("sqlite_master", "sqlite_schema"),
)

DIALECTS = {"postgres": POSTGRES, "mysql": MYSQL, "sqlite": SQLITE}
_ALIASES = {"postgresql": POSTGRES, "mariadb": MYSQL, "sqlite3": SQLITE}


def get_dialect(value: str | Dialect | None) -> Dialect:
    if isinstance(value, Dialect):
        return value
    if value is None:
        return POSTGRES
    name = str(value).strip().lower()
    dialect = DIALECTS.get(name) or _ALIASES.get(name)
    if dialect is None:
        known = ", ".join(sorted(DIALECTS))
        raise ValueError(f"unknown SQL dialect: {value!r}; expected one of {known}")
    return dialect
