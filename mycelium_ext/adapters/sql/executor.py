"""SQL execution over a Mycelium database and catalog.

The read path supports SELECT with payload predicates, vector ordering,
LIMIT/OFFSET, aggregates, GROUP BY/HAVING, joins, derived tables, CTEs
(including bounded WITH RECURSIVE), UNION/INTERSECT/EXCEPT set operations,
window functions, and scalar/IN/EXISTS subqueries. Single-column equality and
USING joins use hash buckets; other joins use nested loops. The write path
covers INSERT ... SELECT, INSERT/UPDATE/DELETE with RETURNING and dialect
upserts, DDL for tables, indexes, read-only views, and triggers,
ALTER/TRUNCATE, transactions and savepoints, SQLite PRAGMA settings, and
SQLite ATTACH/DETACH of another Mycelium snapshot. LATERAL derived tables are
evaluated once per left row; SQLite rejects them.
"""

from __future__ import annotations

import base64
import hashlib
import heapq
import itertools
import json
import math
import numbers
import os
import re
import time
import uuid as _uuid
from collections.abc import Mapping
from dataclasses import dataclass, field, fields, replace
from datetime import date as _date, datetime as _datetime, timedelta as _timedelta, timezone as _timezone
from decimal import Decimal, ROUND_HALF_UP, localcontext
from pathlib import Path

import numpy as np

from mycelium.db import MyceliumDB
from mycelium.filters import compile_where
from .base import numeric_value, resolve_sql_adapter
from .jsonpath import (
    get_path as _json_get_path,
    keys_at as _json_keys_at,
    parse_mysql_path as _json_parse_path,
    remove_path as _json_remove_path,
    set_path as _json_set_path,
)
from .mysql import (
    add_interval as _mysql_add_interval,
    bin_string as _mysql_bin,
    bit_length as _mysql_bit_length,
    conv as _mysql_conv,
    date_format as _mysql_date_format_stamp,
    day_of_week as _mysql_day_of_week,
    day_of_year as _mysql_day_of_year,
    find_in_set as _mysql_find_in_set,
    last_day as _mysql_last_day,
    str_to_date as _mysql_str_to_date,
    substring_index as _mysql_substring_index,
    timestamp_diff as _mysql_timestamp_diff,
    truncate_number as _mysql_truncate_number,
)
from .values import JsonRaw as _JsonRaw
from .values import RowValue as _RowValue
from .postgres import (
    Interval as _Interval,
    Temporal as _Temporal,
    interval_between as _postgres_interval_between,
    age as _postgres_age,
    epoch_to_datetime as _postgres_epoch_to_datetime,
    parse_interval as _postgres_parse_interval,
    parse_temporal_text as _postgres_temporal_text,
    shift_temporal as _postgres_shift_temporal,
    to_date as _postgres_to_date,
    to_char as _postgres_to_char,
    type_name as _postgres_type_name,
)
from .errors import SQLError
from .planner import (
    SelectPlan,
    _field_and_value,
    build_select_plan,
    find_vector_order,
    range_pushdown_allowed,
    to_json_filter,
)
from mycelium.payload_index import EXTREME_UNKNOWN, ordered_extreme
from mycelium.portable import looks_portable
from mycelium.search_budget import SearchBudget
from mycelium.search_calibration import SearchCalibration
from .sqlite.affinity import (
    FAST_INTEGER,
    FAST_REAL,
    FAST_TEXT,
    INTEGER,
    INTEGER_MAX,
    INTEGER_MIN,
    NUMERIC,
    REAL,
    affinity_for,
    coercer_fast_kind,
)
from .catalog import (
    Catalog,
    Column,
    ForeignKey,
    Index,
    JOURNAL_MODES,
    PRAGMA_DEFAULTS,
    Table,
    Trigger,
    View,
)
from .types import (
    OID_BOOL,
    OID_FLOAT8,
    OID_INT4,
    OID_INT8,
    OID_JSON,
    OID_TEXT,
    TYPE_NAMES,
    TYPE_SIZES,
    type_oid,
)
from .parser import (
    KEYWORDS,
    AlterTableStatement,
    AttachStatement,
    Binary,
    CaseExpr,
    Cast,
    Collate,
    CTE,
    ColumnRef,
    CreateIndexStatement,
    CreateTableStatement,
    CreateTriggerStatement,
    CreateViewStatement,
    DefaultValue,
    TemporalDefault,
    DeleteStatement,
    DetachStatement,
    DropIndexStatement,
    DropTableStatement,
    DropTriggerStatement,
    DropViewStatement,
    Exists,
    ExplainStatement,
    Function,
    InsertStatement,
    Join,
    JsonTableColumn,
    JsonTableNested,
    JsonTableRef,
    ListExpr,
    Literal,
    Param,
    PragmaStatement,
    SavepointStatement,
    RowsFromRef,
    ArraySubscript,
    AnyAll,
    SelectItem,
    SelectStatement,
    GroupingConstruct,
    ShowStatement,
    SQLSyntaxError,
    Star,
    SubqueryExpr,
    parse,
    SubqueryRef,
    TableFunctionRef,
    TableRef,
    TransactionStatement,
    TruncateStatement,
    TupleExpr,
    RowExpr,
    FieldAccess,
    RowField,
    Unary,
    UpdateStatement,
    VariableRef,
    Window,
    literal_shape,
    rebind_literals,
    walk_literals,
)

# Single-column set-returning functions that may expand a target list (SL9d).
SRF_NAMES = frozenset(
    {
        "generate_series",
        "unnest",
        "jsonb_array_elements",
        "json_array_elements",
        "jsonb_array_elements_text",
        "json_array_elements_text",
        "jsonb_object_keys",
        "json_object_keys",
        "regexp_split_to_table",
    }
)
MULTI_COLUMN_SRF = frozenset(
    {"jsonb_each", "jsonb_each_text", "json_each", "json_each_text"}
)
# `json_to_record(...)` and `json_to_recordset(...)` return `record`, so they
# are only usable with a column definition list, and the declared type decides
# how each field is read.
JSON_RECORD_SRFS = frozenset(
    {"json_to_record", "jsonb_to_record", "json_to_recordset", "jsonb_to_recordset"}
)
RECORD_LIST_REQUIRED = (
    'a column definition list is required for functions returning "record"'
)
# kind, output OID, low bound, high bound. The engine has no decimal type, so
# `numeric` travels as float8; the OID is the one a client expects to see.
RECORD_TYPE_SPECS = {
    "smallint": ("int", OID_INT8, -32768, 32767),
    "int2": ("int", OID_INT8, -32768, 32767),
    "integer": ("int", OID_INT4, -2147483648, 2147483647),
    "int": ("int", OID_INT4, -2147483648, 2147483647),
    "int4": ("int", OID_INT4, -2147483648, 2147483647),
    "bigint": ("int", OID_INT8, None, None),
    "int8": ("int", OID_INT8, None, None),
    "real": ("float", OID_FLOAT8, None, None),
    "float4": ("float", OID_FLOAT8, None, None),
    "float": ("float", OID_FLOAT8, None, None),
    "float8": ("float", OID_FLOAT8, None, None),
    "double precision": ("float", OID_FLOAT8, None, None),
    "numeric": ("numeric", OID_FLOAT8, None, None),
    "decimal": ("numeric", OID_FLOAT8, None, None),
    "text": ("text", OID_TEXT, None, None),
    "varchar": ("text", OID_TEXT, None, None),
    "character varying": ("text", OID_TEXT, None, None),
    "char": ("text", OID_TEXT, None, None),
    "character": ("text", OID_TEXT, None, None),
    "bpchar": ("text", OID_TEXT, None, None),
    "name": ("text", OID_TEXT, None, None),
    "citext": ("text", OID_TEXT, None, None),
    "uuid": ("text", OID_TEXT, None, None),
    "boolean": ("bool", OID_BOOL, None, None),
    "bool": ("bool", OID_BOOL, None, None),
    "json": ("json", OID_JSON, None, None),
    "jsonb": ("json", OID_JSON, None, None),
    "date": ("temporal", OID_TEXT, None, None),
    "timestamp": ("temporal", OID_TEXT, None, None),
    "timestamp without time zone": ("temporal", OID_TEXT, None, None),
    "timestamp with time zone": ("temporal", OID_TEXT, None, None),
    "timestamptz": ("temporal", OID_TEXT, None, None),
    "time": ("temporal", OID_TEXT, None, None),
    "time without time zone": ("temporal", OID_TEXT, None, None),
    "time with time zone": ("temporal", OID_TEXT, None, None),
    "timetz": ("temporal", OID_TEXT, None, None),
    "interval": ("temporal", OID_TEXT, None, None),
}
_TRUE_WORDS = frozenset({"t", "true", "y", "yes", "on", "1"})
_FALSE_WORDS = frozenset({"f", "false", "n", "no", "off", "0"})
# Column names and OIDs of each table function. `generate_series` widens to
# float8 when its arguments are not all integers, so the static entry is the
# integer shape; the evaluated path overrides it from the arguments.
TABLE_FUNCTION_SCHEMA = {
    "generate_series": (("generate_series",), (OID_INT8,)),
    "unnest": (("unnest",), (OID_TEXT,)),
    "jsonb_array_elements": (("value",), (OID_JSON,)),
    "json_array_elements": (("value",), (OID_JSON,)),
    "jsonb_array_elements_text": (("value",), (OID_TEXT,)),
    "json_array_elements_text": (("value",), (OID_TEXT,)),
    "jsonb_each": (("key", "value"), (OID_TEXT, OID_JSON)),
    "json_each": (("key", "value"), (OID_TEXT, OID_JSON)),
    "jsonb_each_text": (("key", "value"), (OID_TEXT, OID_TEXT)),
    "json_each_text": (("key", "value"), (OID_TEXT, OID_TEXT)),
    "jsonb_object_keys": (("jsonb_object_keys",), (OID_TEXT,)),
    "json_object_keys": (("json_object_keys",), (OID_TEXT,)),
    "regexp_split_to_table": (("regexp_split_to_table",), (OID_TEXT,)),
}

AGGREGATES = {
    "count",
    "sum",
    "avg",
    "min",
    "max",
    "group_concat",
    "string_agg",
    "array_agg",
    "json_agg",
    "jsonb_agg",
    "json_group_array",
    "json_group_object",
    "percentile_cont",
    "percentile_disc",
    "mode",
}

# Ordered-set aggregates take their input through `WITHIN GROUP (ORDER BY ...)`
# rather than a plain argument, so they need that clause; the reverse is also
# true, and `WITHIN GROUP` on any other aggregate is a wrong-object error.
ORDERED_SET_AGGREGATES = frozenset({"percentile_cont", "percentile_disc", "mode"})

# MySQL refuses a text GROUP BY key because its collation is not the byte order
# the index sorts by, so only a non-text declared type may group there; a column
# view can also only sum, average, or compare a number.
_NUMERIC_OIDS = frozenset({OID_INT8, OID_FLOAT8})
# A radix GROUP BY over wide columns can name more groups than there are rows;
# past this the row path is cheaper than a sparse array.
_MAX_COLUMN_GROUPS = 4_000_000
_INDEX_FLOAT_TYPES = frozenset(
    {"double", "double precision", "real", "float", "numeric", "decimal"}
)
_WINDOW_PREFIX = "\x00window:"
TABLE_SEPARATOR = "\x1f"
COMPOSITE_KEY_PREFIX = "\x1e"
_MAX_TEXT_RESULT = 1_000_000
_MAX_BLOB_RESULT = 1_000_000
_MAX_REGEX_INPUT = 1_000_000
_MAX_REGEX_PATTERN = 4_096
_MAX_JSON_DEPTH = 100
_MAX_JSON_PATH_COMPONENTS = 256
_MAX_JSON_PATH_CHARS = 4_096
MAX_TABLE_FUNCTION_ROWS = 1_000_000
# Insert payloads are almost always these exact types; a single set probe per
# value skips the per-row row-value scan on the common path.
_SCALAR_PAYLOAD_TYPES = frozenset({str, int, float, bool, type(None)})
_FAST_COERCER_TYPES = (type(None), str, int, float)
_TEXT_TYPES = frozenset(
    {"text", "varchar", "char", "character", "character varying", "name"}
)


@dataclass(frozen=True)
class _Collated:
    value: object
    key: object
    like_key: object
    case_insensitive: bool
    collation: str


def _unwrap_value(value):
    return value.value if isinstance(value, _Collated) else value


def _copy_result(value):
    """Copy nested containers without changing their Python types."""
    kind = type(value)
    if kind is dict:
        return {key: _copy_result(item) for key, item in value.items()}
    if kind is list:
        return [_copy_result(item) for item in value]
    if kind is tuple:
        return tuple(_copy_result(item) for item in value)
    if isinstance(value, dict):
        return {key: _copy_result(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_copy_result(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_copy_result(item) for item in value)
    return value


def _result_value(value):
    """Unwrap a collated value and own nested containers at the result edge."""
    if isinstance(value, _Collated):
        value = value.value
    if isinstance(value, (dict, list, tuple)):
        # Rows read stored payloads without a copy; copy the nested value at
        # the result boundary so callers can never change stored state.
        return _copy_result(value)
    return value


_KEY_PYTHON_TYPES = {
    "text": str,
    "varchar": str,
    "char": str,
    "integer": int,
    "int": int,
    "bigint": int,
    "smallint": int,
}


def _declared_python_type(table, name):
    """The Python type a key column is stored as, or None when it is unsure.

    A point read may trust its storage key instead of re-evaluating the
    predicate only when the bound value's type matches the declared column
    type, because then ``key = value`` holds for the row the key names.
    """
    try:
        column = table.column(name)
    except (KeyError, TypeError):
        return None
    return _KEY_PYTHON_TYPES.get(str(getattr(column, "data_type", "")).lower())


def _payload_reader(store):
    """Return the store's internal read-only payload lookup."""
    reader = getattr(store, "_payload_ref", None)
    return reader if reader is not None else store.payload_for_key


def _payload_rows(store):
    """Iterate stored payloads without a boundary copy when supported."""
    rows = getattr(store, "_iter_payload_refs", None)
    return rows() if rows is not None else store.iter_payloads()


def _scan_ref_page(db, **kwargs):
    """Read a scan page without payload copies when the store supports it."""
    reader = getattr(db, "_scan_ref_page", None)
    if reader is not None:
        return reader(**kwargs)
    return db.scan(**kwargs)


def _get_many_refs(db, keys):
    """Read a key-probe batch without payload copies when supported."""
    reader = getattr(db, "_get_many_refs", None)
    if reader is not None:
        return reader(keys)
    return db.get_many(keys)


def _get_ref(db, key):
    """Read one point without a payload copy when supported."""
    reader = getattr(db, "_get_ref", None)
    if reader is not None:
        return reader(key)
    return db.get(key)


def _always_true(context) -> bool:
    """Stand-in predicate for a key read that already proved the match."""
    return True


def _get_vector_copy(db, key):
    """Read an owned vector copy without re-reading a stored payload."""
    if type(db) is MyceliumDB:
        reader = getattr(db.store, "_vector_ref", None)
        if reader is not None:
            return reader(key).copy()
    vector, _payload = _get_ref(db, key)
    return vector


def _search_with_budget_refs(db, vector, **kwargs):
    """Read vector search matches without payload copies when supported."""
    reader = getattr(db, "_search_with_budget_refs", None)
    if reader is not None:
        return reader(vector, **kwargs)
    return db.search_with_budget(vector, **kwargs)


@dataclass(frozen=True)
class ResultColumn:
    name: str
    oid: int = OID_TEXT
    size: int = -1


@dataclass(frozen=True)
class Result:
    columns: tuple[ResultColumn, ...]
    rows: tuple[tuple, ...]
    tag: str


@dataclass(frozen=True)
class _PointSelect:
    """A compiled single-table primary-key read.

    Every field is a pure function of the statement shape and the table, so the
    engine builds it once and replays it for each execution.
    """

    table: Table
    alias: str
    columns: tuple[ResultColumn, ...]
    getters: tuple
    where: object
    value_expression: object
    include_vectors: bool
    row_builder: object
    prefix: str
    key_python_type: type | None
    oid_memo: dict = field(default_factory=dict, compare=False, repr=False, hash=False)
    project: object | None = None


@dataclass(frozen=True)
class _PointUpdate:
    """A compiled single-row primary-key UPDATE.

    The statement shape, table, key type, and assignment plan are resolved
    once. The key value comes from the literal or bound parameter per call, and
    any shape outside the narrow subset falls back to the general UPDATE path.
    """

    table: Table
    key_name: str
    key_python_type: type
    value_expression: object
    prefix: str
    assignments: tuple
    changed_names: tuple
    excluded_names: frozenset
    required_columns: tuple
    dim: int


def _update_operand_plan(expression, table: Table, key_names: set[str]):
    """Compile a simple UPDATE assignment operand, or return None.

    Only literals, bound parameters, lowercase declared columns, arithmetic on
    those operands, and unary minus qualify. Everything else keeps the general
    expression evaluator so functions, casts, and edge cases stay exact.
    """
    if type(expression) is Literal:
        return ("literal", expression.value)
    if type(expression) is Param:
        return ("param", expression.name)
    if type(expression) is ColumnRef:
        name = expression.name
        lowered = name.lower()
        if (
            "." in lowered
            or name != lowered
            or lowered == "rowid"
            or lowered in key_names
        ):
            return None
        try:
            column = table.column(lowered)
        except KeyError:
            return None
        if column.name != lowered:
            return None
        return ("column", column.name)
    if type(expression) is Binary and expression.op in ("+", "-", "*", "/", "%"):
        left = _update_operand_plan(expression.left, table, key_names)
        if left is None:
            return None
        right = _update_operand_plan(expression.right, table, key_names)
        if right is None:
            return None
        return ("binary", expression.op, left, right)
    if type(expression) is Unary and expression.op == "-":
        operand = _update_operand_plan(expression.operand, table, key_names)
        if operand is None:
            return None
        return ("negate", operand)
    return None


@dataclass(frozen=True)
class _WhereOnly:
    """The one plan field the ordered page reads, for a compiled caller."""

    where: object


@dataclass(frozen=True)
class _OrderLimitSelect:
    """A compiled single-table ``ORDER BY`` page on one indexed column.

    Everything the page needs from the statement is resolved once: the result
    columns, the projection getters, the row builder, and the ordered index the
    walk reads. The bound values and the page position stay per call.
    """

    table: Table
    alias: str
    columns: tuple[ResultColumn, ...]
    getters: tuple
    include_vectors: bool
    row_builder: object
    field: str
    index: object
    needed: frozenset | None = None
    oid_memo: dict = field(default_factory=dict, compare=False, repr=False, hash=False)
    project: object | None = None


@dataclass(frozen=True)
class _VectorJoinPlan:
    """A join whose driving side is answered by the vector index."""

    join: Join
    table: Table
    db: object
    driving_alias: str
    driving_columns: tuple
    other_item: TableRef
    other_alias: str
    vector_order: object
    where: dict | None
    driving_conjuncts: tuple
    k: int
    needed: dict | None
    select_plan: SelectPlan

    def to_dict(self) -> dict:
        plan = self.select_plan.to_dict()
        plan["strategy"] = "vector_join"
        plan["join"] = {
            "kind": self.join.kind,
            "driving": self.driving_alias,
            "other": self.other_alias,
            "k": self.k,
        }
        return plan


_QUALIFIED_PREFIX = "\x00q:"
# Grouping-set rows carry the set's column names under this key so GROUPING()
# can report the missing-column bitmask without changing the row shape.
_GROUPING_MARK = "\x00grouping-set"
# A plain `GROUP BY a, b` keeps every column, so GROUPING() reports 0 everywhere.
_ALL_GROUPED = object()
_MISSING = object()


_AST_FIELD_CACHE: dict[type, tuple[bool, tuple[str, ...]]] = {}
_AST_SCALARS = (str, bytes, bool, int, float)


def _ast_shape(node_type: type) -> tuple[bool, tuple[str, ...]]:
    entry = _AST_FIELD_CACHE.get(node_type)
    if entry is None:
        parameters = getattr(node_type, "__dataclass_params__", None)
        if parameters is None:
            entry = (False, ())
        else:
            entry = (
                bool(parameters.frozen),
                tuple(field.name for field in fields(node_type)),
            )
        _AST_FIELD_CACHE[node_type] = entry
    return entry


def _shape_matches(statement, values) -> bool:
    """True when a parsed tree holds exactly the literals the scan found.

    The shape cache substitutes by tree order, so a shape is only cached when
    the parser's literal order and types agree with the text scan. A parser that
    folds, reorders, or drops a literal fails this and keeps the exact-text path.
    """
    found = walk_literals(statement)
    if found is None or len(found) != len(values):
        return False
    return all(
        type(found_value) is type(scan_value) and found_value == scan_value
        for found_value, scan_value in zip(found, values)
    )


def _ast_is_immutable(node) -> bool:
    """Return True when a parsed statement is deeply frozen and safe to cache.

    A 1,000-row ``INSERT`` holds 5,000 literals, so this walks an explicit
    stack and short-circuits leaves instead of recursing through generators.
    """
    stack = [node]
    while stack:
        item = stack.pop()
        if item is None or isinstance(item, _AST_SCALARS):
            continue
        if type(item) is Literal:
            value = item.value
            if value is None or isinstance(value, _AST_SCALARS):
                continue
        if isinstance(item, (list, dict, set, bytearray)):
            return False
        if isinstance(item, tuple):
            stack.extend(item)
            continue
        frozen, names = _ast_shape(type(item))
        if not frozen:
            return False
        stack.extend(getattr(item, name) for name in names)
    return True


MAX_IN_KEY_VALUES = 10_000
# A key NOT IN count adds the cost of the excluded list and reads only those
# keys, so a small list beats a scan; a list covering the table keeps the scan.
MAX_KEY_NOT_IN_VALUES = 10_000
_ORDERED_RANGE_OPS = frozenset({"$gt", "$gte", "$lt", "$lte", "$eq"})
# SQL comparison operators that reduce to one ordered bound on the ordering
# column, mapped to the payload filter spelling they stand for.
_ORDERED_SQL_OPS = {
    "=": "$eq",
    ">": "$gt",
    ">=": "$gte",
    "<": "$lt",
    "<=": "$lte",
}


def _ordered_bound_index(entries, bound, inclusive: bool) -> int:
    """Return the first entry index whose value is past ``bound``."""
    low, high = 0, len(entries)
    while low < high:
        middle = (low + high) // 2
        value = entries[middle][0]
        if value < bound or (not inclusive and value == bound):
            low = middle + 1
        else:
            high = middle
    return low


_NO_DISTINCT_VALUE = object()

# A key probe costs more per value than a scan costs per row, so a list that
# covers a large part of the table is a scan in disguise. At 12k rows the
# crossover is about rows / 3 (4,000 keys: 30.6 ms probe against 30.0 ms scan);
# 4 keeps the probe on the winning side of the noise.
MAX_KEY_PROBE_FRACTION = 4
# A prefix probe reads a range per value tuple, so a tuple costs about as much
# as scanning a dozen rows: at 36k rows the crossover is 2,600 tuples of 3,600.
MAX_KEY_PREFIX_FRACTION = 16
# A LIKE range has no key structure to bound its width, so a pattern that
# covers most of the table keeps the scan: at full coverage the probe's paging
# costs more than the scan, and the crossover is around two thirds.
MAX_KEY_LIKE_COVERAGE = 2
# A range read walks the rows it returns, so it wins while the range is
# narrower than the table and loses at full coverage, where its paging costs
# about a quarter more than one scan pass. 4 keeps the range at or below a
# quarter of the table: 8% coverage measured 9-11x, 25% 3.3x, 50% and full
# coverage 0.99x once the scan is kept.
MAX_KEY_RANGE_FRACTION = 4
# Above this many exact matches, one pass over the store key list is cheaper
# than a table-visibility test per match.
EXACT_COUNT_VISIBILITY_LIMIT = 4096
# Below these counts the probe is cheap enough to skip the row count.
MIN_KEY_PROBE_ROW_CHECK = 1_000
MIN_KEY_PREFIX_ROW_CHECK = 64
# A scan that can stop early reads in growing pages so a LIMIT over a
# DISTINCT projection does not materialize the whole table.
STOP_SCAN_CHUNK_ROWS = 256
_KEY_MISMATCH = object()
_INTEGER_DATA_TYPES = (
    "bigint",
    "integer",
    "int",
    "smallint",
    "tinyint",
    "int2",
    "int4",
    "int8",
    "serial",
    "bigserial",
)
_TEXT_DATA_TYPES = (
    "text",
    "varchar",
    "char",
    "character varying",
    "character",
    "string",
    "clob",
    "uuid",
)
MAX_JOIN_ROWS = 1_000_000
MAX_JOIN_INDEX_VALUES = 4096
MAX_JOIN_INDEX_ROWS = 10_000
MAX_JOIN_INDEX_CHUNKS = 64
MAX_VECTOR_JOIN_FETCH = 100_000
MAX_RECURSIVE_ITERATIONS = 1_000
MAX_RECURSIVE_ROWS = 100_000
_VIRTUAL_NAMES = {
    "tables",
    "columns",
    "schemata",
    "pg_tables",
    "pg_class",
    "pg_attribute",
    "pg_type",
    "pg_namespace",
    "pg_index",
    "pg_constraint",
    "pg_indexes",
    "sqlite_master",
    "sqlite_schema",
}
_VIRTUAL_INT_COLUMNS = {
    "oid",
    "rootpage",
    "nspowner",
    "relnamespace",
    "relowner",
    "relam",
    "relnatts",
    "attrelid",
    "atttypid",
    "attnum",
    "attlen",
    "atttypmod",
    "typnamespace",
    "typlen",
    "indexrelid",
    "indrelid",
    "indnatts",
    "indnkeyatts",
    "connamespace",
    "conrelid",
    "contypid",
    "conindid",
    "conparentid",
    "confrelid",
    "coninhcount",
    "ordinal_position",
}
_VIRTUAL_BOOL_COLUMNS = {
    "relhasindex",
    "relrowsecurity",
    "attnotnull",
    "attisdropped",
    "typbyval",
    "typisdefined",
    "indisunique",
    "indisprimary",
    "indisclustered",
    "indisvalid",
    "indisready",
    "indislive",
    "indisreplident",
    "condeferrable",
    "condeferred",
    "convalidated",
    "conislocal",
    "connoinherit",
    "hasindexes",
    "hasrules",
    "hastriggers",
    "rowsecurity",
}


class _Ambiguous:
    pass


AMBIGUOUS = _Ambiguous()


@dataclass(frozen=True)
class SourceColumn:
    alias: str
    name: str
    oid: int
    visible: bool = True


@dataclass(frozen=True)
class Materialized:
    columns: tuple[ResultColumn, ...]
    rows: tuple[tuple, ...]


@dataclass(frozen=True)
class JoinProbe:
    """A bounded probe of the other side of a join.

    ``filters`` holds chunked payload-index filters; ``keys`` holds storage keys
    when the join column is the primary key, which is not in the payload.
    """

    filters: tuple[dict, ...] = ()
    keys: tuple[str, ...] = ()


def _qualify(alias: str, name: str) -> str:
    return f"{_QUALIFIED_PREFIX}{alias.lower()}.{name.lower()}"


def _bare_name(name: str) -> str:
    return name.split(".")[-1].lower()


def _like_matches(name: str, pattern: str | None) -> bool:
    if not pattern or pattern == "%":
        return True
    regex = "".join(
        ".*" if char == "%" else "." if char == "_" else re.escape(char)
        for char in pattern
    )
    return re.match(f"^{regex}$", name, re.IGNORECASE) is not None


def _column_filter_roles(spec):
    """Split the payload fields a filter names into numeric and coded views.

    A comparison against a number reads the numeric view, one against text
    reads the coded view, and ``$ne`` against null needs whichever view the
    column turns out to have.
    """
    numeric: list[str] = []
    coded: list[str] = []
    if not isinstance(spec, dict):
        return numeric, coded
    for field, condition in spec.items():
        if field in ("$and", "$or"):
            for child in condition if isinstance(condition, (list, tuple)) else ():
                child_numeric, child_coded = _column_filter_roles(child)
                numeric.extend(child_numeric)
                coded.extend(child_coded)
            continue
        if not isinstance(field, str) or field.startswith("$"):
            continue
        name = _bare_name(field).lower()
        values = (
            condition.values() if isinstance(condition, dict) else (condition,)
        )
        numeric.append(name)
        if any(
            isinstance(value, str)
            or (
                isinstance(value, (list, tuple))
                and any(isinstance(item, str) for item in value)
            )
            for value in values
        ):
            coded.append(name)
    return numeric, coded


def _oid_for_type(data_type: str) -> int:
    return type_oid(data_type)


def _oid_for_value(value) -> int:
    if isinstance(value, bool):
        return OID_BOOL
    if isinstance(value, int):
        return OID_INT8
    if isinstance(value, float):
        return OID_FLOAT8
    if isinstance(value, (dict, list)):
        return OID_JSON
    return OID_TEXT


def _name_of(expression) -> str:
    if isinstance(expression, ColumnRef):
        return expression.name.split(".")[-1]
    if isinstance(expression, Collate):
        return _name_of(expression.expression)
    if isinstance(expression, Function):
        return expression.name.split(".")[-1]
    if isinstance(expression, Window):
        return expression.function.name.split(".")[-1]
    if isinstance(expression, VariableRef):
        return expression.name
    if isinstance(expression, FieldAccess):
        return expression.name
    return "?column?"


def _is_srf(expression) -> bool:
    if not isinstance(expression, Function):
        return False
    name = expression.name.lower().split(".")[-1]
    return name in SRF_NAMES or name in MULTI_COLUMN_SRF


def _srf_names_in(expression) -> set[str]:
    """Set-returning function names used inside one expression.

    A subquery is its own statement, so its target list is not searched: an SRF
    there is a separate, legal projection.
    """
    names: set[str] = set()
    stack = [expression]
    while stack:
        node = stack.pop()
        if isinstance(node, (SelectStatement, SubqueryExpr)):
            continue
        if isinstance(node, Function):
            name = node.name.lower().split(".")[-1]
            if name in SRF_NAMES or name in MULTI_COLUMN_SRF:
                names.add(name)
        if hasattr(node, "__dataclass_fields__"):
            for field in fields(node):
                value = getattr(node, field.name)
                if isinstance(value, (list, tuple)):
                    stack.extend(value)
                elif value is not None:
                    stack.append(value)
    return names


def _generate_series_temporal(args, max_rows=None):
    """`generate_series(start, stop, step)` over calendar values.

    PostgreSQL returns timestamptz for date arguments and timestamp for
    timestamp arguments. This engine has no zone model, so both render as a
    naive timestamp, which is also what a timestamp argument returns. The
    column keeps the text OID for the same reason: every temporal value here
    travels as text.
    """
    if len(args) != 3:
        raise SQLError(
            "function generate_series(timestamp, timestamp) does not exist; "
            "a temporal series needs an interval step",
            "42883",
        )
    start, stop, step = args
    if not isinstance(step, _Interval):
        raise SQLError(
            "function generate_series(timestamp, timestamp, unknown) does not exist",
            "42883",
        )
    if start is None or stop is None:
        return [], OID_TEXT
    begin = _postgres_temporal_text(start)
    end = _postgres_temporal_text(stop)
    if begin is None or end is None:
        raise SQLError(
            "function generate_series(timestamp, timestamp, interval) does not exist",
            "42883",
        )
    if step.months == 0 and step.days * 86400 + step.seconds == 0:
        raise SQLError("step size cannot equal zero", "22023")
    # The step already carries its direction, so the loop comparison follows it
    # and the shift adds the interval unchanged.
    forward = (step.months, step.days, step.seconds) > (0, 0, 0)
    values = []
    current = begin
    while (current <= end) if forward else (current >= end):
        values.append(_Temporal(current, "timestamp"))
        if max_rows is not None and len(values) >= max_rows:
            break
        if len(values) > MAX_TABLE_FUNCTION_ROWS:
            raise SQLError("generate_series is too large", "54000")
        following = _postgres_shift_temporal(current, step)
        if following == current:
            break
        current = following
    return values, OID_TEXT


def _check_rows_from_names(names) -> None:
    """A row is keyed by name, so two functions of one name cannot both land.

    PostgreSQL allows the duplicate and disambiguates by position; MyceliumDB
    reads a row by name, so the honest answer is an ambiguity error that names
    the fix. `ROWS FROM (f(...) AS (a), f(...) AS (b))` keeps both.
    """
    seen = set()
    for name in names:
        if name in seen:
            raise SQLError(
                f'column reference "{name}" is ambiguous; '
                f"label the functions with AS ({name}) to keep both",
                "42702",
            )
        seen.add(name)


def _check_alias_columns(alias: str, columns, names) -> None:
    if len(names) != len(columns):
        raise SQLError(
            f"table {alias} has {len(columns)} columns available but "
            f"{len(names)} columns specified",
            "42P10",
        )


def _check_record_columns(names) -> None:
    """A column definition list cannot name a column twice."""
    seen = set()
    for name in names:
        if name in seen:
            raise SQLError(
                f'column "{name}" specified more than once', "42701"
            )
        seen.add(name)


def _record_type_spec(data_type: str):
    """Resolve a declared column type to `(kind, oid, low, high, detail)`.

    Type modifiers are dropped, so `numeric(10, 2)` and `varchar(12)` resolve to
    their base type. An array type carries the element spec in `detail`.
    """
    base = re.sub(r"\([^)]*\)", "", data_type).strip()
    base = re.sub(r"\s+", " ", base).lower()
    if base.endswith("[]"):
        return ("array", OID_TEXT, None, None, _record_type_spec(base[:-2]))
    spec = RECORD_TYPE_SPECS.get(base)
    if spec is None:
        raise SQLError(f'type "{data_type}" does not exist', "42704")
    return spec + (base,)


def _record_type_oid(data_type: str) -> int:
    return _record_type_spec(data_type)[1]


def _json_record_value(value, data_type: str):
    """Read one JSON field as the declared column type, PostgreSQL style.

    A missing key and a JSON null both answer SQL NULL. A JSON object or array
    only fits a `text`/`json` column or an array column; a scalar target
    refuses it the way the type input function does.
    """
    return _json_record_coerce(value, _record_type_spec(data_type), data_type)


def _json_record_coerce(value, spec, label: str):
    kind, _oid, low, high, detail = spec
    if value is None:
        return None
    if kind == "array":
        if not isinstance(value, list):
            raise SQLError(
                f"cannot cast JSON {_json_type(value)} to type {label}", "22P02"
            )
        return [_json_record_coerce(item, detail, label) for item in value]
    if kind == "int":
        if isinstance(value, bool):
            raise SQLError(f"cannot cast JSON boolean to type {label}", "22P02")
        if isinstance(value, float):
            if not value.is_integer():
                raise SQLError(
                    f'invalid input syntax for type {label}: "{_json_as_text(value)}"',
                    "22P02",
                )
            number = int(value)
        elif isinstance(value, int):
            number = value
        elif isinstance(value, str):
            try:
                number = int(value.strip())
            except ValueError:
                raise SQLError(
                    f'invalid input syntax for type {label}: "{value}"', "22P02"
                ) from None
        else:
            raise SQLError(
                f"cannot cast JSON {_json_type(value)} to type {label}", "22P02"
            )
        if (low is not None and number < low) or (high is not None and number > high):
            raise SQLError(
                f'value "{number}" is out of range for type {label}', "22003"
            )
        return number
    if kind in ("float", "numeric"):
        if isinstance(value, bool):
            raise SQLError(f"cannot cast JSON boolean to type {label}", "22P02")
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str):
            try:
                return float(value.strip())
            except ValueError:
                raise SQLError(
                    f'invalid input syntax for type {label}: "{value}"', "22P02"
                ) from None
        raise SQLError(
            f"cannot cast JSON {_json_type(value)} to type {label}", "22P02"
        )
    if kind == "bool":
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            word = value.strip().lower()
            if word in _TRUE_WORDS:
                return True
            if word in _FALSE_WORDS:
                return False
            raise SQLError(
                f'invalid input syntax for type boolean: "{value}"', "22P02"
            )
        if isinstance(value, int) and value in (0, 1):
            return bool(value)
        raise SQLError(
            f"cannot cast JSON {_json_type(value)} to type {label}", "22P02"
        )
    if kind == "text":
        return _json_as_text(value)
    if kind == "json":
        if isinstance(value, str):
            try:
                return json.loads(value)
            except (json.JSONDecodeError, RecursionError):
                raise SQLError(
                    f'invalid input syntax for type {label}: "{value}"', "22P02"
                ) from None
        return value
    if kind == "temporal":
        if isinstance(value, str):
            return value
        raise SQLError(
            f"cannot cast JSON {_json_type(value)} to type {label}", "22P02"
        )
    raise SQLError(f'type "{label}" does not exist', "42704")


def _json_record_documents(name: str, argument):
    """The JSON objects `json_to_record[set]` reads, one per output row."""
    is_set = name.endswith("recordset")
    if argument is None:
        return [] if is_set else [{}]
    value = argument
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (json.JSONDecodeError, RecursionError):
            raise SQLError("invalid input syntax for type json", "22P02") from None
    if is_set:
        if not isinstance(value, list):
            raise SQLError(f"cannot call {name} on a non-array", "22023")
        documents = []
        for element in value:
            if not isinstance(element, dict):
                raise SQLError(f"cannot call {name} on a non-object", "22023")
            documents.append(element)
        return documents
    if isinstance(value, list):
        raise SQLError(f"cannot call {name} on an array", "22023")
    if not isinstance(value, dict):
        raise SQLError(f"cannot call {name} on a non-object", "22023")
    return [value]


def _postgres_json_object(name: str, args):
    """`json_object(text[])` and `json_object(keys text[], values text[])`.

    PostgreSQL has no scalar key/value `json_object`; the pairs arrive as one
    alternating array or as two parallel arrays, and each value renders as a
    JSON string because the declared element type is `text`. A later duplicate
    key wins, as it does when PostgreSQL builds the object.
    """
    if any(argument is None for argument in args):
        return None
    if len(args) == 1:
        array = _unwrap_value(args[0])
        if not isinstance(array, (list, tuple)):
            raise SQLError(f"function {name}(unknown) does not exist", "42883")
        if len(array) % 2:
            raise SQLError("array must have even number of elements", "22023")
        keys, values = array[0::2], array[1::2]
    elif len(args) == 2:
        keys, values = _unwrap_value(args[0]), _unwrap_value(args[1])
        if not isinstance(keys, (list, tuple)) or not isinstance(
            values, (list, tuple)
        ):
            raise SQLError(
                f"function {name}(unknown, unknown) does not exist", "42883"
            )
        if len(keys) != len(values):
            raise SQLError("mismatched array lengths", "22023")
    else:
        raise SQLError(f"function {name}(...) does not exist", "42883")
    pairs: dict[str, object] = {}
    for key, value in zip(keys, values):
        key = _unwrap_value(key)
        if key is None:
            raise SQLError("null value not allowed for object key", "22004")
        pairs[str(key)] = _json_as_text(_unwrap_value(value))
    return _JsonRaw(_json_dump(pairs))


def _column_refs(expression):
    """Every column reference in one expression, subqueries excluded."""
    stack = [expression]
    while stack:
        node = stack.pop()
        if isinstance(node, (SelectStatement, SubqueryExpr)):
            continue
        if isinstance(node, ColumnRef):
            yield node
        if hasattr(node, "__dataclass_fields__"):
            for field in fields(node):
                value = getattr(node, field.name)
                if isinstance(value, (list, tuple)):
                    stack.extend(value)
                elif value is not None:
                    stack.append(value)


def _functions_in(expression):
    """Every function call in one expression, subqueries excluded."""
    stack = [expression]
    while stack:
        node = stack.pop()
        if isinstance(node, (SelectStatement, SubqueryExpr)):
            continue
        if isinstance(node, Function):
            yield node
        if hasattr(node, "__dataclass_fields__"):
            for field in fields(node):
                value = getattr(node, field.name)
                if isinstance(value, (list, tuple)):
                    stack.extend(value)
                elif value is not None:
                    stack.append(value)


def _is_aggregate(expression) -> bool:
    if isinstance(expression, Window):
        return False
    if isinstance(expression, Function):
        if expression.name.lower().split(".")[-1] in AGGREGATES:
            return True
        return any(_is_aggregate(argument) for argument in expression.args)
    if isinstance(expression, Cast):
        return _is_aggregate(expression.expression)
    if isinstance(expression, Collate):
        return _is_aggregate(expression.expression)
    if isinstance(expression, Binary):
        return _is_aggregate(expression.left) or _is_aggregate(expression.right)
    if isinstance(expression, Unary):
        return _is_aggregate(expression.operand)
    if isinstance(expression, (ListExpr, TupleExpr, RowExpr)):
        return any(_is_aggregate(value) for value in expression.values)
    if isinstance(expression, FieldAccess):
        return _is_aggregate(expression.row)
    if isinstance(expression, CaseExpr):
        return any(
            _is_aggregate(when) or _is_aggregate(then)
            for when, then in expression.branches
        ) or (expression.otherwise is not None and _is_aggregate(expression.otherwise))
    return False


def _iter_windows(expression):
    if isinstance(expression, Window):
        yield expression
        return
    if isinstance(expression, Function):
        for argument in expression.args:
            yield from _iter_windows(argument)
        if expression.filter is not None:
            yield from _iter_windows(expression.filter)
    elif isinstance(expression, Binary):
        yield from _iter_windows(expression.left)
        yield from _iter_windows(expression.right)
    elif isinstance(expression, Unary):
        yield from _iter_windows(expression.operand)
    elif isinstance(expression, Cast):
        yield from _iter_windows(expression.expression)
    elif isinstance(expression, Collate):
        yield from _iter_windows(expression.expression)
    elif isinstance(expression, (ListExpr, TupleExpr, RowExpr)):
        for value in expression.values:
            yield from _iter_windows(value)
    elif isinstance(expression, FieldAccess):
        yield from _iter_windows(expression.row)
    elif isinstance(expression, CaseExpr):
        if expression.operand is not None:
            yield from _iter_windows(expression.operand)
        for when, then in expression.branches:
            yield from _iter_windows(when)
            yield from _iter_windows(then)
        if expression.otherwise is not None:
            yield from _iter_windows(expression.otherwise)


def _mentions_column(node, name: str) -> bool:
    if node is None or isinstance(node, (Literal, Param, VariableRef, Star)):
        return False
    if isinstance(node, ColumnRef):
        return node.name.rsplit(".", 1)[-1].lower() == name
    if isinstance(node, (list, tuple)):
        return any(_mentions_column(item, name) for item in node)
    if hasattr(node, "__dataclass_fields__"):
        return any(
            _mentions_column(getattr(node, field.name), name)
            for field in fields(node)
        )
    return False


def _param_names(statement) -> tuple:
    """Collect every parameter name in a parsed statement tree in order."""
    names = []
    seen = set()
    stack = [statement]
    while stack:
        node = stack.pop()
        if node is None:
            continue
        if isinstance(node, Param):
            if node.name not in seen:
                seen.add(node.name)
                names.append(node.name)
            continue
        if isinstance(node, (tuple, list)):
            stack.extend(node)
        elif isinstance(node, dict):
            stack.extend(node.values())
        elif hasattr(node, "__dataclass_fields__"):
            stack.extend(
                getattr(node, name) for name in node.__dataclass_fields__
            )
    return tuple(names)


def _value_key(value):
    if isinstance(value, np.ndarray):
        return ("ndarray", value.dtype.str, value.shape, value.tobytes())
    if isinstance(value, (dict, list)):
        try:
            return json.dumps(value, sort_keys=True)
        except RecursionError:
            try:
                return (type(value).__name__, repr(value))
            except RecursionError:
                return ("recursive", type(value).__name__)
    if isinstance(value, (int, float)):
        return ("number", value)
    try:
        hash(value)
    except TypeError:
        return (type(value).__name__, repr(value))
    return (type(value).__name__, value)


def _encode_key_component(value):
    if value is None:
        return ["n"]
    if isinstance(value, bool):
        return ["b", 1 if value else 0]
    if isinstance(value, numbers.Integral):
        return ["i", str(int(value))]
    if isinstance(value, numbers.Real):
        return ["f", repr(float(value))]
    if isinstance(value, (bytes, bytearray)):
        return ["x", base64.b64encode(bytes(value)).decode("ascii")]
    return ["s", str(value)]


def _key_token(value):
    if value is None:
        return ("n",)
    if isinstance(value, bool):
        return ("b", bool(value))
    if isinstance(value, numbers.Integral):
        return ("i", int(value))
    if isinstance(value, numbers.Real):
        return ("f", float(value))
    if isinstance(value, (bytes, bytearray)):
        return ("x", bytes(value))
    return ("s", str(value))


def _decode_key_component(payload):
    if not isinstance(payload, list) or not payload:
        raise ValueError("bad composite key component")
    tag = payload[0]
    if tag == "n" and len(payload) == 1:
        return None
    if len(payload) != 2:
        raise ValueError("bad composite key component")
    value = payload[1]
    if tag == "b" and value in (0, 1):
        return bool(value)
    if tag == "i" and isinstance(value, str):
        return int(value)
    if tag == "f" and isinstance(value, str):
        return float(value)
    if tag == "x" and isinstance(value, str):
        return base64.b64decode(value, validate=True)
    if tag == "s" and isinstance(value, str):
        return value
    raise ValueError("bad composite key component")


def _encode_composite_key(values) -> str:
    payload = [_encode_key_component(value) for value in values]
    return COMPOSITE_KEY_PREFIX + json.dumps(
        payload, separators=(",", ":"), ensure_ascii=False
    )


def _encode_composite_prefix(values) -> str:
    """Encode leading key components as an open prefix of the key array."""
    payload = [_encode_key_component(value) for value in values]
    encoded = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    return COMPOSITE_KEY_PREFIX + encoded[:-1]


def _like_prefix_literal(pattern: str, escape: str | None):
    """Split a LIKE pattern into the literal it starts with.

    Returns ``(literal, "exact")`` for a pattern without wildcards,
    ``(literal, "prefix")`` for ``literal%``, and ``None`` for anything a byte
    range cannot serve.
    """
    literal = []
    for index, char in enumerate(pattern):
        if escape is not None and char == escape:
            return None
        if char == "%":
            if index != len(pattern) - 1 or not literal:
                return None
            return "".join(literal), "prefix"
        if char == "_":
            return None
        literal.append(char)
    return "".join(literal), "exact"


def _like_prefix_upper(literal: str) -> str | None:
    """Return the smallest string above every string with this prefix."""
    if not literal:
        return None
    last = ord(literal[-1])
    if last >= 0x10FFFF:
        return None
    return literal[:-1] + chr(last + 1)


def _key_prefix_upper(prefix: str) -> str | None:
    """Return the smallest string above every key that starts with ``prefix``."""
    chars = list(prefix)
    for index in range(len(chars) - 1, -1, -1):
        code = ord(chars[index])
        if code < 0x10FFFF:
            chars[index] = chr(code + 1)
            return "".join(chars[: index + 1])
    return None


def _glob_prefix_literal(pattern: str):
    """Split a GLOB pattern into the literal it starts with.

    GLOB has no escape character, so ``literal*`` is a prefix, a pattern with
    no wildcard is exact, and ``?``, ``[``, or a ``*`` before the end is not a
    prefix.
    """
    literal = []
    for index, char in enumerate(pattern):
        if char == "*":
            if index != len(pattern) - 1 or not literal:
                return None
            return "".join(literal), "prefix"
        if char in ("?", "["):
            return None
        literal.append(char)
    return "".join(literal), "exact"


_FLIPPED_COMPARISON = {">": "<", ">=": "<=", "<": ">", "<=": ">="}


def _tighter_lower(current, candidate):
    """Keep the larger lower bound; an exclusive tie beats an inclusive one."""
    if current is None:
        return candidate
    value, inclusive = current
    other, other_inclusive = candidate
    if other > value:
        return candidate
    if other < value:
        return current
    return (value, inclusive and other_inclusive)


def _tighter_upper(current, candidate):
    """Keep the smaller upper bound; an exclusive tie beats an inclusive one."""
    if current is None:
        return candidate
    value, inclusive = current
    other, other_inclusive = candidate
    if other < value:
        return candidate
    if other > value:
        return current
    return (value, inclusive and other_inclusive)


def _encode_composite_like_prefix(values, literal: str) -> str:
    """Encode a leading-component prefix that ends inside a text component."""
    components = [_encode_key_component(value) for value in values]
    encoded = json.dumps(
        components, separators=(",", ":"), ensure_ascii=False
    )[:-1]
    escaped = json.dumps(literal, ensure_ascii=False)[1:-1]
    tail = '["s","' + escaped
    if components:
        return COMPOSITE_KEY_PREFIX + encoded + "," + tail
    return COMPOSITE_KEY_PREFIX + "[" + tail


def _decode_composite_key(key: str):
    if not key.startswith(COMPOSITE_KEY_PREFIX):
        raise ValueError("bad composite key")
    payload = json.loads(key[len(COMPOSITE_KEY_PREFIX) :])
    if not isinstance(payload, list) or not payload:
        raise ValueError("bad composite key")
    return tuple(_decode_key_component(item) for item in payload)


def _columns_outside_aggregate(expression) -> list[str]:
    if isinstance(expression, Function):
        if expression.name.lower().split(".")[-1] in AGGREGATES:
            return []
        names = []
        for argument in expression.args:
            names.extend(_columns_outside_aggregate(argument))
        return names
    if isinstance(expression, ColumnRef):
        return [expression.name]
    if isinstance(expression, Cast):
        return _columns_outside_aggregate(expression.expression)
    if isinstance(expression, Collate):
        return _columns_outside_aggregate(expression.expression)
    if isinstance(expression, Binary):
        return _columns_outside_aggregate(expression.left) + _columns_outside_aggregate(
            expression.right
        )
    if isinstance(expression, Unary):
        return _columns_outside_aggregate(expression.operand)
    if isinstance(expression, (ListExpr, TupleExpr)):
        names = []
        for value in expression.values:
            names.extend(_columns_outside_aggregate(value))
        return names
    if isinstance(expression, CaseExpr):
        names = []
        if expression.operand is not None:
            names.extend(_columns_outside_aggregate(expression.operand))
        for when, then in expression.branches:
            names.extend(_columns_outside_aggregate(when))
            names.extend(_columns_outside_aggregate(then))
        if expression.otherwise is not None:
            names.extend(_columns_outside_aggregate(expression.otherwise))
        return names
    return []


def _relation_names(from_item) -> set[str]:
    """Every table name and alias reachable from a FROM item."""
    names: set[str] = set()
    stack = [from_item]
    while stack:
        node = stack.pop()
        if node is None:
            continue
        name = getattr(node, "name", None)
        if isinstance(name, str):
            names.add(name.lower())
        alias = getattr(node, "alias", None)
        if isinstance(alias, str):
            names.add(alias.lower())
        left = getattr(node, "left", None)
        right = getattr(node, "right", None)
        stack.extend([left, right])
    return names


def _grouping_arguments(expression) -> list:
    """Every argument of every GROUPING() call in an expression."""
    arguments = []
    stack = [expression]
    while stack:
        node = stack.pop()
        if isinstance(node, Function) and node.name.lower().split(".")[-1] == "grouping":
            arguments.extend(node.args)
            continue
        if isinstance(node, (list, tuple)):
            stack.extend(node)
        elif hasattr(node, "__dataclass_fields__"):
            stack.extend(
                getattr(node, field.name) for field in fields(node)
            )
    return arguments


def _construct_grouping_sets(construct: GroupingConstruct) -> tuple[tuple, ...]:
    """The grouping sets one ROLLUP, CUBE, or GROUPING SETS element expands to."""
    if construct.kind == "sets":
        return construct.sets
    elements = construct.elements
    if construct.kind == "cube":
        return tuple(
            tuple(member for index in indexes for member in elements[index])
            for size in range(len(elements), -1, -1)
            for indexes in itertools.combinations(range(len(elements)), size)
        )
    return tuple(
        tuple(member for group in elements[:size] for member in group)
        for size in range(len(elements), -1, -1)
    )


def _grouping_leaves(group_by) -> list[object]:
    """Every expression named in GROUP BY, flattened across constructs."""
    leaves: list[object] = []
    for item in group_by:
        if isinstance(item, GroupingConstruct):
            for group in _construct_grouping_sets(item):
                leaves.extend(group)
        else:
            leaves.append(item)
    return leaves


def _as_vector(value, dim: int) -> np.ndarray:
    if isinstance(value, str):
        text = value.strip()
        try:
            value = json.loads(text)
        except json.JSONDecodeError:
            value = [piece for piece in re.split(r"[,\s]+", text.strip("{}[]")) if piece]
    if not isinstance(value, (list, tuple, np.ndarray)):
        raise SQLError("vector parameter must be a list or JSON array", "22P02")
    vector = np.asarray(value, dtype=float)
    if vector.shape != (dim,):
        raise SQLError(f"vector parameter must have {dim} dimensions", "22000")
    if not np.isfinite(vector).all():
        raise SQLError("vector parameter must be finite", "22000")
    return vector


def _declared_dimension(declared_type: str) -> int | None:
    match = re.match(r"\s*[A-Za-z_]+\s*\(\s*(\d+)\s*\)", declared_type)
    return int(match.group(1)) if match else None


def _sqlite_declared_type(column: Column) -> str:
    if column.declared_type:
        return column.declared_type
    if column.data_type == "vector":
        return "BLOB"
    if column.data_type == "bigint":
        return "INTEGER"
    if column.data_type == "double precision":
        return "REAL"
    if column.data_type == "text":
        return "TEXT"
    return column.data_type.upper()


def _sqlite_create_sql(table: Table) -> str:
    definitions = []
    primary_key = table.primary_key()
    composite = len(primary_key) > 1
    for column in table.columns:
        if not composite and column.name == table.key:
            declaration = (
                "INTEGER PRIMARY KEY AUTOINCREMENT"
                if table.autoincrement
                else "TEXT PRIMARY KEY"
            )
        elif column.name == table.vector:
            declaration = "BLOB"
        else:
            declaration = _sqlite_declared_type(column)
            if not column.nullable or column.name in primary_key:
                declaration += " NOT NULL"
        definitions.append(f'"{column.name}" {declaration}')
    if composite:
        columns = ", ".join(f'"{name}"' for name in primary_key)
        definitions.append(f"PRIMARY KEY ({columns})")
    sql = f'CREATE TABLE "{table.name}" ({", ".join(definitions)})'
    if table.without_rowid:
        sql += " WITHOUT ROWID"
    return sql


@dataclass(frozen=True)
class _SqlToken:
    kind: str
    start: int
    end: int
    value: str
    quoted: bool = False
    quote: str = ""


def _scan_sql(sql: str, dialect) -> list[_SqlToken]:
    tokens: list[_SqlToken] = []
    index = 0
    length = len(sql)
    while index < length:
        char = sql[index]
        if char.isspace():
            index += 1
            continue
        if sql.startswith("--", index) or (char == "#" and dialect.hash_comments):
            newline = sql.find("\n", index)
            index = length if newline < 0 else newline + 1
            continue
        if sql.startswith("/*", index):
            close = sql.find("*/", index + 2)
            index = length if close < 0 else close + 2
            continue
        if char == "'":
            start = index
            index += 1
            while index < length:
                if dialect.backslash_escapes and sql[index] == "\\":
                    index += 2
                    continue
                if sql[index] == "'":
                    if index + 1 < length and sql[index + 1] == "'":
                        index += 2
                        continue
                    index += 1
                    break
                index += 1
            tokens.append(_SqlToken("string", start, index, sql[start:index]))
            continue
        if char in dialect.identifier_quotes or char == "[":
            quote = char
            close = "]" if quote == "[" else quote
            start = index
            index += 1
            value = []
            while index < length:
                if sql[index] == close:
                    if index + 1 < length and sql[index + 1] == close:
                        value.append(close)
                        index += 2
                        continue
                    index += 1
                    break
                value.append(sql[index])
                index += 1
            tokens.append(
                _SqlToken("ident", start, index, "".join(value), True, quote)
            )
            continue
        if char.isalpha() or char == "_":
            start = index
            index += 1
            while index < length and (
                sql[index].isalnum() or sql[index] in "_$"
            ):
                index += 1
            tokens.append(_SqlToken("ident", start, index, sql[start:index]))
            continue
        tokens.append(_SqlToken("punct", index, index + 1, char))
        index += 1
    return tokens


_TABLE_CONTEXT = frozenset(
    ("from", "join", "update", "into", "table", "references")
)
_OBJECT_CONTEXT = frozenset(("view", "trigger", "index", "table"))


def _render_identifier(name: str, quote: str) -> str:
    if quote:
        close = "]" if quote == "[" else quote
        return f"{quote}{name.replace(close, close + close)}{close}"
    if re.match(r"^[A-Za-z_][A-Za-z0-9_$]*$", name) and name.upper() not in KEYWORDS:
        return name
    return '"' + name.replace('"', '""') + '"'


def _rewrite_sql_references(
    sql: str,
    old: str,
    new: str,
    dialect,
    *,
    table: bool,
    trigger: bool = False,
    on_only: bool = False,
) -> str:
    if not sql:
        return sql
    tokens = _scan_sql(sql, dialect)
    replacements: dict[int, str] = {}
    for index, token in enumerate(tokens):
        if token.kind != "ident" or token.value.lower() != old.lower():
            continue
        if not token.quoted and token.value.upper() in KEYWORDS:
            continue
        previous = tokens[index - 1] if index else None
        following = tokens[index + 1] if index + 1 < len(tokens) else None
        previous_word = (
            previous.value.lower()
            if previous is not None and previous.kind == "ident"
            else None
        )
        if table:
            if trigger and previous_word == "on":
                replacements[index] = _render_identifier(new, token.quote)
                continue
            if on_only:
                continue
            if previous_word in _TABLE_CONTEXT:
                replacements[index] = _render_identifier(new, token.quote)
                continue
            if (
                following is not None
                and following.kind == "punct"
                and following.value == "."
                and previous_word != "."
            ):
                replacements[index] = _render_identifier(new, token.quote)
            continue
        if (
            previous_word in _TABLE_CONTEXT
            or previous_word in _OBJECT_CONTEXT
            or previous_word == "on"
        ):
            continue
        if (
            following is not None
            and following.kind == "punct"
            and following.value == "."
        ):
            continue
        replacements[index] = _render_identifier(new, token.quote)
    if not replacements:
        return sql
    pieces = []
    cursor = 0
    for index, token in enumerate(tokens):
        replacement = replacements.get(index)
        if replacement is None:
            continue
        pieces.append(sql[cursor : token.start])
        pieces.append(replacement)
        cursor = token.end
    pieces.append(sql[cursor:])
    return "".join(pieces)


def _sql_mentions_reference(sql: str, name: str, dialect) -> bool:
    if not sql:
        return False
    tokens = _scan_sql(sql, dialect)
    for index, token in enumerate(tokens):
        if token.kind != "ident" or token.value.lower() != name.lower():
            continue
        if not token.quoted and token.value.upper() in KEYWORDS:
            continue
        previous = tokens[index - 1] if index else None
        following = tokens[index + 1] if index + 1 < len(tokens) else None
        previous_word = (
            previous.value.lower()
            if previous is not None and previous.kind == "ident"
            else None
        )
        if (
            previous_word in _TABLE_CONTEXT
            or previous_word in _OBJECT_CONTEXT
            or previous_word == "on"
        ):
            continue
        if (
            following is not None
            and following.kind == "punct"
            and following.value == "."
        ):
            continue
        return True
    return False


def _coerce(
    value,
    data_type: str,
    dialect="postgres",
    declared_type: str | None = None,
):
    return resolve_sql_adapter(dialect).coerce_value(
        value, data_type, declared_type
    )


def _sql_round(value, digits: int = 0, dialect: str = "postgres"):
    if not math.isfinite(value):
        return float(value)
    if dialect == "sqlite" and digits < 0:
        return float(value)
    number = Decimal(str(value))
    quantum = Decimal(1).scaleb(-digits)
    precision = max(28, number.adjusted() + abs(digits) + 2)
    with localcontext() as context:
        context.prec = precision
        return float(number.quantize(quantum, rounding=ROUND_HALF_UP))


def _sql_substr(value, start: int, length=None, dialect: str = "postgres"):
    text = str(value)
    if length is not None and length < 0:
        if dialect == "postgres":
            raise SQLError("negative substring length not allowed", "22011")
        return ""
    if dialect == "mysql" and start == 0:
        return ""
    if dialect == "postgres" and start < 0:
        return text if length is None else ""
    if start < 0:
        start = len(text) + start + 1
        if start < 1:
            return ""
    if start == 0:
        if length is None:
            return text
        return text[: max(length - 1, 0)]
    begin = start - 1
    if length is None:
        return text[begin:]
    return text[begin : begin + length]


def _join_text_capped(separator: str, items):
    pieces = []
    total = 0
    first = True
    for value in items:
        if value is None:
            continue
        text = str(value)
        if not first and separator:
            total += len(separator)
            if total > _MAX_TEXT_RESULT:
                raise SQLError("requested string is too large", "54000")
        total += len(text)
        if total > _MAX_TEXT_RESULT:
            raise SQLError("requested string is too large", "54000")
        pieces.append(text)
        first = False
    return separator.join(pieces)


def _sql_concat(args, null_propagates: bool):
    if null_propagates and any(value is None for value in args):
        return None
    return _join_text_capped("", args)


def _sql_concat_ws(separator, args):
    if separator is None:
        return None
    return _join_text_capped(str(separator), args)


def _sql_null_safe_equal(adapter, left_expr, right_expr, left, right):
    if left is None or right is None:
        return left is None and right is None
    left, right = adapter.compare_values(left_expr, right_expr, left, right)
    return left == right


def _midnight():
    return _datetime.min.time()


def _sort_key(value):
    if value is None:
        return (1, "")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return (0, value)
    return (0, str(value))


def _json_load(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (json.JSONDecodeError, RecursionError):
            return None
    if isinstance(value, (dict, list)):
        return value
    return None


def _json_as_text(value):
    """The `_text` variants return text, as PostgreSQL does."""
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        return json.dumps(value, separators=(",", ":"), ensure_ascii=False)
    return str(value)


def _json_extract(value, path):
    if path is None:
        return value
    if isinstance(path, int) and not isinstance(path, bool):
        # PostgreSQL (and SQLite) accept an integer as an array subscript:
        # `json -> 0`, with negative indexes counting from the end.
        current = _json_load(value)
        if not isinstance(current, list) or not -len(current) <= path < len(current):
            return None
        return current[path]
    if not isinstance(path, str):
        raise SQLError(f"invalid JSON path: {path!r}", "22023")
    if len(path) > _MAX_JSON_PATH_CHARS:
        raise SQLError("JSON path is too long", "54000")
    if not path.startswith("$"):
        return _json_path_lookup(value, [path])
    current = _json_load(value)
    if current is None:
        return None
    index = 1
    while index < len(path):
        if path[index] == ".":
            index += 1
            start = index
            while index < len(path) and path[index] not in ".[":
                index += 1
            key = path[start:index]
            if not isinstance(current, dict) or key not in current:
                return None
            current = current[key]
        elif path[index] == "[":
            close = path.find("]", index + 1)
            if close < 0:
                raise SQLError(f"invalid JSON path: {path!r}", "22023")
            try:
                position = int(path[index + 1 : close])
            except ValueError:
                raise SQLError(f"invalid JSON path: {path!r}", "22023") from None
            if not isinstance(current, list) or not -len(current) <= position < len(current):
                return None
            current = current[position]
            index = close + 1
        else:
            raise SQLError(f"invalid JSON path: {path!r}", "22023")
    return current


def _json_type(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "real"
    if isinstance(value, (dict,)):
        return "object"
    if isinstance(value, (list, tuple)):
        return "array"
    return "text"


def _json_text(value) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    except RecursionError:
        raise SQLError("JSON value is too deeply nested", "22023") from None


def _type_label(value) -> str:
    try:
        return _postgres_type_name(value)
    except (TypeError, ValueError):
        return type(value).__name__


def _json_dump(value) -> str:
    if isinstance(value, _JsonRaw):
        return str(value)
    if isinstance(value, dict):
        return "{" + ",".join(
            _json_dump(str(key)) + ":" + _json_dump(item)
            for key, item in value.items()
        ) + "}"
    if isinstance(value, _JsonObject):
        return "{" + ",".join(
            _json_dump(str(key)) + ":" + _json_dump(item) for key, item in value
        ) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(_json_dump(item) for item in value) + "]"
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


class _JsonObject(list):
    """Ordered JSON object pairs.

    A dict would collapse two columns that share a name, and PostgreSQL keeps
    both: `row_to_json((SELECT 1, 2))` answers `{"?column?":1,"?column?":2}`.
    """


def _json_encode(value):
    """Turn an engine value into something ``json.dumps`` accepts."""
    value = _unwrap_value(value)
    if isinstance(value, _RowValue):
        return _JsonObject(
            (name, _json_encode(item))
            for name, item in zip(value.names, value.values)
        )
    if isinstance(value, (list, tuple)):
        return [_json_encode(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_encode(item) for key, item in value.items()}
    if isinstance(value, float) and not math.isfinite(value):
        raise SQLError("cannot convert a non-finite number to JSON", "22003")
    return value


def _alias_source_name(expression, sources):
    if not isinstance(expression, ColumnRef) or "." in expression.name:
        return None
    name = expression.name.lower()
    if any(source.name.lower() == name for source in sources):
        # A column of that name wins, as it does in the runtime lookup.
        return None
    for source in sources:
        if source.alias.lower() == name and source.visible:
            return name
    return None





def _json_scalar_text(value):
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        return _json_text(value)
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _json_path_keys(path):
    if isinstance(path, (list, tuple)):
        keys = list(path)
        if len(keys) > _MAX_JSON_PATH_COMPONENTS:
            raise SQLError("JSON path has too many components", "54000")
        return keys
    if not isinstance(path, str):
        raise SQLError(f"invalid JSON path: {path!r}", "22023")
    if len(path) > _MAX_JSON_PATH_CHARS:
        raise SQLError("JSON path is too long", "54000")
    if path.startswith("{"):
        if not path.endswith("}"):
            raise SQLError(f"invalid JSON path: {path!r}", "22023")
        body = path[1:-1].strip()
        if not body:
            return []
        items = []
        current = []
        in_quotes = False
        index = 0
        while index < len(body):
            char = body[index]
            if char == '"':
                if in_quotes and index + 1 < len(body) and body[index + 1] == '"':
                    current.append('""')
                    index += 2
                    continue
                in_quotes = not in_quotes
                current.append(char)
            elif char == "," and not in_quotes:
                items.append("".join(current))
                current = []
            else:
                current.append(char)
            index += 1
        if in_quotes:
            raise SQLError(f"invalid JSON path: {path!r}", "22023")
        items.append("".join(current))
        keys = []
        for raw_item in items:
            item = raw_item.strip()
            if not item:
                raise SQLError(f"invalid JSON path: {path!r}", "22023")
            quoted = len(item) >= 2 and item[0] == item[-1] == '"'
            if quoted:
                item = item[1:-1].replace('""', '"')
            keys.append(
                item
                if quoted
                else (int(item) if re.fullmatch(r"-?\d+", item) else item)
            )
        if len(keys) > _MAX_JSON_PATH_COMPONENTS:
            raise SQLError("JSON path has too many components", "54000")
        return keys
    if path.startswith("["):
        try:
            value = json.loads(path)
        except json.JSONDecodeError:
            raise SQLError(f"invalid JSON path: {path!r}", "22023") from None
        if not isinstance(value, list):
            raise SQLError(f"invalid JSON path: {path!r}", "22023")
        if len(value) > _MAX_JSON_PATH_COMPONENTS:
            raise SQLError("JSON path has too many components", "54000")
        return value
    raise SQLError(f"invalid JSON path: {path!r}", "22023")


def _json_path_lookup(value, keys):
    if len(keys) > _MAX_JSON_PATH_COMPONENTS:
        raise SQLError("JSON path has too many components", "54000")
    current = _json_load(value)
    for key in keys:
        if isinstance(current, dict):
            if str(key) not in current:
                return None
            current = current[str(key)]
        elif isinstance(current, list):
            try:
                position = int(key)
            except (TypeError, ValueError):
                return None
            if not -len(current) <= position < len(current):
                return None
            current = current[position]
        else:
            return None
    return current


def _subscript_index(value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SQLError("array subscript must be an integer", "42804")
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise SQLError("array subscript must be an integer", "42804") from None
    if isinstance(value, float) and value != int(value):
        raise SQLError("array subscript must be an integer", "42804")
    return number


def _subscript(expr, value, lower, upper, is_slice):
    """`arr[i]` and `arr[l:u]` with PostgreSQL's 1-based bounds and NULL misses."""
    if value is None:
        return None
    if not isinstance(value, (list, tuple)):
        raise SQLError(
            "cannot subscript a value that is not an array", "42804"
        )
    items = list(value)
    if not is_slice:
        index = _subscript_index(lower)
        if index is None or index < 1 or index > len(items):
            return None
        return items[index - 1]
    start = 1 if lower is None else _subscript_index(lower)
    stop = len(items) if upper is None else _subscript_index(upper)
    if start is None or stop is None:
        return None
    start = max(start, 1)
    stop = min(stop, len(items))
    if stop < start:
        return []
    return items[start - 1:stop]


def _array_concat(left, right):
    """`||` with an array on either side, so `ARRAY[1] || 2` is `{1,2}`."""
    if isinstance(left, (list, tuple)):
        if right is None:
            return list(left)
        if isinstance(right, (list, tuple)):
            return list(left) + list(right)
        return list(left) + [right]
    if isinstance(right, (list, tuple)):
        if left is None:
            return None
        return [left] + list(right)
    return None


def _unnest_values(value):
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    if isinstance(value, str):
        parsed = _json_value(value)
        if isinstance(parsed, list):
            return parsed
    raise SQLError("unnest requires an array", "22023")


def _json_value(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (json.JSONDecodeError, RecursionError):
            return value
    return value


def _json_table_path(value, path: str) -> list:
    if not isinstance(path, str) or not path.startswith("$"):
        raise SQLError(f"invalid JSON path: {path!r}", "22023")
    if len(path) > _MAX_JSON_PATH_CHARS:
        raise SQLError("JSON path is too long", "54000")
    if path.count(".") + path.count("[") > _MAX_JSON_PATH_COMPONENTS:
        raise SQLError("JSON path has too many components", "54000")
    if path == "$":
        return [value]
    matches = [value]
    index = 1
    while index < len(path):
        marker = path[index]
        if marker == ".":
            index += 1
            start = index
            while index < len(path) and path[index] not in ".[":
                index += 1
            key = path[start:index]
            if not key:
                raise SQLError(f"invalid JSON path: {path!r}", "22023")
            next_matches = []
            for current in matches:
                if isinstance(current, dict):
                    if key == "*":
                        next_matches.extend(current.values())
                    elif key in current:
                        next_matches.append(current[key])
            matches = next_matches
        elif marker == "[":
            close = path.find("]", index + 1)
            if close < 0:
                raise SQLError(f"invalid JSON path: {path!r}", "22023")
            token = path[index + 1 : close].strip()
            if token == "*":
                next_matches = []
                for current in matches:
                    if isinstance(current, list):
                        next_matches.extend(current)
                    elif isinstance(current, dict):
                        next_matches.extend(current.values())
                matches = next_matches
            else:
                try:
                    position = int(token)
                except ValueError:
                    raise SQLError(
                        f"invalid JSON path: {path!r}", "22023"
                    ) from None
                next_matches = []
                for current in matches:
                    if (
                        isinstance(current, list)
                        and -len(current) <= position < len(current)
                    ):
                        next_matches.append(current[position])
                matches = next_matches
            index = close + 1
        else:
            raise SQLError(f"invalid JSON path: {path!r}", "22023")
    return matches


def _json_table_base_type(data_type: str) -> str:
    return data_type.lower().split("(", 1)[0].strip()


def _json_table_coerce_type(data_type: str) -> str:
    base = _json_table_base_type(data_type)
    if base in {
        "int",
        "integer",
        "bigint",
        "smallint",
        "tinyint",
        "mediumint",
        "year",
    }:
        return "bigint"
    if base in {"decimal", "numeric"}:
        return "numeric"
    if base in {"float", "double", "real"}:
        return "float"
    if base in {"bool", "boolean"}:
        return "boolean"
    if base == "json":
        return "json"
    return "text"


def _json_table_oid(column: JsonTableColumn) -> int:
    if column.kind in ("ordinality", "exists"):
        return OID_INT8
    base = _json_table_base_type(column.data_type)
    if base in {
        "int",
        "integer",
        "bigint",
        "smallint",
        "tinyint",
        "mediumint",
        "year",
    }:
        return OID_INT8
    if base in {"decimal", "numeric", "float", "double", "real"}:
        return OID_FLOAT8
    if base in {"bool", "boolean"}:
        return OID_BOOL
    if base == "json":
        return OID_JSON
    return OID_TEXT


def _json_contains(left, right, depth: int = 0) -> bool:
    if depth > _MAX_JSON_DEPTH:
        raise SQLError("JSON value is too deeply nested", "22023")
    left = _json_value(left)
    right = _json_value(right)
    if isinstance(left, dict) and isinstance(right, dict):
        return all(
            key in left and _json_contains(left[key], value, depth + 1)
            for key, value in right.items()
        )
    if isinstance(left, list) and isinstance(right, list):
        return all(
            any(_json_contains(item, candidate, depth + 1) for item in left)
            for candidate in right
        )
    if isinstance(left, bool) or isinstance(right, bool):
        return isinstance(left, bool) and isinstance(right, bool) and left == right
    if isinstance(left, (dict, list)) or isinstance(right, (dict, list)):
        return False
    numeric = (
        isinstance(left, (int, float))
        and isinstance(right, (int, float))
        and not isinstance(left, bool)
        and not isinstance(right, bool)
    )
    if type(left) is not type(right) and not numeric:
        return False
    return left == right


def _json_exists(value, keys) -> bool:
    value = _json_value(value)
    if isinstance(value, dict):
        return any(str(key) in value for key in keys)
    if isinstance(value, list):
        return any(item in value for item in keys if isinstance(item, str))
    return False


_SQLITE_DATE_FORMATS = (
    "%Y-%m-%d %H:%M:%S.%f",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M:%S.%f",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d",
    "%H:%M:%S",
    "%H:%M",
)


def _now_utc() -> _datetime:
    return _datetime.now(_timezone.utc).replace(tzinfo=None)


def _parse_temporal(value) -> _datetime | None:
    if isinstance(value, _datetime):
        return value.replace(tzinfo=None)
    if isinstance(value, _date):
        return _datetime(value.year, value.month, value.day)
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text.lower() == "now":
        return _now_utc()
    if text.endswith("Z"):
        text = text[:-1]
    for pattern in _SQLITE_DATE_FORMATS:
        try:
            return _datetime.strptime(text, pattern)
        except ValueError:
            continue
    return None


def _apply_temporal_modifier(value: _datetime, modifier: str) -> _datetime | None:
    text = str(modifier).strip().lower()
    if text in ("utc", "localtime"):
        return value
    if text in ("start of day", "start of month", "start of year"):
        if text == "start of day":
            return value.replace(hour=0, minute=0, second=0, microsecond=0)
        if text == "start of month":
            return value.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        return value.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
    if text.startswith("weekday "):
        try:
            target = int(text.split()[1])
        except (IndexError, ValueError):
            return None
        if not 0 <= target <= 6:
            return None
        delta = (target - value.weekday()) % 7
        return value + _timedelta(days=delta)
    match = re.fullmatch(
        r"([+-]?\d+)\s+(second|minute|hour|day|month|year)s?", text
    )
    if match is None:
        return None
    amount = int(match.group(1))
    unit = match.group(2)
    if unit == "second":
        return value + _timedelta(seconds=amount)
    if unit == "minute":
        return value + _timedelta(minutes=amount)
    if unit == "hour":
        return value + _timedelta(hours=amount)
    if unit == "day":
        return value + _timedelta(days=amount)
    months = value.month - 1 + amount
    year = value.year + months // 12
    month = months % 12 + 1
    day = min(value.day, _days_in_month(year, month))
    return value.replace(year=year, month=month, day=day)


def _days_in_month(year: int, month: int) -> int:
    if month == 12:
        return 31
    return (_date(year, month + 1, 1) - _timedelta(days=1)).day


_MYSQL_DATE_PART = {
    "year": "year",
    "month": "month",
    "day": "day",
    "dayofmonth": "day",
    "hour": "hour",
    "minute": "minute",
    "second": "second",
}

def _mysql_date_format(value, pattern):
    stamp = _parse_temporal(value)
    if stamp is None or pattern is None:
        return None
    return _mysql_date_format_stamp(stamp, pattern)


def _sql_datediff(left, right) -> int | None:
    first = _parse_temporal(left)
    second = _parse_temporal(right)
    if first is None or second is None:
        return None
    return (first.date() - second.date()).days


def _format_temporal(value: _datetime, kind: str) -> str:
    if kind == "date":
        return value.strftime("%Y-%m-%d")
    if kind == "time":
        return value.strftime("%H:%M:%S")
    return value.strftime("%Y-%m-%d %H:%M:%S")


def _sqlite_temporal(name: str, args) -> object:
    if not args:
        return None
    if args[0] is None:
        return None
    value = _parse_temporal(args[0])
    if value is None:
        return None
    for modifier in args[1:]:
        if modifier is None:
            return None
        value = _apply_temporal_modifier(value, modifier)
        if value is None:
            return None
    if name == "date":
        return _format_temporal(value, "date")
    if name == "time":
        return _format_temporal(value, "time")
    if name == "datetime":
        return _format_temporal(value, "datetime")
    if name == "julianday":
        return value.toordinal() + 1721424.5 + (
            value.hour * 3600 + value.minute * 60 + value.second
        ) / 86400.0
    if name == "unixepoch":
        epoch = _datetime(1970, 1, 1)
        return int((value - epoch).total_seconds())
    return None


def _sqlite_strftime(fmt, args) -> str | None:
    if fmt is None or not args or args[0] is None:
        return None
    value = _parse_temporal(args[0])
    if value is None:
        return None
    for modifier in args[1:]:
        if modifier is None:
            return None
        value = _apply_temporal_modifier(value, modifier)
        if value is None:
            return None
    replacements = {
        "%Y": f"{value.year:04d}",
        "%m": f"{value.month:02d}",
        "%d": f"{value.day:02d}",
        "%H": f"{value.hour:02d}",
        "%M": f"{value.minute:02d}",
        "%S": f"{value.second:02d}",
        "%j": f"{value.timetuple().tm_yday:03d}",
        "%w": str((value.weekday() + 1) % 7),
        "%s": str(int((value - _datetime(1970, 1, 1)).total_seconds())),
        "%%": "%",
    }
    output = str(fmt)
    for key, replacement in replacements.items():
        output = output.replace(key, replacement)
    return output


def _sql_quote(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bytes):
        return "X'" + value.hex() + "'"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


def _sql_quote_ident(value) -> str:
    if value is None:
        return "NULL"
    return '"' + str(value).replace('"', '""') + '"'


def _printf_format(fmt, values) -> str | None:
    if fmt is None:
        return None
    text = str(fmt)
    output = []
    total = 0

    def append(piece: str) -> None:
        nonlocal total
        total += len(piece)
        if total > _MAX_TEXT_RESULT:
            raise SQLError("requested string is too large", "54000")
        output.append(piece)

    index = 0
    position = 0
    while index < len(text):
        if text[index] != "%":
            append(text[index])
            index += 1
            continue
        if index + 1 < len(text) and text[index + 1] == "%":
            append("%")
            index += 2
            continue
        match = re.match(r"%(-?\d+)?(?:\.(\d+))?([sdifxoXIL])", text[index:])
        if match is None:
            raise SQLError(f"invalid format string: {text!r}", "22023")
        if position >= len(values):
            raise SQLError("not enough arguments for format string", "22023")
        value = values[position]
        position += 1
        width, precision, conversion = match.groups()
        try:
            width_value = int(width) if width is not None else None
            precision_value = int(precision) if precision is not None else None
        except (ValueError, OverflowError):
            raise SQLError("format width or precision is too large", "54000") from None
        if width_value is not None and abs(width_value) > _MAX_TEXT_RESULT:
            raise SQLError("requested string is too large", "54000")
        if precision_value is not None and precision_value > _MAX_TEXT_RESULT:
            raise SQLError("requested string is too large", "54000")
        if width_value is not None and total + abs(width_value) > _MAX_TEXT_RESULT:
            raise SQLError("requested string is too large", "54000")
        if precision_value is not None and total + precision_value > _MAX_TEXT_RESULT:
            raise SQLError("requested string is too large", "54000")
        if conversion == "I":
            formatted = _sql_quote_ident(value)
        elif conversion == "L":
            formatted = _sql_quote(value)
        elif conversion in ("s",):
            if value is None:
                formatted = ""
            else:
                formatted = str(value)
                if precision_value is not None:
                    formatted = formatted[:precision_value]
                if width_value is not None:
                    formatted = formatted.rjust(width_value)
        else:
            spec = "%" + (width or "") + ("." + precision if precision else "") + conversion
            try:
                formatted = spec % (0 if value is None else value)
            except (TypeError, ValueError):
                raise SQLError(f"invalid format value for {conversion}", "22023") from None
        append(formatted)
        index += match.end()
    return "".join(output)


def _mysql_number_format(value, decimals) -> str | None:
    if value is None:
        return None
    try:
        digits = max(0, int(decimals or 0))
    except (ValueError, OverflowError):
        raise SQLError("invalid decimal count", "22023") from None
    if digits > _MAX_TEXT_RESULT:
        raise SQLError("requested string is too large", "54000")
    text = f"{float(value):,.{digits}f}"
    if len(text) > _MAX_TEXT_RESULT:
        raise SQLError("requested string is too large", "54000")
    return text


def _split_part(text, delimiter, index):
    if text is None or delimiter is None or index is None:
        return None
    position = int(index)
    if position == 0:
        raise SQLError("field position must not be zero", "22023")
    parts = str(text).split(str(delimiter))
    if position < 0:
        return parts[position] if -position <= len(parts) else ""
    return parts[position - 1] if position <= len(parts) else ""


def _check_regex_safety(pattern: str) -> None:
    """Reject nested quantifiers and quantified alternation that may backtrack."""
    depth_stack: list[bool] = []
    in_class = False
    escaped = False
    index = 0
    length = len(pattern)

    def quantifier_at(position: int) -> bool:
        if position >= length:
            return False
        char = pattern[position]
        if char in "*+?":
            return True
        if char == "{":
            close = pattern.find("}", position + 1)
            if close > position + 1:
                body = pattern[position + 1 : close]
                if body.replace(",", "").isdigit():
                    return True
        return False

    while index < length:
        char = pattern[index]
        if escaped:
            escaped = False
            index += 1
            continue
        if char == "\\":
            escaped = True
            index += 1
            continue
        if in_class:
            if char == "]":
                in_class = False
            index += 1
            continue
        if char == "[":
            in_class = True
            index += 1
            continue
        if char == "(":
            depth_stack.append(False)
            index += 1
            if index < length and pattern[index] == "?":
                if pattern.startswith("?P<", index):
                    close_name = pattern.find(">", index + 3)
                    index = length if close_name < 0 else close_name + 1
                else:
                    index += 1
                    if index < length and pattern[index] in ":=!<>":
                        index += 1
            continue
        if char in "*+?{":
            if char in "*+?" or quantifier_at(index):
                if depth_stack:
                    depth_stack[-1] = True
            index += 1
            continue
        if char == "|":
            if depth_stack:
                depth_stack[-1] = True
            index += 1
            continue
        if char == ")":
            inner = depth_stack.pop() if depth_stack else False
            index += 1
            if quantifier_at(index):
                if inner:
                    raise SQLError(
                        "regular expression is too complex or may backtrack",
                        "54001",
                    )
                if index < length and pattern[index] == "?":
                    index += 1
            continue
        index += 1


def _regexp_replace(value, pattern, replacement, flags=None):
    if value is None or pattern is None or replacement is None:
        return None
    text = str(value)
    pattern_text = str(pattern)
    replacement_text = str(replacement)
    if len(text) > _MAX_REGEX_INPUT:
        raise SQLError("regular expression input is too large", "54000")
    if len(pattern_text) > _MAX_REGEX_PATTERN:
        raise SQLError("regular expression pattern is too large", "54000")
    _check_regex_safety(pattern_text)
    count = 0 if "g" in str(flags or "") else 1
    re_flags = 0
    for flag in str(flags or ""):
        if flag == "i":
            re_flags |= re.IGNORECASE
        elif flag == "m":
            re_flags |= re.MULTILINE
        elif flag == "s":
            re_flags |= re.DOTALL
    try:
        compiled = re.compile(pattern_text, re_flags)
        pieces = []
        total = 0
        last = 0
        matches = 0
        for match in compiled.finditer(text):
            if count and matches >= count:
                break
            start, end = match.span()
            segment = text[last:start]
            if total + len(segment) > _MAX_TEXT_RESULT:
                raise SQLError("requested string is too large", "54000")
            pieces.append(segment)
            total += len(segment)
            expanded = match.expand(replacement_text)
            if total + len(expanded) > _MAX_TEXT_RESULT:
                raise SQLError("requested string is too large", "54000")
            pieces.append(expanded)
            total += len(expanded)
            last = end
            matches += 1
            if count and matches >= count:
                break
        tail = text[last:]
        if total + len(tail) > _MAX_TEXT_RESULT:
            raise SQLError("requested string is too large", "54000")
        pieces.append(tail)
        return "".join(pieces)
    except re.error as error:
        raise SQLError(f"invalid regular expression: {error}", "22023") from None


def _translate(value, source, target):
    if value is None or source is None or target is None:
        return None
    mapping = {}
    for index, character in enumerate(str(source)):
        mapping[ord(character)] = (
            str(target)[index] if index < len(str(target)) else None
        )
    return str(value).translate(mapping)


def _initcap(value):
    if value is None:
        return None
    return re.sub(
        r"[A-Za-z0-9]+", lambda match: match.group(0).capitalize(), str(value)
    )


def _hash_hex(value, algorithm: str) -> str | None:
    if value is None:
        return None
    data = value if isinstance(value, bytes) else str(value).encode("utf-8")
    return hashlib.new(algorithm, data).hexdigest()


def _hex_value(value, upper: bool) -> str | None:
    if value is None:
        return None
    if isinstance(value, bytes):
        data = value
    elif isinstance(value, int):
        data = format(value, "x").encode("ascii")
        text = data.decode("ascii")
        return text.upper() if upper else text
    else:
        data = str(value).encode("utf-8")
    text = data.hex()
    return text.upper() if upper else text


def _unhex_value(value) -> bytes | None:
    if value is None:
        return None
    try:
        return bytes.fromhex(str(value))
    except ValueError:
        return None


def _extract_field(field, value):
    if value is None:
        return None
    if not isinstance(value, (_date, _datetime)):
        value = _parse_temporal(value)
        if value is None:
            return None
    if isinstance(value, _datetime):
        moment = value.replace(tzinfo=None)
    else:
        moment = _datetime(value.year, value.month, value.day)
    name = str(field).lower()
    if name == "year":
        return moment.year
    if name == "month":
        return moment.month
    if name == "day":
        return moment.day
    if name == "hour":
        return moment.hour
    if name == "minute":
        return moment.minute
    if name == "second":
        return moment.second + moment.microsecond / 1_000_000
    if name == "milliseconds":
        return moment.second * 1000 + moment.microsecond / 1000
    if name == "microseconds":
        return moment.second * 1_000_000 + moment.microsecond
    if name == "dow":
        return (moment.weekday() + 1) % 7
    if name == "isodow":
        return moment.weekday() + 1
    if name == "doy":
        return moment.timetuple().tm_yday
    if name == "week":
        return moment.isocalendar().week
    if name == "isoyear":
        return moment.isocalendar().year
    if name == "quarter":
        return (moment.month - 1) // 3 + 1
    if name == "decade":
        return moment.year // 10
    if name == "century":
        return (moment.year - 1) // 100 + 1
    if name == "millennium":
        return (moment.year - 1) // 1000 + 1
    if name == "epoch":
        return (moment - _datetime(1970, 1, 1)).total_seconds()
    if name in ("timezone", "timezone_hour", "timezone_minute"):
        return 0
    if name == "year_month":
        return moment.year * 100 + moment.month
    if name == "day_hour":
        return moment.day * 100 + moment.hour
    if name == "day_minute":
        return moment.day * 10000 + moment.hour * 100 + moment.minute
    if name == "day_second":
        return (
            moment.day * 1_000_000
            + moment.hour * 10000
            + moment.minute * 100
            + moment.second
        )
    if name == "hour_minute":
        return moment.hour * 100 + moment.minute
    if name == "hour_second":
        return moment.hour * 10000 + moment.minute * 100 + moment.second
    if name == "minute_second":
        return moment.minute * 100 + moment.second
    raise SQLError(f"unsupported EXTRACT field: {field}", "22023")


def _current_temporal(name: str) -> str:
    value = _now_utc()
    if name in ("current_date", "curdate"):
        return _format_temporal(value, "date")
    if name in ("current_time", "curtime", "localtime"):
        return _format_temporal(value, "time")
    return _format_temporal(value, "datetime")


def _distance(left, right, metric: str) -> float:
    a = np.asarray(left, dtype=float)
    b = np.asarray(right, dtype=float)
    if a.shape != b.shape:
        raise SQLError("vector distance operands have different dimensions", "22000")
    if metric == "cosine":
        denominator = float(np.linalg.norm(a) * np.linalg.norm(b))
        if denominator == 0:
            return 0.0
        return 1.0 - float(np.dot(a, b) / denominator)
    return float(np.linalg.norm(a - b))


_ASCII_LOWER = str.maketrans(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"
)


def _like(
    value,
    pattern,
    case_insensitive: bool = False,
    escape=None,
    trailing_escape_error: bool = False,
) -> bool:
    if value is None or pattern is None:
        return False
    value = str(value)
    pattern = str(pattern)
    if escape is not None:
        escape = str(escape)
        if len(escape) != 1:
            raise SQLError("ESCAPE must be a single character", "22025")
    if case_insensitive:
        value = value.translate(_ASCII_LOWER)
        pattern = pattern.translate(_ASCII_LOWER)
        if escape is not None:
            escape = escape.translate(_ASCII_LOWER)
    if escape is not None and escape not in pattern:
        escape = None
    if escape is None and "_" not in pattern:
        if "%" not in pattern:
            return value == pattern
        parts = pattern.split("%")
        position = 0
        for index, part in enumerate(parts):
            if not part:
                continue
            if index == 0:
                if not value.startswith(part):
                    return False
                position = len(part)
            elif index == len(parts) - 1:
                return value.endswith(part) and len(value) - len(part) >= position
            else:
                found = value.find(part, position)
                if found < 0:
                    return False
                position = found + len(part)
        return True
    if escape is None:
        value_index = pattern_index = 0
        wildcard = -1
        resume = 0
        while value_index < len(value):
            if pattern_index < len(pattern) and pattern[pattern_index] == "%":
                wildcard = pattern_index
                resume = value_index
                pattern_index += 1
            elif pattern_index < len(pattern) and (
                pattern[pattern_index] == "_"
                or pattern[pattern_index] == value[value_index]
            ):
                value_index += 1
                pattern_index += 1
            elif wildcard >= 0:
                pattern_index = wildcard + 1
                resume += 1
                value_index = resume
            else:
                return False
        while pattern_index < len(pattern) and pattern[pattern_index] == "%":
            pattern_index += 1
        return pattern_index == len(pattern)
    tokens = []
    index = 0
    while index < len(pattern):
        char = pattern[index]
        if char == escape:
            index += 1
            if index >= len(pattern):
                if trailing_escape_error:
                    raise SQLError(
                        "LIKE pattern must not end with escape character",
                        "22025",
                    )
                return False
            tokens.append(("literal", pattern[index]))
            index += 1
        elif char == "%":
            tokens.append(("any",))
            index += 1
        elif char == "_":
            tokens.append(("one",))
            index += 1
        else:
            tokens.append(("literal", char))
            index += 1
    value_index = token_index = 0
    wildcard = -1
    resume = 0
    while value_index < len(value):
        if token_index < len(tokens):
            token = tokens[token_index]
            if token[0] == "any":
                wildcard = token_index
                resume = value_index
                token_index += 1
                continue
            if token[0] == "one" or token[1] == value[value_index]:
                value_index += 1
                token_index += 1
                continue
        if wildcard >= 0:
            token_index = wildcard + 1
            resume += 1
            value_index = resume
        else:
            return False
    while token_index < len(tokens) and tokens[token_index][0] == "any":
        token_index += 1
    return token_index == len(tokens)


_NO_CONSTANT = object()


def _constant_value(expression, params, engine):
    if isinstance(expression, Literal):
        return expression.value
    if isinstance(expression, Param):
        try:
            return engine._param(params, expression.name)
        except Exception:
            return _NO_CONSTANT
    return _NO_CONSTANT


def _like_tokens(value: str, tokens) -> bool:
    value_index = token_index = 0
    wildcard = -1
    resume = 0
    length = len(value)
    token_count = len(tokens)
    while value_index < length:
        if token_index < token_count:
            token = tokens[token_index]
            kind = token[0]
            if kind == "any":
                wildcard = token_index
                resume = value_index
                token_index += 1
                continue
            if kind == "one" or token[1] == value[value_index]:
                value_index += 1
                token_index += 1
                continue
        if wildcard >= 0:
            token_index = wildcard + 1
            resume += 1
            value_index = resume
        else:
            return False
    while token_index < token_count and tokens[token_index][0] == "any":
        token_index += 1
    return token_index == token_count


def _glob_tokens(pattern: str):
    """Tokenize a SQLite GLOB pattern: ``*``, ``?``, and ``[...]`` classes."""
    tokens = []
    index = 0
    length = len(pattern)
    while index < length:
        char = pattern[index]
        if char == "*":
            tokens.append(("any",))
            index += 1
        elif char == "?":
            tokens.append(("one",))
            index += 1
        elif char == "[":
            cursor = index + 1
            negate = False
            if cursor < length and pattern[cursor] == "^":
                negate = True
                cursor += 1
            ranges = []
            if cursor < length and pattern[cursor] == "]":
                ranges.append(("]", "]"))
                cursor += 1
            closed = False
            while cursor < length:
                if pattern[cursor] == "]":
                    closed = True
                    cursor += 1
                    break
                low = pattern[cursor]
                if (
                    cursor + 2 < length
                    and pattern[cursor + 1] == "-"
                    and pattern[cursor + 2] != "]"
                ):
                    ranges.append((low, pattern[cursor + 2]))
                    cursor += 3
                else:
                    ranges.append((low, low))
                    cursor += 1
            if not closed:
                tokens.append(("never",))
                return tokens
            tokens.append(("class", negate, tuple(ranges)))
            index = cursor
        else:
            tokens.append(("literal", char))
            index += 1
    return tokens


def _glob_match_tokens(value: str, tokens) -> bool:
    value_index = 0
    token_index = 0
    wildcard = -1
    resume = 0
    while value_index < len(value):
        if token_index < len(tokens):
            token = tokens[token_index]
            kind = token[0]
            if kind == "any":
                wildcard = token_index
                resume = value_index
                token_index += 1
                continue
            if kind == "never":
                return False
            if kind == "one":
                value_index += 1
                token_index += 1
                continue
            if kind == "literal":
                if token[1] == value[value_index]:
                    value_index += 1
                    token_index += 1
                    continue
            else:
                char = value[value_index]
                hit = any(low <= char <= high for low, high in token[2])
                if hit != token[1]:
                    value_index += 1
                    token_index += 1
                    continue
        if wildcard >= 0:
            token_index = wildcard + 1
            resume += 1
            value_index = resume
        else:
            return False
    while token_index < len(tokens) and tokens[token_index][0] == "any":
        token_index += 1
    return token_index == len(tokens)


def _glob(value, pattern) -> bool:
    """Match a value against a case-sensitive SQLite GLOB pattern."""
    if value is None or pattern is None:
        return False
    return _glob_match_tokens(str(value), _glob_tokens(str(pattern)))


def _compile_glob_match(pattern: str):
    tokens = _glob_tokens(pattern)
    if all(token[0] == "literal" for token in tokens):
        target = "".join(token[1] for token in tokens)
        return lambda text: text == target
    if tokens and tokens[-1][0] == "any" and all(
        token[0] == "literal" for token in tokens[:-1]
    ):
        head = "".join(token[1] for token in tokens[:-1])
        return lambda text: text.startswith(head)
    return lambda text: _glob_match_tokens(text, tokens)


def _compile_like_match(case_insensitive: bool, pattern: str):
    if case_insensitive:
        pattern = pattern.translate(_ASCII_LOWER)
    if "_" not in pattern:
        if "%" not in pattern:
            if case_insensitive:

                def match_exact(text):
                    return text.translate(_ASCII_LOWER) == pattern

            else:

                def match_exact(text):
                    return text == pattern

            return match_exact
        parts = tuple(pattern.split("%"))
        last = len(parts) - 1
        if case_insensitive:

            def match_parts(text):
                text = text.translate(_ASCII_LOWER)
                position = 0
                for index, part in enumerate(parts):
                    if not part:
                        continue
                    if index == 0:
                        if not text.startswith(part):
                            return False
                        position = len(part)
                    elif index == last:
                        return (
                            text.endswith(part)
                            and len(text) - len(part) >= position
                        )
                    else:
                        found = text.find(part, position)
                        if found < 0:
                            return False
                        position = found + len(part)
                return True

        else:

            def match_parts(text):
                position = 0
                for index, part in enumerate(parts):
                    if not part:
                        continue
                    if index == 0:
                        if not text.startswith(part):
                            return False
                        position = len(part)
                    elif index == last:
                        return (
                            text.endswith(part)
                            and len(text) - len(part) >= position
                        )
                    else:
                        found = text.find(part, position)
                        if found < 0:
                            return False
                        position = found + len(part)
                return True

        return match_parts
    tokens = tuple(
        ("any",)
        if char == "%"
        else ("one",)
        if char == "_"
        else ("literal", char)
        for char in pattern
    )
    if case_insensitive:

        def match_tokens(text):
            return _like_tokens(text.translate(_ASCII_LOWER), tokens)

    else:

        def match_tokens(text):
            return _like_tokens(text, tokens)

    return match_tokens


class Engine:
    def __init__(
        self,
        db: MyceliumDB,
        catalog: Catalog,
        budget=None,
        dialect=None,
        allow_unsafe_fsync: bool | None = None,
        calibration=None,
    ):
        self._base_db = db
        self.db = db
        # Every engine is one session: temporary tables, views, triggers, and
        # attached databases stay local to it while permanent schema objects
        # stay shared through the catalog root.
        self.catalog = catalog.session()
        self.adapter = resolve_sql_adapter(dialect)
        self.dialect = self.adapter.dialect
        self.budget = SearchBudget.from_dict(budget) if budget is not None else None
        if calibration is not None and not isinstance(
            calibration, SearchCalibration
        ):
            calibration = SearchCalibration.from_receipt(calibration)
        self.calibration = calibration
        self._synchronous = int(PRAGMA_DEFAULTS["synchronous"])
        self._foreign_keys = int(PRAGMA_DEFAULTS["foreign_keys"])
        self._legacy_alter_table = 0
        self._recursive_triggers = 0
        self._journal_mode = str(
            catalog.pragma("journal_mode", PRAGMA_DEFAULTS["journal_mode"])
        )
        if allow_unsafe_fsync is None:
            allow_unsafe_fsync = os.environ.get(
                "MYCELIUM_SQL_ALLOW_UNSAFE_FSYNC", ""
            ).lower() in ("1", "true", "yes", "on")
        self._allow_unsafe_fsync = bool(allow_unsafe_fsync)
        if self._base_db.store.fsync:
            self._base_db.store.fsync = self._fsync_for_synchronous(
                self._synchronous
            )
        self._apply_journal_mode()
        self._last_plan = None
        self._last_explain = None
        self._transaction = None
        self._transaction_failed = False
        self._last_insert_rowid = 0
        self._last_changes = 0
        self._session_nonce = _uuid.uuid4().hex[:12]
        self._outer_rows: list[dict] = []
        self._cte_scope: dict[str, Materialized] = {}
        self._affinity_cache: dict[str, str] | None = None
        self._view_stack: set[str] = set()
        self._trigger_rows: list[dict] = []
        self._alias_orders: dict[str, list] = {}
        self._trigger_stack: list[str] = []
        self._trigger_depth = 0
        self._parse_cache: dict[str, object] = {}
        self._shape_cache: dict[str, object] = {}
        self._parse_cache_bytes = 0
        self._param_names_cache: dict[object, tuple] = {}
        self._plan_memo: dict[tuple[int, int], tuple] = {}
        self._autoincrement_cache: dict[tuple[int, int], tuple] = {}
        self._insert_plan_memo: dict[tuple[int, int], tuple] = {}
        self._insert_fast_memo: dict[int, tuple] = {}
        self._point_update_memo: dict[tuple[int, int], tuple] = {}
        self._point_plan_memo: dict[tuple, tuple] = {}
        self._schema_generation = 0
        self._schema_stamp = self.catalog.schema_stamp()
        self._point_plan_quick: dict[object, tuple] = {}
        self._point_plan_fast: dict[int, tuple] = {}
        self._order_plan_quick: dict[object, tuple] = {}

    _PARSE_CACHE_LIMIT = 256
    _SHAPE_CACHE_LIMIT = 512
    _PARSE_CACHE_BYTES = 1_000_000
    _PLAN_MEMO_LIMIT = 256
    _AUTOINCREMENT_CACHE_LIMIT = 256
    _INSERT_PLAN_MEMO_LIMIT = 256
    _POINT_UPDATE_MEMO_LIMIT = 256

    def _reset_schema_plans(self) -> None:
        """Drop this connection's plans after any schema change."""
        self._schema_generation += 1
        self._plan_memo.clear()
        self._point_plan_memo.clear()
        self._point_plan_quick.clear()
        self._point_plan_fast.clear()
        self._insert_plan_memo.clear()
        self._insert_fast_memo.clear()
        self._point_update_memo.clear()
        self._autoincrement_cache.clear()
        self._order_plan_quick.clear()

    def _invalidate_schema_plans(self) -> None:
        """Drop plans whose answer can change with schema, triggers, or FKs."""
        self._schema_stamp = self.catalog.bump_schema_stamp()
        self._reset_schema_plans()
        self._affinity_cache = None

    def _sync_schema_plans(self) -> None:
        """Notice DDL run by another session on the shared catalog."""
        stamp = self.catalog.schema_stamp()
        if stamp != self._schema_stamp:
            self._schema_stamp = stamp
            self._reset_schema_plans()
            self._affinity_cache = None

    def _required_param_names(self, statement) -> tuple:
        """Return every parameter name bound by a statement, cached per shape."""
        shape_key = getattr(statement, "_shape_key", None)
        if shape_key is not None:
            cached = self._param_names_cache.get(shape_key)
            if cached is not None:
                return cached
        names = getattr(statement, "_param_names", None)
        if not isinstance(names, tuple):
            names = _param_names(statement)
            try:
                object.__setattr__(statement, "_param_names", names)
            except (AttributeError, TypeError):
                pass
        if shape_key is not None:
            if len(self._param_names_cache) >= self._SHAPE_CACHE_LIMIT:
                self._param_names_cache.clear()
            self._param_names_cache[shape_key] = names
        return names

    def _validate_params(self, statement, params) -> None:
        """Reject missing bindings before execution, even on an empty table."""
        for name in self._required_param_names(statement):
            self._param(params, name)

    def _select_shape(self, statement, table) -> tuple[bool, frozenset[str] | None]:
        """The two AST walks a plain SELECT needs, remembered per statement.

        Both answers are pure functions of an immutable statement and the table
        it reads. A repeated statement hands back the same object, and a
        literal rebind hands back a new object under the same shape key, so the
        entry is keyed on whichever of those identifies the statement. Together
        the walks were 38% of a 20-key IN select. Holding the statement in the
        entry keeps its id unique for as long as the entry lives.
        """
        shape_key = getattr(statement, "_shape_key", None)
        holder = statement if shape_key is None else shape_key
        key = (id(statement) if shape_key is None else shape_key, id(table))
        entry = self._plan_memo.get(key)
        if (
            entry is not None
            and entry[1] is table
            and (entry[0] is statement if shape_key is None else entry[0] == shape_key)
        ):
            return entry[2]
        qualify = self._needs_qualified(statement)
        needed = None if qualify else self._needed_columns(statement, table)
        if needed is not None and self._names_a_table(needed, statement):
            # `SELECT d FROM documents d` asks for the whole row, so every
            # column of the alias is needed.
            needed = None
        shape = (qualify, None if needed is None else frozenset(needed))
        if len(self._plan_memo) >= self._PLAN_MEMO_LIMIT:
            self._plan_memo.clear()
        self._plan_memo[key] = (holder, table, shape)
        return shape

    def _parse_cached(self, sql: str):
        statement = self._parse_cache.get(sql)
        if statement is not None:
            return statement
        shape_key, shape_values = literal_shape(sql)
        if shape_key is not None:
            cached = self._shape_cache.get(shape_key)
            if cached is not None:
                rebound = rebind_literals(cached, shape_values)
                if rebound is not None:
                    # The tree is frozen and has no slots, so the stamp is the
                    # only field that is set after construction.
                    object.__setattr__(rebound, "_shape_key", shape_key)
                    return rebound
        statement = parse(sql, self.adapter)
        size = len(sql)
        if size <= self._PARSE_CACHE_BYTES and _ast_is_immutable(statement):
            if (
                len(self._parse_cache) >= self._PARSE_CACHE_LIMIT
                or self._parse_cache_bytes + size > self._PARSE_CACHE_BYTES
            ):
                self._parse_cache.clear()
                self._parse_cache_bytes = 0
            self._parse_cache[sql] = statement
            self._parse_cache_bytes += size
            if shape_key is not None and _shape_matches(statement, shape_values):
                if len(self._shape_cache) >= self._SHAPE_CACHE_LIMIT:
                    self._shape_cache.clear()
                object.__setattr__(statement, "_shape_key", shape_key)
                self._shape_cache[shape_key] = statement
        return statement

    def fork(self) -> "Engine":
        """Return a connection-local engine; the base database stays shared."""
        clone = Engine(
            self._base_db,
            self.catalog,
            dialect=self.adapter,
            allow_unsafe_fsync=self._allow_unsafe_fsync,
            calibration=self.calibration,
        )
        clone.budget = self.budget
        clone._synchronous = self._synchronous
        clone._foreign_keys = self._foreign_keys
        clone._legacy_alter_table = self._legacy_alter_table
        clone._recursive_triggers = self._recursive_triggers
        if clone._base_db.store.fsync:
            clone._base_db.store.fsync = clone._fsync_for_synchronous(
                clone._synchronous
            )
        return clone

    def calibration_for(self, db: MyceliumDB):
        """Return the configured calibration when it matches this database."""
        calibration = self.calibration
        if calibration is None:
            return None
        try:
            calibration.validate_for(db.store.index_name, db.dim)
        except ValueError:
            return None
        return calibration

    @property
    def in_transaction(self) -> bool:
        return self._transaction is not None

    @property
    def transaction_status(self) -> str:
        if self._transaction is None:
            return "I"
        return "E" if self._transaction_failed else "T"

    def fail_transaction(self) -> None:
        if self._transaction is not None:
            self._transaction_failed = True

    def close_transaction(self) -> None:
        if self._transaction is None:
            return
        try:
            self._transaction.rollback()
        finally:
            self._transaction = None
            self._transaction_failed = False
            self.db = self._base_db

    def _begin(self) -> Result:
        if self._transaction is not None:
            raise SQLError("transaction already in progress", "25001")
        self._transaction = self._base_db.transaction()
        self.db = self._transaction
        self._transaction_failed = False
        return Result((), (), "BEGIN")

    def _commit(self) -> Result:
        if self._transaction is None:
            return Result((), (), "COMMIT")
        if self._transaction_failed:
            self.close_transaction()
            return Result((), (), "ROLLBACK")
        transaction = self._transaction
        try:
            self._check_deferred_foreign_keys()
            transaction.commit()
        except Exception:
            transaction.rollback()
            raise
        finally:
            self._transaction = None
            self._transaction_failed = False
            self.db = self._base_db
        return Result((), (), "COMMIT")

    def _rollback(self) -> Result:
        if self._transaction is None:
            return Result((), (), "ROLLBACK")
        transaction = self._transaction
        try:
            transaction.rollback()
        finally:
            self._transaction = None
            self._transaction_failed = False
            self.db = self._base_db
        return Result((), (), "ROLLBACK")

    def _savepoint(self, statement: SavepointStatement) -> Result:
        if self._transaction is None:
            raise SQLError(
                "SAVEPOINT can only be used in transaction blocks", "25P01"
            )
        if self._transaction_failed and statement.action != "rollback_to":
            raise SQLError(
                "current transaction is aborted, commands ignored until end of transaction block",
                "25P02",
            )
        try:
            if statement.action == "savepoint":
                self._transaction.savepoint(statement.name)
                tag = "SAVEPOINT"
            elif statement.action == "release":
                self._transaction.release_savepoint(statement.name)
                tag = "RELEASE"
            else:
                self._transaction.rollback_to_savepoint(statement.name)
                self._transaction_failed = False
                tag = "ROLLBACK"
        except KeyError:
            raise SQLError(
                f"savepoint does not exist: {statement.name}", "3B001"
            ) from None
        return Result((), (), tag)

    def execute(self, sql: str, params=None, max_rows: int | None = None) -> Result:
        statement = None
        try:
            statement = self._parse_cached(sql)
            result = self._run_statement(statement, params, max_rows)
            # The row cap is part of the result contract. Some compiled fast
            # paths build their rows without consulting it, so apply it once
            # more at the door; a capped result keeps its column shape.
            if (
                max_rows is not None
                and max_rows >= 0
                and isinstance(statement, SelectStatement)
                and len(result.rows) > max_rows
            ):
                rows = result.rows[:max_rows]
                return Result(result.columns, rows, f"SELECT {len(rows)}")
            return result
        except Exception as error:
            nested_begin = (
                isinstance(statement, TransactionStatement)
                and statement.kind == "BEGIN"
            )
            if self._transaction is not None and not nested_begin:
                self._transaction_failed = True
            if isinstance(error, (SQLError, SQLSyntaxError)):
                raise
            if isinstance(error, RecursionError):
                raise SQLError("statement nesting is too deep", "54001") from None
            if isinstance(error, OverflowError):
                raise SQLError("numeric value is out of range", "22003") from None
            if isinstance(error, MemoryError):
                raise SQLError("statement is too large", "54000") from None
            if isinstance(error, ValueError):
                raise SQLError(str(error) or "invalid value", "22023") from None
            raise

    def _run_statement(
        self, statement, params=None, max_rows: int | None = None
    ) -> Result:
        if isinstance(statement, TransactionStatement):
            if statement.kind == "BEGIN":
                return self._begin()
            if self._transaction_failed:
                if statement.kind == "ROLLBACK":
                    return self._rollback()
                return self._commit()
            return self._commit() if statement.kind == "COMMIT" else self._rollback()
        if isinstance(statement, SavepointStatement):
            return self._savepoint(statement)
        if self._transaction_failed:
            raise SQLError(
                "current transaction is aborted, commands ignored until end of transaction block",
                "25P02",
            )
        self._validate_params(statement, params)
        self._sync_schema_plans()
        if isinstance(statement, SelectStatement):
            return self._select(statement, params, max_rows)
        if isinstance(statement, CreateTableStatement):
            return self._create_table(statement)
        if isinstance(statement, CreateViewStatement):
            return self._create_view(statement)
        if isinstance(statement, DropViewStatement):
            return self._drop_view(statement)
        if isinstance(statement, CreateTriggerStatement):
            return self._create_trigger(statement)
        if isinstance(statement, DropTriggerStatement):
            return self._drop_trigger(statement)
        if isinstance(statement, CreateIndexStatement):
            return self._create_index(statement)
        if isinstance(statement, DropIndexStatement):
            return self._drop_index(statement)
        if isinstance(statement, AlterTableStatement):
            return self._alter_table(statement)
        if isinstance(statement, TruncateStatement):
            return self._truncate(statement)
        if isinstance(statement, DropTableStatement):
            return self._drop_table(statement)
        if isinstance(statement, InsertStatement):
            return self._insert(statement, params, max_rows)
        if isinstance(statement, UpdateStatement):
            return self._update(statement, params, max_rows)
        if isinstance(statement, DeleteStatement):
            return self._delete(statement, params, max_rows)
        if isinstance(statement, ExplainStatement):
            return self._explain(statement, params)
        if isinstance(statement, ShowStatement):
            return self._show(statement)
        if isinstance(statement, PragmaStatement):
            return self._pragma(statement, params)
        if isinstance(statement, AttachStatement):
            return self._attach(statement, params)
        if isinstance(statement, DetachStatement):
            return self._detach(statement)
        if statement.__class__.__name__ == "SetStatement":
            return Result((), (), "SET")
        if statement.__class__.__name__ == "DiscardStatement":
            return Result((), (), f"DISCARD {statement.what.upper()}")
        raise SQLError(f"unsupported statement: {statement.__class__.__name__}")

    def describe(self, sql: str) -> tuple[ResultColumn, ...]:
        self._sync_schema_plans()
        statement = self._parse_cached(sql)
        if isinstance(statement, SelectStatement):
            return self._select_columns(statement)
        if isinstance(statement, (InsertStatement, UpdateStatement, DeleteStatement)):
            if statement.returning is not None:
                table = self._table(statement.table)
                return self._returning_columns(table, statement.returning)
            return ()
        if isinstance(statement, ExplainStatement):
            return (ResultColumn("QUERY PLAN", OID_JSON, -1),)
        if isinstance(statement, ShowStatement):
            return self._show_columns(statement)
        if isinstance(statement, PragmaStatement):
            return self._pragma_columns(statement.name)
        return ()

    @property
    def last_insert_rowid(self):
        return self._last_insert_rowid

    @property
    def changes(self) -> int:
        return self._last_changes

    def _param(self, params, name) -> object:
        if isinstance(name, int):
            if isinstance(params, dict):
                raise SQLError(f"positional parameter ${name} needs a list", "42P02")
            if params is None or name - 1 >= len(params):
                raise SQLError(f"missing parameter ${name}", "42P02")
            return params[name - 1]
        if not isinstance(params, dict) or name not in params:
            raise SQLError(f"missing parameter :{name}", "42P02")
        return params[name]

    def _variable(self, name: str) -> str:
        if not self.adapter.supports_system_variables():
            raise SQLError(f"unknown system variable: {name}", "42704")
        value = self.adapter.system_variable(name)
        if value is None:
            raise SQLError(f"unknown system variable: {name}", "42704")
        return value

    def _table(self, name: str) -> Table:
        try:
            return self.catalog.table(name)
        except KeyError as error:
            raise SQLError(f"relation does not exist: {name}", "42P01") from error

    def _table_sources(self, table: Table, alias: str) -> list[SourceColumn]:
        sources = [
            SourceColumn(alias, column.name, _oid_for_type(column.data_type))
            for column in table.columns
        ]
        if self.adapter.has_rowid():
            sources.append(
                SourceColumn(alias, "rowid", OID_TEXT, visible=False)
            )
        return sources

    def field_list(
        self, table_name: str, pattern: str | None = None
    ) -> tuple[ResultColumn, ...]:
        table = self._table(table_name)
        columns = []
        for column in table.columns:
            if not _like_matches(column.name, pattern):
                continue
            oid = _oid_for_type(column.data_type)
            columns.append(ResultColumn(column.name, oid, TYPE_SIZES[oid]))
        return tuple(columns)

    def _write_check(self, statement: str) -> None:
        if getattr(self.db, "readonly", False):
            raise SQLError(
                f"cannot execute {statement} in a read-only transaction", "25006"
            )

    def _attached_table(self, table: Table) -> bool:
        return any(
            attached.db is table.db
            for attached in self.catalog.attached.values()
        )

    def _write_table(self, name: str) -> Table:
        table = self._table(name)
        if table.db is not None:
            if not self._attached_table(table):
                raise SQLError(
                    f"table {table.name} is read-only in this catalog", "0A000"
                )
            if self._transaction is not None:
                raise SQLError(
                    "attached writes are not supported inside a transaction",
                    "0A000",
                )
            if getattr(table.db, "readonly", False):
                raise SQLError(
                    f"table {table.name} is read-only in this catalog", "0A000"
                )
        return table

    def _write_catalog(self, name: str) -> Catalog:
        if "." not in name:
            return self.catalog
        schema = name.rsplit(".", 1)[0].lower()
        if schema in ("main", "public"):
            return self.catalog
        attached = self.catalog.attached.get(schema)
        if attached is None:
            raise SQLError(f"unknown database: {schema}", "1")
        return attached.catalog

    def _write_schema(self, name: str) -> None:
        if "." in name:
            schema = name.rsplit(".", 1)[0].lower()
            if schema not in ("main", "public"):
                raise SQLError(
                    "attached views and triggers are not supported", "0A000"
                )

    def _catalog_for_table(self, table: Table) -> Catalog:
        if table.db is None:
            return self.catalog
        for attached in self.catalog.attached.values():
            if attached.catalog.tables.get(table.name.lower()) is table:
                return attached.catalog
        return self.catalog

    def _db_for_catalog(self, catalog: Catalog):
        if catalog is self.catalog:
            return self._base_db
        for attached in self.catalog.attached.values():
            if attached.catalog is catalog:
                return attached.db
        return self._base_db

    @staticmethod
    def _target_db(table: Table, db):
        return table.db or db

    def _attach(self, statement: AttachStatement, params) -> Result:
        if self._transaction is not None:
            raise SQLError("ATTACH is not supported inside a transaction", "0A000")
        schema = statement.schema.lower()
        if schema in ("main", "temp", "local", "public") or schema.startswith(
            "sqlite_"
        ):
            raise SQLError(f"cannot attach database with reserved name: {schema}", "1")
        if schema in self.catalog.attached:
            raise SQLError(f"database {schema} is already in use", "1")
        path = self._eval(statement.path, {}, params)
        if not isinstance(path, str) or not path:
            raise SQLError("database path must be a non-empty string", "22023")
        if path.lower().endswith((".sqlite", ".sqlite3")):
            raise SQLError(
                "SQLite files are not supported; attach a Mycelium snapshot", "0A000"
            )
        try:
            if Path(path).resolve() == Path(self._base_db.path).resolve():
                raise SQLError("cannot attach the primary database", "1")
        except OSError:
            pass
        resolved = Path(path).resolve()
        shared = None
        for table in self.catalog.tables.values():
            if table.db is None:
                continue
            if Path(table.db.path).resolve() == resolved:
                shared = table.db
                break
        if shared is None:
            try:
                db = (
                    MyceliumDB.open_portable(path)
                    if looks_portable(path)
                    else MyceliumDB.open(path, readonly=False)
                )
            except Exception as error:
                raise SQLError(
                    f"cannot open database {path}: {error}", "58030"
                ) from None
        else:
            db = shared
        try:
            catalog = Catalog.from_store(db)
            for table in catalog.tables.values():
                table.db = db
            self.catalog.add_attached(
                schema, Path(path), db, catalog, owned=shared is None
            )
        except ValueError as error:
            if shared is None:
                db.close()
            raise SQLError(str(error), "1") from None
        except Exception:
            if shared is None:
                db.close()
            raise
        self._invalidate_schema_plans()
        return Result((), (), "ATTACH")

    def _detach(self, statement: DetachStatement) -> Result:
        if self._transaction is not None:
            raise SQLError("DETACH is not supported inside a transaction", "0A000")
        schema = statement.schema.lower()
        if schema in ("main", "temp", "local", "public"):
            raise SQLError(f"cannot detach database {schema}", "1")
        try:
            attached = self.catalog.detach(schema)
        except KeyError:
            raise SQLError(f"no such database: {schema}", "1") from None
        attached.close()
        self._invalidate_schema_plans()
        return Result((), (), "DETACH")

    def _primary_table(self) -> Table | None:
        for table in self.catalog.tables.values():
            if table.db is None:
                return table
        return None

    def _create_table(self, statement: CreateTableStatement) -> Result:
        self._invalidate_schema_plans()
        self._write_check("CREATE TABLE")
        if self._transaction is not None:
            raise SQLError("DDL is not supported inside a transaction", "0A000")
        target_catalog = self._write_catalog(statement.table)
        target_db = self._db_for_catalog(target_catalog)
        name = statement.table.split(".")[-1]
        if target_catalog.has_view(name):
            raise SQLError(f"relation {name} already exists", "42P07")
        existing = target_catalog.tables.get(name.lower())
        if existing is not None and existing.declared:
            if statement.if_not_exists:
                return Result((), (), "CREATE TABLE")
            raise SQLError(f"table {existing.name} already exists", "42P07")
        if statement.temporary:
            # Temporary rows share the index with other sessions, so they live
            # under a session-specific prefix. Two sessions may both create a
            # table named ``scratch`` without colliding or purging each other.
            prefix = (
                f"{name.lower()}{TABLE_SEPARATOR}tmp"
                f"{self._session_nonce}{TABLE_SEPARATOR}"
            )
        elif existing is not None:
            prefix = existing.prefix
        elif name.lower() == "documents":
            prefix = ""
        else:
            prefix = f"{name.lower()}{TABLE_SEPARATOR}"
        columns = []
        key_columns = []
        key_types = []
        vector = None
        explicit_autoincrement = False
        integer_key = False
        seen = set()
        for definition in statement.columns:
            if definition.name.lower() in seen:
                raise SQLError(
                    f"duplicate column name: {definition.name}", "42701"
                )
            seen.add(definition.name.lower())
            data_type = self.adapter.column_type(definition.data_type)
            nullable = not definition.not_null
            if definition.autoincrement:
                if not definition.primary_key:
                    raise SQLError(
                        "AUTOINCREMENT requires a primary key", "42601"
                    )
                if data_type != "bigint":
                    raise SQLError(
                        "AUTOINCREMENT requires an INTEGER primary key", "0A000"
                    )
                explicit_autoincrement = True
            if definition.primary_key:
                if data_type not in ("text", "bigint"):
                    raise SQLError(
                        "primary key must be TEXT or INTEGER", "0A000"
                    )
                if data_type == "bigint":
                    declared = definition.data_type.lower().split("(", 1)[0].strip()
                    if declared in ("serial", "bigserial") or self.dialect.name == "sqlite":
                        integer_key = True
                key_columns.append(definition.name)
                key_types.append(data_type)
                nullable = False
            if data_type == "vector":
                if vector is not None:
                    raise SQLError(
                        "table has more than one vector column", "42601"
                    )
                dimension = _declared_dimension(definition.data_type)
                if dimension is not None and dimension != target_db.dim:
                    raise SQLError(
                        f"vector column {definition.name} declares {dimension} "
                        f"dimensions but the collection has {target_db.dim}",
                        "22000",
                    )
                vector = definition.name
                nullable = False
            columns.append(
                Column(
                    definition.name,
                    data_type,
                    nullable,
                    definition.data_type,
                    definition.default,
                    definition.has_default,
                )
            )
        if not key_columns:
            raise SQLError("CREATE TABLE needs a primary key", "42601")
        if len(key_columns) > 1 and explicit_autoincrement:
            raise SQLError(
                "AUTOINCREMENT requires a single-column primary key", "0A000"
            )
        autoincrement = False
        if len(key_columns) == 1:
            if explicit_autoincrement:
                autoincrement = True
            elif key_types[0] == "bigint":
                if not integer_key:
                    raise SQLError(
                        "INTEGER primary keys require AUTOINCREMENT", "0A000"
                    )
                autoincrement = True
        if statement.without_rowid and autoincrement:
            raise SQLError(
                "WITHOUT ROWID cannot be combined with AUTOINCREMENT", "0A000"
            )
        table = Table(
            statement.table.split(".")[-1],
            key_columns[0],
            vector,
            target_db.dim,
            columns,
            declared=True,
            without_rowid=statement.without_rowid,
            autoincrement=autoincrement,
            prefix=prefix,
            key_columns=tuple(key_columns),
            temporary=statement.temporary,
        )
        for definition in statement.foreign_keys:
            for column_name in definition.columns:
                self._column(table, column_name)
            is_self = "." not in definition.parent and (
                definition.parent.lower() == table.name.lower()
            )
            if is_self:
                parent_table = table
            else:
                try:
                    parent_table = (
                        self.catalog.table(definition.parent)
                        if "." in definition.parent
                        else target_catalog.table(definition.parent)
                    )
                except KeyError:
                    parent_table = None
            parent_columns = ()
            if parent_table is not None:
                parent_key = parent_table.primary_key()
                parent_columns = (
                    tuple(definition.parent_columns)
                    if definition.parent_columns
                    else parent_key
                )
                if len(parent_columns) != len(definition.columns):
                    raise SQLError(
                        "foreign key column count must match the parent primary key",
                        "0A000",
                    )
                normalized = tuple(
                    self._column(parent_table, name).name for name in parent_columns
                )
                if tuple(name.lower() for name in normalized) != tuple(
                    name.lower() for name in parent_key
                ):
                    raise SQLError(
                        "foreign keys must reference the parent primary key",
                        "0A000",
                    )
                parent_columns = normalized
            table.foreign_keys.append(
                ForeignKey(
                    definition.name,
                    tuple(definition.columns),
                    definition.parent,
                    parent_columns,
                    definition.on_delete,
                    definition.on_update,
                    definition.deferrable,
                    definition.initially,
                )
            )
        table.db = target_db if target_catalog is not self.catalog else None
        target_catalog.add(table)
        target_catalog.save_schema()
        self._affinity_cache = None
        return Result((), (), "CREATE TABLE")

    def _view_query(self, view: View):
        if view.query is None:
            if not view.sql.strip():
                raise SQLError(
                    f"view definition is not available: {view.name}", "42P01"
                )
            parsed = parse(view.sql, self.adapter)
            if not isinstance(parsed, CreateViewStatement):
                raise SQLError(
                    f"view definition is not a CREATE VIEW: {view.name}", "42P01"
                )
            view.query = parsed.query
        return view.query

    def _create_view(self, statement: CreateViewStatement) -> Result:
        self._write_check("CREATE VIEW")
        if self._transaction is not None:
            raise SQLError("DDL is not supported inside a transaction", "0A000")
        self._write_schema(statement.name)
        name = statement.name.split(".")[-1]
        if self.catalog.tables.get(name.lower()) is not None:
            raise SQLError(f"relation {name} already exists", "42P07")
        if self.catalog.has_view(name):
            if statement.if_not_exists:
                return Result((), (), "CREATE VIEW")
            raise SQLError(f"view {name} already exists", "42P07")
        view = View(
            name,
            statement.sql,
            statement.query,
            temporary=statement.temporary,
        )
        self.catalog.add_view(view)
        self.catalog.save_schema()
        self._invalidate_schema_plans()
        return Result((), (), "CREATE VIEW")

    def _drop_view(self, statement: DropViewStatement) -> Result:
        self._write_check("DROP VIEW")
        if self._transaction is not None:
            raise SQLError("DDL is not supported inside a transaction", "0A000")
        self._write_schema(statement.name)
        name = statement.name.split(".")[-1]
        if not self.catalog.has_view(name):
            if statement.if_exists:
                return Result((), (), "DROP VIEW")
            raise SQLError(f"view does not exist: {statement.name}", "42P01")
        self.catalog.remove_view(name)
        self._invalidate_schema_plans()
        return Result((), (), "DROP VIEW")

    def _trigger_statement(self, trigger: Trigger) -> CreateTriggerStatement:
        if trigger.statement is None:
            parsed = parse(trigger.sql, self.adapter)
            if not isinstance(parsed, CreateTriggerStatement):
                raise SQLError(
                    f"trigger definition is not a CREATE TRIGGER: {trigger.name}",
                    "42P01",
                )
            trigger.statement = parsed
        return trigger.statement

    def _create_trigger(self, statement: CreateTriggerStatement) -> Result:
        self._write_check("CREATE TRIGGER")
        if self._transaction is not None:
            raise SQLError("DDL is not supported inside a transaction", "0A000")
        self._write_schema(statement.name)
        self._write_schema(statement.table)
        table = self.catalog.tables.get(statement.table.lower().split(".")[-1])
        if table is None:
            if self.catalog.has_view(statement.table):
                raise SQLError("triggers on views are not supported", "0A000")
            raise SQLError(
                f"relation does not exist: {statement.table}", "42P01"
            )
        if self.catalog.has_trigger(statement.name):
            if statement.if_not_exists:
                return Result((), (), "CREATE TRIGGER")
            raise SQLError(
                f"trigger {statement.name} already exists", "42P07"
            )
        trigger = Trigger(
            statement.name,
            table.name,
            statement.timing,
            statement.event,
            statement.sql,
            statement=statement,
            # A trigger on a temporary table belongs to that session too; it
            # must never leak into the shared catalog or the schema file.
            temporary=statement.temporary or table.temporary,
        )
        self.catalog.add_trigger(trigger)
        self.catalog.save_schema()
        self._invalidate_schema_plans()
        return Result((), (), "CREATE TRIGGER")

    def _drop_trigger(self, statement: DropTriggerStatement) -> Result:
        self._write_check("DROP TRIGGER")
        if self._transaction is not None:
            raise SQLError("DDL is not supported inside a transaction", "0A000")
        self._write_schema(statement.name)
        if not self.catalog.has_trigger(statement.name):
            if statement.if_exists:
                return Result((), (), "DROP TRIGGER")
            raise SQLError(
                f"trigger does not exist: {statement.name}", "42P01"
            )
        self.catalog.remove_trigger(statement.name)
        self._invalidate_schema_plans()
        return Result((), (), "DROP TRIGGER")

    def _trigger_row(self, table: Table, old, new) -> dict:
        row = {}
        for alias, values in (("old", old), ("new", new)):
            for column in table.columns:
                row[_qualify(alias, column.name)] = (
                    None if values is None else values.get(column.name)
                )
        return row

    def _fire_triggers(self, table, timing, event, old, new, params) -> None:
        triggers = [
            trigger
            for trigger in self.catalog.triggers_for(table.name)
            if trigger.timing == timing and trigger.event == event
        ]
        if not triggers:
            return
        row = self._trigger_row(table, old, new)
        for trigger in triggers:
            key = trigger.name.lower()
            if key in self._trigger_stack and not self._recursive_triggers:
                continue
            statement = self._trigger_statement(trigger)
            if statement.when is not None and not self._truth(
                self._eval(statement.when, row, params)
            ):
                continue
            if self._trigger_depth >= 32:
                raise SQLError(
                    "trigger recursion limit exceeded", "54001"
                )
            self._trigger_depth += 1
            self._trigger_stack.append(key)
            self._trigger_rows.append(row)
            try:
                self._run_statement(statement.body, params)
            finally:
                self._trigger_rows.pop()
                self._trigger_stack.pop()
                self._trigger_depth -= 1

    def _create_index(self, statement: CreateIndexStatement) -> Result:
        self._invalidate_schema_plans()
        self._write_check("CREATE INDEX")
        if self._transaction is not None:
            raise SQLError("DDL is not supported inside a transaction", "0A000")
        table = self._write_table(statement.table)
        target_catalog = self._catalog_for_table(table)
        name = statement.index.split(".")[-1]
        if name.lower() == f"{table.name}_pkey".lower():
            raise SQLError(
                f"index {name} conflicts with the primary-key index", "42P07"
            )
        for index in table.indexes:
            if index.name.lower() == name.lower():
                if statement.if_not_exists:
                    return Result((), (), "CREATE INDEX")
                raise SQLError(f"index {index.name} already exists", "42P07")
        columns = []
        for column_name in statement.columns:
            column = self._column(table, column_name)
            if column.name in columns:
                raise SQLError(
                    f"duplicate column in index: {column.name}", "42701"
                )
            columns.append(column.name)
        if statement.unique and tuple(columns) != table.primary_key():
            raise SQLError(
                "unique indexes are limited to the primary key", "0A000"
            )
        method = (statement.method or "btree").lower()
        if method not in ("btree", "mycelium", "hash"):
            raise SQLError(f"unsupported index method: {method}", "0A000")
        table.indexes.append(
            Index(name, tuple(columns), statement.unique, method)
        )
        target_catalog.save_schema()
        self._ensure_payload_index(table)
        return Result((), (), "CREATE INDEX")

    def _ensure_payload_index(self, table: Table) -> None:
        """A declared index answers lookups, so build the payload index it implies."""
        db = table.db if table.db is not None else self._base_db
        if db is None or getattr(db, "readonly", False):
            return
        store = getattr(db, "store", None)
        if store is None or getattr(store, "_payload_index", None) is not None:
            return
        if not hasattr(db, "build_payload_index"):
            return
        db.build_payload_index()

    def _drop_index(self, statement: DropIndexStatement) -> Result:
        self._invalidate_schema_plans()
        self._write_check("DROP INDEX")
        if self._transaction is not None:
            raise SQLError("DDL is not supported inside a transaction", "0A000")
        name = statement.index.split(".")[-1].lower()
        catalogs = [self.catalog]
        if statement.table:
            catalogs = [self._write_catalog(statement.table)]
        else:
            catalogs.extend(
                attached.catalog for attached in self.catalog.attached.values()
            )
        matches = []
        for catalog in catalogs:
            for table in catalog.tables.values():
                if (
                    statement.table
                    and table.name.lower() != statement.table.split(".")[-1].lower()
                ):
                    continue
                if name == f"{table.name}_pkey".lower():
                    raise SQLError(
                        f"cannot drop primary-key index {statement.index}", "2BP01"
                    )
                for index in table.indexes:
                    if index.name.lower() == name:
                        matches.append((catalog, table, index))
        if not matches:
            if statement.if_exists:
                return Result((), (), "DROP INDEX")
            raise SQLError(f"index does not exist: {statement.index}", "42704")
        if len(matches) > 1:
            raise SQLError(f"index name is ambiguous: {statement.index}", "42702")
        catalog, table, index = matches[0]
        table.indexes = [item for item in table.indexes if item is not index]
        catalog.save_schema()
        if catalog is not self.catalog:
            self.catalog.save_schema()
        self._affinity_cache = None
        return Result((), (), "DROP INDEX")

    def _alter_table(self, statement: AlterTableStatement) -> Result:
        self._invalidate_schema_plans()
        self._write_check("ALTER TABLE")
        if self._transaction is not None:
            raise SQLError("DDL is not supported inside a transaction", "0A000")
        if statement.action == "rename_table":
            return self._rename_table(statement)
        if statement.action == "rename_column":
            return self._rename_column(statement)
        if statement.action == "drop_column":
            return self._drop_column(statement)
        table = self._write_table(statement.table)
        target_catalog = self._catalog_for_table(table)
        definition = statement.column
        if definition is None:
            raise SQLError("ALTER TABLE action is missing", "42601")
        if table.has_column(definition.name):
            if getattr(statement, "if_not_exists", False):
                return Result((), (), "ALTER TABLE")
            raise SQLError(
                f"column {definition.name} already exists", "42701"
            )
        data_type = self.adapter.column_type(definition.data_type)
        if definition.primary_key:
            raise SQLError("ALTER TABLE cannot add a primary key", "0A000")
        if definition.autoincrement:
            raise SQLError("ALTER TABLE cannot add AUTOINCREMENT", "0A000")
        if definition.not_null:
            raise SQLError(
                "ALTER TABLE ADD COLUMN with NOT NULL needs a default", "0A000"
            )
        if data_type == "vector":
            raise SQLError("ALTER TABLE cannot add a vector column", "0A000")
        table.columns.append(
            Column(
                definition.name,
                data_type,
                True,
                definition.data_type,
                definition.default,
                definition.has_default,
            )
        )
        table.declared = True
        target_catalog.save_schema()
        self._affinity_cache = None
        return Result((), (), "ALTER TABLE")

    def _truncate(self, statement: TruncateStatement) -> Result:
        self._write_check("TRUNCATE")
        if self._transaction is not None:
            raise SQLError("DDL is not supported inside a transaction", "0A000")
        table = self._write_table(statement.table)
        target = table.db or self._base_db
        page = _scan_ref_page(
            target,
            prefix=table.prefix or None,
            limit=max(1, len(target)),
        )
        keys = [
            item.key
            for item in page.items
            if self._table_key_visible(table, item.key)
        ]
        if keys:
            target.delete_many(keys)
        self._last_changes = len(keys)
        return Result((), (), "TRUNCATE TABLE")

    def _rename_fk_parent(
        self,
        parent: str,
        old: str,
        new: str,
        schema: str,
        catalog_schema: str,
    ) -> str:
        parts = parent.rsplit(".", 1)
        if parts[-1].lower() != old.lower():
            return parent
        if len(parts) == 1:
            return new if catalog_schema.lower() == schema.lower() else parent
        prefix = parts[0].lower()
        if prefix == schema.lower() or (
            schema.lower() == "main" and prefix in ("main", "public")
        ):
            return f"{parts[0]}.{new}"
        return parent

    def _rename_table(self, statement: AlterTableStatement) -> Result:
        table = self._write_table(statement.table)
        target_catalog = self._catalog_for_table(table)
        new_name = statement.new_name
        if not new_name:
            raise SQLError("ALTER TABLE RENAME needs a new name", "42601")
        old_name = table.name
        old_key = old_name.lower()
        new_key = new_name.lower()
        if new_key != old_key:
            if new_key in target_catalog.tables:
                raise SQLError(f"table {new_name} already exists", "42P07")
            if target_catalog.has_view(new_name):
                raise SQLError(f"relation {new_name} already exists", "42P07")
        new_prefix = "" if new_key == "documents" else f"{new_key}{TABLE_SEPARATOR}"
        if new_prefix != table.prefix and any(
            other is not table and other.prefix == new_prefix
            for other in target_catalog.tables.values()
        ):
            raise SQLError(f"table prefix for {new_name} is already in use", "42P07")

        target = table.db or self._base_db
        operations = []
        page = _scan_ref_page(
            target,
            prefix=table.prefix or None,
            limit=max(1, len(target)),
            include_vectors=True,
        )
        for item in page.items:
            if not self._table_key_visible(table, item.key):
                continue
            suffix = item.key[len(table.prefix) :] if table.prefix else item.key
            new_storage = f"{new_prefix}{suffix}"
            if new_storage == item.key:
                continue
            operations.append(
                {
                    "op": "put",
                    "key": new_storage,
                    "vector": item.vector,
                    "payload": item.payload,
                }
            )
            operations.append({"op": "delete", "key": item.key})
        if operations:
            self._apply_operations(operations, target)

        target_catalog.tables.pop(old_key, None)
        table.name = new_name
        table.prefix = new_prefix
        target_catalog.add(table)

        catalogs = [target_catalog]
        if target_catalog is not self.catalog:
            catalogs.append(self.catalog)
        schema = (
            "main"
            if target_catalog is self.catalog
            else next(
                (
                    attached.schema
                    for attached in self.catalog.attached.values()
                    if attached.catalog is target_catalog
                ),
                "main",
            )
        )
        for catalog in catalogs:
            catalog_schema = (
                "main"
                if catalog is self.catalog
                else next(
                    (
                        attached.schema
                        for attached in self.catalog.attached.values()
                        if attached.catalog is catalog
                    ),
                    "main",
                )
            )
            for candidate in catalog.tables.values():
                candidate.foreign_keys = [
                    replace(
                        foreign_key,
                        parent=self._rename_fk_parent(
                            foreign_key.parent,
                            old_name,
                            new_name,
                            schema,
                            catalog_schema,
                        ),
                    )
                    for foreign_key in candidate.foreign_keys
                ]

        for trigger in target_catalog.triggers.values():
            if trigger.table.lower().split(".")[-1] == old_key:
                trigger.table = new_name
                trigger.sql = _rewrite_sql_references(
                    trigger.sql,
                    old_name,
                    new_name,
                    self.dialect,
                    table=True,
                    trigger=True,
                    on_only=bool(self._legacy_alter_table),
                )
                trigger.statement = None
            elif not self._legacy_alter_table:
                trigger.sql = _rewrite_sql_references(
                    trigger.sql,
                    old_name,
                    new_name,
                    self.dialect,
                    table=True,
                )
                trigger.statement = None
        if not self._legacy_alter_table:
            for view in target_catalog.views.values():
                view.sql = _rewrite_sql_references(
                    view.sql,
                    old_name,
                    new_name,
                    self.dialect,
                    table=True,
                )
                view.query = None

        target_catalog.save_schema()
        if target_catalog is not self.catalog:
            self.catalog.save_schema()
        self._affinity_cache = None
        return Result((), (), "ALTER TABLE")

    def _rename_column(self, statement: AlterTableStatement) -> Result:
        table = self._write_table(statement.table)
        target_catalog = self._catalog_for_table(table)
        old_name = statement.old_name
        new_name = statement.new_name
        if not old_name or not new_name:
            raise SQLError("ALTER TABLE RENAME COLUMN needs both names", "42601")
        old_column = self._column(table, old_name)
        old_name = old_column.name
        if old_name == new_name:
            return Result((), (), "ALTER TABLE")
        if any(
            column.name.lower() == new_name.lower() and column is not old_column
            for column in table.columns
        ):
            raise SQLError(f"column {new_name} already exists", "42701")

        primary_key = table.primary_key()
        is_key = old_name.lower() in {name.lower() for name in primary_key}
        is_vector = (
            table.vector is not None
            and old_name.lower() == table.vector.lower()
        )
        table.columns = [
            replace(column, name=new_name) if column is old_column else column
            for column in table.columns
        ]
        if table.key.lower() == old_name.lower():
            table.key = new_name
        if is_vector:
            table.vector = new_name
        table.key_columns = tuple(
            new_name if name.lower() == old_name.lower() else name
            for name in table.key_columns
        )
        table.indexes = [
            replace(
                index,
                columns=tuple(
                    new_name if name.lower() == old_name.lower() else name
                    for name in index.columns
                ),
            )
            for index in table.indexes
        ]
        table.foreign_keys = [
            replace(
                foreign_key,
                columns=tuple(
                    new_name if name.lower() == old_name.lower() else name
                    for name in foreign_key.columns
                ),
                parent_columns=(
                    tuple(
                        new_name if name.lower() == old_name.lower() else name
                        for name in foreign_key.parent_columns
                    )
                    if self._foreign_key_parent(table, foreign_key) is table
                    else foreign_key.parent_columns
                ),
            )
            for foreign_key in table.foreign_keys
        ]

        catalogs = [target_catalog]
        if target_catalog is not self.catalog:
            catalogs.append(self.catalog)
        for catalog in catalogs:
            for candidate in catalog.tables.values():
                if candidate is table:
                    continue
                candidate.foreign_keys = [
                    replace(
                        foreign_key,
                        parent_columns=tuple(
                            new_name if name.lower() == old_name.lower() else name
                            for name in foreign_key.parent_columns
                        ),
                    )
                    if self._foreign_key_parent(candidate, foreign_key) is table
                    else foreign_key
                    for foreign_key in candidate.foreign_keys
                ]

        for trigger in target_catalog.triggers.values():
            trigger.sql = _rewrite_sql_references(
                trigger.sql,
                old_name,
                new_name,
                self.dialect,
                table=False,
            )
            trigger.statement = None
        for view in target_catalog.views.values():
            view.sql = _rewrite_sql_references(
                view.sql,
                old_name,
                new_name,
                self.dialect,
                table=False,
            )
            view.query = None

        if not is_key and not is_vector:
            target = table.db or self._base_db
            operations = []
            page = _scan_ref_page(
                target,
                prefix=table.prefix or None,
                limit=max(1, len(target)),
                include_vectors=True,
            )
            for item in page.items:
                if not self._table_key_visible(table, item.key):
                    continue
                payload = dict(item.payload) if isinstance(item.payload, dict) else {}
                if old_name not in payload:
                    continue
                payload[new_name] = payload.pop(old_name)
                operations.append(
                    {
                        "op": "put",
                        "key": item.key,
                        "vector": item.vector,
                        "payload": payload,
                    }
                )
            if operations:
                self._apply_operations(operations, target)

        target_catalog.save_schema()
        if target_catalog is not self.catalog:
            self.catalog.save_schema()
        self._affinity_cache = None
        return Result((), (), "ALTER TABLE")

    def _drop_column(self, statement: AlterTableStatement) -> Result:
        table = self._write_table(statement.table)
        target_catalog = self._catalog_for_table(table)
        try:
            column = table.column(statement.old_name or "")
        except KeyError:
            if statement.if_exists:
                return Result((), (), "ALTER TABLE")
            raise SQLError(
                f"column does not exist: {statement.old_name}", "42703"
            ) from None
        name = column.name
        if name.lower() in {item.lower() for item in table.primary_key()}:
            raise SQLError(f"cannot drop primary-key column {name}", "2BP01")
        if table.vector is not None and name.lower() == table.vector.lower():
            raise SQLError(f"cannot drop vector column {name}", "2BP01")
        for index in table.indexes:
            if name.lower() in {item.lower() for item in index.columns}:
                raise SQLError(
                    f"cannot drop column {name}: index {index.name} depends on it",
                    "2BP01",
                )
        for foreign_key in table.foreign_keys:
            if name.lower() in {item.lower() for item in foreign_key.columns}:
                raise SQLError(
                    f"cannot drop column {name}: a foreign key depends on it",
                    "2BP01",
                )
        for candidate in target_catalog.tables.values():
            if candidate is table:
                continue
            for foreign_key in candidate.foreign_keys:
                if (
                    self._foreign_key_parent(candidate, foreign_key) is table
                    and name.lower()
                    in {item.lower() for item in foreign_key.parent_columns}
                ):
                    raise SQLError(
                        f"cannot drop column {name}: a foreign key depends on it",
                        "2BP01",
                    )
        for view in target_catalog.views.values():
            if _sql_mentions_reference(view.sql, name, self.dialect):
                raise SQLError(
                    f"cannot drop column {name}: view {view.name} depends on it",
                    "2BP01",
                )
        for trigger in target_catalog.triggers.values():
            if _sql_mentions_reference(trigger.sql, name, self.dialect):
                raise SQLError(
                    f"cannot drop column {name}: trigger {trigger.name} depends on it",
                    "2BP01",
                )

        table.columns = [
            item for item in table.columns if item.name.lower() != name.lower()
        ]
        target = table.db or self._base_db
        operations = []
        page = _scan_ref_page(
            target,
            prefix=table.prefix or None,
            limit=max(1, len(target)),
            include_vectors=True,
        )
        for item in page.items:
            if not self._table_key_visible(table, item.key):
                continue
            payload = dict(item.payload) if isinstance(item.payload, dict) else {}
            if name not in payload:
                continue
            payload.pop(name)
            operations.append(
                {
                    "op": "put",
                    "key": item.key,
                    "vector": item.vector,
                    "payload": payload,
                }
            )
        if operations:
            self._apply_operations(operations, target)
        target_catalog.save_schema()
        if target_catalog is not self.catalog:
            self.catalog.save_schema()
        self._affinity_cache = None
        return Result((), (), "ALTER TABLE")

    def _drop_table(self, statement: DropTableStatement) -> Result:
        self._invalidate_schema_plans()
        self._write_check("DROP TABLE")
        if self._transaction is not None:
            raise SQLError(
                "DDL is not supported inside a transaction", "0A000"
            )
        target_catalog = self._write_catalog(statement.table)
        name = statement.table.split(".")[-1]
        table = target_catalog.tables.get(name.lower())
        if statement.temporary and (table is None or not table.temporary):
            # MySQL's DROP TEMPORARY TABLE never touches a permanent table.
            if statement.if_exists:
                return Result((), (), "DROP TABLE")
            raise SQLError(f"table does not exist: {statement.table}", "42P01")
        if table is None:
            if statement.if_exists:
                return Result((), (), "DROP TABLE")
            raise SQLError(f"relation does not exist: {statement.table}", "42P01")
        self._purge_table(target_catalog, table)
        target_catalog.save_schema()
        return Result((), (), "DROP TABLE")

    def _purge_table(self, catalog, table: Table) -> None:
        """Delete a table's rows, triggers, and catalog entry."""
        target = table.db or self._base_db
        page = _scan_ref_page(
            target,
            prefix=table.prefix or None,
            limit=max(1, len(target)),
        )
        keys = [
            item.key
            for item in page.items
            if self._table_key_visible(table, item.key)
        ]
        if keys:
            target.delete_many(keys)
        catalog.remove_triggers_for(table.name)
        catalog.remove(table.name)

    def close(self) -> None:
        """End the session: temporary tables and their rows go away."""
        catalogs = [self.catalog]
        catalogs.extend(
            attached.catalog for attached in self.catalog.attached.values()
        )
        for catalog in catalogs:
            temporary = [
                table
                for table in catalog.tables.values()
                if table.temporary
            ]
            if not temporary:
                continue
            for table in temporary:
                self._purge_table(catalog, table)
            catalog.save_schema()
        for catalog in catalogs:
            for name, view in list(catalog.views.items()):
                if view.temporary:
                    catalog.views.pop(name, None)
            for name, trigger in list(catalog.triggers.items()):
                if trigger.temporary:
                    catalog.triggers.pop(name, None)
        self.catalog.close_attached()

    def _column(self, table: Table, name: str):
        try:
            return table.column(name)
        except KeyError:
            raise SQLError(f"column does not exist: {name}", "42703") from None

    def _existing_row(self, table: Table, key: str) -> dict | None:
        try:
            vector, payload = _get_ref(
                table.db or self.db, self._storage_key(table, key)
            )
        except KeyError:
            return None
        payload = payload if isinstance(payload, dict) else {}
        row = {**payload}
        self._apply_key(table, row, key)
        if table.vector is not None:
            row[table.vector] = vector
        for column in table.columns:
            row.setdefault(column.name, None)
        return row

    @staticmethod
    def _primary_columns(table: Table):
        return table.key_columns if table.key_columns else (table.key,)

    def _scalar_key(self, table: Table, key: str):
        try:
            column = self._primary_columns(table)[0]
            if table.column(column).data_type == "bigint":
                return int(key)
        except (KeyError, TypeError, ValueError):
            pass
        return key

    def _key_values(self, table: Table, key: str):
        if len(self._primary_columns(table)) == 1:
            return (self._scalar_key(table, key),)
        return _decode_composite_key(str(key))

    def _key_from_values(self, table: Table, values) -> str:
        values = tuple(values)
        if len(values) != len(self._primary_columns(table)):
            raise ValueError("wrong number of primary-key values")
        if len(values) == 1:
            return str(values[0])
        return _encode_composite_key(values)

    def _row_key(self, table: Table, row: dict) -> str:
        columns = self._primary_columns(table)
        values = tuple(row.get(name) for name in columns)
        if len(values) == 1:
            return str(values[0])
        return _encode_composite_key(values)

    def _apply_key(self, table: Table, row: dict, key: str) -> None:
        columns = self._primary_columns(table)
        for name, value in zip(columns, self._key_values(table, key)):
            row[name] = value

    def _display_key(self, table: Table, key: str):
        values = self._key_values(table, key)
        return values[0] if len(values) == 1 else values

    def _key_label(self, table: Table, key: str) -> str:
        values = self._key_values(table, key)
        if len(values) == 1:
            return str(values[0])
        return "(" + ", ".join(str(value) for value in values) + ")"

    def _rowid_value(self, table: Table, key: str):
        display = self._display_key(table, key)
        return display[0] if isinstance(display, tuple) else display

    def _storage_key(self, table: Table, key) -> str:
        if isinstance(key, _RowValue):
            raise SQLError("cannot store a row value in a column", "42804")
        return f"{table.prefix}{key}"

    def _display_storage_key(self, table: Table, key: str):
        if table.prefix and key.startswith(table.prefix):
            return key[len(table.prefix) :]
        return key

    def _table_key_visible(self, table: Table, key: str) -> bool:
        if table.prefix:
            return key.startswith(table.prefix)
        return TABLE_SEPARATOR not in key

    def _foreign_key_parent(self, table: Table, foreign_key: ForeignKey):
        if "." not in foreign_key.parent and (
            foreign_key.parent.lower() == table.name.lower()
        ):
            return table
        try:
            return self.catalog.table(foreign_key.parent)
        except KeyError:
            return None

    def _foreign_key_parent_columns(
        self, table: Table, foreign_key: ForeignKey
    ) -> tuple[Table | None, tuple[str, ...]]:
        parent = self._foreign_key_parent(table, foreign_key)
        if parent is None:
            return None, ()
        parent_key = parent.primary_key()
        columns = foreign_key.parent_columns or parent_key
        if len(columns) != len(foreign_key.columns) or len(columns) != len(parent_key):
            raise SQLError(
                "foreign key column count must match the parent primary key", "0A000"
            )
        normalized = tuple(self._column(parent, name).name for name in columns)
        if tuple(name.lower() for name in normalized) != tuple(
            name.lower() for name in parent_key
        ):
            raise SQLError(
                "foreign keys must reference the parent primary key", "0A000"
            )
        return parent, normalized

    def _foreign_key_values(self, row: dict, foreign_key: ForeignKey):
        return tuple(row.get(name) for name in foreign_key.columns)

    def _foreign_key_parent_exists(
        self,
        table: Table,
        foreign_key: ForeignKey,
        row: dict,
        pending: dict | None = None,
    ) -> bool:
        parent, parent_columns = self._foreign_key_parent_columns(table, foreign_key)
        if parent is None:
            raise SQLError(
                f"foreign key parent table does not exist: {foreign_key.parent}",
                "42P01",
            )
        values = self._foreign_key_values(row, foreign_key)
        if any(value is None for value in values):
            return True
        coerced = []
        for column_name, value in zip(parent_columns, values):
            column = parent.column(column_name)
            coerced.append(
                self.adapter.coerce_value(
                    value, column.data_type, column.declared_type
                )
            )
        parent_key = self._key_from_values(parent, coerced)
        if pending is not None and parent is table and parent_key in pending:
            return True
        source = parent.db or self.db
        try:
            _get_ref(source, self._storage_key(parent, parent_key))
        except KeyError:
            return False
        return True

    def _foreign_key_deferred(self, foreign_key: ForeignKey) -> bool:
        return (
            foreign_key.deferrable
            and foreign_key.initially == "DEFERRED"
            and self._transaction is not None
        )

    def _check_foreign_keys(
        self, table: Table, row: dict, pending: dict | None = None
    ) -> None:
        if not self._foreign_keys:
            return
        for foreign_key in table.foreign_keys:
            if self._foreign_key_deferred(foreign_key):
                continue
            if not self._foreign_key_parent_exists(table, foreign_key, row, pending):
                columns = ", ".join(foreign_key.columns)
                raise SQLError(
                    "FOREIGN KEY constraint failed: "
                    f"{table.name}.({columns}) -> {foreign_key.parent}",
                    "23503",
                )

    def _foreign_key_child_tables(self, parent: Table):
        for table in self.catalog.tables.values():
            if table.db is not None:
                continue
            for foreign_key in table.foreign_keys:
                if "." in foreign_key.parent:
                    continue
                if foreign_key.parent.lower() == parent.name.lower():
                    yield table, foreign_key

    def _foreign_key_delete_plan(
        self, table: Table, keys, *, replace: bool = False
    ) -> tuple[list, list]:
        deletes = []
        updates = []
        seen = {(table.name.lower(), str(key)) for key in keys}
        pending = [str(key) for key in keys]

        def matches(row: dict, foreign_key: ForeignKey, parent_values) -> bool:
            values = self._foreign_key_values(row, foreign_key)
            if any(value is None for value in values):
                return False
            return tuple(_key_token(value) for value in values) == tuple(
                _key_token(value) for value in parent_values
            )

        def visit(parent: Table, parent_key: str) -> None:
            parent_values = self._key_values(parent, parent_key)
            for child, foreign_key in self._foreign_key_child_tables(parent):
                for row in self._collection_rows(child):
                    if not matches(row, foreign_key, parent_values):
                        continue
                    child_key = self._row_key(child, row)
                    if child is parent and child_key == parent_key:
                        continue
                    identity = (child.name.lower(), child_key)
                    if identity in seen:
                        continue
                    action = foreign_key.on_delete
                    if action == "RESTRICT" or (
                        action == "NO ACTION" and not replace
                    ):
                        columns = ", ".join(foreign_key.columns)
                        raise SQLError(
                            "FOREIGN KEY constraint failed: "
                            f"{child.name}.({columns}) -> {parent.name}",
                            "23503",
                        )
                    if action == "NO ACTION":
                        # REPLACE reinserts the same parent key, so the child
                        # reference is valid again by the end of the statement.
                        continue
                    if action == "CASCADE":
                        seen.add(identity)
                        deletes.append((child, child_key, row))
                        visit(child, child_key)
                        continue
                    if action in ("SET NULL", "SET DEFAULT"):
                        payload = {
                            name: value
                            for name, value in row.items()
                            if name not in (*child.primary_key(), child.vector)
                        }
                        for column_name in foreign_key.columns:
                            column_def = child.column(column_name)
                            value = (
                                column_def.default
                                if action == "SET DEFAULT"
                                and column_def.has_default
                                else None
                            )
                            if not column_def.nullable and value is None:
                                raise SQLError(
                                    "NOT NULL constraint failed: "
                                    f"{child.name}.{column_name}",
                                    "23502",
                                )
                            payload[column_name] = value
                        seen.add(identity)
                        updates.append((child, child_key, row, payload))

        for key in pending:
            visit(table, key)
        return deletes, updates

    def _apply_operations(self, operations, db=None) -> None:
        target = db or self.db
        if hasattr(target, "write_batch"):
            target.write_batch(operations)
            return
        for operation in operations:
            if operation["op"] == "put":
                target.put(
                    operation["key"],
                    operation["vector"],
                    operation.get("payload"),
                )
            else:
                target.delete(operation["key"])

    def _check_deferred_foreign_keys(self) -> None:
        if not self._foreign_keys:
            return
        violations = self._foreign_key_violations()
        if violations:
            child, key, parent, _ = violations[0]
            raise SQLError(
                "FOREIGN KEY constraint failed: "
                f"{child}.{key} -> {parent}",
                "23503",
            )

    def _foreign_key_violations(self, table: Table | None = None):
        tables = [table] if table is not None else [
            item for item in self.catalog.tables.values() if item.db is None
        ]
        rows = []
        for child in tables:
            for foreign_key in child.foreign_keys:
                for row in self._collection_rows(child):
                    if not self._foreign_key_parent_exists(
                        child, foreign_key, row
                    ):
                        rows.append(
                            (
                                child.name,
                                self._display_key(
                                    child, self._row_key(child, row)
                                ),
                                foreign_key.parent,
                                0,
                            )
                        )
        return rows

    def _autoincrement_token(self, source):
        """Cheap state token that changes when visible keys can change."""
        store = getattr(source, "store", None)
        base = getattr(store, "revision", None)
        if base is None:
            return None
        revision = getattr(source, "revision", None)
        if revision is None:
            return base
        return (base, revision)

    def _scan_autoincrement_max(self, table: Table, source) -> int:
        """Largest numeric key for a table, reading keys without payload copies."""
        largest = 0
        if hasattr(source, "keys"):
            keys = source.keys()
        else:
            records = getattr(source, "_records_refs", None)
            if records is not None:
                keys = (key for key, _vector, _payload in records())
            else:
                keys = (key for key, _vector, _payload in source._records())
        for key in keys:
            if not self._table_key_visible(table, key):
                continue
            key = self._display_storage_key(table, key)
            try:
                value = int(key)
            except (TypeError, ValueError):
                continue
            if value > largest:
                largest = value
        return largest

    def _remember_autoincrement(
        self, table: Table, source, largest: int, token=None
    ) -> None:
        if token is None:
            token = self._autoincrement_token(source)
            if token is None:
                return
        if len(self._autoincrement_cache) >= self._AUTOINCREMENT_CACHE_LIMIT:
            self._autoincrement_cache.clear()
        self._autoincrement_cache[(id(table), id(source))] = (
            table,
            source,
            token,
            largest,
        )

    def _autoincrement_floor(self, table: Table, source) -> int:
        """Cached largest numeric key; scan once until the source changes."""
        token = self._autoincrement_token(source)
        if token is None:
            return self._scan_autoincrement_max(table, source)
        entry = self._autoincrement_cache.get((id(table), id(source)))
        if (
            entry is not None
            and entry[0] is table
            and entry[1] is source
            and entry[2] == token
        ):
            return entry[3]
        largest = self._scan_autoincrement_max(table, source)
        self._remember_autoincrement(table, source, largest, token=token)
        return largest

    def _conflict_target(self, table: Table, columns) -> None:
        if columns is None:
            return
        target = tuple(self._column(table, name).name for name in columns)
        if tuple(name.lower() for name in target) != tuple(
            name.lower() for name in table.primary_key()
        ):
            raise SQLError("ON CONFLICT target must be the primary key", "0A000")

    def _column_default(self, column):
        """The value a column takes when a statement omits it or says DEFAULT.

        A literal default is the value itself. A temporal default
        (``DEFAULT NOW()``) is evaluated here, per row, so every insert
        stamped by the default carries its own timestamp.
        """
        default = column.default
        if isinstance(default, TemporalDefault):
            return _current_temporal(default.name)
        return default if column.has_default else None

    def _insert_plan(self, table: Table, statement: InsertStatement) -> tuple:
        """Column resolution and row shape, remembered per statement and table.

        Every part of it is a pure function of the table's schema, the
        statement, triggers, and the connection's foreign-key switch, and a
        single-row INSERT pays it once per row. A repeated statement hands back
        the same object and a literal rebind hands back a new object under the
        same shape key, so the entry is keyed on whichever of those identifies
        it. DDL, trigger changes, and PRAGMA foreign_keys bump the schema
        generation and invalidate the memo.
        """
        shape_key = getattr(statement, "_shape_key", None)
        holder = statement if shape_key is None else shape_key
        key = (id(statement) if shape_key is None else shape_key, id(table))
        entry = self._insert_plan_memo.get(key)
        if (
            entry is not None
            and entry[1] is table
            and entry[3] == self._schema_generation
            and (entry[0] is statement if shape_key is None else entry[0] == shape_key)
        ):
            return entry[2]
        if statement.default_values:
            columns = []
        else:
            columns = (
                [self._column(table, name) for name in statement.columns]
                if statement.columns is not None
                else list(table.columns)
            )
        if not columns and not statement.default_values:
            raise SQLError("INSERT needs at least one column", "42601")
        if len({column.name.lower() for column in columns}) != len(columns):
            raise SQLError("INSERT has duplicate columns", "42701")
        table_vector = table.vector
        has_triggers = bool(self.catalog.triggers_for(table.name))
        plan = (
            columns,
            [
                (
                    column,
                    column.name,
                    column.data_type.lower() == "vector",
                    self.adapter.coerce_plan(column.data_type, column.declared_type),
                )
                for column in columns
            ],
            [
                column
                for column in table.columns
                if column.has_default and column.name != table_vector
            ],
            (
                [column for column in table.columns if not column.nullable]
                if table.declared
                else []
            ),
            bool(
                statement.returning is not None
                or statement.on_conflict == "update"
                or has_triggers
                or (self._foreign_keys and table.foreign_keys)
            ),
            has_triggers,
        )
        fast = self._insert_fast_plan(
            table,
            statement,
            plan,
            has_triggers,
            len(table.primary_key()) == 1,
        )
        plan = plan + (fast,)
        if len(self._insert_plan_memo) >= self._INSERT_PLAN_MEMO_LIMIT:
            self._insert_plan_memo.clear()
        self._insert_plan_memo[key] = (holder, table, plan, self._schema_generation)
        return plan

    def _insert_fast_plan(
        self, table: Table, statement: InsertStatement, plan, has_triggers, single_primary
    ):
        """Pre-bound row layout for a full-width single-row positional INSERT.

        The general path dispatches on the expression type, rebuilds a row dict,
        and re-checks defaults, constraints, and conflicts for every row. When
        the statement is the plain shape, every one of those answers is already
        fixed, so the descriptor holds the parameter slots, the coercers, and
        the NOT NULL names and the row is built straight from ``params``.
        Anything else keeps the general path.
        """
        if (
            statement.select is not None
            or statement.default_values
            or statement.replace_existing
            or statement.on_conflict is not None
            or statement.returning is not None
            or has_triggers
            or not single_primary
            or not statement.rows
            or len(plan[0]) != len(table.columns)
        ):
            return None
        if self._foreign_keys and table.foreign_keys:
            return None
        columns, column_specs, default_columns = plan[0], plan[1], plan[2]
        if default_columns:
            return None
        if {column.name for column in columns} != {
            column.name for column in table.columns
        }:
            return None
        values = statement.rows[0]
        if len(values) != len(column_specs):
            return None
        slots = []
        for (column, name, is_vector, coerce_column), expression in zip(
            column_specs, values
        ):
            if type(expression) is not Param or type(expression.name) is not int:
                return None
            slots.append((column, name, is_vector, coerce_column, expression.name - 1))
        key_name = table.primary_key()[0]
        key_slot = None
        key_bigint = False
        vector_slot = None
        payload_specs = []
        required = []
        for column, name, is_vector, coerce_column, position in slots:
            if name == key_name:
                key_kind = coercer_fast_kind(coerce_column)
                key_slot = (
                    position,
                    coerce_column,
                    _FAST_COERCER_TYPES[key_kind] if key_kind else None,
                    key_kind == FAST_INTEGER,
                )
                key_bigint = column.data_type == "bigint"
                continue
            if is_vector and name == table.vector:
                vector_slot = position
                continue
            # A second vector column is not the stored vector; the general path
            # keeps it in the payload uncoerced, so this one does too.
            payload_coercer = None if is_vector else coerce_column
            payload_kind = coercer_fast_kind(payload_coercer)
            payload_specs.append(
                (
                    name,
                    position,
                    payload_coercer,
                    _FAST_COERCER_TYPES[payload_kind] if payload_kind else None,
                    payload_kind == FAST_INTEGER,
                )
            )
            if not column.nullable:
                required.append((position, name))
        if key_slot is None:
            return None
        arity = 1 + max(
            [position for _, position, _, _, _ in payload_specs]
            + [key_slot[0]]
            + ([] if vector_slot is None else [vector_slot])
        )
        row_count = len(statement.rows)
        if row_count > 1:
            # A multi-row statement numbers its parameters across every row, so
            # row ``n`` is row 0's slots plus ``n * arity``. Anything else (a
            # literal, a DEFAULT, a gap in the numbering) keeps the general
            # path.
            if arity != len(column_specs):
                return None
            for index in range(1, row_count):
                values = statement.rows[index]
                if len(values) != arity:
                    return None
                for position, expression in enumerate(values):
                    if (
                        type(expression) is not Param
                        or type(expression.name) is not int
                        or expression.name - 1 != index * arity + position
                    ):
                        return None
        plain = (
            tuple((name, position) for name, position, _, _, _ in payload_specs)
            if all(coercer is None for _, _, coercer, _, _ in payload_specs)
            else None
        )
        required_names = frozenset(name for _, name in required)
        return (
            key_slot,
            key_name,
            vector_slot,
            table.vector,
            tuple(payload_specs),
            tuple(required),
            arity,
            (
                np.zeros(table.dim, dtype=float)
                if table.vector is None
                else None
            ),
            plain,
            required_names,
            row_count,
            key_bigint,
        )

    def _insert_fast(
        self, table: Table, target, fast, params, tag: str
    ) -> Result:
        """Apply one pre-planned full-width row without the general row loop."""
        (
            key_slot,
            key_name,
            vector_slot,
            table_vector,
            payload_specs,
            required,
            arity,
            zero_vector,
            plain,
            required_names,
            row_count,
            key_bigint,
        ) = fast
        if len(params) < arity * row_count:
            raise SQLError(
                f"missing parameter ${len(params) + 1}", "42P02"
            )
        position, coerce_key, key_fast_type, key_fast_is_int = key_slot
        rows = [] if row_count > 1 else None
        seen = set() if row_count > 1 else None
        row_one = None
        scalar_types = _SCALAR_PAYLOAD_TYPES
        int_min = INTEGER_MIN
        int_max = INTEGER_MAX
        separator = TABLE_SEPARATOR
        append_row = rows.append if rows is not None else None
        seen_add = seen.add if seen is not None else None
        prefix = table.prefix
        guard_separator = not prefix
        last_key = None
        checker = getattr(target, "key_checker", None)
        contains = target.__contains__ if checker is None else checker()
        zero_rows = None
        vector_matrix = None
        if table_vector is None and row_count > 1:
            zero_rows = np.zeros(
                (row_count,) + zero_vector.shape, dtype=zero_vector.dtype
            )
        if table_vector is not None and row_count > 1:
            # One conversion and one finiteness pass for the whole statement.
            # Anything that is not a plain list of numbers, or that would make
            # the matrix the wrong shape, falls back to the per-row parser so
            # the error code and message stay the ones a single row gives.
            raw_vectors = [
                params[index * arity + vector_slot] for index in range(row_count)
            ]
            if all(
                isinstance(value, (list, tuple, np.ndarray)) for value in raw_vectors
            ):
                try:
                    candidate = np.asarray(raw_vectors, dtype=float)
                except (TypeError, ValueError):
                    candidate = None
                if candidate is not None and candidate.shape == (row_count, table.dim):
                    if not np.isfinite(candidate).all():
                        raise SQLError("vector parameter must be finite", "22000")
                    vector_matrix = candidate
        for index in range(row_count):
            base = index * arity
            key_value = params[base + position]
            if key_value is None:
                raise SQLError(f"INSERT needs a {key_name} value", "23502")
            if (
                key_fast_type is not None
                and type(key_value) is key_fast_type
                and (not key_fast_is_int or int_min <= key_value <= int_max)
            ):
                key = key_value if key_fast_type is str else str(key_value)
            elif coerce_key is None and type(key_value) is str:
                key = key_value
            else:
                key = str(coerce_key(key_value))
            if table_vector is not None:
                vector_value = params[base + vector_slot]
                if vector_value is None:
                    raise SQLError(
                        f"INSERT needs an {table_vector} value", "23502"
                    )
                vector = (
                    vector_matrix[index]
                    if vector_matrix is not None
                    else _as_vector(vector_value, table.dim)
                )
            else:
                # The plan's zero vector is one object. Staging hands the array
                # to the store by reference, so a shared one would make every
                # row of the batch the same row. One buffer of rows per
                # statement gives each row its own data without an allocation
                # per row.
                vector = zero_vector.copy() if row_count == 1 else zero_rows[index]
            needs_row_check = False
            if plain is not None:
                payload = {
                    name: params[base + slot] for name, slot in plain
                }
                for slot, name in required:
                    if payload[name] is None:
                        raise SQLError(
                            f"NOT NULL constraint failed: {table.name}.{name}",
                            "23502",
                        )
                for value in payload.values():
                    if type(value) not in scalar_types:
                        needs_row_check = True
                        break
            else:
                # NOT NULL is checked as each value is read; both the plan and
                # the required list walk the columns in declared order, so the
                # first offence is the same one a second pass would report.
                payload = {}
                for name, slot, coercer, fast_type, fast_is_int in payload_specs:
                    value = params[base + slot]
                    if value is None:
                        if name in required_names:
                            raise SQLError(
                                f"NOT NULL constraint failed: {table.name}.{name}",
                                "23502",
                            )
                        payload[name] = None
                        continue
                    if (
                        fast_type is not None
                        and type(value) is fast_type
                        and (not fast_is_int or int_min <= value <= int_max)
                    ):
                        payload[name] = value
                        continue
                    if coercer is not None:
                        value = coercer(value)
                    payload[name] = value
                    if type(value) not in scalar_types:
                        needs_row_check = True
            if guard_separator and separator in key:
                raise SQLError(
                    "key contains the reserved table separator", "22023"
                )
            storage_key = prefix + key
            # Every row is checked before any is written, so a statement that
            # collides part-way leaves nothing behind.
            if contains(storage_key) or (
                seen is not None and storage_key in seen
            ):
                raise SQLError(
                    "duplicate key value violates unique constraint: "
                    f"{self._key_label(table, key)}",
                    "23505",
                )
            if seen_add is not None:
                seen_add(storage_key)
            if needs_row_check:
                self._reject_row_values(payload)
            if rows is None:
                row_one = (storage_key, vector, payload)
            else:
                append_row((storage_key, vector, payload))
            last_key = key
        if row_one is not None:
            stage_one = getattr(target, "_stage_owned", None)
            if stage_one is not None:
                stage_one(*row_one)
            else:
                target.put(*row_one)
        else:
            stage = getattr(target, "_stage_owned_many", None)
            if stage is not None:
                stage(rows)
            else:
                target.put_many(
                    [row[0] for row in rows],
                    [row[1] for row in rows],
                    [row[2] for row in rows],
                )
        if key_bigint:
            try:
                rowid = int(last_key)
            except ValueError:
                rowid = last_key
        else:
            rowid = last_key
        self._last_insert_rowid = rowid
        self._last_changes = row_count
        return Result((), (), tag if row_count == 1 else f"INSERT 0 {row_count}")

    def _insert(
        self, statement: InsertStatement, params, max_rows: int | None = None
    ) -> Result:
        # A repeated parameterized INSERT reuses one prepared layout. The quick
        # entry keeps the resolved table and fast descriptor so a single-row
        # INSERT does not re-walk catalog lookup and the plan memo per row.
        quick = self._insert_fast_memo.get(id(statement))
        if (
            quick is not None
            and quick[0] is statement
            and quick[1] is self.db
            and quick[2] == self._schema_generation
        ):
            fast = quick[4]
            key_position = fast[0][0]
            if (
                isinstance(params, (tuple, list))
                and len(params) > key_position
                and params[key_position] is not None
            ):
                if getattr(self.db, "readonly", False):
                    self._write_check("INSERT")
                return self._insert_fast(quick[3], self.db, fast, params, "INSERT 0 1")
        self._write_check("INSERT")
        table = self._write_table(statement.table)
        target = table.db or self.db
        if statement.replace_existing and statement.on_conflict is not None:
            raise SQLError(
                "INSERT OR REPLACE cannot be combined with ON CONFLICT", "42601"
            )
        (
            columns,
            column_specs,
            default_columns,
            required_columns,
            needs_row,
            has_triggers,
            fast,
        ) = self._insert_plan(table, statement)
        if fast is not None and table.db is None:
            if len(self._insert_fast_memo) >= self._INSERT_PLAN_MEMO_LIMIT:
                self._insert_fast_memo.clear()
            self._insert_fast_memo[id(statement)] = (
                statement,
                self.db,
                self._schema_generation,
                table,
                fast,
            )
        self._conflict_target(table, statement.conflict_columns)
        conflict_assignments = []
        if statement.on_conflict == "update":
            if not statement.conflict_assignments:
                raise SQLError(
                    "ON CONFLICT DO UPDATE needs at least one assignment", "42601"
                )
            for name, expression in statement.conflict_assignments:
                column = self._column(table, name)
                if column.name in table.primary_key():
                    raise SQLError(
                        "primary key updates are not supported", "0A000"
                    )
                conflict_assignments.append((column, expression))
        elif statement.on_conflict not in (None, "nothing"):
            raise SQLError(
                f"unsupported ON CONFLICT action: {statement.on_conflict}", "42601"
            )
        if (
            fast is not None
            and isinstance(params, (tuple, list))
            and len(params) > fast[0][0]
            # A missing key on an autoincrement table generates one, which is
            # the general path's job.
            and params[fast[0][0]] is not None
        ):
            return self._insert_fast(table, target, fast, params, "INSERT 0 1")
        source_rows = ((),) if statement.default_values else statement.rows
        if statement.select is not None:
            source_rows = self._select(statement.select, params, None).rows
        prepared = []
        replace_keys = []
        pending_largest = 0
        autoincrement_largest = None
        primary_key = table.primary_key()
        single_primary = len(primary_key) == 1
        table_columns = table.columns
        table_vector = table.vector
        pending: dict[str, object] = {}
        coerce = self.adapter.coerce_value
        zero_vector = (
            np.zeros(table.dim, dtype=float) if table_vector is None else None
        )
        for values in source_rows:
            if len(values) != len(columns):
                raise SQLError("INSERT has the wrong number of values", "42601")
            row = {}
            for (column, name, is_vector, coerce_column), expression in zip(
                column_specs, values
            ):
                if isinstance(expression, DefaultValue):
                    value = self._column_default(column)
                elif statement.select is not None:
                    value = expression
                elif type(expression) is Literal:
                    value = expression.value
                elif type(expression) is Param:
                    if type(params) is tuple and type(expression.name) is int:
                        try:
                            value = params[expression.name - 1]
                        except IndexError:
                            raise SQLError(
                                f"missing parameter ${expression.name}", "42P02"
                            ) from None
                    else:
                        value = self._param(params, expression.name)
                else:
                    value = self._eval(expression, {}, params)
                if is_vector:
                    row[name] = value
                elif value is None:
                    row[name] = None
                else:
                    row[name] = coerce_column(value)
            for column in default_columns:
                if column.name not in row:
                    row[column.name] = coerce(
                        self._column_default(column),
                        column.data_type,
                        column.declared_type,
                    )
            missing = [name for name in primary_key if row.get(name) is None]
            if missing:
                if table.autoincrement and single_primary:
                    if autoincrement_largest is None:
                        autoincrement_largest = max(
                            self._autoincrement_floor(table, target),
                            pending_largest,
                        )
                    row[table.key] = str(autoincrement_largest + 1)
                    autoincrement_largest += 1
                else:
                    raise SQLError(f"INSERT needs a {missing[0]} value", "23502")
            if required_columns:
                for column in required_columns:
                    if row.get(column.name) is None:
                        raise SQLError(
                            f"NOT NULL constraint failed: {table.name}.{column.name}",
                            "23502",
                        )
            if table_vector is not None and (
                table_vector not in row or row[table_vector] is None
            ):
                raise SQLError(f"INSERT needs an {table_vector} value", "23502")
            key_values = tuple(row[name] for name in primary_key)
            key = (
                str(key_values[0])
                if single_primary
                else _encode_composite_key(key_values)
            )
            if not table.prefix and TABLE_SEPARATOR in key:
                raise SQLError("key contains the reserved table separator", "22023")
            storage_key = self._storage_key(table, key)
            existing = pending.get(key)
            if existing is None:
                if statement.on_conflict == "update":
                    existing = self._existing_row(table, key)
                elif storage_key in target:
                    existing = True
            if existing is not None:
                if statement.on_conflict == "nothing":
                    continue
                if not statement.replace_existing and statement.on_conflict != "update":
                    raise SQLError(
                        "duplicate key value violates unique constraint: "
                        f"{self._key_label(table, key)}",
                        "23505",
                    )
                if existing is True and statement.replace_existing:
                    replace_keys.append(key)
            if existing is not None and statement.on_conflict == "update":
                excluded = {column.name: None for column in table_columns}
                excluded.update(row)
                aliases = {
                    f"excluded.{name}": value for name, value in excluded.items()
                }
                aliases.update(
                    {
                        f"excluded.{name}".lower(): value
                        for name, value in excluded.items()
                    }
                )
                vector = (
                    np.asarray(existing[table_vector], dtype=float)
                    if table_vector is not None
                    else zero_vector
                )
                payload = {
                    name: value
                    for name, value in existing.items()
                    if name not in (*primary_key, table_vector)
                }
                for column, expression in conflict_assignments:
                    if isinstance(expression, DefaultValue):
                        value = self._column_default(column)
                    else:
                        value = self._eval(
                            expression, existing, params, aliases=aliases
                        )
                    if column.name == table_vector:
                        vector = _as_vector(value, table.dim)
                    else:
                        payload[column.name] = (
                            None
                            if value is None
                            else self.adapter.coerce_plan(
                                column.data_type, column.declared_type
                            )(value)
                        )
            else:
                vector = (
                    _as_vector(row[table_vector], table.dim)
                    if table_vector is not None
                    else zero_vector
                )
                payload = {
                    name: value
                    for name, value in row.items()
                    if name not in (*primary_key, table_vector)
                }
            if table.autoincrement:
                try:
                    accepted_id = int(key)
                except (TypeError, ValueError):
                    accepted_id = None
                if accepted_id is not None:
                    if accepted_id > pending_largest:
                        pending_largest = accepted_id
                    if (
                        autoincrement_largest is not None
                        and accepted_id > autoincrement_largest
                    ):
                        autoincrement_largest = accepted_id
            if needs_row:
                result_row = {**payload}
                self._apply_key(table, result_row, key)
                if table_vector is not None:
                    result_row[table_vector] = vector
                if self._foreign_keys and table.foreign_keys:
                    self._check_foreign_keys(table, result_row, pending)
                pending[key] = result_row
            else:
                result_row = None
                pending[key] = True
            self._reject_row_values(payload)
            prepared.append((storage_key, vector, payload, result_row))
        cascade_deletes, cascade_updates = (
            self._foreign_key_delete_plan(table, replace_keys, replace=True)
            if self._foreign_keys and replace_keys
            else ([], [])
        )
        tag = f"INSERT 0 {len(prepared)}"
        result = None
        if statement.returning is not None:
            result = self._returning_result(
                table,
                statement.returning,
                [row for _, _, _, row in prepared],
                params,
                tag,
                max_rows,
            )
        if not cascade_deletes and not cascade_updates:
            if not has_triggers:
                if len(prepared) == 1:
                    storage_key, vector, payload, _ = prepared[0]
                    target.put(storage_key, vector, payload)
                elif prepared:
                    target.put_many(
                        [item[0] for item in prepared],
                        [item[1] for item in prepared],
                        [item[2] for item in prepared],
                    )
            else:
                for storage_key, vector, payload, result_row in prepared:
                    self._fire_triggers(
                        table, "before", "insert", None, result_row, params
                    )
                    target.put(storage_key, vector, payload)
                    self._fire_triggers(
                        table, "after", "insert", None, result_row, params
                    )
        else:
            for storage_key, vector, payload, result_row in prepared:
                self._fire_triggers(
                    table, "before", "insert", None, result_row, params
                )
            for child, child_key, row in cascade_deletes:
                self._fire_triggers(child, "before", "delete", row, None, params)
            for child, child_key, row, payload in cascade_updates:
                new_row = {**payload}
                self._apply_key(child, new_row, child_key)
                if child.vector is not None:
                    new_row[child.vector] = row[child.vector]
                self._fire_triggers(
                    child, "before", "update", row, new_row, params
                )
            operations = []
            for child, child_key, row in cascade_deletes:
                operations.append(
                    {
                        "op": "delete",
                        "key": self._storage_key(child, child_key),
                    }
                )
            for child, child_key, row, payload in cascade_updates:
                operations.append(
                    {
                        "op": "put",
                        "key": self._storage_key(child, child_key),
                        "vector": (
                            row[child.vector]
                            if child.vector is not None
                            else np.zeros(child.dim, dtype=float)
                        ),
                        "payload": payload,
                    }
                )
            for storage_key, vector, payload, result_row in prepared:
                operations.append(
                    {
                        "op": "put",
                        "key": storage_key,
                        "vector": vector,
                        "payload": payload,
                    }
                )
            self._apply_operations(operations, target)
            for child, child_key, row in cascade_deletes:
                self._fire_triggers(child, "after", "delete", row, None, params)
            for child, child_key, row, payload in cascade_updates:
                new_row = {**payload}
                self._apply_key(child, new_row, child_key)
                if child.vector is not None:
                    new_row[child.vector] = row[child.vector]
                self._fire_triggers(
                    child, "after", "update", row, new_row, params
                )
            for storage_key, vector, payload, result_row in prepared:
                self._fire_triggers(
                    table, "after", "insert", None, result_row, params
                )
        if (
            autoincrement_largest is not None
            and not has_triggers
            and not cascade_deletes
            and not cascade_updates
        ):
            self._remember_autoincrement(
                table, target, autoincrement_largest
            )
        if prepared:
            last_key = self._display_storage_key(table, prepared[-1][0])
            self._last_insert_rowid = self._rowid_value(table, last_key)
        self._last_changes = len(prepared)
        if result is not None:
            return result
        return Result((), (), tag)

    def _foreign_key_update_plan(self, table: Table, old_key, new_key):
        updates = []
        seen = set()
        old_values = self._key_values(table, old_key)
        new_values = self._key_values(table, new_key)
        for child, foreign_key in self._foreign_key_child_tables(table):
            for row in self._collection_rows(child):
                values = self._foreign_key_values(row, foreign_key)
                if any(value is None for value in values):
                    continue
                if tuple(_key_token(value) for value in values) != tuple(
                    _key_token(value) for value in old_values
                ):
                    continue
                child_key = self._row_key(child, row)
                if child is table and child_key == old_key:
                    raise SQLError(
                        "self-referential ON UPDATE actions are not supported",
                        "0A000",
                    )
                identity = (child.name.lower(), child_key)
                if identity in seen:
                    continue
                action = foreign_key.on_update
                if action in ("NO ACTION", "RESTRICT"):
                    columns = ", ".join(foreign_key.columns)
                    raise SQLError(
                        "FOREIGN KEY constraint failed: "
                        f"{child.name}.({columns}) -> {table.name}",
                        "23503",
                    )
                payload = {
                    name: value
                    for name, value in row.items()
                    if name not in (*child.primary_key(), child.vector)
                }
                for column_name, new_value in zip(
                    foreign_key.columns, new_values
                ):
                    if action == "CASCADE":
                        payload[column_name] = new_value
                        continue
                    column_def = child.column(column_name)
                    value = (
                        column_def.default
                        if action == "SET DEFAULT" and column_def.has_default
                        else None
                    )
                    if not column_def.nullable and value is None:
                        raise SQLError(
                            f"NOT NULL constraint failed: {child.name}.{column_name}",
                            "23502",
                        )
                    payload[column_name] = value
                seen.add(identity)
                updates.append((child, child_key, row, payload))
        return updates

    def _eval_row(self, table: Table, row: dict, alias: str | None = None) -> dict:
        """Fill declared columns the payload omits, for predicate evaluation.

        A missing payload key reads as NULL, so a write must not fail because
        one row never carried the column. The stored payload is rebuilt from
        the original row, so filling here does not materialize nulls.
        """
        qualified = (
            _QUALIFIED_PREFIX + alias.lower() + "." if alias is not None else None
        )
        missing = [
            column.name for column in table.columns if column.name not in row
        ]
        filled = None
        for name in missing:
            if filled is None:
                filled = dict(row)
            filled[name] = None
        if qualified is not None:
            for column in table.columns:
                name = column.name
                qualified_name = qualified + name.lower()
                if qualified_name in row:
                    continue
                if filled is None:
                    filled = dict(row)
                filled[qualified_name] = None
        return row if filled is None else filled

    def _source_equality_pairs(
        self, table: Table, where, source_rows
    ) -> list[tuple[str, str]] | None:
        """Target column to source reference pairs from ``t.col = s.col``.

        ``UPDATE ... FROM`` and ``DELETE ... USING`` merged the target with every
        source row, so a 5k x 5k statement built 25M pairs. These pairs let the
        write path bucket the source once and test only the rows whose key
        matches; the exact predicate still runs on each candidate.
        """
        if where is None or not source_rows:
            return None
        target_name = _bare_name(table.name).lower()
        sample = source_rows[0]
        source_aliases = {
            key[len(_QUALIFIED_PREFIX) :].split(".", 1)[0]
            for key in sample
            if key.startswith(_QUALIFIED_PREFIX)
        }
        target_columns = {
            column.name.lower(): column.name for column in table.columns
        }

        def side(reference) -> str | None:
            lowered = reference.name.lower()
            if "." in lowered:
                qualifier = lowered.split(".", 1)[0]
                if qualifier == target_name:
                    return "target"
                return "source" if qualifier in source_aliases else None
            in_target = lowered in target_columns
            in_source = lowered in sample
            if in_target and not in_source:
                return "target"
            if in_source and not in_target:
                return "source"
            return None

        found: list[tuple[str, str]] = []

        def walk(node) -> None:
            if not isinstance(node, Binary):
                return
            operator = node.op.lower()
            if operator == "and":
                walk(node.left)
                walk(node.right)
                return
            if operator != "=":
                return
            if not isinstance(node.left, ColumnRef) or not isinstance(
                node.right, ColumnRef
            ):
                return
            left, right = side(node.left), side(node.right)
            if left is None or right is None or left == right:
                return
            target_ref, source_ref = (
                (node.left, node.right)
                if left == "target"
                else (node.right, node.left)
            )
            column = target_columns.get(target_ref.name.lower().split(".")[-1])
            if column is not None:
                found.append((column, source_ref.name))

        walk(where)
        return list(dict.fromkeys(found)) or None

    def _source_index(self, source_rows, pairs) -> dict[tuple, list[dict]] | None:
        """Bucket source rows by the equality pairs; ``None`` when unreadable."""
        index: dict[tuple, list[dict]] = {}
        value_key = self._value_key
        for source in source_rows:
            try:
                values = tuple(
                    self._side_value(source, reference) for _, reference in pairs
                )
            except SQLError:
                return None
            if any(value is None for value in values):
                continue
            index.setdefault(
                tuple(value_key(value) for value in values), []
            ).append(source)
        return index

    def _source_candidates(
        self, target_context: dict, source_rows, pairs, source_index
    ):
        """The source rows that can match one target row."""
        if source_index is None:
            return source_rows
        values = tuple(target_context.get(column) for column, _ in pairs)
        if any(value is None for value in values):
            return ()
        return source_index.get(
            tuple(self._value_key(value) for value in values), ()
        )

    def _update(
        self, statement: UpdateStatement, params, max_rows: int | None = None
    ) -> Result:
        self._write_check("UPDATE")
        table = self._write_table(statement.table)
        target = table.db or self.db
        point = self._point_update_plan(statement, table)
        if point is not None:
            fast = self._run_point_update(point, target, params)
            if fast is not None:
                return fast
        assignments = []
        key_assignments = []
        primary_key = table.primary_key()
        primary_lookup = {name.lower(): name for name in primary_key}
        for name, expression in statement.assignments:
            column = self._column(table, name)
            if column.name.lower() in primary_lookup:
                key_assignments.append((column, expression))
            else:
                assignments.append((column, expression))
        if not assignments and not key_assignments:
            raise SQLError("UPDATE needs at least one assignment", "42601")
        if len({column.name.lower() for column, _ in assignments}) != len(assignments):
            raise SQLError("UPDATE has duplicate columns", "42701")
        prepared = []
        child_updates = []
        old_keys = set()
        new_keys = set()
        source_rows = None
        source_pairs = None
        source_index = None
        if statement.from_item is not None:
            source_rows, _ = self._relation_rows(
                statement.from_item, self._cte_scope, params
            )
            source_pairs = self._source_equality_pairs(
                table, statement.where, source_rows
            )
            if source_pairs:
                source_index = self._source_index(source_rows, source_pairs)
        predicate = None
        triggers = self.catalog.triggers_for(table.name)
        need_row_image = bool(
            statement.returning is not None
            or key_assignments
            or self._foreign_keys
            or triggers
        )
        single_key = len(primary_key) == 1
        has_rowid = self.adapter.has_rowid()
        excluded_names = set(primary_key)
        if table.vector is not None:
            excluded_names.add(table.vector)
        if has_rowid:
            excluded_names.add("rowid")
        non_key_columns = [
            column for column in table.columns if column.name not in primary_key
        ]
        zero_vector = (
            np.zeros(table.dim, dtype=float) if table.vector is None else None
        )
        if source_rows is None:
            rows = self._point_key_row(
                statement.where,
                table,
                target,
                params,
                include_vectors=table.vector is not None,
            )
            if rows is not None:
                # The storage key already answered the predicate exactly.
                predicate = _always_true
            else:
                key_rows = self._primary_key_rows(
                    statement.where,
                    table,
                    target,
                    params,
                    alias=None,
                    include_vectors=table.vector is not None,
                    fill_columns=False,
                )
                if key_rows is not None:
                    rows = key_rows
                else:
                    pushdown, exact_keys = self._write_pushdown(
                        table, target, statement.where, params
                    )
                    if exact_keys is not None:
                        rows = (
                            self._collection_rows(
                                table,
                                extra_keys=exact_keys,
                                include_vectors=table.vector is not None,
                            )
                            if exact_keys
                            else []
                        )
                    else:
                        rows = self._collection_rows(
                            table,
                            extra_filter=pushdown,
                            include_vectors=table.vector is not None,
                        )
                predicate = self._compile_predicate(statement.where, params)
        else:
            rows = self._collection_rows(
                table,
                alias=_bare_name(table.name),
                include_vectors=table.vector is not None,
            )
        if (
            source_index is None
            and source_rows is not None
            and len(rows) * len(source_rows) > MAX_JOIN_ROWS
        ):
            raise SQLError(
                "UPDATE ... FROM would exceed 1000000 row pairs; "
                "add an equality between the target and the source",
                "54000",
            )
        for row in rows:
            context = self._eval_row(table, row)
            if source_rows is not None:
                context = None
                target_context = self._eval_row(
                    table, row, _bare_name(table.name)
                )
                for source in self._source_candidates(
                    target_context, source_rows, source_pairs, source_index
                ):
                    merged = self._merge_rows(target_context, source, ())
                    if statement.where is None or self._truth(
                        self._eval(statement.where, merged, params)
                    ):
                        context = merged
                        break
                if context is None:
                    continue
            elif statement.where is not None:
                if predicate is not None:
                    if not predicate(context):
                        continue
                elif not self._truth(
                    self._eval(statement.where, context, params)
                ):
                    continue
            old_key = (
                str(row.get(primary_key[0]))
                if single_key
                else self._row_key(table, row)
            )
            vector = (
                np.asarray(row[table.vector], dtype=float)
                if table.vector is not None
                else zero_vector
            )
            payload = {
                name: value
                for name, value in row.items()
                if name not in excluded_names
                and not name.startswith(_QUALIFIED_PREFIX)
            }
            for column, expression in assignments:
                value = (
                    self._column_default(column)
                    if isinstance(expression, DefaultValue)
                    else self._eval(expression, context, params)
                )
                if column.name == table.vector:
                    vector = _as_vector(value, table.dim)
                else:
                    payload[column.name] = self.adapter.coerce_value(
                        value,
                        column.data_type,
                        column.declared_type,
                    )
            if key_assignments:
                key_values = {name: row.get(name) for name in primary_key}
                for column, expression in key_assignments:
                    value = self._eval(expression, context, params)
                    value = self.adapter.coerce_value(
                        value, column.data_type, column.declared_type
                    )
                    if value is None:
                        raise SQLError(
                            f"NOT NULL constraint failed: {table.name}.{column.name}",
                            "23502",
                        )
                    key_values[column.name] = value
                new_key = self._key_from_values(
                    table, tuple(key_values[name] for name in primary_key)
                )
            else:
                new_key = old_key
            if not table.prefix and TABLE_SEPARATOR in new_key:
                raise SQLError(
                    "key contains the reserved table separator", "22023"
                )
            if new_key != old_key:
                if (
                    new_key in old_keys
                    or new_key in new_keys
                    or self._existing_row(table, new_key) is not None
                ):
                    raise SQLError(
                        "duplicate key value violates unique constraint: "
                        f"{self._key_label(table, new_key)}",
                        "23505",
                    )
            if key_assignments:
                old_keys.add(old_key)
                new_keys.add(new_key)
            if table.declared:
                for column in non_key_columns:
                    value = (
                        vector
                        if column.name == table.vector
                        else payload.get(column.name)
                    )
                    if not column.nullable and value is None:
                        raise SQLError(
                            f"NOT NULL constraint failed: {table.name}.{column.name}",
                            "23502",
                        )
            if need_row_image:
                new_row = {**payload}
                self._apply_key(table, new_row, new_key)
                if table.vector is not None:
                    new_row[table.vector] = vector
                self._check_foreign_keys(table, new_row)
                if new_key != old_key and self._foreign_keys:
                    child_updates.extend(
                        self._foreign_key_update_plan(table, old_key, new_key)
                    )
            else:
                new_row = None
            self._reject_row_values(payload)
            prepared.append((old_key, new_key, vector, payload, row, new_row))
        result = None
        if statement.returning is not None:
            result = self._returning_result(
                table,
                statement.returning,
                [item[5] for item in prepared],
                params,
                f"UPDATE {len(prepared)}",
                max_rows,
            )
        changed_keys = bool(key_assignments) and any(
            old != str(new) for old, new, *_ in prepared
        )
        if not changed_keys and not child_updates:
            if not triggers:
                if len(prepared) == 1:
                    _, new_key, vector, payload, _, _ = prepared[0]
                    stage_one = getattr(target, "_stage_owned", None)
                    if stage_one is not None:
                        stage_one(
                            self._storage_key(table, new_key),
                            vector,
                            payload,
                            changed=tuple(
                                column.name
                                for column, _ in assignments
                                if column.name != table.vector
                            ),
                        )
                    else:
                        target.put(
                            self._storage_key(table, new_key), vector, payload
                        )
                elif prepared:
                    target.put_many(
                        [
                            self._storage_key(table, item[1])
                            for item in prepared
                        ],
                        [item[2] for item in prepared],
                        [item[3] for item in prepared],
                        changed=tuple(
                            column.name
                            for column, _ in assignments
                            if column.name != table.vector
                        ),
                    )
            else:
                for old_key, new_key, vector, payload, old_row, new_row in prepared:
                    self._fire_triggers(
                        table, "before", "update", old_row, new_row, params
                    )
                    target.put(
                        self._storage_key(table, new_key), vector, payload
                    )
                    self._fire_triggers(
                        table, "after", "update", old_row, new_row, params
                    )
        else:
            for old_key, new_key, vector, payload, old_row, new_row in prepared:
                self._fire_triggers(
                    table, "before", "update", old_row, new_row, params
                )
            for child, child_key, row, payload in child_updates:
                new_row = {**payload}
                self._apply_key(child, new_row, child_key)
                if child.vector is not None:
                    new_row[child.vector] = row[child.vector]
                self._fire_triggers(
                    child, "before", "update", row, new_row, params
                )
            operations = []
            for old_key, new_key, vector, payload, old_row, new_row in prepared:
                operations.append(
                    {"op": "delete", "key": self._storage_key(table, old_key)}
                )
                operations.append(
                    {
                        "op": "put",
                        "key": self._storage_key(table, new_key),
                        "vector": vector,
                        "payload": payload,
                    }
                )
            for child, child_key, row, payload in child_updates:
                operations.append(
                    {
                        "op": "put",
                        "key": self._storage_key(child, child_key),
                        "vector": (
                            row[child.vector]
                            if child.vector is not None
                            else np.zeros(child.dim, dtype=float)
                        ),
                        "payload": payload,
                    }
                )
            self._apply_operations(operations, target)
            for old_key, new_key, vector, payload, old_row, new_row in prepared:
                self._fire_triggers(
                    table, "after", "update", old_row, new_row, params
                )
            for child, child_key, row, payload in child_updates:
                new_row = {**payload}
                self._apply_key(child, new_row, child_key)
                if child.vector is not None:
                    new_row[child.vector] = row[child.vector]
                self._fire_triggers(
                    child, "after", "update", row, new_row, params
                )
        self._last_changes = len(prepared)
        if result is not None:
            return result
        return Result((), (), f"UPDATE {len(prepared)}")

    def _delete(
        self, statement: DeleteStatement, params, max_rows: int | None = None
    ) -> Result:
        self._write_check("DELETE")
        table = self._write_table(statement.table)
        target = table.db or self.db
        rows = []
        keys = []
        source_rows = None
        if statement.using:
            source_rows = [{}]
            for item in statement.using:
                item_rows, _ = self._relation_rows(
                    item, self._cte_scope, params, include_vectors=False
                )
                if len(source_rows) * len(item_rows) > MAX_JOIN_ROWS:
                    raise SQLError(
                        "DELETE ... USING would exceed 1000000 rows; add a WHERE",
                        "54000",
                    )
                source_rows = [
                    self._merge_rows(left, right, ())
                    for left in source_rows
                    for right in item_rows
                ]
        source_pairs = None
        source_index = None
        if source_rows is not None:
            source_pairs = self._source_equality_pairs(
                table, statement.where, source_rows
            )
            if source_pairs:
                source_index = self._source_index(source_rows, source_pairs)
        predicate = None
        if source_rows is None:
            key_rows = self._primary_key_rows(
                statement.where,
                table,
                target,
                params,
                alias=None,
                include_vectors=True,
                fill_columns=False,
            )
            if key_rows is not None:
                candidates = key_rows
            else:
                pushdown, exact_keys = self._write_pushdown(
                    table, target, statement.where, params
                )
                if exact_keys is not None:
                    candidates = (
                        self._collection_rows(table, extra_keys=exact_keys)
                        if exact_keys
                        else []
                    )
                else:
                    candidates = self._collection_rows(table, extra_filter=pushdown)
            predicate = self._compile_predicate(statement.where, params)
        else:
            candidates = self._collection_rows(
                table, alias=_bare_name(table.name)
            )
        for row in candidates:
            context = self._eval_row(table, row)
            if source_rows is not None:
                context = None
                target_context = self._eval_row(
                    table, row, _bare_name(table.name)
                )
                for source in self._source_candidates(
                    target_context, source_rows, source_pairs, source_index
                ):
                    merged = self._merge_rows(target_context, source, ())
                    if statement.where is None or self._truth(
                        self._eval(statement.where, merged, params)
                    ):
                        context = merged
                        break
                if context is None:
                    continue
            elif statement.where is not None:
                if predicate is not None:
                    if not predicate(context):
                        continue
                elif not self._truth(
                    self._eval(statement.where, context, params)
                ):
                    continue
            rows.append(row)
            keys.append(self._row_key(table, row))
        result = None
        if statement.returning is not None:
            result = self._returning_result(
                table,
                statement.returning,
                rows,
                params,
                f"DELETE {len(keys)}",
                max_rows,
            )
        cascade_deletes, cascade_updates = (
            self._foreign_key_delete_plan(table, keys)
            if self._foreign_keys
            else ([], [])
        )
        for row in rows:
            self._fire_triggers(table, "before", "delete", row, None, params)
        for child, child_key, row in cascade_deletes:
            self._fire_triggers(child, "before", "delete", row, None, params)
        for child, child_key, row, payload in cascade_updates:
            new_row = {**payload}
            self._apply_key(child, new_row, child_key)
            if child.vector is not None:
                new_row[child.vector] = row[child.vector]
            self._fire_triggers(
                child, "before", "update", row, new_row, params
            )
        if not cascade_deletes and not cascade_updates:
            storage_keys = [self._storage_key(table, key) for key in keys]
            delete_many = getattr(target, "delete_many_count", None)
            deleted = (
                delete_many(storage_keys)
                if delete_many is not None
                else target.delete_many(storage_keys)
            )
        else:
            operations = []
            seen_keys = set()
            for key in keys:
                storage_key = self._storage_key(table, key)
                if storage_key in seen_keys:
                    continue
                seen_keys.add(storage_key)
                operations.append({"op": "delete", "key": storage_key})
            for child, child_key, row in cascade_deletes:
                storage_key = self._storage_key(child, child_key)
                if storage_key in seen_keys:
                    continue
                seen_keys.add(storage_key)
                operations.append({"op": "delete", "key": storage_key})
            for child, child_key, row, payload in cascade_updates:
                operations.append(
                    {
                        "op": "put",
                        "key": self._storage_key(child, child_key),
                        "vector": (
                            row[child.vector]
                            if child.vector is not None
                            else np.zeros(child.dim, dtype=float)
                        ),
                        "payload": payload,
                    }
                )
            self._apply_operations(operations, target)
            deleted = len(keys)
        for row in rows:
            self._fire_triggers(table, "after", "delete", row, None, params)
        for child, child_key, row in cascade_deletes:
            self._fire_triggers(child, "after", "delete", row, None, params)
        for child, child_key, row, payload in cascade_updates:
            new_row = {**payload}
            self._apply_key(child, new_row, child_key)
            if child.vector is not None:
                new_row[child.vector] = row[child.vector]
            self._fire_triggers(child, "after", "update", row, new_row, params)
        self._last_changes = deleted
        if result is not None:
            return replace(result, tag=f"DELETE {deleted}")
        return Result((), (), f"DELETE {deleted}")

    def _virtual(self, name: str):
        lowered = name.lower()
        if self.adapter.is_sqlite_master(lowered):
            return self._sqlite_master()
        if lowered.startswith(("main.", "public.")):
            bare = lowered.split(".", 1)[1]
            if self.adapter.is_sqlite_master(bare):
                return self._sqlite_master()
        if lowered.endswith((".sqlite_master", ".sqlite_schema")):
            schema = lowered.rsplit(".", 1)[0]
            attached = self.catalog.attached.get(schema)
            if attached is None:
                raise SQLError(f"unknown database: {schema}", "1")
            return self._sqlite_master(attached.catalog)
        if lowered in ("sqlite_master", "sqlite_schema"):
            raise SQLError(f"relation does not exist: {name}", "42P01")
        if lowered in ("information_schema.tables", "tables"):
            return self.catalog.information_schema_tables()
        if lowered in ("information_schema.columns", "columns"):
            return self.catalog.information_schema_columns()
        if lowered in ("information_schema.schemata", "schemata"):
            return self.catalog.information_schema_schemata()
        if lowered in ("pg_catalog.pg_namespace", "pg_namespace"):
            return self.catalog.pg_namespace()
        if lowered in ("pg_catalog.pg_class", "pg_class"):
            return self.catalog.pg_class()
        if lowered in ("pg_catalog.pg_attribute", "pg_attribute"):
            return self.catalog.pg_attribute()
        if lowered in ("pg_catalog.pg_type", "pg_type"):
            return self.catalog.pg_type()
        if lowered in ("pg_catalog.pg_tables", "pg_tables"):
            return self.catalog.pg_tables()
        if lowered in ("pg_catalog.pg_index", "pg_index"):
            return self.catalog.pg_index()
        if lowered in ("pg_catalog.pg_constraint", "pg_constraint"):
            return self.catalog.pg_constraint()
        if lowered in ("pg_catalog.pg_indexes", "pg_indexes"):
            return self.catalog.pg_indexes()
        raise SQLError(f"relation does not exist: {name}", "42P01")

    @staticmethod
    def _virtual_oid(column: str) -> int:
        lowered = column.lower()
        if lowered in _VIRTUAL_INT_COLUMNS:
            return OID_INT8
        if lowered in _VIRTUAL_BOOL_COLUMNS:
            return OID_BOOL
        return OID_TEXT

    def _sqlite_master(
        self, catalog: Catalog | None = None
    ) -> tuple[tuple[str, ...], list[tuple]]:
        names = ("type", "name", "tbl_name", "rootpage", "sql")
        rows = []
        catalog = catalog or self.catalog
        tables = [
            table
            for table in catalog.tables.values()
            if catalog is not self.catalog or table.db is None
        ]
        for table in sorted(tables, key=lambda item: item.name):
            rows.append(
                (
                    "table",
                    table.name,
                    table.name,
                    0,
                    _sqlite_create_sql(table),
                )
            )
            rows.append(("index", f"{table.name}_pkey", table.name, 0, None))
            for index in table.indexes:
                rows.append(
                    (
                        "index",
                        index.name,
                        table.name,
                        0,
                        f"CREATE {'UNIQUE ' if index.unique else ''}INDEX "
                        f"{index.name} ON {table.name} "
                        f"({', '.join(index.columns)})",
                    )
                )
        for view in sorted(catalog.views.values(), key=lambda item: item.name):
            rows.append(
                (
                    "view",
                    view.name,
                    view.name,
                    0,
                    view.sql or f"CREATE VIEW {view.name} AS ...",
                )
            )
        for trigger in sorted(
            catalog.triggers.values(), key=lambda item: item.name
        ):
            rows.append(
                (
                    "trigger",
                    trigger.name,
                    trigger.table,
                    0,
                    trigger.sql or f"CREATE TRIGGER {trigger.name} ...",
                )
            )
        return names, rows

    def _select_columns(
        self, statement: SelectStatement, ctes: dict[str, tuple[ResultColumn, ...]] | None = None
    ) -> tuple[ResultColumn, ...]:
        local = self._cte_columns(statement.ctes, ctes or {})
        if statement.set_ops:
            columns = self._select_columns(
                replace(statement, set_ops=()), local
            )
            for operation in statement.set_ops:
                other = self._select_columns(operation.select, local)
                if len(other) != len(columns):
                    raise SQLError(
                        "each set operation query must have the same number of columns",
                        "42601",
                    )
            return columns
        if statement.values is not None:
            return self._values_columns(len(statement.values[0]))
        sources = (
            self._source_columns(statement.from_item, local)
            if statement.from_item is not None
            else []
        )
        columns = []
        for item in statement.items:
            if isinstance(item.expression, Star):
                for source in self._star_sources(sources, item.expression):
                    oid = source.oid
                    columns.append(ResultColumn(source.name, oid, TYPE_SIZES[oid]))
            else:
                oid = self._expression_oid(item.expression, sources, local)
                columns.append(
                    ResultColumn(
                        item.alias or _name_of(item.expression), oid, TYPE_SIZES[oid]
                    )
                )
        return tuple(columns)

    def _cte_columns(
        self, ctes: tuple[CTE, ...], base: dict[str, tuple[ResultColumn, ...]]
    ) -> dict[str, tuple[ResultColumn, ...]]:
        local = dict(base)
        seen = set()
        for cte in ctes:
            key = cte.name.lower()
            if key in seen:
                raise SQLError(
                    f"WITH query name {cte.name!r} specified more than once", "42712"
                )
            seen.add(key)
            if cte.recursive and self._select_mentions(cte.select, key):
                base = replace(cte.select, set_ops=())
                if self._select_mentions(base, key):
                    raise SQLError(
                        f"recursive reference to {cte.name!r} is not in the recursive term",
                        "42P19",
                    )
                columns = self._select_columns(base, local)
                recursive_scope = dict(local)
                recursive_scope[key] = columns
                for operation in cte.select.set_ops:
                    other = self._select_columns(operation.select, recursive_scope)
                    if len(other) != len(columns):
                        raise SQLError(
                            "each set operation query must have the same number of columns",
                            "42601",
                        )
            else:
                columns = self._select_columns(cte.select, local)
            if cte.columns is not None:
                if len(cte.columns) != len(columns):
                    raise SQLError(
                        f"WITH query {cte.name!r} has {len(columns)} columns available "
                        f"but {len(cte.columns)} columns were specified",
                        "42P10",
                    )
                columns = tuple(
                    ResultColumn(name, column.oid, column.size)
                    for name, column in zip(cte.columns, columns)
                )
            local[key] = columns
        return local

    @classmethod
    def _select_mentions(cls, select, name: str) -> bool:
        if not isinstance(select, SelectStatement):
            return False
        if select.from_item is not None and cls._relation_mentions(
            select.from_item, name
        ):
            return True
        return any(cls._select_mentions(op.select, name) for op in select.set_ops)

    @classmethod
    def _relation_mentions(cls, item, name: str) -> bool:
        if isinstance(item, TableRef):
            return item.name.lower() == name
        if isinstance(item, SubqueryRef):
            return cls._select_mentions(item.select, name)
        if isinstance(item, Join):
            return cls._relation_mentions(item.left, name) or cls._relation_mentions(
                item.right, name
            )
        return False

    def _source_columns(
        self, item, ctes: dict[str, tuple[ResultColumn, ...]]
    ) -> list[SourceColumn]:
        if isinstance(item, TableRef):
            alias = item.alias or _bare_name(item.name)
            key = item.name.lower()
            if key in ctes:
                return [
                    SourceColumn(alias, column.name, column.oid)
                    for column in ctes[key]
                ]
            if self._is_virtual(item.name):
                names, _ = self._virtual(item.name)
                return [
                    SourceColumn(alias, name, self._virtual_oid(name))
                    for name in names
                ]
            table = self._table(item.name)
            return self._table_sources(table, alias)
        if isinstance(item, RowsFromRef):
            return self._rows_from_source_columns(item)
        if isinstance(item, SubqueryRef):
            columns = self._select_columns(item.select, ctes)
            if item.columns:
                _check_alias_columns(item.alias, columns, item.columns)
                columns = [
                    replace(column, name=name)
                    for column, name in zip(columns, item.columns)
                ]
            return [
                SourceColumn(item.alias, column.name, column.oid)
                for column in columns
            ]
        if isinstance(item, TableFunctionRef):
            return self._table_function_source_columns(item)
        if isinstance(item, Join):
            left = self._source_columns(item.left, ctes)
            right = self._source_columns(item.right, ctes)
            if item.using:
                names = {name.lower() for name in item.using}
                for name in names:
                    if not any(column.name.lower() == name for column in left):
                        raise SQLError(f"column does not exist: {name}", "42703")
                    if not any(column.name.lower() == name for column in right):
                        raise SQLError(f"column does not exist: {name}", "42703")
                right = [
                    replace(column, visible=False)
                    if column.name.lower() in names
                    else column
                    for column in right
                ]
            return left + right
        raise SQLError(f"unsupported FROM item: {type(item).__name__}", "42601")

    def _table_function_source_columns(self, item: TableFunctionRef):
        """Columns of a table function without evaluating its arguments.

        A subquery's FROM may reference outer rows, so the arguments are not
        available when the result shape is needed.
        """
        name = item.name.lower().split(".")[-1]
        if name in JSON_RECORD_SRFS:
            if not item.definitions:
                raise SQLError(RECORD_LIST_REQUIRED, "42601")
            columns = [definition.name for definition in item.definitions]
            _check_record_columns(columns)
            oids = [
                _record_type_oid(definition.data_type)
                for definition in item.definitions
            ]
            if item.ordinality:
                columns.append("ordinality")
                oids.append(OID_INT8)
            return [
                SourceColumn(item.alias, column, oid)
                for column, oid in zip(columns, oids)
            ]
        if name == "unnest" and len(item.args) > 1:
            columns = ["unnest"] * len(item.args)
            oids = [OID_TEXT] * len(item.args)
        else:
            schema = TABLE_FUNCTION_SCHEMA.get(name)
            if schema is None:
                raise SQLError(f"function does not exist: {item.name}", "42883")
            columns, oids = list(schema[0]), list(schema[1])
        if item.ordinality:
            columns.append("ordinality")
            oids.append(OID_INT8)
        if item.columns:
            if len(item.columns) != len(columns):
                raise SQLError(
                    f"table function {name} has {len(columns)} columns but "
                    f"{len(item.columns)} aliases were specified",
                    "42601",
                )
            columns = list(item.columns)
        return [
            SourceColumn(item.alias, column, oid)
            for column, oid in zip(columns, oids)
        ]

    @staticmethod
    def _star_sources(sources: list[SourceColumn], star: Star) -> list[SourceColumn]:
        if star.qualifier:
            selected = [
                source
                for source in sources
                if source.alias.lower() == star.qualifier.lower()
            ]
            if not selected:
                if star.composite and any(
                    source.name.lower() == star.qualifier.lower()
                    for source in sources
                ):
                    raise SQLError(
                        f"column notation .* applied to column {star.qualifier}, "
                        "which is not a composite type",
                        "42809",
                    )
                raise SQLError(
                    f"missing FROM-clause entry for table {star.qualifier!r}", "42P01"
                )
            return selected
        return [source for source in sources if source.visible]

    @staticmethod
    def _source_oid(expression: ColumnRef, sources: list[SourceColumn]) -> int:
        name = expression.name.lower()
        if "." in name:
            alias, column = name.split(".", 1)
            for source in sources:
                if source.alias.lower() == alias and source.name.lower() == column:
                    return source.oid
            return OID_TEXT
        matches = [source for source in sources if source.name.lower() == name]
        if len(matches) == 1:
            return matches[0].oid
        return OID_TEXT

    def _expression_oid(
        self,
        expression,
        sources: list[SourceColumn],
        ctes: dict[str, tuple[ResultColumn, ...]] | None = None,
    ) -> int:
        if isinstance(expression, ColumnRef):
            return self._source_oid(expression, sources)
        if isinstance(expression, Cast):
            return _oid_for_type(
                self.adapter.cast_type(expression.data_type)
            )
        if isinstance(expression, Collate):
            return self._expression_oid(expression.expression, sources, ctes)
        if isinstance(expression, Literal):
            return _oid_for_value(expression.value)
        if isinstance(expression, VariableRef):
            return OID_TEXT
        if isinstance(expression, CaseExpr):
            return OID_TEXT
        if isinstance(expression, Exists):
            return OID_BOOL
        if isinstance(expression, SubqueryExpr):
            metadata = {
                key: value.columns if isinstance(value, Materialized) else value
                for key, value in (ctes or {}).items()
            }
            columns = self._select_columns(expression.select, metadata)
            return columns[0].oid if len(columns) == 1 else OID_TEXT
        if isinstance(expression, Binary):
            if expression.op == "<->":
                return OID_FLOAT8
            if expression.op in (
                "=",
                "!=",
                "<>",
                "<",
                "<=",
                ">",
                ">=",
                "LIKE",
                "IN",
                "BETWEEN",
                "AND",
                "OR",
            ):
                return OID_BOOL
            if expression.op in ("+", "-", "*", "/"):
                return OID_FLOAT8
        if isinstance(expression, Unary):
            if expression.op in ("IS NULL", "IS NOT NULL", "NOT"):
                return OID_BOOL
            if expression.op == "-":
                return OID_FLOAT8
        if isinstance(expression, Function):
            name = expression.name.lower().split(".")[-1]
            if name in ("count", "changes"):
                return OID_INT8
            if name in ("sum", "avg", "min", "max", "vector_distance"):
                return OID_FLOAT8
            if name in ("length", "pg_backend_pid"):
                return OID_INT8
            if name in ("pg_is_in_recovery",):
                return OID_BOOL
            if name in ("coalesce", "ifnull", "nullif") and expression.args:
                return self._expression_oid(expression.args[0], sources, ctes)
            return OID_TEXT
        return OID_TEXT

    def _lookup_key_value(self, expression, params):
        if isinstance(expression, Literal):
            return True, expression.value
        if isinstance(expression, Param):
            name = expression.name
            if isinstance(name, int):
                if (
                    isinstance(params, dict)
                    or params is None
                    or name - 1 >= len(params)
                ):
                    return False, None
                return True, params[name - 1]
            if not isinstance(params, dict) or name not in params:
                return False, None
            return True, params[name]
        return False, None

    def _is_key_reference(self, expression, lowered_key, qualifiers) -> bool:
        return self._key_column(expression, (lowered_key,), qualifiers) is not None

    def _key_column(self, expression, key_names, qualifiers) -> str | None:
        """Return the lowered key column this expression references, if any."""
        if not isinstance(expression, ColumnRef):
            return None
        reference = expression.name.lower()
        if "." in reference:
            qualifier, bare = reference.split(".", 1)
            if qualifier not in qualifiers:
                return None
            return bare if bare in key_names else None
        return reference if reference in key_names else None

    def _key_qualifiers(self, table: Table, alias: str | None) -> set[str]:
        """Names that may qualify a column of this table in a predicate."""
        qualifiers = {_bare_name(table.name), table.name.lower()}
        if alias is not None:
            qualifiers.add(alias.lower())
        return qualifiers

    def _key_bound_conjunct(self, conjunct, key_names, qualifiers):
        """Return the key bounds of one conjunct, or None when it has none.

        Only ``<``, ``<=``, ``>``, ``>=`` and ``BETWEEN`` qualify: an equality
        or ``IN`` list names keys instead of a range.
        """
        if not isinstance(conjunct, Binary):
            return None
        if conjunct.op in _FLIPPED_COMPARISON:
            for column_expression, value_expression, op in (
                (conjunct.left, conjunct.right, conjunct.op),
                (
                    conjunct.right,
                    conjunct.left,
                    _FLIPPED_COMPARISON[conjunct.op],
                ),
            ):
                if (
                    self._key_column(column_expression, key_names, qualifiers)
                    == key_names[0]
                ):
                    return [(op, value_expression)]
            return None
        if conjunct.op == "BETWEEN" and isinstance(conjunct.right, TupleExpr):
            if (
                self._key_column(conjunct.left, key_names, qualifiers)
                != key_names[0]
            ):
                return None
            low, high = conjunct.right.values
            return [(">=", low), ("<=", high)]
        return None

    def _split_key_bounds(self, where, key_names, qualifiers):
        """Split a predicate into its key bounds and the rest of the conjuncts.

        Returns ``(bounds, residual)`` where ``residual`` is the list of
        conjuncts that are not key bounds, or ``None`` when nothing is a bound.
        """
        if len(key_names) != 1:
            return None, None
        bounds = []
        residual = []
        for conjunct in self._split_conjuncts(where):
            found = self._key_bound_conjunct(conjunct, key_names, qualifiers)
            if found is None:
                residual.append(conjunct)
            else:
                bounds.extend(found)
        if not bounds:
            return None, None
        return bounds, residual or None

    def _key_bound_expressions(self, where, key_names, qualifiers):
        """Return the bounds when the predicate is nothing but key bounds."""
        bounds, residual = self._split_key_bounds(
            where, key_names, qualifiers
        )
        if bounds is None or residual is not None:
            return None
        return bounds

    def _key_bounds_only(self, where, key_names, qualifiers) -> bool:
        """True when the predicate is nothing but bounds on one key column."""
        return (
            self._key_bound_expressions(where, key_names, qualifiers)
            is not None
        )

    def _key_order(self, order, key_names, qualifiers) -> str | None:
        """Return ``asc``/``desc`` when the ORDER BY is exactly the key column."""
        if len(order) != 1 or len(key_names) != 1:
            return None
        item = order[0]
        if item.nulls is not None:
            return None
        if self._key_column(item.expression, key_names, qualifiers) != (
            key_names[0]
        ):
            return None
        return "desc" if item.descending else "asc"

    def _coerce_key_value(self, table, value, column_name=None):
        try:
            column = table.column(column_name or table.primary_key()[0])
        except KeyError:
            return _KEY_MISMATCH
        data_type = column.data_type.lower()
        if isinstance(value, bool):
            if data_type not in ("boolean", "bool"):
                return _KEY_MISMATCH
        elif data_type in ("boolean", "bool"):
            return _KEY_MISMATCH
        elif data_type in _TEXT_DATA_TYPES and not isinstance(value, str):
            return _KEY_MISMATCH
        try:
            return self.adapter.coerce_value(
                value, column.data_type, column.declared_type
            )
        except Exception:
            return _KEY_MISMATCH

    def _key_columns(
        self, table: Table, names, equal_expressions, in_lists, params
    ) -> list[tuple] | None:
        """Resolve one value tuple per key column.

        ``None`` means the statement cannot be probed, and an empty list means
        it matches no row.
        """
        columns = []
        for name in names:
            if name in equal_expressions:
                available, value = self._lookup_key_value(
                    equal_expressions[name], params
                )
                if not available:
                    return None
                if value is None:
                    return []
                coerced = self._coerce_key_value(table, value, name)
                if coerced is _KEY_MISMATCH:
                    return None
                columns.append((coerced,))
                continue
            values = []
            for expression in in_lists[name]:
                available, value = self._lookup_key_value(expression, params)
                if not available:
                    return None
                if value is None:
                    continue
                coerced = self._coerce_key_value(table, value, name)
                if coerced is _KEY_MISMATCH:
                    return None
                values.append(coerced)
            if not values:
                return []
            columns.append(tuple(values))
        return columns

    def _key_probe_declines(
        self, table: Table, db, total: int, fraction: int
    ) -> bool:
        """True when the key count is too large a share of the table to probe."""
        visible = (
            len(db) if not table.prefix else db.count(prefix=table.prefix)
        )
        return total * fraction > visible

    def _pattern_key_column(
        self, table: Table, name: str, glob: bool = False
    ) -> bool:
        """True when a byte-prefix range can answer a pattern on this column."""
        if not glob and self.dialect.like_case_insensitive:
            return False
        if not getattr(self.adapter, "plain_compare", True):
            return False
        try:
            data_type = table.column(name).data_type.lower()
        except KeyError:
            return False
        return data_type in _TEXT_DATA_TYPES

    def _key_like_rows(
        self,
        table: Table,
        names,
        literal: str,
        equal_expressions,
        in_lists,
        params,
        *,
        alias: str | None,
        include_vectors: bool,
        fill_columns: bool,
        db,
    ) -> list[dict] | None:
        """Read the key range a leading ``LIKE 'literal%'`` names.

        The literal is a byte prefix of the storage key, or of the leading
        component inside an encoded composite key. Any trailing key column
        stays exact because the caller applies the predicate to these rows.
        """
        if names:
            columns = self._key_columns(
                table, names, equal_expressions, in_lists, params
            )
            if columns is None:
                return None
            if not columns:
                return []
        else:
            columns = []
        total = 1
        for column_values in columns:
            total *= len(column_values)
        if total > MIN_KEY_PREFIX_ROW_CHECK and self._key_probe_declines(
            table, db, total, MAX_KEY_PREFIX_FRACTION
        ):
            return None
        build = self._row_builder(table, alias, fill_columns=fill_columns)
        composite = len(table.primary_key()) > 1
        counted = hasattr(db, "count")
        visible = (
            (len(db) if not table.prefix else db.count(prefix=table.prefix))
            if counted
            else 0
        )
        found: list[tuple[str, dict]] = []
        ranges = 0
        matched = 0
        for combination in itertools.product(*columns):
            ranges += 1
            prefix = (
                f"{table.prefix}"
                f"{_encode_composite_like_prefix(combination, literal)}"
                if composite
                else f"{table.prefix}{literal}"
            )
            if counted:
                matched += db.count(prefix=prefix)
                if matched * MAX_KEY_LIKE_COVERAGE > visible:
                    return None
            after = None
            while True:
                page = _scan_ref_page(
                    db,
                    prefix=prefix,
                    limit=MAX_IN_KEY_VALUES,
                    after=after,
                    include_vectors=include_vectors,
                )
                for item in page.items:
                    if not self._table_key_visible(table, item.key):
                        continue
                    found.append(
                        (
                            item.key,
                            build(
                                item.payload,
                                self._display_storage_key(table, item.key),
                                item.vector,
                            ),
                        )
                    )
                if not page.has_more:
                    break
                after = page.next_after
                if after is None:
                    break
        if ranges > 1:
            found.sort(key=lambda pair: pair[0])
        return [row for _, row in found]

    def _key_prefix_rows(
        self,
        table: Table,
        names,
        equal_expressions,
        in_lists,
        params,
        *,
        alias: str | None,
        include_vectors: bool,
        fill_columns: bool,
        db,
    ) -> list[dict] | None:
        """Read the key ranges named by the leading columns of a composite key.

        The storage key is the encoded key array, so a fully constrained leading
        prefix is a range: one seek per value tuple instead of a table scan. A
        trailing column that is unconstrained stays exact because the caller
        still applies the predicate to these rows.
        """
        if not getattr(self.adapter, "plain_compare", True) and any(
            table.column(name).data_type.lower() in _TEXT_DATA_TYPES
            for name in names
        ):
            return None
        columns = self._key_columns(
            table, names, equal_expressions, in_lists, params
        )
        if columns is None:
            return None
        if not columns:
            return []
        build = self._row_builder(table, alias, fill_columns=fill_columns)
        found: list[tuple[str, dict]] = []
        for combination in itertools.product(*columns):
            prefix = f"{table.prefix}{_encode_composite_prefix(combination)}"
            after = None
            while True:
                page = _scan_ref_page(
                    db,
                    prefix=prefix,
                    limit=MAX_IN_KEY_VALUES,
                    after=after,
                    include_vectors=include_vectors,
                )
                for item in page.items:
                    if not self._table_key_visible(table, item.key):
                        continue
                    found.append(
                        (
                            item.key,
                            build(
                                item.payload,
                                self._display_storage_key(table, item.key),
                                item.vector,
                            ),
                        )
                    )
                if not page.has_more:
                    break
                after = page.next_after
                if after is None:
                    break
        found.sort(key=lambda pair: pair[0])
        return [row for _, row in found]

    def _key_range_rows(
        self,
        table: Table,
        name: str,
        bounds,
        params,
        *,
        alias: str | None,
        include_vectors: bool,
        fill_columns: bool,
        db,
        stop_after: int | None = None,
        reverse: bool = False,
        where=None,
    ) -> list[dict] | None:
        """Read the storage-key range a comparison on a one-column key names.

        A one-column text key stores the value as its own bytes, so value order
        is storage order and the comparison is a seek. A composite key encodes a
        typed JSON array and any other key type is coerced to text, so neither
        keeps value order; those keep the scan. ``start`` is inclusive and
        ``end`` exclusive, so an exclusive lower bound starts at the value
        followed by NUL, which is the smallest string greater than it.

        ``stop_after`` reads only the first (or last, when ``reverse``) rows in
        key order, which is the page an ``ORDER BY <key> LIMIT`` asks for. The
        caller sets it only when no row outside the page can belong to the
        result, which a pushed ``where`` filter makes true for a page of matches.

        ``where`` is the payload filter the rest of the predicate translated to.
        It is applied inside the scan, so a page is a page of matches and a
        residual predicate no longer costs a read of the whole range. A pushed
        filter is never more expensive than the unfiltered read it replaces, so
        the quarter-table guard stays on the unfiltered read.
        """
        status, start, end = self._key_range_bounds(table, name, bounds, params)
        if status != "ok":
            return [] if status == "empty" else None
        if hasattr(db, "count") and where is None:
            span = db.count(prefix=table.prefix or None, start=start, end=end)
            if span == 0:
                return []
            if stop_after is None:
                visible = db.count(prefix=table.prefix or None)
                if span * MAX_KEY_RANGE_FRACTION > visible:
                    return None
        build = self._row_builder(table, alias, fill_columns=fill_columns)
        if stop_after is not None:
            page = _scan_ref_page(
                db,
                prefix=table.prefix or None,
                start=start,
                end=end,
                where=where,
                limit=stop_after,
                reverse=reverse,
                include_vectors=include_vectors,
            )
            return [
                build(
                    item.payload,
                    self._display_storage_key(table, item.key),
                    item.vector,
                )
                for item in page.items
                if self._table_key_visible(table, item.key)
            ]
        found: list[dict] = []
        after = None
        while True:
            page = _scan_ref_page(
                db,
                prefix=table.prefix or None,
                start=start,
                end=end,
                where=where,
                limit=MAX_IN_KEY_VALUES,
                after=after,
                include_vectors=include_vectors,
            )
            for item in page.items:
                if not self._table_key_visible(table, item.key):
                    continue
                found.append(
                    build(
                        item.payload,
                        self._display_storage_key(table, item.key),
                        item.vector,
                    )
                )
            if not page.has_more:
                break
            after = page.next_after
            if after is None:
                break
        return found

    def _key_range_bounds(self, table: Table, name: str, bounds, params):
        """Return ``(status, start, end)`` for the storage-key range of bounds.

        ``status`` is ``ok`` with the inclusive ``start`` and exclusive ``end``
        of the range, ``empty`` when the bounds cannot match a row, or
        ``decline`` when value order is not storage order.
        """
        if len(table.primary_key()) > 1:
            return "decline", None, None
        if not getattr(self.adapter, "plain_compare", True):
            return "decline", None, None
        try:
            data_type = table.column(name).data_type.lower()
        except KeyError:
            return "decline", None, None
        if data_type not in _TEXT_DATA_TYPES:
            return "decline", None, None
        lower = None
        upper = None
        for op, expression in bounds:
            available, value = self._lookup_key_value(expression, params)
            if not available:
                return "decline", None, None
            value = self._coerce_key_value(table, value, name)
            if value is _KEY_MISMATCH:
                return "decline", None, None
            if value is None:
                return "empty", None, None
            if op in (">", ">="):
                lower = _tighter_lower(lower, (value, op == ">="))
            else:
                upper = _tighter_upper(upper, (value, op == "<="))
        start = end = None
        if lower is not None:
            value, inclusive = lower
            start = f"{table.prefix}{value}" + ("" if inclusive else "\x00")
        if upper is not None:
            value, inclusive = upper
            end = f"{table.prefix}{value}" + ("\x00" if inclusive else "")
        if start is not None and end is not None and start >= end:
            return "empty", None, None
        return "ok", start, end

    def _key_range_count(self, where, table: Table, db, params, alias=None):
        """Count the rows a key range names without reading them.

        The residual conjuncts are pushed into the count as one payload filter,
        so ``WHERE id > ? AND n > 500`` intersects the range with the payload
        plan instead of reading every row of the range.
        """
        if where is None or not hasattr(db, "count"):
            return None
        key_names = tuple(name.lower() for name in table.primary_key())
        bounds, residual = self._split_key_bounds(
            where, key_names, self._key_qualifiers(table, alias)
        )
        if bounds is None:
            return None
        status, start, end = self._key_range_bounds(
            table, key_names[0], bounds, params
        )
        if status == "empty":
            return 0
        if status != "ok":
            return None
        if not table.prefix and self._store_has_separator(db.store):
            return None
        payload_filter = None
        if residual is not None:
            payload_filter = self._payload_filter(table, residual, params)
            if payload_filter is None:
                return None
        return db.count(
            where=payload_filter,
            prefix=table.prefix or None,
            start=start,
            end=end,
        )

    def _key_not_in_count(self, where, table: Table, db, params, alias=None):
        """Count rows a small primary-key ``NOT IN`` list leaves in the table.

        The count is the table (or residual payload filter) total minus the
        listed keys that exist, so it reads O(list) keys instead of scanning
        every row. ``NULL`` in the list makes the predicate unknown for every
        key, and a composite key, non-constant value, or table-sized list keeps
        the scan.
        """
        if where is None or not hasattr(db, "count"):
            return None
        key_names = tuple(name.lower() for name in table.primary_key())
        if len(key_names) != 1:
            return None
        key_name = key_names[0]
        try:
            key_type = table.column(key_name).data_type.lower()
        except KeyError:
            key_type = None
        # Folding dialects compare text by collation, not storage-key bytes.
        if key_type in _TEXT_DATA_TYPES and not getattr(
            self.adapter, "plain_compare", True
        ):
            return None
        qualifiers = self._key_qualifiers(table, alias)
        excluded_lists = []
        residual = []
        for conjunct in self._split_conjuncts(where):
            operand = conjunct.operand if isinstance(conjunct, Unary) else None
            if (
                isinstance(conjunct, Unary)
                and conjunct.op == "NOT"
                and isinstance(operand, Binary)
                and operand.op == "IN"
                and isinstance(operand.right, ListExpr)
                and self._key_column(operand.left, key_names, qualifiers)
                == key_name
            ):
                excluded_lists.append(operand.right.values)
            else:
                residual.append(conjunct)
        if not excluded_lists:
            return None
        values = []
        seen_values = set()
        has_null = False
        for expressions in excluded_lists:
            for expression in expressions:
                available, value = self._lookup_key_value(expression, params)
                if not available:
                    return None
                if value is None:
                    has_null = True
                    continue
                coerced = self._coerce_key_value(table, value, key_name)
                if coerced is _KEY_MISMATCH:
                    return None
                try:
                    if coerced in seen_values:
                        continue
                    seen_values.add(coerced)
                except TypeError:
                    return None
                values.append(coerced)
        if has_null:
            return 0
        if len(values) > MAX_KEY_NOT_IN_VALUES:
            return None
        if len(values) > MIN_KEY_PROBE_ROW_CHECK and self._key_probe_declines(
            table, db, len(values), MAX_KEY_PROBE_FRACTION
        ):
            return None
        storage_keys = []
        seen_keys = set()
        for value in values:
            storage_key = self._storage_key(
                table, self._key_from_values(table, (value,))
            )
            if storage_key in seen_keys or not self._table_key_visible(
                table, storage_key
            ):
                continue
            seen_keys.add(storage_key)
            storage_keys.append(storage_key)
        store = db.store
        payload_filter = None
        predicate = None
        if residual:
            if len(self._safe_pushdown_conjuncts(table, residual)) != len(
                residual
            ):
                return None
            payload_filter = self._payload_filter(table, residual, params)
            if payload_filter is None:
                return None
            predicate = compile_where(payload_filter)
            total = self._exact_payload_count(table, db, payload_filter)
            if total is None:
                plan = getattr(store, "payload_plan", None)
                if plan is not None:
                    candidates, exact = plan(payload_filter)
                    if exact is not None:
                        total = self._visible_count(table, store, exact)
                    elif candidates is not None:
                        total = sum(
                            1
                            for key in candidates
                            if self._table_key_visible(table, key)
                            and predicate(store._payload_ref(key))
                        )
                if total is None:
                    total = sum(
                        1
                        for key, payload in store._iter_payload_refs()
                        if self._table_key_visible(table, key)
                        and predicate(payload)
                    )
        else:
            keys = getattr(store, "_keys", None)
            if table.prefix:
                if isinstance(keys, list):
                    total = sum(
                        1 for key in keys if key.startswith(table.prefix)
                    )
                else:
                    total = db.count(prefix=table.prefix)
            elif not self._store_has_separator(store):
                total = db.count() if keys is None else len(keys)
            elif isinstance(keys, list):
                total = sum(1 for key in keys if TABLE_SEPARATOR not in key)
            else:
                total = sum(
                    1
                    for key in store.ordered_keys()
                    if TABLE_SEPARATOR not in key
                )
        items = _get_many_refs(db, storage_keys) if storage_keys else []
        if predicate is None:
            excluded = sum(1 for item in items if item.found)
        else:
            excluded = sum(
                1
                for item in items
                if item.found and predicate(item.payload)
            )
        return max(0, total - excluded)

    def _point_update_plan(self, statement, table: Table) -> "_PointUpdate | None":
        """Return the cached point-UPDATE plan, or none for the general path."""
        key = (id(statement), id(table))
        cached = self._point_update_memo.get(key)
        if (
            cached is not None
            and cached[0] is statement
            and cached[1] is table
            and cached[3] == self._schema_generation
        ):
            return cached[2]
        if (
            statement.from_item is not None
            or statement.returning is not None
            or self._trigger_rows
            or self._outer_rows
            or table.vector is not None
            or table.foreign_keys
        ):
            return None
        if self.catalog.triggers_for(table.name):
            return None
        primary_key = table.primary_key()
        if len(primary_key) != 1:
            return None
        key_name = primary_key[0]
        key_lower = key_name.lower()
        key_type = _declared_python_type(table, key_name)
        if key_type is None:
            return None
        where = statement.where
        if type(where) is not Binary or where.op != "=":
            return None
        column_side = self._key_column(where.left, (key_lower,), ())
        value_side = where.right
        if column_side is None:
            column_side = self._key_column(where.right, (key_lower,), ())
            value_side = where.left
        if column_side is None or not isinstance(value_side, (Literal, Param)):
            return None
        key_names = {name.lower() for name in primary_key}
        assignments = []
        seen = set()
        for name, expression in statement.assignments:
            try:
                column = table.column(name)
            except KeyError:
                return None
            if column.name.lower() in key_names or column.name in seen:
                return None
            seen.add(column.name)
            if column.name != column.name.lower():
                return None
            value_plan = (
                ("default", None)
                if type(expression) is DefaultValue
                else _update_operand_plan(expression, table, key_names)
            )
            if value_plan is None:
                return None
            assignments.append((column, value_plan))
        if not assignments:
            return None
        excluded = set(primary_key)
        if table.vector is not None:
            excluded.add(table.vector)
        if self.adapter.has_rowid():
            excluded.add("rowid")
        required = ()
        if table.declared:
            required = tuple(
                column.name
                for column in table.columns
                if column.name not in primary_key and not column.nullable
            )
        plan = _PointUpdate(
            table=table,
            key_name=key_name,
            key_python_type=key_type,
            value_expression=value_side,
            prefix=table.prefix,
            assignments=tuple(assignments),
            changed_names=tuple(column.name for column, _ in assignments),
            excluded_names=frozenset(excluded),
            required_columns=required,
            dim=table.dim,
        )
        if len(self._point_update_memo) >= self._POINT_UPDATE_MEMO_LIMIT:
            self._point_update_memo.clear()
        self._point_update_memo[key] = (
            statement,
            table,
            plan,
            self._schema_generation,
        )
        return plan

    def _eval_update_value(self, plan, payload: dict, params):
        kind = plan[0]
        if kind == "literal":
            return plan[1]
        if kind == "param":
            return self._param(params, plan[1])
        if kind == "column":
            return payload.get(plan[1])
        if kind == "negate":
            return self._negate3(
                self._eval_update_value(plan[1], payload, params)
            )
        left = self._eval_update_value(plan[2], payload, params)
        right = self._eval_update_value(plan[3], payload, params)
        return self._arithmetic3(plan[1], left, right)

    def _run_point_update(
        self, plan: "_PointUpdate", target, params
    ) -> Result | None:
        """Apply one compiled point UPDATE, or None to use the general path."""
        available, value = self._lookup_key_value(plan.value_expression, params)
        if not available or value is None or isinstance(value, (bool, float)):
            return None
        if type(value) is not plan.key_python_type:
            return None
        try:
            storage_key = f"{plan.prefix}{value}"
        except (TypeError, ValueError):
            return None
        table = plan.table
        if not self._table_key_visible(table, storage_key):
            self._last_changes = 0
            return Result((), (), "UPDATE 0")
        try:
            _vector, payload = _get_ref(target, storage_key)
        except KeyError:
            self._last_changes = 0
            return Result((), (), "UPDATE 0")
        stored = payload if isinstance(payload, dict) else {}
        excluded = plan.excluded_names
        updated = {
            name: value
            for name, value in stored.items()
            if name not in excluded and not name.startswith(_QUALIFIED_PREFIX)
        }
        for column, value_plan in plan.assignments:
            assigned = (
                self._column_default(column)
                if value_plan[0] == "default"
                else self._eval_update_value(value_plan, stored, params)
            )
            updated[column.name] = self.adapter.coerce_value(
                assigned, column.data_type, column.declared_type
            )
        if table.declared:
            for name in plan.required_columns:
                if updated.get(name) is None:
                    raise SQLError(
                        f"NOT NULL constraint failed: {table.name}.{name}",
                        "23502",
                    )
        self._reject_row_values(updated)
        vector = np.zeros(plan.dim, dtype=float)
        stage_one = getattr(target, "_stage_owned", None)
        if stage_one is not None:
            stage_one(
                storage_key, vector, updated, changed=plan.changed_names
            )
        else:
            target.put(storage_key, vector, updated)
        self._last_changes = 1
        return Result((), (), "UPDATE 1")

    def _point_key_row(
        self, where, table: Table, db, params, *, include_vectors: bool
    ) -> list[dict] | None:
        """Resolve ``primary_key = <literal|param>`` without the general walk.

        The storage key *is* the predicate for a single-column key read whose
        bound value carries the declared column type, so the row needs neither
        a conjunct walk nor a re-check. Anything else, including a coercing
        comparison (``id = '12'``), a wider predicate tree, a composite key, or
        a non-scalar value, returns ``None`` and takes the general path.
        """
        if type(where) is not Binary or where.op != "=":
            return None
        key_names = table.primary_key()
        if len(key_names) != 1:
            return None
        lowered = (key_names[0].lower(),)
        # The general UPDATE path reads unqualified rows, so `items.id` is a
        # 42703 there; the quick path must decline rather than accept it.
        column = self._key_column(where.left, lowered, ())
        value_side = where.right
        if column is None:
            column = self._key_column(where.right, lowered, ())
            value_side = where.left
        if column is None or not isinstance(value_side, (Literal, Param)):
            return None
        available, value = self._lookup_key_value(value_side, params)
        if not available or value is None or isinstance(value, (bool, float)):
            return None
        if type(value) is not _declared_python_type(table, key_names[0]):
            return None
        try:
            storage_key = f"{table.prefix}{value}"
        except (TypeError, ValueError):
            return None
        if not self._table_key_visible(table, storage_key):
            return []
        try:
            vector, payload = _get_ref(db, storage_key)
        except KeyError:
            return []
        build = self._row_builder(table, None, fill_columns=False)
        return [
            build(
                payload,
                self._display_storage_key(table, storage_key),
                vector if include_vectors else None,
            )
        ]

    def _primary_key_rows(
        self,
        where,
        table: Table,
        db,
        params,
        *,
        alias: str | None,
        include_vectors: bool,
        fill_columns: bool,
        stop_after: int | None = None,
        reverse: bool = False,
    ) -> list[dict] | None:
        """Read rows named by a primary-key equality or ``IN`` list.

        A primary key is the storage key, so neither form can use the payload
        index. A composite key needs every column constrained: an equality per
        column plus at most one ``IN`` list, or one list per column when the
        product stays bounded. Reading the named keys keeps the cost at
        O(values) instead of O(rows * values); the caller still applies the
        exact predicate to the rows returned here.
        """
        if where is None:
            return None
        key_names = tuple(name.lower() for name in table.primary_key())
        qualifiers = {_bare_name(table.name), table.name.lower()}
        if alias is not None:
            qualifiers.add(alias.lower())
        equal_expressions: dict[str, object] = {}
        in_lists: dict[str, tuple] = {}
        pattern_literals: dict[str, str] = {}
        bounds: dict[str, list] = {}
        for conjunct in self._split_conjuncts(where):
            if not isinstance(conjunct, Binary):
                continue
            if conjunct.op == "=":
                for column_expression, candidate in (
                    (conjunct.left, conjunct.right),
                    (conjunct.right, conjunct.left),
                ):
                    column = self._key_column(
                        column_expression, key_names, qualifiers
                    )
                    if column is not None:
                        equal_expressions.setdefault(column, candidate)
                        break
            elif conjunct.op == "IN" and isinstance(conjunct.right, ListExpr):
                column = self._key_column(
                    conjunct.left, key_names, qualifiers
                )
                if column is not None:
                    in_lists.setdefault(column, tuple(conjunct.right.values))
            elif conjunct.op == "LIKE":
                column = self._key_column(
                    conjunct.left, key_names, qualifiers
                )
                if column is None or not self._pattern_key_column(
                    table, column
                ):
                    continue
                if conjunct.escape is not None:
                    continue
                available, pattern = self._lookup_key_value(
                    conjunct.right, params
                )
                if not available or not isinstance(pattern, str):
                    continue
                split = _like_prefix_literal(
                    pattern, self.dialect.like_default_escape
                )
                if split is None:
                    continue
                literal, kind = split
                if kind == "exact":
                    equal_expressions.setdefault(column, conjunct.right)
                else:
                    pattern_literals.setdefault(column, literal)
            elif conjunct.op == "GLOB":
                column = self._key_column(
                    conjunct.left, key_names, qualifiers
                )
                if column is None or not self._pattern_key_column(
                    table, column, glob=True
                ):
                    continue
                available, pattern = self._lookup_key_value(
                    conjunct.right, params
                )
                if not available or not isinstance(pattern, str):
                    continue
                split = _glob_prefix_literal(pattern)
                if split is None:
                    continue
                literal, kind = split
                if kind == "exact":
                    equal_expressions.setdefault(column, conjunct.right)
                else:
                    pattern_literals.setdefault(column, literal)
            elif conjunct.op in _FLIPPED_COMPARISON:
                for column_expression, value_expression, op in (
                    (conjunct.left, conjunct.right, conjunct.op),
                    (
                        conjunct.right,
                        conjunct.left,
                        _FLIPPED_COMPARISON[conjunct.op],
                    ),
                ):
                    column = self._key_column(
                        column_expression, key_names, qualifiers
                    )
                    if column is not None:
                        bounds.setdefault(column, []).append(
                            (op, value_expression)
                        )
                        break
            elif conjunct.op == "BETWEEN" and isinstance(
                conjunct.right, TupleExpr
            ):
                column = self._key_column(
                    conjunct.left, key_names, qualifiers
                )
                if column is not None:
                    low, high = conjunct.right.values
                    bounds.setdefault(column, []).extend(
                        [(">=", low), ("<=", high)]
                    )
        if (
            not equal_expressions
            and not in_lists
            and not pattern_literals
            and not bounds
        ):
            return None
        residual = [
            conjunct
            for conjunct in self._split_conjuncts(where)
            if self._key_bound_conjunct(conjunct, key_names, qualifiers) is None
        ]
        payload_filter = (
            self._payload_filter(table, residual, params) if residual else None
        )
        bounded = stop_after is not None and (
            payload_filter is not None or not residual
        )
        for name in list(bounds):
            if (
                name in equal_expressions
                or name in in_lists
                or name in pattern_literals
            ):
                continue
            rows = self._key_range_rows(
                table,
                name,
                bounds[name],
                params,
                alias=alias,
                include_vectors=include_vectors,
                fill_columns=fill_columns,
                db=db,
                stop_after=stop_after if bounded else None,
                reverse=reverse,
                where=payload_filter,
            )
            if rows is not None:
                return rows
        leading = 0
        like_column = None
        for name in key_names:
            if name in pattern_literals:
                like_column = name
                leading += 1
                break
            if name in equal_expressions or name in in_lists:
                leading += 1
            else:
                break
        if leading == 0:
            return None
        if like_column is not None:
            return self._key_like_rows(
                table,
                key_names[: leading - 1],
                pattern_literals[like_column],
                equal_expressions,
                in_lists,
                params,
                alias=alias,
                include_vectors=include_vectors,
                fill_columns=fill_columns,
                db=db,
            )
        total = 1
        for name in key_names[:leading]:
            if name in equal_expressions:
                continue
            total *= len(in_lists[name])
        if leading < len(key_names):
            if total > MIN_KEY_PREFIX_ROW_CHECK and self._key_probe_declines(
                table, db, total, MAX_KEY_PREFIX_FRACTION
            ):
                return None
            return self._key_prefix_rows(
                table,
                key_names[:leading],
                equal_expressions,
                in_lists,
                params,
                alias=alias,
                include_vectors=include_vectors,
                fill_columns=fill_columns,
                db=db,
            )
        if total > MIN_KEY_PROBE_ROW_CHECK and self._key_probe_declines(
            table, db, total, MAX_KEY_PROBE_FRACTION
        ):
            return None
        columns = self._key_columns(
            table, key_names, equal_expressions, in_lists, params
        )
        if columns is None:
            return None
        if not columns:
            return []
        total = 1
        for column_values in columns:
            total *= len(column_values)
        if total == 0:
            return []
        build = self._row_builder(table, alias, fill_columns=fill_columns)
        if total == 1:
            storage_key = self._storage_key(
                table,
                self._key_from_values(table, tuple(item[0] for item in columns)),
            )
            if not self._table_key_visible(table, storage_key):
                return []
            try:
                vector, payload = _get_ref(db, storage_key)
            except KeyError:
                return []
            return [
                build(
                    payload,
                    self._display_storage_key(table, storage_key),
                    vector if include_vectors else None,
                )
            ]
        rows = []
        pending: list[str] = []
        seen: set[str] = set()
        combinations = [()]
        for column_values in columns:
            combinations = [
                prefix + (value,)
                for prefix in combinations
                for value in column_values
            ]
        for combination in combinations:
            storage_key = self._storage_key(
                table, self._key_from_values(table, combination)
            )
            if storage_key in seen or not self._table_key_visible(
                table, storage_key
            ):
                continue
            seen.add(storage_key)
            pending.append(storage_key)
            if len(pending) < MAX_IN_KEY_VALUES:
                continue
            rows.extend(self._probe_key_rows(table, db, pending, build, include_vectors))
            pending = []
        if pending:
            rows.extend(self._probe_key_rows(table, db, pending, build, include_vectors))
        return rows

    def _probe_key_rows(self, table, db, storage_keys, build, include_vectors):
        """Read one bounded batch of storage keys in key order."""
        storage_keys = sorted(storage_keys)
        rows = []
        for item in _get_many_refs(db, storage_keys):
            if not item.found:
                continue
            rows.append(
                build(
                    item.payload,
                    self._display_storage_key(table, item.key),
                    item.vector if include_vectors else None,
                )
            )
        return rows

    def _order_index_rows(
        self,
        statement,
        table: Table,
        db,
        plan,
        params,
        *,
        alias: str | None,
        include_vectors: bool,
        fill_columns: bool,
        limit: int | None,
        offset: int,
        row_builder=None,
        raw: bool = False,
    ) -> list[dict] | None:
        """Read the page an ``ORDER BY`` on one payload column asks for.

        The payload index keeps every ordered column as a sorted ``(value, key)``
        list, so a page is the first matches in that list and only those rows
        are read. Ties keep key order in both directions, matching the stable
        sort the row path applies. ``None`` means the statement is not this
        shape, or the index cannot answer it exactly.
        """
        if limit is None or limit < 0 or offset < 0 or len(statement.order) not in (1, 2):
            return None
        item = statement.order[0]
        expression = item.expression
        if not isinstance(expression, ColumnRef):
            return None
        name = expression.name.lower()
        if "." in name:
            qualifier, bare = name.split(".", 1)
            if alias is None or qualifier != alias.lower():
                return None
            name = bare
        try:
            table.column(name)
        except KeyError:
            return None
        if name in {column.lower() for column in table.primary_key()}:
            return None
        if table.vector is not None and name == table.vector.lower():
            return None
        if not hasattr(db, "count"):
            # A transaction overlay stages rows the store index cannot see.
            return None
        tie_descending = False
        tie_sort = None
        if len(statement.order) == 2:
            # The index orders ties by key text, so a text key is already in
            # order; an integer key needs a numeric sort of each tie group.
            key_names = table.primary_key()
            tie = statement.order[1]
            tie_expression = tie.expression
            if (
                len(key_names) != 1
                or tie.nulls is not None
                or not isinstance(tie_expression, ColumnRef)
                or tie_expression.name.lower().split(".")[-1] != key_names[0].lower()
            ):
                return None
            key_type = table.column(key_names[0]).data_type.lower()
            if key_type in _TEXT_DATA_TYPES:
                tie_sort = None
            elif key_type in _INTEGER_DATA_TYPES:

                tie_prefix = table.prefix or ""
                tie_prefix_len = len(tie_prefix)

                def tie_sort(
                    key, _prefix=tie_prefix, _plen=tie_prefix_len
                ):
                    # The index stores the full storage key, so the table
                    # prefix has to come off before the id is a number. Keys
                    # that are not ids (another table's rows in the same run)
                    # sort after the numeric ones and are filtered later.
                    text = key[_plen:] if _prefix and key.startswith(_prefix) else key
                    try:
                        return (0, int(text))
                    except (TypeError, ValueError):
                        return (1, key)

            else:
                return None
            tie_descending = bool(tie.descending)
        store = db.store
        index = getattr(store, "_payload_index", None)
        if index is None:
            return None
        prefix = table.prefix or None
        if prefix is None and self._store_has_separator(store):
            # An unprefixed table cannot claim the other tables' index entries.
            return None
        view = index.ordered_page_view(name)
        overlay = None
        if view is None:
            kinds = index._ordered.get(name)
            if not kinds or len(kinds) != 1:
                return None
            kind, entries = next(iter(kinds.items()))
        else:
            kind, entries, removed, added = view
            if removed is not None:
                if statement.where is not None or len(statement.order) != 1:
                    kinds = index._ordered.get(name)
                    if not kinds or len(kinds) != 1:
                        return None
                    kind, entries = next(iter(kinds.items()))
                else:
                    overlay = (removed, added)
        if kind == "string" and not getattr(self.adapter, "plain_compare", True):
            return None
        candidates = None
        start = 0
        stop = len(entries)
        ranged = False
        if statement.where is not None:
            where = plan.where
            bounds = None
            if where is None:
                # The compiled page did not translate the filter: a pure range
                # on the ordering column is answered from the SQL tree, and only
                # anything else pays for the translation it then re-reads.
                bounds = self._ordered_bounds_from_sql(
                    statement.where, table, params, name, kind
                )
                if bounds is None:
                    where = self._order_where_filter(
                        statement.where, table, db, params
                    )
                    if where is None:
                        return None
                    bounds = self._ordered_range_bounds(where, name, kind)
            else:
                bounds = self._ordered_range_bounds(where, name, kind)
            if bounds is not None:
                # A range on the ordering column needs no candidate set: the walk
                # starts at the first matching value and stops at the last.
                ranged = True
                low, low_inclusive, high, high_inclusive = bounds
                if low is not None:
                    start = _ordered_bound_index(entries, low, low_inclusive)
                if high is not None:
                    stop = _ordered_bound_index(entries, high, not high_inclusive)
                stop = max(stop, start)
            else:
                _conservative, exact = store.payload_plan(where)
                if exact is None:
                    return None
                candidates = exact
        visible = db.count(prefix=table.prefix or None)
        want = offset + limit
        if want <= 0:
            return []
        if want >= visible or (ranged and want >= stop - start):
            return None
        if ranged:
            null_keys = []
        else:
            explicit_nulls = index._values.get(name, {}).get(("null",))
            present = index._exists.get(name)
            if not explicit_nulls and present is not None and len(present) == len(index._keys):
                # Every key has a non-null value for the field, so there is no
                # null group to order. Building the missing-key set difference
                # walked the whole index on every query.
                null_keys = []
            else:
                null_keys = sorted(
                    set(explicit_nulls or ())
                    | (index._keys - (present if present is not None else set())),
                    reverse=tie_descending,
                )
        if prefix is not None:
            null_keys = [key for key in null_keys if key.startswith(prefix)]
        nulls_first = self._order_nulls_first(item)
        descending = bool(item.descending)
        sort_keys = None
        if tie_sort is not None:
            sort_keys = index.sort_keys(name, entries, tie_sort)

        def matching_keys():
            if nulls_first:
                for key in null_keys:
                    if candidates is None or key in candidates:
                        yield key
            if overlay is not None:
                removed, added = overlay
                page_keys = self._ordered_overlay_keys(
                    entries, removed, added, descending
                )
            else:
                page_keys = self._ordered_page_keys(
                    entries,
                    descending,
                    tie_descending,
                    start,
                    stop,
                    tie_sort,
                    want,
                    sort_keys,
                )
            for key in page_keys:
                if prefix is not None and not key.startswith(prefix):
                    continue
                if candidates is None or key in candidates:
                    yield key
            if not nulls_first:
                for key in null_keys:
                    if candidates is None or key in candidates:
                        yield key

        # SQL OFFSET counts output rows. Walk and skip index keys instead of
        # reading offset rows and throwing their payloads away.
        page = list(itertools.islice(matching_keys(), offset, offset + limit))
        rows = []
        if not page:
            return rows
        if raw:
            reader = getattr(db, "_payload_refs", None)
            if reader is None:
                return None
            return list(zip(page, reader(page)))
        build = row_builder or self._row_builder(
            table, alias, fill_columns=fill_columns
        )
        for found in _get_many_refs(db, page):
            if not found.found:
                continue
            rows.append(
                build(
                    found.payload,
                    self._display_storage_key(table, found.key),
                    found.vector if include_vectors else None,
                )
            )
        return rows

    @staticmethod
    def _ordered_overlay_keys(entries, removed, added, descending):
        """Yield keys from a base sorted list merged with pending deltas."""
        if descending:
            base_index = len(entries) - 1
            add_index = len(added) - 1
            while base_index >= 0 or add_index >= 0:
                while base_index >= 0 and entries[base_index] in removed:
                    base_index -= 1
                if base_index >= 0 and (
                    add_index < 0 or entries[base_index] >= added[add_index]
                ):
                    yield entries[base_index][1]
                    base_index -= 1
                else:
                    yield added[add_index][1]
                    add_index -= 1
            return
        base_index = 0
        add_index = 0
        base_len = len(entries)
        add_len = len(added)
        while base_index < base_len or add_index < add_len:
            while base_index < base_len and entries[base_index] in removed:
                base_index += 1
            if base_index < base_len and (
                add_index >= add_len or entries[base_index] <= added[add_index]
            ):
                yield entries[base_index][1]
                base_index += 1
            else:
                yield added[add_index][1]
                add_index += 1

    @staticmethod
    def _ordered_page_keys(
        entries,
        descending: bool,
        tie_descending: bool = False,
        start=0,
        stop=None,
        tie_sort=None,
        limit=None,
        sort_keys=None,
    ):
        """Yield index keys in value order, ties in key order.

        The index stores ties by ascending key text. A descending tiebreak turns
        each equal-value run around; ``tie_sort`` re-orders a run whose key text
        is not its key order (an integer key). ``sort_keys`` carries one
        precomputed ``tie_sort`` result per entry, so a page does not decorate
        every key of a tie run on every execution.
        """
        stop = len(entries) if stop is None else stop
        positions = (
            range(stop - 1, start - 1, -1) if descending else range(start, stop)
        )
        if descending == tie_descending and tie_sort is None:
            for position in positions:
                yield entries[position][1]
            return

        def ordered_run(run: list, ranked: bool = False) -> list[str]:
            ordered = None
            if tie_sort is not None:
                key_of = sort_keys.__getitem__ if ranked else tie_sort
                try:
                    if limit is not None and limit < len(run):
                        # Only the first ``limit`` keys of the run can reach
                        # the page, so a low-cardinality column does not sort
                        # its whole tie group to answer a ten-row page.
                        pick = heapq.nlargest if tie_descending else heapq.nsmallest
                        ordered = pick(limit, run, key=key_of)
                    else:
                        ordered = sorted(run, key=key_of)
                except (TypeError, ValueError):
                    ordered = None
            if ordered is None:
                # The run is still in walk order, so it turns around when the
                # walk runs against the tie direction.
                ordered = list(run)
                if descending != tie_descending:
                    ordered = list(reversed(ordered))
            elif tie_descending:
                # A sorted run is always ascending, whatever the walk did. A
                # bounded pick already came back in the tie direction.
                if limit is None or limit >= len(run):
                    ordered = list(reversed(ordered))
            if ranked:
                return [entries[position][1] for position in ordered]
            return ordered

        # A run of one key is the common case on a high-cardinality column, and
        # every branch of ``ordered_run`` answers it with that same key, so it is
        # yielded without the sort or the reversal. With precomputed sort keys a
        # run is carried as entry positions, so the selection indexes the ranks
        # instead of decorating every key.
        ranked = sort_keys is not None
        run: list = []
        last = object()

        def run_keys(chunk: list) -> list[str]:
            return [entries[position][1] for position in chunk] if ranked else chunk

        for position in positions:
            value, key = entries[position]
            if run and value != last:
                if len(run) == 1:
                    yield run_keys(run)[0]
                else:
                    yield from ordered_run(run, ranked)
                run = []
            run.append(position if ranked else key)
            last = value
        if run:
            if len(run) == 1:
                yield run_keys(run)[0]
            else:
                yield from ordered_run(run, ranked)

    def _order_where_filter(self, expression, table, db, params):
        """Translate an ordered-page predicate into the payload filter language."""
        allow_range = self.adapter.supports_payload_range_pushdown() or (
            range_pushdown_allowed(db, table, expression, params, self.adapter)
        )
        return to_json_filter(
            expression, table, params, self.adapter, allow_range=allow_range
        )

    def _ordered_bounds_from_sql(self, expression, table, params, name: str, kind: str):
        """Reduce a pure ordered range on the ordering column to index bounds.

        The compiled page answers a range from the bounds alone, so translating
        the filter first and reading the bounds back out of it is work for
        nothing. Only comparisons of the ordering column against a literal or a
        bound parameter qualify, and the operand has to match the index kind the
        same way ``range_pushdown_allowed`` requires. ``None`` keeps the
        translated path, which stays the only answer for anything else.
        """
        wanted = "string" if kind == "string" else "number"
        low = high = None
        low_inclusive = high_inclusive = True
        pending = [expression]
        while pending:
            node = pending.pop()
            if isinstance(node, Binary) and node.op == "AND":
                pending.append(node.left)
                pending.append(node.right)
                continue
            if not isinstance(node, Binary):
                return None
            operator = _ORDERED_SQL_OPS.get(node.op)
            if operator is None or not isinstance(node.left, ColumnRef):
                return None
            if node.left.name.lower().split(".")[-1] != name:
                return None
            found, operand = self._lookup_key_value(node.right, params)
            if not found or operand is None or isinstance(operand, bool):
                return None
            if not isinstance(operand, (int, float, str)):
                return None
            if wanted == "string" and not isinstance(operand, str):
                return None
            if wanted == "number" and isinstance(operand, str):
                return None
            if operator == "$eq":
                low = high = operand
                low_inclusive = high_inclusive = True
            elif operator in ("$gt", "$gte"):
                if low is None or operand > low or (operator == "$gt" and operand == low):
                    low, low_inclusive = operand, operator == "$gte"
            else:
                if high is None or operand < high or (operator == "$lt" and operand == high):
                    high, high_inclusive = operand, operator == "$lte"
        return low, low_inclusive, high, high_inclusive

    def _ordered_range_bounds(self, where, name: str, kind: str):
        """Reduce a filter to ``(low, low_inclusive, high, high_inclusive)``.

        Only comparisons on the ordering column qualify. ``None`` means the
        filter says something else, so the caller keeps the candidate-set path.
        """
        conditions = where.get("$and") if list(where) == ["$and"] else [where]
        if not isinstance(conditions, list) or not conditions:
            return None
        low = high = None
        low_inclusive = high_inclusive = True
        wanted = "string" if kind == "string" else "number"
        for condition in conditions:
            if not isinstance(condition, Mapping) or len(condition) != 1:
                return None
            for column, operators in condition.items():
                if column != name:
                    return None
                if not isinstance(operators, Mapping) or not operators:
                    return None
                for operator, operand in operators.items():
                    if operator not in _ORDERED_RANGE_OPS:
                        return None
                    if isinstance(operand, bool) or not isinstance(
                        operand, (int, float, str)
                    ):
                        return None
                    if wanted == "string" and not isinstance(operand, str):
                        return None
                    if wanted == "number" and isinstance(operand, str):
                        return None
                    if operator == "$eq":
                        low = high = operand
                        low_inclusive = high_inclusive = True
                    elif operator in ("$gt", "$gte"):
                        if low is None or operand > low or (
                            operator == "$gt" and operand == low
                        ):
                            low, low_inclusive = operand, operator == "$gte"
                    else:
                        if high is None or operand < high or (
                            operator == "$lt" and operand == high
                        ):
                            high, high_inclusive = operand, operator == "$lte"
        return low, low_inclusive, high, high_inclusive

    def _compile_predicate(self, expression, params):
        if expression is None:
            return None
        scalar = self._compile_scalar(expression, params)
        if scalar is None:
            return None
        truth = self._truth
        return lambda row: truth(scalar(row, None))

    def _in_scalar(self, expression, left_scalar, constants):
        """Compile a constant ``IN`` list once per statement.

        The values are row-independent, so they are folded here instead of
        re-evaluated per row. A same-typed list uses a set; anything the base
        comparison would coerce falls back to ``_in3`` for each row.
        """
        present = [value for value in constants if value is not None]
        has_null = len(present) != len(constants)
        strings = all(isinstance(value, str) for value in present)
        numbers = all(
            isinstance(value, (int, float)) and not isinstance(value, bool)
            for value in present
        )
        plain = getattr(self.adapter, "plain_compare", True)
        lookup = frozenset(present) if plain and (strings or numbers) else None
        left_expression = expression.left
        candidate_expressions = expression.right.values
        candidate_values = list(constants)

        def in_list(row, aliases):
            left = left_scalar(row, aliases)
            if left is None:
                return None
            if lookup is not None and (
                (strings and isinstance(left, str))
                or (
                    numbers
                    and isinstance(left, (int, float))
                    and not isinstance(left, bool)
                )
            ):
                if left in lookup:
                    return True
                return None if has_null else False
            return self._in3(
                left_expression, candidate_expressions, left, candidate_values
            )

        return in_list

    def _compile_scalar(self, expression, params):
        """Compile common scalar expressions into row closures.

        Returns None when an expression is not covered; callers fall back to
        the general recursive evaluator.
        """
        if isinstance(expression, Literal):
            value = expression.value
            return lambda row, aliases: value
        if isinstance(expression, Param):
            name = expression.name
            return lambda row, aliases: self._param(params, name)
        if isinstance(expression, ColumnRef):
            name = expression.name
            lowered = name.lower()
            if "." in lowered:
                qualified_key = _QUALIFIED_PREFIX + lowered

                def qualified_column(row, aliases):
                    if aliases:
                        if name in aliases:
                            return aliases[name]
                        if lowered in aliases:
                            return aliases[lowered]
                    if qualified_key in row:
                        return row[qualified_key]
                    return self._column_value(expression, row, aliases or {})

                return qualified_column

            def column(row, aliases):
                if aliases:
                    if name in aliases:
                        return aliases[name]
                    if lowered in aliases:
                        return aliases[lowered]
                if lowered in row:
                    value = row[lowered]
                    if value is AMBIGUOUS:
                        raise SQLError(
                            f"column reference {lowered!r} is ambiguous", "42702"
                        )
                    return value
                return self._column_value(expression, row, aliases or {})

            return column
        if isinstance(expression, Unary):
            operand = self._compile_scalar(expression.operand, params)
            if operand is None:
                return None
            op = expression.op
            if op == "NOT":
                truth = self.adapter.truth

                def negate(row, aliases):
                    value = truth(operand(row, aliases))
                    return None if value is None else not value

                return negate
            if op == "-":
                negate = self._negate3

                def negate_value(row, aliases):
                    return negate(operand(row, aliases))

                return negate_value
            if op == "IS NULL":
                return lambda row, aliases: operand(row, aliases) is None
            if op == "IS NOT NULL":
                return lambda row, aliases: operand(row, aliases) is not None
            return None
        if isinstance(expression, Binary):
            op = expression.op
            if op in ("AND", "OR"):
                left = self._compile_scalar(expression.left, params)
                right = self._compile_scalar(expression.right, params)
                if left is None or right is None:
                    return None
                truth = self.adapter.truth
                if op == "AND":

                    def logical_and(row, aliases):
                        left_value = truth(left(row, aliases))
                        if left_value is False:
                            return False
                        right_value = truth(right(row, aliases))
                        if right_value is False:
                            return False
                        if left_value is None or right_value is None:
                            return None
                        return True

                    return logical_and

                def logical_or(row, aliases):
                    left_value = truth(left(row, aliases))
                    if left_value is True:
                        return True
                    right_value = truth(right(row, aliases))
                    if right_value is True:
                        return True
                    if left_value is None or right_value is None:
                        return None
                    return False

                return logical_or
            if op in ("=", "!=", "<>", "<", "<=", ">", ">="):
                left = self._compile_scalar(expression.left, params)
                right = self._compile_scalar(expression.right, params)
                if left is None or right is None:
                    return None
                left_expression = expression.left
                right_expression = expression.right

                def compare(row, aliases):
                    return self._compare3(
                        op,
                        left_expression,
                        right_expression,
                        left(row, aliases),
                        right(row, aliases),
                    )

                return compare
            if op in ("+", "-", "*", "/", "%"):
                left = self._compile_scalar(expression.left, params)
                right = self._compile_scalar(expression.right, params)
                if left is None or right is None:
                    return None

                def arithmetic(row, aliases):
                    return self._arithmetic3(
                        op, left(row, aliases), right(row, aliases)
                    )

                return arithmetic
            if op == "IN" and not isinstance(expression.right, SubqueryExpr):
                left = self._compile_scalar(expression.left, params)
                if left is None:
                    return None
                constants = []
                for value in expression.right.values:
                    constant = _constant_value(value, params, self)
                    if constant is _NO_CONSTANT:
                        return None
                    constants.append(constant)
                return self._in_scalar(expression, left, constants)
            if op in ("LIKE", "ILIKE"):
                left = self._compile_scalar(expression.left, params)
                right = self._compile_scalar(expression.right, params)
                if left is None or right is None:
                    return None
                escape = None
                if expression.escape is not None:
                    escape = self._compile_scalar(expression.escape, params)
                    if escape is None:
                        return None
                constant_right = _constant_value(expression.right, params, self)
                constant_escape = True
                escape_value = self.dialect.like_default_escape
                if expression.escape is not None:
                    constant_escape = False
                    escape_value = _constant_value(
                        expression.escape, params, self
                    )
                    if escape_value is not _NO_CONSTANT:
                        constant_escape = True
                fast_escape = _NO_CONSTANT
                if isinstance(constant_right, str) and constant_escape:
                    if isinstance(escape_value, str) and len(escape_value) == 1:
                        if escape_value not in constant_right:
                            fast_escape = None
                    elif escape_value is None:
                        fast_escape = None
                if fast_escape is None and self.dialect.name != "mysql":
                    matcher = _compile_like_match(
                        op == "ILIKE"
                        or self.dialect.like_case_insensitive,
                        constant_right,
                    )
                    raw_pattern = constant_right

                    def like_constant(row, aliases):
                        value = left(row, aliases)
                        if value is None:
                            return None
                        if isinstance(value, _Collated):
                            return self._like3(op, value, raw_pattern, None)
                        return matcher(str(value))

                    return like_constant

                def like(row, aliases):
                    left_value = left(row, aliases)
                    right_value = right(row, aliases)
                    if left_value is None or right_value is None:
                        return None
                    escape_value = (
                        escape(row, aliases)
                        if escape is not None
                        else self.dialect.like_default_escape
                    )
                    return self._like3(
                        op,
                        left_value,
                        right_value,
                        escape_value,
                    )

                return like
            if op == "GLOB":
                left = self._compile_scalar(expression.left, params)
                right = self._compile_scalar(expression.right, params)
                if left is None or right is None:
                    return None
                constant_right = _constant_value(expression.right, params, self)
                if isinstance(constant_right, str):
                    matcher = _compile_glob_match(constant_right)

                    def glob_constant(row, aliases):
                        value = left(row, aliases)
                        if value is None:
                            return None
                        return matcher(str(_unwrap_value(value)))

                    return glob_constant

                def glob(row, aliases):
                    left_value = left(row, aliases)
                    right_value = right(row, aliases)
                    if left_value is None or right_value is None:
                        return None
                    return _glob(
                        _unwrap_value(left_value), _unwrap_value(right_value)
                    )

                return glob
        return None

    def _glob3(self, left, right):
        """GLOB is case-sensitive and ignores collations."""
        if left is None or right is None:
            return None
        return _glob(_unwrap_value(left), _unwrap_value(right))

    def _like3(self, op, left, right, escape):
        collated = None
        if isinstance(left, _Collated):
            collated = left
            left = left.like_key
            right = (
                right.like_key
                if isinstance(right, _Collated)
                else self._collation_like_key(collated.collation, right)
            )
        elif isinstance(right, _Collated):
            collated = right
            right = right.like_key
            left = self._collation_like_key(collated.collation, left)
        elif self.dialect.name == "mysql":
            left = self.adapter.like_collation_key(str(left))
            right = self.adapter.like_collation_key(str(right))
        return _like(
            left,
            right,
            collated.case_insensitive
            if collated is not None
            else (
                op == "ILIKE"
                or self.dialect.like_case_insensitive
            ),
            escape,
            self.dialect.like_trailing_escape_error,
        )

    def _arithmetic3(self, op, left, right):
        if left is None or right is None:
            return None
        if isinstance(left, _Interval) or isinstance(right, _Interval):
            return self._interval_arithmetic(op, left, right)
        if isinstance(left, (list, tuple)) or isinstance(right, (list, tuple)):
            raise SQLError(
                f"operator does not exist: array {op} value", "42883"
            )
        if isinstance(left, _RowValue) or isinstance(right, _RowValue):
            raise SQLError(
                f"operator does not exist: record {op} value", "42883"
            )
        if isinstance(left, _Temporal) and isinstance(right, _Temporal):
            if op != "-":
                raise SQLError(
                    f"operator does not exist: {left.kind} {op} {right.kind}", "42883"
                )
            return _postgres_interval_between(left.stamp, right.stamp)
        left = self.adapter.numeric_operand(left)
        right = self.adapter.numeric_operand(right)
        if op == "%" and self.adapter.integer_modulo():
            left = int(left)
            right = int(right)
        if op in ("/", "%") and right == 0:
            if self.dialect.name in ("sqlite", "mysql"):
                return None
            raise SQLError("division by zero", "22012")
        if op == "+":
            return left + right
        if op == "-":
            return left - right
        if op == "*":
            return left * right
        if op == "/":
            if (
                self.adapter.integer_division()
                and isinstance(left, int)
                and isinstance(right, int)
            ):
                return int(left / right)
            return left / right
        if self.adapter.integer_modulo():
            return left - int(left / right) * right
        result = math.fmod(left, right)
        if isinstance(left, int) and isinstance(right, int):
            return int(result)
        return result

    def _interval_arithmetic(self, op, left, right):
        if op not in ("+", "-"):
            raise SQLError(f"operator does not exist: interval {op}", "42883")
        if isinstance(left, _Interval) and isinstance(right, _Interval):
            if op == "-":
                return _Interval(
                    left.months - right.months,
                    left.days - right.days,
                    left.seconds - right.seconds,
                )
            return _Interval(
                left.months + right.months,
                left.days + right.days,
                left.seconds + right.seconds,
            )
        if isinstance(right, _Interval):
            stamp = _parse_temporal(left)
            if stamp is None:
                raise SQLError("operator does not exist: interval", "42883")
            date_only = isinstance(left, str) and len(left.strip()) == 10
            shifted = _postgres_shift_temporal(stamp, right, 1 if op == "+" else -1)
            keeps_date = date_only and shifted.time() == _midnight()
            return _format_temporal(shifted, "date" if keeps_date else "datetime")
        if op != "+":
            raise SQLError("operator does not exist: interval - timestamp", "42883")
        stamp = _parse_temporal(right)
        if stamp is None:
            raise SQLError("operator does not exist: interval + value", "42883")
        date_only = isinstance(right, str) and len(right.strip()) == 10
        shifted = _postgres_shift_temporal(stamp, left, 1)
        keeps_date = date_only and shifted.time() == _midnight()
        return _format_temporal(shifted, "date" if keeps_date else "datetime")

    _POINT_PLAN_MEMO_LIMIT = 256

    def _point_select(self, statement: SelectStatement, params) -> "_PointSelect | None":
        """Compile the point-read shape, or return None for the general path.

        A single-table SELECT whose only predicate is ``primary_key = value``
        still walks the generic machinery: plan building, shape walks, the
        aggregate and extreme probes, projection compilation. None of it can
        change the answer here, so it is resolved once per statement shape and
        replayed. Anything outside this shape falls back untouched.
        """
        if (
            statement.ctes
            or statement.set_ops
            or statement.group_by
            or statement.having is not None
            or statement.distinct
            or statement.distinct_on
            or statement.order
        ):
            return None
        from_item = statement.from_item
        if not isinstance(from_item, TableRef):
            return None
        if (
            from_item.name.lower() in (self._cte_scope or {})
            or self._is_virtual(from_item.name)
            or self.catalog.has_view(from_item.name)
        ):
            return None
        where = statement.where
        if not isinstance(where, Binary) or where.op != "=":
            return None
        shape_key = getattr(statement, "_shape_key", None)
        holder = statement if shape_key is None else shape_key
        # A rebound literal is a fresh node per statement text, so a plan is
        # only reusable when the key value arrives as a bound parameter.
        bound = where.left if type(where.left) is Param else where.right
        quick_key = (holder, id(bound)) if type(bound) is Param else None
        if quick_key is not None:
            quick = self._point_plan_quick.get(quick_key)
            if quick is not None:
                # Schema, trigger, and attach changes clear the quick memo, so
                # a hit already names the same table and alias. Avoid a second
                # catalog lookup on every point read.
                return quick[0]
        try:
            table = self._table(from_item.name)
        except SQLError:
            return None
        key_names = tuple(name.lower() for name in table.primary_key())
        if len(key_names) != 1:
            return None
        alias = from_item.alias or _bare_name(from_item.name)
        qualifiers = {_bare_name(table.name), table.name.lower(), alias.lower()}
        column_side = value_side = None
        for left, right in ((where.left, where.right), (where.right, where.left)):
            column = self._key_column(left, key_names, qualifiers)
            if column is not None:
                column_side, value_side = column, right
                break
        if column_side is None or value_side is None:
            return None
        if not isinstance(value_side, (Literal, Param)):
            return None
        for item in statement.items:
            if not isinstance(item.expression, (Star, ColumnRef)):
                return None
        value_id = id(value_side) if type(value_side) is Literal else 0
        key = (
            id(statement) if shape_key is None else shape_key,
            id(table),
            value_id,
        )
        token = (len(table.columns), tuple(column.name for column in table.columns))
        cached = self._point_plan_memo.get(key)
        if (
            cached is not None
            and cached[1] is table
            and cached[3] == token
            and cached[0] == holder
        ):
            return cached[2]
        sources = self._table_sources(table, alias)
        columns = tuple(self._projection_columns(statement, sources, {}))
        getters = []
        for item in statement.items:
            expression = item.expression
            if isinstance(expression, Star):
                for source in self._star_sources(sources, expression):
                    getters.append(_qualify(source.alias, source.name))
                continue
            compiled = self._compile_scalar(expression, params)
            if compiled is None:
                return None
            getters.append(compiled)
        plan = _PointSelect(
            table=table,
            alias=alias,
            columns=columns,
            getters=tuple(getters),
            where=where,
            value_expression=value_side,
            include_vectors=self._select_needs_vector(statement, table),
            row_builder=self._row_builder(table, alias, fill_columns=True),
            prefix=table.prefix,
            key_python_type=_declared_python_type(table, key_names[0]),
            project=self._order_page_projector(statement, table, alias),
        )
        if len(self._point_plan_memo) >= self._POINT_PLAN_MEMO_LIMIT:
            self._point_plan_memo.clear()
        self._point_plan_memo[key] = (holder, table, plan, token)
        if len(self._point_plan_quick) >= self._POINT_PLAN_MEMO_LIMIT:
            self._point_plan_quick.clear()
        if quick_key is not None:
            self._point_plan_quick[quick_key] = (plan, table, alias)
        if (
            statement.offset is None
            and statement.limit is None
            and statement.locking is None
        ):
            if len(self._point_plan_fast) >= self._POINT_PLAN_MEMO_LIMIT:
                self._point_plan_fast.clear()
            self._point_plan_fast[id(statement)] = (statement, plan)
        return plan

    def _key_text_value(self, table, value):
        """Give a text operand the numeric class its key column declares.

        The storage key for an INTEGER or REAL key is the number's text, so a
        text operand such as ``'2.0'`` names no key even though SQLite's numeric
        affinity makes it equal to 2. Anything the affinity leaves as text keeps
        its own text, and None means the general path must decide.
        """
        if not isinstance(value, str):
            return value
        try:
            column = table.column(table.primary_key()[0])
        except (KeyError, IndexError):
            return value
        declared = column.declared_type or column.data_type
        if affinity_for(declared) not in (INTEGER, REAL, NUMERIC):
            return value
        coerced = self.adapter.cast_value(value, column.data_type, column.declared_type)
        if isinstance(coerced, bool) or coerced is None:
            return None
        return coerced

    def _run_point_select(
        self, plan: "_PointSelect", statement: SelectStatement, params, offset: int,
        limit: int | None, max_rows: int | None,
    ) -> Result | None:
        """Read one row by storage key, or None to hand back to the general path."""
        if offset or limit == 0:
            return Result(plan.columns, (), "SELECT 1")
        expression = plan.value_expression
        if type(expression) is Literal:
            value = expression.value
        elif (
            type(expression) is Param
            and (type(params) is tuple or type(params) is list)
        ):
            name = expression.name
            if type(name) is int:
                try:
                    value = params[name - 1]
                except IndexError:
                    return None
            else:
                value = self._eval(expression, {}, params)
        else:
            value = self._eval(expression, {}, params)
        if value is None or isinstance(value, (bool, float)):
            return None
        table = plan.table
        if type(value) is str:
            value = self._key_text_value(table, value)
            if value is None:
                return None
        try:
            storage_key = plan.prefix + str(value)
        except (TypeError, ValueError):
            return None
        if not self._table_key_visible(table, storage_key):
            return None
        # The storage key is the predicate for a single-column key read whose
        # bound value carries the declared column type, so the re-check is only
        # needed for the coercing forms the general path has to agree with.
        typed = type(value) is plan.key_python_type
        project = plan.project
        db = table.db or self.db
        if project is not None and typed and not plan.include_vectors:
            reader = getattr(db, "_payload_ref", None)
            if reader is not None:
                try:
                    payload = reader(storage_key)
                except KeyError:
                    return Result(plan.columns, (), "SELECT 1")
                projected = project(payload or {}, storage_key)
                columns = self._point_result_columns(plan, projected)
                if max_rows is not None and max_rows <= 0:
                    return Result(columns, (), "SELECT 1")
                return Result(columns, (projected,), "SELECT 1")
        try:
            vector, payload = _get_ref(db, storage_key)
        except KeyError:
            return Result(plan.columns, (), "SELECT 1")
        if project is not None and typed:
            projected = project(payload or {}, storage_key)
        else:
            row = plan.row_builder(
                payload,
                self._display_storage_key(table, storage_key),
                vector if plan.include_vectors else None,
            )
            if not typed:
                if not self._truth(self._eval(plan.where, row, params)):
                    return None
            projected = tuple(
                _result_value(getter(row, None))
                if callable(getter)
                else row.get(getter)
                for getter in plan.getters
            )
        columns = self._point_result_columns(plan, projected)
        if max_rows is not None and max_rows <= 0:
            return Result(columns, (), "SELECT 1")
        return Result(columns, (projected,), "SELECT 1")

    def _point_result_columns(self, plan: "_PointSelect", row: tuple) -> tuple:
        """Reuse the result columns for a row shape the plan already answered."""
        shape = tuple(map(type, row))
        cached = plan.oid_memo.get(shape)
        if cached is not None:
            return cached
        columns = list(plan.columns)
        self._apply_result_oids(columns, [row])
        columns = tuple(columns)
        if len(plan.oid_memo) < 64:
            plan.oid_memo[shape] = columns
        return columns

    _ORDER_PLAN_MEMO_LIMIT = 256

    def _order_limit_select(
        self, statement: SelectStatement, params
    ) -> "_OrderLimitSelect | None":
        """Compile the ordered-page shape, or return None for the general path.

        ``ORDER BY col [DESC] [, primary key] LIMIT n`` is answered from the
        payload index's ordered list, but only after the generic machinery has
        built a plan, walked the statement for aggregates and windows, compiled
        the projection, and probed the primary-key page. None of that can
        change the answer for this shape, so it is resolved once and replayed.
        """
        if (
            statement.ctes
            or statement.set_ops
            or statement.group_by
            or statement.having is not None
            or statement.distinct
            or statement.distinct_on
            or statement.limit is None
            or len(statement.order) not in (1, 2)
        ):
            return None
        from_item = statement.from_item
        if not isinstance(from_item, TableRef):
            return None
        if (
            from_item.name.lower() in (self._cte_scope or {})
            or self._is_virtual(from_item.name)
            or self.catalog.has_view(from_item.name)
        ):
            return None
        for item in statement.items:
            if not isinstance(item.expression, (Star, ColumnRef)):
                return None
        shape_key = getattr(statement, "_shape_key", None)
        holder = statement if shape_key is None else shape_key
        quick = self._order_plan_quick.get(holder)
        if quick is not None:
            plan, plan_table = quick
            try:
                current = self._table(from_item.name)
            except SQLError:
                current = None
            if (
                current is plan_table
                and plan.index is getattr((current.db or self.db).store, "_payload_index", None)
                and plan.index.has_ordered_field(plan.field)
            ):
                return plan
        try:
            table = self._table(from_item.name)
        except SQLError:
            return None
        alias = from_item.alias or _bare_name(from_item.name)
        expression = statement.order[0].expression
        if not isinstance(expression, ColumnRef):
            return None
        name = expression.name.lower()
        if "." in name:
            qualifier, bare = name.split(".", 1)
            if qualifier != alias.lower():
                return None
            name = bare
        try:
            table.column(name)
        except KeyError:
            return None
        key_names = table.primary_key()
        if name in {column.lower() for column in key_names}:
            return None
        if table.vector is not None and name == table.vector.lower():
            return None
        if len(statement.order) == 2:
            tie = statement.order[1]
            tie_expression = tie.expression
            if (
                len(key_names) != 1
                or tie.nulls is not None
                or not isinstance(tie_expression, ColumnRef)
                or tie_expression.name.lower().split(".")[-1] != key_names[0].lower()
                or table.column(key_names[0]).data_type.lower()
                not in _TEXT_DATA_TYPES + _INTEGER_DATA_TYPES
            ):
                return None
        db = table.db or self.db
        if not hasattr(db, "count"):
            # A transaction overlay stages rows the store index cannot see.
            return None
        index = getattr(db.store, "_payload_index", None)
        if index is None or not table.prefix and self._store_has_separator(db.store):
            return None
        if not index.has_single_ordered_kind(name):
            kinds = index._ordered.get(name)
            if not kinds or len(kinds) != 1:
                return None
        sources = self._table_sources(table, alias)
        columns = tuple(self._projection_columns(statement, sources, {}))
        getters = []
        for item in statement.items:
            item_expression = item.expression
            if isinstance(item_expression, Star):
                for source in self._star_sources(sources, item_expression):
                    getters.append(_qualify(source.alias, source.name))
                continue
            compiled = self._compile_scalar(item_expression, params)
            if compiled is None:
                return None
            getters.append(compiled)
        # A bare-column projection needs only the columns it names, so the row
        # builder can skip the rest of the payload. ``SELECT *`` keeps the full
        # row.
        needed = None
        if not any(isinstance(item.expression, Star) for item in statement.items):
            needed = frozenset(
                item.expression.name.lower().split(".")[-1]
                for item in statement.items
            )
        plan = _OrderLimitSelect(
            table=table,
            alias=alias,
            columns=columns,
            getters=tuple(getters),
            include_vectors=self._select_needs_vector(statement, table),
            row_builder=self._row_builder(
                table, alias, fill_columns=True, needed=needed
            ),
            field=name,
            index=index,
            needed=needed,
            project=self._order_page_projector(statement, table, alias),
        )
        if len(self._order_plan_quick) >= self._ORDER_PLAN_MEMO_LIMIT:
            self._order_plan_quick.clear()
        self._order_plan_quick[holder] = (plan, table)
        return plan

    def _order_page_projector(self, statement, table: Table, alias: str):
        """Build a direct ``(payload, storage_key) -> tuple`` projection.

        The shared row builder materializes every column twice, once bare and
        once qualified, so a page of ten rows pays for a dict the projection
        immediately discards. This returns a tuple straight from the stored
        payload for a plain bare-column projection, or ``None`` when the shape
        needs the general machinery.
        """
        primary_key = table.primary_key()
        if len(primary_key) != 1:
            return None
        key_name = primary_key[0].lower()
        key_bigint = table.column(primary_key[0]).data_type == "bigint"
        vector = table.vector.lower() if table.vector is not None else None
        names: list[str | None] = []
        for item in statement.items:
            expression = item.expression
            if not isinstance(expression, ColumnRef):
                return None
            name = expression.name.lower()
            if "." in name:
                qualifier, bare = name.split(".", 1)
                if qualifier != alias.lower():
                    return None
                name = bare
            if (vector is not None and name == vector) or name == "rowid":
                return None
            try:
                column = table.column(name)
            except KeyError:
                return None
            names.append(
                None if column.name.lower() == key_name else column.name
            )
        names = tuple(names)
        scalar = (str, int, float, bool)
        prefix = table.prefix or ""
        keyed = any(name is None for name in names)

        def project(payload, storage_key):
            if keyed and prefix and storage_key.startswith(prefix):
                storage_key = storage_key[len(prefix) :]
            values = []
            for name in names:
                if name is None:
                    if key_bigint:
                        try:
                            values.append(int(storage_key))
                        except (TypeError, ValueError):
                            values.append(storage_key)
                    else:
                        values.append(storage_key)
                    continue
                # A column the row never stored reads as NULL, the same
                # fill the shared row builder applies.
                value = payload.get(name)
                if type(value) not in scalar and value is not None:
                    value = _result_value(value)
                values.append(value)
            return tuple(values)

        return project

    def _run_order_limit_select(
        self,
        plan: "_OrderLimitSelect",
        statement: SelectStatement,
        params,
        offset: int,
        limit: int | None,
        max_rows: int | None,
    ) -> Result | None:
        """Read the compiled page, or None to hand back to the general path."""
        if limit is None or limit <= 0 or offset < 0:
            return None
        table = plan.table
        db = table.db or self.db
        raw = plan.project is not None
        rows = self._order_index_rows(
            statement,
            table,
            db,
            _WhereOnly(None),
            params,
            alias=plan.alias,
            include_vectors=plan.include_vectors,
            fill_columns=True,
            limit=limit,
            offset=offset,
            row_builder=plan.row_builder,
            raw=raw,
        )
        if rows is None:
            return None
        if raw:
            project = plan.project
            # A key the index lists but the store no longer holds still
            # answers one NULL-filled row, the same way the row builder does.
            projected = tuple(
                project(payload or {}, key) for key, payload in rows
            )
        else:
            getters = plan.getters
            projected = tuple(
                tuple(
                    _result_value(getter(row, None)) if callable(getter) else row.get(getter)
                    for getter in getters
                )
                for row in rows
            )
        if max_rows is not None:
            projected = projected[:max_rows]
        columns = self._order_result_columns(plan, projected[0] if projected else ())
        return Result(columns, projected, f"SELECT {len(projected)}")

    def _order_result_columns(
        self, plan: "_OrderLimitSelect", row: tuple
    ) -> tuple:
        """Reuse the result columns for a row shape the plan already answered."""
        shape = tuple(map(type, row))
        cached = plan.oid_memo.get(shape)
        if cached is not None:
            return cached
        columns = list(plan.columns)
        self._apply_result_oids(columns, [row] if row else [])
        columns = tuple(columns)
        if len(plan.oid_memo) < 64:
            plan.oid_memo[shape] = columns
        return columns

    def _select(
        self,
        statement: SelectStatement,
        params,
        max_rows: int | None,
        ctes: dict[str, Materialized] | None = None,
        outer_row: dict | None = None,
    ) -> Result:
        if outer_row is not None:
            self._outer_rows.append(outer_row)
        try:
            return self._select_impl(statement, params, max_rows, ctes or {})
        finally:
            if outer_row is not None:
                self._outer_rows.pop()

    def _values_columns(self, width: int) -> tuple[ResultColumn, ...]:
        return tuple(
            ResultColumn(
                self.dialect.values_columns.format(
                    index + self.dialect.values_column_base
                ),
                OID_TEXT,
                -1,
            )
            for index in range(width)
        )

    def _select_values(
        self,
        statement: SelectStatement,
        params,
        max_rows: int | None,
        ctes: dict[str, Materialized],
    ) -> Result:
        """Evaluate a `VALUES` list; it has no target list and no source."""
        offset = (
            self._limit_value(statement.offset, params, "OFFSET")
            if statement.offset is not None
            else 0
        )
        limit = (
            self._limit_value(statement.limit, params, "LIMIT")
            if statement.limit is not None
            else None
        )
        columns = list(self._values_columns(len(statement.values[0])))
        names = [column.name for column in columns]
        rows = [
            dict(zip(names, (self._eval(expression, {}, params) for expression in row)))
            for row in statement.values
        ]
        sources = [
            SourceColumn(None, column.name, column.oid) for column in columns
        ]
        if statement.order:
            rows = self._ordered(
                rows,
                statement.order,
                params,
                statement,
                sources,
                limit=offset + limit if limit is not None else None,
                outputs=[ColumnRef(name) for name in names],
            )
        if offset:
            rows = rows[offset:]
        if limit is not None:
            rows = rows[:limit]
        if max_rows is not None:
            rows = rows[:max_rows]
        projected = [tuple(row[name] for name in names) for row in rows]
        self._apply_result_oids(columns, projected)
        return Result(tuple(columns), tuple(projected), f"SELECT {len(projected)}")

    def _select_impl(
        self,
        statement: SelectStatement,
        params,
        max_rows: int | None,
        ctes: dict[str, Materialized],
    ) -> Result:
        if (
            not ctes
            and not self._cte_scope
            and not statement.ctes
            and statement.locking is None
            and statement.offset is None
            and statement.limit is None
        ):
            fast = self._point_plan_fast.get(id(statement))
            if fast is not None and fast[0] is statement:
                self._last_plan = None
                self._last_explain = None
                result = self._run_point_select(
                    fast[1], statement, params, 0, None, max_rows
                )
                if result is not None:
                    return result
        local_ctes = self._materialize_ctes(statement.ctes, params, ctes)
        self._validate_within_group(statement)
        if statement.locking is not None:
            self._validate_locking(statement)
        self._cte_scope = local_ctes
        if statement.set_ops:
            return self._select_set_ops(statement, params, max_rows, local_ctes)
        if statement.values is not None:
            return self._select_values(statement, params, max_rows, local_ctes)
        offset = (
            self._limit_value(statement.offset, params, "OFFSET")
            if statement.offset is not None
            else 0
        )
        limit = (
            self._limit_value(statement.limit, params, "LIMIT")
            if statement.limit is not None
            else None
        )
        self._last_plan = None
        self._last_explain = None
        point = self._point_select(statement, params)
        if point is not None:
            fast = self._run_point_select(
                point, statement, params, offset, limit, max_rows
            )
            if fast is not None:
                return fast
        ordered = self._order_limit_select(statement, params)
        if ordered is not None:
            fast = self._run_order_limit_select(
                ordered, statement, params, offset, limit, max_rows
            )
            if fast is not None:
                return fast
        plan = None
        from_item = statement.from_item
        sources: list[SourceColumn] = []
        rows: list[dict] = []
        offset_applied = False
        relation_where_applied = False
        if (
            isinstance(from_item, TableRef)
            and from_item.name.lower() not in local_ctes
            and not self._is_virtual(from_item.name)
            and not self.catalog.has_view(from_item.name)
        ):
            table = self._table(from_item.name)
            alias = from_item.alias or _bare_name(from_item.name)
            sources = self._table_sources(table, alias)
            db = table.db or self.db
            plan = build_select_plan(
                db,
                statement,
                params,
                table,
                limit,
                offset,
                self.budget,
                self.adapter,
            )
            self._last_plan = plan.to_dict()
            if (
                plan.strategy == "scan"
                and plan.where is None
                and statement.where is not None
            ):
                like_filter = self._like_prefix_filter(
                    table, db, statement.where, params, alias=alias
                )
                if like_filter is not None:
                    # The prefix range is the whole predicate, so no partial
                    # filter is left beside it.
                    plan = replace(
                        plan,
                        where=like_filter,
                        where_pushdown=True,
                        fallback=None,
                        where_partial=None,
                    )
                    self._last_plan = plan.to_dict()
            if plan.strategy == "vector_search":
                vector = _as_vector(
                    self._eval(plan.vector_order.expression, {}, params), table.dim
                )
                matches, result = self._visible_search(
                    table, db, vector, plan
                )
                self._last_explain = result.explain.to_dict()
                include_vector = self._vector_search_needs_vector(
                    statement, table
                )
                rows = [
                    self._match_row(
                        match,
                        table,
                        alias,
                        db,
                        include_vector=include_vector,
                    )
                    for match in matches
                ]
            else:
                qualify, needed_columns = self._select_shape(statement, table)
                include_vectors = self._select_needs_vector(statement, table)
                if self._counts_rows(statement, table):
                    counted = self._key_range_count(
                        statement.where, table, db, params, alias
                    )
                    if counted is None:
                        counted = self._key_not_in_count(
                            statement.where, table, db, params, alias
                        )
                    if counted is not None:
                        columns = self._projection_columns(
                            statement, sources, local_ctes
                        )
                        projected = [(counted,)]
                        self._apply_result_oids(columns, projected)
                        return Result(
                            tuple(columns), tuple(projected), "SELECT 1"
                        )
                key_stop = None
                key_reverse = False
                key_names = tuple(name.lower() for name in table.primary_key())
                order = (
                    self._key_order(
                        statement.order,
                        key_names,
                        self._key_qualifiers(table, alias),
                    )
                    if statement.order
                    else "any"
                )
                plain_projection = (
                    statement.having is None
                    and not statement.group_by
                    and not statement.set_ops
                    and not any(
                        _is_aggregate(item.expression)
                        for item in statement.items
                    )
                    and not any(
                        _is_srf(item.expression) for item in statement.items
                    )
                    and not any(
                        window
                        for item in statement.items
                        for window in _iter_windows(item.expression)
                    )
                )
                # A LIMIT may only be pushed into the scan when one scanned row
                # is one output row, because DISTINCT, grouping, and window
                # frames decide the count after the scan.
                row_per_row = (
                    plain_projection
                    and not statement.distinct
                    and not statement.distinct_on
                )
                if limit is not None and offset + limit > 0 and row_per_row:
                    if order is not None:
                        key_stop = offset + limit
                        key_reverse = order == "desc"
                key_rows = self._primary_key_rows(
                    statement.where,
                    table,
                    db,
                    params,
                    alias=alias if qualify else None,
                    include_vectors=include_vectors,
                    fill_columns=True,
                    stop_after=key_stop,
                    reverse=key_reverse,
                )
                order_rows = (
                    self._order_index_rows(
                        statement,
                        table,
                        db,
                        plan,
                        params,
                        alias=alias if qualify else None,
                        include_vectors=include_vectors,
                        fill_columns=True,
                        limit=limit,
                        offset=offset,
                    )
                    if key_rows is None
                    and limit is not None
                    and row_per_row
                    and order is None
                    else None
                )
                if order_rows is not None:
                    rows = order_rows
                    offset_applied = True
                elif key_rows is not None:
                    rows = key_rows
                else:
                    has_grouping_construct = any(
                        isinstance(item, GroupingConstruct)
                        for item in statement.group_by
                    )
                    fast_count = self._fast_count(statement, table, db, plan)
                    if fast_count is not None:
                        columns = self._projection_columns(
                            statement, sources, local_ctes
                        )
                        projected = [(fast_count,)]
                        self._apply_result_oids(columns, projected)
                        return Result(
                            tuple(columns), tuple(projected), "SELECT 1"
                        )
                    fast_extreme = self._fast_extreme(
                        statement, table, db, plan, params
                    )
                    if fast_extreme is not None:
                        return fast_extreme
                    fast_aggregates = self._fast_aggregates(
                        statement, table, db, plan
                    )
                    if fast_aggregates is not None:
                        return fast_aggregates
                    # The grouped fast paths assume a flat GROUP BY list; a
                    # grouping construct needs the general grouped path.
                    if not has_grouping_construct:
                        column_groups = self._column_group_aggregate(
                            statement, table, db, plan, params, sources, local_ctes
                        )
                        if column_groups is not None:
                            return column_groups
                        fast_counts = self._fast_group_counts(
                            statement, table, db, plan, params, sources, local_ctes,
                            max_rows,
                        )
                        if fast_counts is not None:
                            return fast_counts
                        fast_groups = self._fast_group_aggregate(
                            statement, table, db, plan, params, sources, local_ctes
                        )
                        if fast_groups is not None:
                            return fast_groups
                    fast_distinct = self._fast_distinct_values(
                        statement, table, db, plan, params, sources
                    )
                    if fast_distinct is not None:
                        return fast_distinct
                    distinct_stop = None
                    if (
                        plain_projection
                        and statement.distinct
                        and not statement.distinct_on
                        and limit is not None
                        and offset + limit > 0
                        and order in ("any", "asc", "desc")
                        # The scan may only stop when it already applies the
                        # whole predicate; otherwise the rows it skips might
                        # have matched.
                        and (statement.where is None or plan.where is not None)
                    ):
                        distinct_stop = self._distinct_stop(
                            statement, sources, params, offset + limit
                        )
                    if plan.where is None and statement.where is not None:
                        pushdown = self._homogeneous_range_filter(
                            table, db, statement.where, params
                        )
                        if pushdown is not None:
                            plan = replace(
                                plan, where=pushdown, where_partial=None
                            )
                    if (
                        limit is not None
                        and offset + limit > 0
                        and row_per_row
                        and order == "any"
                        and statement.where is not None
                        and plan.where is None
                    ):
                        predicate = self._compile_predicate(
                            statement.where, params
                        )
                        if predicate is None:
                            predicate = lambda row, _where=statement.where: (
                                self._truth(self._eval(_where, row, params))
                            )
                        rows = self._scan_filtered_rows_limited(
                            table,
                            db,
                            alias=alias,
                            qualify=qualify,
                            include_vectors=include_vectors,
                            needed=needed_columns,
                            predicate=predicate,
                            wanted=offset + limit,
                        )
                    else:
                        rows = self._scan_rows(
                            table,
                            plan,
                            not row_per_row
                            or (statement.order and order not in ("asc", "desc"))
                            or (statement.where is not None and plan.where is None),
                            alias,
                            db,
                            qualify=qualify,
                            include_vectors=include_vectors,
                            needed=needed_columns,
                            reverse=key_reverse
                            or (distinct_stop is not None and order == "desc"),
                            stop=distinct_stop,
                        )
        elif from_item is not None:
            self._last_plan = None
            vector_join = self._vector_join_rows(
                statement, from_item, params, local_ctes, limit, offset
            )
            if vector_join is not None:
                rows, sources, plan, vector_plan = vector_join
                self._last_plan = vector_plan.to_dict()
            else:
                fast_join_count = self._fast_join_count(
                    statement, from_item, local_ctes, params
                )
                if fast_join_count is not None:
                    self._last_plan = None
                    return fast_join_count
                limited = self._limited_join_rows(
                    statement,
                    from_item,
                    local_ctes,
                    params,
                    limit,
                    offset,
                    max_rows,
                )
                if limited is not None:
                    rows, sources = limited
                    self._last_plan = None
                    relation_where_applied = True
                else:
                    stop_after = None
                    if (
                        limit is not None
                        and not statement.order
                        and not statement.group_by
                        and not statement.distinct
                        and not statement.distinct_on
                        and not statement.set_ops
                        and not any(
                            _is_aggregate(item.expression)
                            for item in statement.items
                        )
                        and not any(
                            window
                            for item in statement.items
                            for window in _iter_windows(item.expression)
                        )
                        and self._where_fully_pushable(statement.where, from_item)
                    ):
                        stop_after = offset + limit
                    needed_aliases = None
                    if isinstance(from_item, Join):
                        joined = self._column_join_aggregate(
                            statement, from_item, local_ctes, params
                        )
                        if joined is not None:
                            return joined
                        needed_aliases = self._join_needed_columns(
                            statement, from_item, local_ctes
                        )
                    rows, sources = self._relation_rows(
                        from_item,
                        local_ctes,
                        params,
                        where=statement.where,
                        stop_after=stop_after,
                        needed=needed_aliases,
                        include_vectors=self._join_order_needs_vector(
                            statement, from_item, local_ctes
                        ),
                    )
                    relation_where_applied = (
                        isinstance(from_item, Join)
                        and self._where_handled_by_join(
                            statement.where, from_item, local_ctes
                        )
                    )
                    self._last_plan = None
        else:
            rows = [{}]

        if statement.where is not None and not relation_where_applied:
            predicate = self._compile_predicate(statement.where, params)
            if predicate is not None:
                rows = [row for row in rows if predicate(row)]
            else:
                rows = [
                    row
                    for row in rows
                    if self._truth(self._eval(statement.where, row, params))
                ]
        aggregate = (
            any(_is_aggregate(item.expression) for item in statement.items)
            or _is_aggregate(statement.having)
            or any(_is_aggregate(item.expression) for item in statement.order)
        ) or bool(statement.group_by)
        self._set_alias_orders(sources)
        if statement.distinct and plan is not None and plan.strategy == "vector_search":
            raise SQLError("SELECT DISTINCT cannot use vector ordering", "0A000")
        if statement.distinct_on and plan is not None and plan.strategy == "vector_search":
            raise SQLError("DISTINCT ON cannot use vector ordering", "0A000")
        expanding = any(_is_srf(item.expression) for item in statement.items)
        if expanding and plan is not None and plan.strategy == "vector_search":
            raise SQLError(
                "set-returning functions cannot use vector ordering", "0A000"
            )
        if expanding and statement.distinct_on:
            raise SQLError(
                "DISTINCT ON cannot be combined with set-returning functions",
                "0A000",
            )
        if statement.distinct_on and aggregate:
            raise SQLError("DISTINCT ON cannot be combined with aggregates", "0A000")
        if aggregate and expanding:
            raise SQLError(
                "set-returning functions cannot be combined with aggregates in "
                "the same select list",
                "0A000",
            )
        windows = []
        seen_windows = set()
        for item in statement.items:
            for window in _iter_windows(item.expression):
                if id(window) not in seen_windows:
                    seen_windows.add(id(window))
                    windows.append(window)
        for item in statement.order:
            for window in _iter_windows(item.expression):
                if id(window) not in seen_windows:
                    seen_windows.add(id(window))
                    windows.append(window)
        if windows:
            if aggregate:
                raise SQLError(
                    "window functions cannot be combined with aggregates", "0A000"
                )
            if plan is not None and plan.strategy == "vector_search":
                raise SQLError(
                    "window functions cannot use vector ordering", "0A000"
                )
            self._apply_windows(windows, rows, params)
        if aggregate:
            if plan is not None and plan.strategy == "vector_search":
                raise SQLError(
                    "aggregate queries cannot use vector ordering", "0A000"
                )
            self._validate_grouping(statement, sources)
            grouping_sets = self._grouping_sets(statement, sources)
            if grouping_sets is None:
                group_by = self._resolved_group_expressions(statement, sources)
                groups = [
                    (key, group, _ALL_GROUPED)
                    for key, group in self._groups(rows, group_by, params)
                ]
            else:
                groups = self._grouped_sets(rows, grouping_sets, params)
            if statement.having is not None:
                filtered = []
                for key, group, present in groups:
                    first = self._group_first(group, present)
                    aliases = {
                        item.alias: self._eval(
                            item.expression,
                            first,
                            params,
                            group_rows=group,
                        )
                        for item in statement.items
                        if item.alias is not None
                    }
                    if self._truth(
                        self._eval(
                            statement.having,
                            first,
                            params,
                            aliases,
                            group_rows=group,
                        )
                    ):
                        filtered.append((key, group, present))
                groups = filtered
            if statement.order:
                groups = self._ordered_groups(
                    groups, statement.order, params, statement, sources
                )
            if offset:
                groups = groups[offset:]
            if limit is not None:
                groups = groups[:limit]
            if max_rows is not None:
                groups = groups[:max_rows]
            columns = self._projection_columns(statement, sources, local_ctes)
            projected = []
            for _, group, present in groups:
                first = self._group_first(group, present)
                values = []
                for item in statement.items:
                    if isinstance(item.expression, Star):
                        raise SQLError(
                            "* is not valid in an aggregate select list", "42601"
                        )
                    values.append(
                        _result_value(
                            self._eval(
                                item.expression,
                                first,
                                params,
                                group_rows=group,
                            )
                        )
                    )
                projected.append(tuple(values))
            if statement.distinct:
                projected = self._unique_rows(projected)
            self._apply_result_oids(columns, projected)
            return Result(tuple(columns), tuple(projected), f"SELECT {len(projected)}")

        if plan is None or plan.strategy != "vector_search":
            if statement.order:
                order_limit = (
                    offset + limit
                    if limit is not None
                    and not statement.distinct
                    and not statement.distinct_on
                    else None
                )
                rows = self._ordered(
                    rows,
                    statement.order,
                    params,
                    statement,
                    sources,
                    limit=order_limit,
                )
        if statement.distinct_on:
            rows = self._distinct_on(rows, statement.distinct_on, params)
        columns = self._projection_columns(statement, sources, local_ctes)
        if statement.distinct:
            projected = []
            seen = set()
            value_key = self._value_key
            for raw in self._project_rows_raw(statement, rows, sources, params):
                key = tuple(value_key(value) for value in raw)
                if key in seen:
                    continue
                seen.add(key)
                projected.append(tuple(_result_value(value) for value in raw))
            if offset:
                projected = projected[offset:]
            if limit is not None:
                projected = projected[:limit]
            if max_rows is not None:
                projected = projected[:max_rows]
            self._apply_result_oids(columns, projected)
            return Result(
                tuple(columns), tuple(projected), f"SELECT {len(projected)}"
            )

        if expanding:
            # One input row can become many output rows, so LIMIT and OFFSET
            # count projections rather than scanned rows.
            wanted = None
            if limit is not None:
                wanted = offset + limit
            elif max_rows is not None:
                wanted = offset + max_rows
            raw = self._project_rows_raw(
                statement, rows, sources, params, limit=wanted
            )
            if offset:
                raw = raw[offset:]
            if limit is not None:
                raw = raw[:limit]
            if max_rows is not None:
                raw = raw[:max_rows]
            projected = [tuple(_result_value(value) for value in row) for row in raw]
        else:
            if offset and not offset_applied:
                rows = rows[offset:]
            if limit is not None:
                rows = rows[:limit]
            if max_rows is not None:
                rows = rows[:max_rows]

            evaluators = self._projection_evaluators(statement, sources, params)
            projected = self._project_with(evaluators, rows)
        self._apply_result_oids(columns, projected)
        return Result(tuple(columns), tuple(projected), f"SELECT {len(projected)}")

    def _select_set_ops(
        self,
        statement: SelectStatement,
        params,
        max_rows: int | None,
        ctes: dict[str, Materialized],
    ) -> Result:
        base = replace(statement, set_ops=(), order=(), limit=None, offset=None)
        if base.locking is not None:
            raise SQLError(
                f"{base.locking.upper()} is not allowed with a set operation",
                "0A000",
            )
        result = self._select(base, params, None, ctes)
        columns = list(result.columns)
        rows = [tuple(row) for row in result.rows]
        for operation in statement.set_ops:
            operand = operation.select
            if operand.locking is not None:
                raise SQLError(
                    f"{operand.locking.upper()} is not allowed with a set"
                    " operation",
                    "0A000",
                )
            right = self._select(operand, params, None, ctes)
            if len(right.columns) != len(columns):
                raise SQLError(
                    "each set operation query must have the same number of columns",
                    "42601",
                )
            rows = self._combine_set_rows(rows, list(right.rows), operation.operator)
        names = [column.name for column in columns]
        row_keys = []
        seen_names = set()
        used_keys = set(names)
        for index, name in enumerate(names):
            if name not in seen_names:
                seen_names.add(name)
                row_keys.append(name)
                continue
            key = f"__set_column_{index}"
            suffix = 0
            while key in used_keys:
                suffix += 1
                key = f"__set_column_{index}_{suffix}"
            used_keys.add(key)
            row_keys.append(key)
        dictionaries = [dict(zip(row_keys, row)) for row in rows]
        if statement.order:
            # A set operation orders its result rows by output column, not by
            # re-evaluating the first SELECT's expressions. Rewrite the target
            # list to plain column references over the combined rows so both
            # positional and named ORDER BY read the result columns.
            ordering = replace(
                statement,
                items=tuple(SelectItem(ColumnRef(key), None) for key in row_keys),
                values=None,
            )
            dictionaries = self._ordered(
                dictionaries,
                statement.order,
                params,
                ordering,
                [],
                outputs=[ColumnRef(key) for key in row_keys],
            )
        offset = (
            self._limit_value(statement.offset, params, "OFFSET")
            if statement.offset is not None
            else 0
        )
        limit = (
            self._limit_value(statement.limit, params, "LIMIT")
            if statement.limit is not None
            else None
        )
        if offset:
            dictionaries = dictionaries[offset:]
        if limit is not None:
            dictionaries = dictionaries[:limit]
        if max_rows is not None:
            dictionaries = dictionaries[:max_rows]
        projected = [
            tuple(row.get(name) for name in row_keys) for row in dictionaries
        ]
        self._apply_result_oids(columns, projected)
        return Result(tuple(columns), tuple(projected), f"SELECT {len(projected)}")

    def _combine_set_rows(self, left, right, operator: str):
        left_keys = [tuple(self._value_key(value) for value in row) for row in left]
        right_keys = [tuple(self._value_key(value) for value in row) for row in right]
        if operator == "union all":
            return list(left) + list(right)
        if operator == "union":
            seen = set()
            combined = []
            for row, key in zip(list(left) + list(right), left_keys + right_keys):
                if key in seen:
                    continue
                seen.add(key)
                combined.append(row)
            return combined
        if operator == "intersect":
            right_set = set(right_keys)
            seen = set()
            return [
                row
                for row, key in zip(left, left_keys)
                if key in right_set and key not in seen and not seen.add(key)
            ]
        if operator == "intersect all":
            counts = {}
            for key in right_keys:
                counts[key] = counts.get(key, 0) + 1
            result = []
            for row, key in zip(left, left_keys):
                if counts.get(key, 0):
                    counts[key] -= 1
                    result.append(row)
            return result
        if operator == "except":
            right_set = set(right_keys)
            seen = set()
            return [
                row
                for row, key in zip(left, left_keys)
                if key not in right_set and key not in seen and not seen.add(key)
            ]
        if operator == "except all":
            counts = {}
            for key in right_keys:
                counts[key] = counts.get(key, 0) + 1
            result = []
            for row, key in zip(left, left_keys):
                if counts.get(key, 0):
                    counts[key] -= 1
                    continue
                result.append(row)
            return result
        raise SQLError(f"unsupported set operation: {operator}", "0A000")

    def _materialize_recursive_cte(
        self,
        cte: CTE,
        key: str,
        local: dict[str, Materialized],
        params,
    ) -> Materialized:
        base = replace(cte.select, set_ops=())
        if self._select_mentions(base, key):
            raise SQLError(
                f"recursive reference to {cte.name!r} is not in the recursive term",
                "42P19",
            )
        if len(cte.select.set_ops) != 1:
            raise SQLError(
                "a recursive CTE requires exactly one UNION or UNION ALL",
                "42P19",
            )
        operation = cte.select.set_ops[0]
        if operation.operator not in ("union", "union all"):
            raise SQLError(
                "recursive CTEs support only UNION and UNION ALL", "42P19"
            )
        base_result = self._select(base, params, None, local)
        columns = base_result.columns
        if cte.columns is not None:
            if len(cte.columns) != len(columns):
                raise SQLError(
                    f"WITH query {cte.name!r} has {len(columns)} columns available "
                    f"but {len(cte.columns)} columns were specified",
                    "42P10",
                )
            columns = tuple(
                ResultColumn(name, column.oid, column.size)
                for name, column in zip(cte.columns, columns)
            )
        frontier = list(base_result.rows)
        if operation.operator == "union":
            deduped = []
            seen_base = set()
            for row in frontier:
                row_key = tuple(self._value_key(value) for value in row)
                if row_key in seen_base:
                    continue
                seen_base.add(row_key)
                deduped.append(row)
            frontier = deduped
        accumulated = list(frontier)
        if len(accumulated) > MAX_RECURSIVE_ROWS:
            raise SQLError("recursive query exceeds 100000 rows", "54000")
        seen = {
            tuple(self._value_key(value) for value in row) for row in accumulated
        }
        for _ in range(MAX_RECURSIVE_ITERATIONS):
            scope = dict(local)
            scope[key] = Materialized(columns, tuple(frontier))
            result = self._select(operation.select, params, None, scope)
            if len(result.columns) != len(columns):
                raise SQLError(
                    "each set operation query must have the same number of columns",
                    "42601",
                )
            if operation.operator == "union all":
                new_rows = list(result.rows)
            else:
                new_rows = []
                for row in result.rows:
                    row_key = tuple(self._value_key(value) for value in row)
                    if row_key in seen:
                        continue
                    seen.add(row_key)
                    new_rows.append(row)
            if not new_rows:
                return Materialized(columns, tuple(accumulated))
            if len(accumulated) + len(new_rows) > MAX_RECURSIVE_ROWS:
                raise SQLError(
                    "recursive query exceeds 100000 rows", "54000"
                )
            accumulated.extend(new_rows)
            frontier = new_rows
        raise SQLError(
            "recursive query exceeds 1000 iterations; check the termination condition",
            "54000",
        )

    def _materialize_ctes(
        self,
        ctes: tuple[CTE, ...],
        params,
        base: dict[str, Materialized],
    ) -> dict[str, Materialized]:
        local = dict(base)
        seen = set()
        for cte in ctes:
            key = cte.name.lower()
            if key in seen:
                raise SQLError(
                    f"WITH query name {cte.name!r} specified more than once", "42712"
                )
            seen.add(key)
            if cte.recursive and self._select_mentions(cte.select, key):
                local[key] = self._materialize_recursive_cte(cte, key, local, params)
                continue
            previous_scope = self._cte_scope
            try:
                result = self._select(cte.select, params, None, local)
            finally:
                self._cte_scope = previous_scope
            columns = result.columns
            if cte.columns is not None:
                if len(cte.columns) != len(columns):
                    raise SQLError(
                        f"WITH query {cte.name!r} has {len(columns)} columns available "
                        f"but {len(cte.columns)} columns were specified",
                        "42P10",
                    )
                columns = tuple(
                    ResultColumn(name, column.oid, column.size)
                    for name, column in zip(cte.columns, columns)
                )
            local[key] = Materialized(columns, result.rows)
        return local

    @staticmethod
    def _is_virtual(name: str) -> bool:
        key = name.lower()
        if key.endswith((".sqlite_master", ".sqlite_schema")):
            return True
        return (
            key.startswith(("information_schema.", "pg_catalog."))
            or key in _VIRTUAL_NAMES
        )

    @staticmethod
    def _split_conjuncts(expression) -> list:
        if isinstance(expression, Binary) and expression.op.upper() == "AND":
            return Engine._split_conjuncts(
                expression.left
            ) + Engine._split_conjuncts(expression.right)
        return [expression] if expression is not None else []

    def _pushdown_for_alias(self, where, alias: str) -> list:
        conjuncts = []
        for conjunct in self._split_conjuncts(where):
            names = _columns_outside_aggregate(conjunct)
            if not names:
                continue
            if all(
                "." in name and name.split(".", 1)[0].lower() == alias.lower()
                for name in names
            ):
                conjuncts.append(conjunct)
        return conjuncts

    @staticmethod
    def _join_aliases(item) -> set[str]:
        if isinstance(item, TableRef):
            return {(item.alias or _bare_name(item.name)).lower()}
        if isinstance(item, Join):
            return Engine._join_aliases(item.left) | Engine._join_aliases(item.right)
        return set()

    def _where_fully_pushable(self, where, item) -> bool:
        if where is None:
            return True
        aliases = self._join_aliases(item)
        if not aliases:
            return False
        for conjunct in self._split_conjuncts(where):
            names = _columns_outside_aggregate(conjunct)
            if not names:
                return False
            for name in names:
                if "." not in name:
                    return False
                if name.split(".", 1)[0].lower() not in aliases:
                    return False
        return True

    def _where_handled_by_join(self, where, item, ctes) -> bool:
        """True when every WHERE conjunct was applied to one base join side."""
        if where is None:
            return True
        if not isinstance(item, Join) or item.kind not in ("inner", "left"):
            return False
        if not isinstance(item.left, TableRef) or not isinstance(item.right, TableRef):
            return False
        for reference in (item.left, item.right):
            name = reference.name.lower()
            if (
                name in ctes
                or self._is_virtual(reference.name)
                or self.catalog.has_view(reference.name)
            ):
                return False
        left_alias = (item.left.alias or _bare_name(item.left.name)).lower()
        right_alias = (item.right.alias or _bare_name(item.right.name)).lower()
        if left_alias == right_alias:
            return False
        aliases = {left_alias, right_alias}
        for conjunct in self._split_conjuncts(where):
            names = _columns_outside_aggregate(conjunct)
            if not names:
                return False
            prefix = None
            for name in names:
                if "." not in name:
                    return False
                qualifier = name.split(".", 1)[0].lower()
                if qualifier not in aliases:
                    return False
                if prefix is None:
                    prefix = qualifier
                elif qualifier != prefix:
                    return False
            if item.kind == "left" and prefix != left_alias:
                return False
        return True

    def _relation_rows(
        self,
        item,
        ctes: dict[str, Materialized],
        params,
        where=None,
        stop_after=None,
        include_vectors: bool = True,
        outer_row: dict | None = None,
        needed: dict[str, set[str]] | None = None,
        extra_filter: dict | list | None = None,
        extra_keys: list | tuple | None = None,
    ) -> tuple[list[dict], list[SourceColumn]]:
        if isinstance(item, TableRef):
            alias = item.alias or _bare_name(item.name)
            key = item.name.lower()
            if key in ctes:
                materialized = ctes[key]
                rows = self._rows_from_result(
                    Result(materialized.columns, materialized.rows, ""), alias
                )[0]
                return rows, [
                    SourceColumn(alias, column.name, column.oid)
                    for column in materialized.columns
                ]
            if self._is_virtual(item.name):
                names, raw_rows = self._virtual(item.name)
                rows = []
                for raw in raw_rows:
                    row = dict(zip(names, raw))
                    rows.append(self._qualify_row(row, alias))
                return rows, [
                    SourceColumn(alias, name, self._virtual_oid(name))
                    for name in names
                ]
            if self.catalog.has_view(item.name):
                if "." in item.name:
                    schema = item.name.lower().rsplit(".", 1)[0]
                    if schema not in ("main", "public"):
                        raise SQLError(
                            "attached views are not supported", "0A000"
                        )
                view_key = item.name.lower()
                if view_key in self._view_stack:
                    raise SQLError(
                        f"view {item.name} is circular", "42P01"
                    )
                self._view_stack.add(view_key)
                try:
                    view = self.catalog.view(item.name)
                    result = self._select(
                        self._view_query(view), params, None, ctes
                    )
                finally:
                    self._view_stack.discard(view_key)
                return self._rows_from_result(result, alias)
            table = self._table(item.name)
            db = table.db or self.db
            conjuncts = self._pushdown_for_alias(where, alias)
            safe_conjuncts = self._safe_pushdown_conjuncts(table, conjuncts)
            rows = self._collection_rows(
                table,
                db,
                include_vectors=include_vectors,
                alias=alias,
                conjuncts=safe_conjuncts,
                params=params,
                needed=(
                    needed.get(alias.lower()) if needed is not None else None
                ),
                extra_filter=extra_filter,
                extra_keys=extra_keys,
                fill_columns=True,
            )
            if conjuncts and not safe_conjuncts:
                rows = [
                    row
                    for row in rows
                    if all(
                        self._truth(self._eval(conjunct, row, params))
                        for conjunct in conjuncts
                    )
                ]
            return rows, self._table_sources(table, alias)
        if isinstance(item, SubqueryRef):
            previous_scope = self._cte_scope
            try:
                result = self._select(
                    item.select, params, None, ctes, outer_row=outer_row
                )
            finally:
                self._cte_scope = previous_scope
            return self._rows_from_result(result, item.alias, item.columns)
        if isinstance(item, RowsFromRef):
            return self._rows_from_function_rows(item, params, outer_row)
        if isinstance(item, TableFunctionRef):
            return self._table_function_rows(item, params, outer_row)
        if isinstance(item, JsonTableRef):
            return self._json_table_rows(item, params, outer_row)
        if isinstance(item, Join):
            reverse = False
            if (
                item.kind in ("inner", "right")
                and isinstance(item.left, TableRef)
                and isinstance(item.right, TableRef)
                and where is not None
            ):
                left_alias = item.left.alias or _bare_name(item.left.name)
                right_alias = item.right.alias or _bare_name(item.right.name)
                reverse = bool(
                    self._pushdown_for_alias(where, right_alias)
                    and not self._pushdown_for_alias(where, left_alias)
                )
            if reverse:
                right_rows, right_columns = self._relation_rows(
                    item.right,
                    ctes,
                    params,
                    where=where,
                    include_vectors=include_vectors,
                    outer_row=outer_row,
                    needed=needed,
                )
                left_probe = self._join_index_probe(
                    item,
                    right_rows,
                    right_columns,
                    ctes,
                    where,
                    source_side="right",
                )
                left_rows, left_columns = self._relation_rows(
                    item.left,
                    ctes,
                    params,
                    where=where,
                    include_vectors=include_vectors,
                    outer_row=outer_row,
                    needed=needed,
                    extra_filter=left_probe.filters if left_probe else None,
                    extra_keys=left_probe.keys or None if left_probe else None,
                )
            else:
                left_rows, left_columns = self._relation_rows(
                    item.left,
                    ctes,
                    params,
                    where=where,
                    include_vectors=include_vectors,
                    outer_row=outer_row,
                    needed=needed,
                )
            if not reverse and (
                isinstance(item.right, JsonTableRef)
                or (
                    isinstance(item.right, (SubqueryRef, TableFunctionRef))
                    and item.right.lateral
                )
            ):
                if item.kind not in ("cross", "inner", "left"):
                    raise SQLError(
                        f"LATERAL does not support {item.kind} joins", "0A000"
                    )
                probe = left_rows[0] if left_rows else {
                    column.name: None for column in left_columns
                }
                _, right_columns = self._relation_rows(
                    item.right, ctes, params, include_vectors=False, outer_row=probe
                )
                if item.using:
                    names = {name.lower() for name in item.using}
                    for name in names:
                        if not any(
                            column.name.lower() == name
                            for column in left_columns
                        ):
                            raise SQLError(f"column does not exist: {name}", "42703")
                        if not any(
                            column.name.lower() == name
                            for column in right_columns
                        ):
                            raise SQLError(f"column does not exist: {name}", "42703")
                    right_columns = [
                        replace(column, visible=False)
                        if column.name.lower() in names
                        else column
                        for column in right_columns
                    ]
                rows = []
                for left in left_rows:
                    right_rows, _ = self._relation_rows(
                        item.right,
                        ctes,
                        params,
                        include_vectors=False,
                        outer_row=left,
                    )
                    rows.extend(
                        self._join_rows(
                            [left],
                            right_rows,
                            left_columns,
                            right_columns,
                            item,
                            params,
                            stop_after=stop_after,
                        )
                    )
                    if len(rows) > MAX_JOIN_ROWS and (
                        stop_after is None or stop_after > MAX_JOIN_ROWS
                    ):
                        raise SQLError(
                            f"join would exceed {MAX_JOIN_ROWS} rows; "
                            "add a WHERE or lower LIMIT",
                            "54000",
                        )
                    if stop_after is not None and len(rows) >= stop_after:
                        break
                return rows, left_columns + right_columns
            if not reverse:
                right_probe = self._join_index_probe(
                    item, left_rows, left_columns, ctes, where
                )
                right_rows, right_columns = self._relation_rows(
                    item.right,
                    ctes,
                    params,
                    where=where,
                    include_vectors=include_vectors,
                    outer_row=outer_row,
                    needed=needed,
                    extra_filter=right_probe.filters if right_probe else None,
                    extra_keys=right_probe.keys or None if right_probe else None,
                )
            if item.using:
                names = {name.lower() for name in item.using}
                for name in names:
                    if not any(column.name.lower() == name for column in left_columns):
                        raise SQLError(f"column does not exist: {name}", "42703")
                    if not any(column.name.lower() == name for column in right_columns):
                        raise SQLError(f"column does not exist: {name}", "42703")
                right_columns = [
                    replace(column, visible=False)
                    if column.name.lower() in names
                    else column
                    for column in right_columns
                ]
            rows = self._join_rows(
                left_rows,
                right_rows,
                left_columns,
                right_columns,
                item,
                params,
                stop_after=stop_after,
            )
            return rows, left_columns + right_columns
        raise SQLError(f"unsupported FROM item: {type(item).__name__}", "42601")

    def _table_function_values(self, name: str, args, label: str, max_rows=None):
        """Columns, OIDs, and rows of one table function, before FROM aliasing."""
        if name in JSON_RECORD_SRFS:
            raise SQLError(
                RECORD_LIST_REQUIRED,
                "42601",
            )
        if name == "generate_series":
            if any(
                isinstance(value, _Interval)
                or _postgres_temporal_text(value) is not None
                for value in args
            ):
                values, oid = _generate_series_temporal(args, max_rows)
                return [(value,) for value in values], ["generate_series"], [oid]
            series_oid = OID_INT8
            if len(args) not in (2, 3):
                raise SQLError("generate_series takes two or three arguments", "42883")
            if any(value is None for value in args):
                values = []
            else:
                start, stop = args[0], args[1]
                step = args[2] if len(args) == 3 else 1
                if not all(
                    isinstance(value, numbers.Real)
                    for value in (start, stop, step)
                ):
                    raise SQLError(
                        "generate_series arguments must be numeric", "22023"
                    )
                if step == 0:
                    raise SQLError("generate_series step must not be zero", "22023")
                if not all(
                    math.isfinite(float(value)) for value in (start, stop, step)
                ):
                    raise SQLError(
                        "generate_series arguments must be finite", "22023"
                    )
                if all(
                    isinstance(value, int) and not isinstance(value, bool)
                    for value in (start, stop, step)
                ):
                    if step > 0:
                        count = 0 if start > stop else (stop - start) // step + 1
                    else:
                        count = 0 if start < stop else (start - stop) // (-step) + 1
                    if count > MAX_TABLE_FUNCTION_ROWS:
                        raise SQLError("generate_series is too large", "54000")
                    if max_rows is not None:
                        count = min(count, max_rows)
                    values = [start + index * step for index in range(count)]
                else:
                    start, stop, step = float(start), float(stop), float(step)
                    series_oid = OID_FLOAT8
                    if step > 0:
                        count = (
                            0
                            if start > stop
                            else int(math.floor((stop - start) / step)) + 1
                        )
                    else:
                        count = (
                            0
                            if start < stop
                            else int(math.floor((start - stop) / (-step))) + 1
                        )
                    if count > MAX_TABLE_FUNCTION_ROWS:
                        raise SQLError("generate_series is too large", "54000")
                    if max_rows is not None:
                        count = min(count, max_rows)
                    values = [start + index * step for index in range(count)]
            columns, oids = ["generate_series"], [series_oid]
            rows = [(value,) for value in values]
        elif name == "unnest":
            if not args:
                raise SQLError("unnest takes at least one argument", "42883")
            blocks = [_unnest_values(value) for value in args]
            columns, oids = ["unnest"] * len(blocks), [OID_TEXT] * len(blocks)
            if len(blocks) == 1:
                rows = [(value,) for value in blocks[0]]
            else:
                longest = max(len(block) for block in blocks)
                rows = [
                    tuple(
                        block[index] if index < len(block) else None
                        for block in blocks
                    )
                    for index in range(longest)
                ]
        elif name in ("jsonb_array_elements", "json_array_elements"):
            if len(args) != 1:
                raise SQLError(f"{name} takes one argument", "42883")
            value = [] if args[0] is None else _json_value(args[0])
            if not isinstance(value, list):
                raise SQLError(f"{name} requires a JSON array", "22023")
            columns, oids = ["value"], [OID_JSON]
            rows = [(element,) for element in value]
        elif name in ("jsonb_array_elements_text", "json_array_elements_text"):
            if len(args) != 1:
                raise SQLError(f"{name} takes one argument", "42883")
            value = [] if args[0] is None else _json_value(args[0])
            if not isinstance(value, list):
                raise SQLError(f"{name} requires a JSON array", "22023")
            columns, oids = ["value"], [OID_TEXT]
            rows = [
                (element if isinstance(element, str) else _json_text(element),)
                for element in value
            ]
        elif name in ("jsonb_each", "jsonb_each_text", "json_each", "json_each_text"):
            if len(args) != 1:
                raise SQLError(f"{name} takes one argument", "42883")
            value = {} if args[0] is None else _json_value(args[0])
            if not isinstance(value, dict):
                raise SQLError(f"{name} requires a JSON object", "22023")
            text = name.endswith("_text")
            columns = ["key", "value"]
            oids = [OID_TEXT, OID_TEXT if text else OID_JSON]
            rows = []
            for key, value in value.items():
                if text and not isinstance(value, str):
                    value = _json_text(value)
                rows.append((key, value))
        elif name in ("jsonb_object_keys", "json_object_keys"):
            if len(args) != 1:
                raise SQLError(f"{name} takes one argument", "42883")
            value = {} if args[0] is None else _json_value(args[0])
            if not isinstance(value, dict):
                raise SQLError(f"{name} requires a JSON object", "22023")
            columns, oids = [name], [OID_TEXT]
            rows = [(key,) for key in value]
        elif name == "regexp_split_to_table":
            if len(args) not in (2, 3):
                raise SQLError(
                    "regexp_split_to_table takes two or three arguments", "42883"
                )
            if args[0] is None or args[1] is None:
                rows = []
            else:
                if len(str(args[0])) > _MAX_REGEX_INPUT:
                    raise SQLError("regular expression input is too large", "54000")
                if len(str(args[1])) > _MAX_REGEX_PATTERN:
                    raise SQLError("regular expression pattern is too large", "54000")
                _check_regex_safety(str(args[1]))
                flags = 0
                for flag in str(args[2] if len(args) == 3 else ""):
                    if flag == "i":
                        flags |= re.IGNORECASE
                    elif flag == "m":
                        flags |= re.MULTILINE
                    elif flag == "s":
                        flags |= re.DOTALL
                try:
                    values = re.split(str(args[1]), str(args[0]), flags=flags)
                except re.error as error:
                    raise SQLError(
                        f"invalid regular expression: {error}", "22023"
                    ) from None
                rows = [(value,) for value in values]
            columns, oids = ["regexp_split_to_table"], [OID_TEXT]
        else:
            raise SQLError(f"table function does not exist: {label}", "42883")
        return rows, columns, oids

    def _table_function_rows(
        self, item: TableFunctionRef, params, outer_row: dict | None = None
    ) -> tuple[list[dict], list[SourceColumn]]:
        name = item.name.lower().split(".")[-1]
        if name in JSON_RECORD_SRFS:
            return self._json_record_rows(item, name, params, outer_row)
        if outer_row is not None:
            self._outer_rows.append(outer_row)
        try:
            args = [
                self._eval(argument, {}, params, {}) for argument in item.args
            ]
        finally:
            if outer_row is not None:
                self._outer_rows.pop()
        rows, columns, oids = self._table_function_values(name, args, item.name)
        if len(rows) > MAX_TABLE_FUNCTION_ROWS:
            raise SQLError("table function returned too many rows", "54000")
        if item.ordinality:
            columns.append("ordinality")
            oids.append(OID_INT8)
        if item.columns:
            if len(item.columns) != len(columns):
                raise SQLError(
                    f"table function {name} has {len(columns)} columns but "
                    f"{len(item.columns)} aliases were specified",
                    "42601",
                )
            columns = list(item.columns)
        result_rows = []
        for index, values in enumerate(rows, start=1):
            if item.ordinality:
                values = tuple(values) + (index,)
            row = {}
            for column, value in zip(columns, values):
                row[column] = value
                row[_qualify(item.alias, column)] = value
            result_rows.append(row)
        return result_rows, [
            SourceColumn(item.alias, column, oid)
            for column, oid in zip(columns, oids)
        ]

    def _json_record_rows(
        self,
        item: TableFunctionRef,
        name: str,
        params,
        outer_row: dict | None = None,
    ) -> tuple[list[dict], list[SourceColumn]]:
        if not item.definitions:
            raise SQLError(
                RECORD_LIST_REQUIRED,
                "42601",
            )
        if outer_row is not None:
            self._outer_rows.append(outer_row)
        try:
            args = [
                self._eval(argument, {}, params, {}) for argument in item.args
            ]
        finally:
            if outer_row is not None:
                self._outer_rows.pop()
        if len(args) != 1:
            raise SQLError(f"{name} takes exactly one argument", "42883")
        columns = [definition.name for definition in item.definitions]
        _check_record_columns(columns)
        oids = [
            _record_type_oid(definition.data_type) for definition in item.definitions
        ]
        if item.ordinality:
            columns.append("ordinality")
            oids.append(OID_INT8)
        documents = _json_record_documents(name, args[0])
        if len(documents) > MAX_TABLE_FUNCTION_ROWS:
            raise SQLError("table function returned too many rows", "54000")
        result_rows = []
        for index, document in enumerate(documents, start=1):
            values = [
                _json_record_value(
                    document.get(definition.name), definition.data_type
                )
                for definition in item.definitions
            ]
            if item.ordinality:
                values.append(index)
            row = {}
            for column, value in zip(columns, values):
                row[column] = value
                row[_qualify(item.alias, column)] = value
            result_rows.append(row)
        return result_rows, [
            SourceColumn(item.alias, column, oid)
            for column, oid in zip(columns, oids)
        ]

    def _json_table_rows(
        self, item: JsonTableRef, params, outer_row: dict | None = None
    ) -> tuple[list[dict], list[SourceColumn]]:
        if outer_row is not None:
            self._outer_rows.append(outer_row)
        try:
            source = self._eval(item.source, {}, params, {})
        finally:
            if outer_row is not None:
                self._outer_rows.pop()
        if isinstance(source, str):
            try:
                source = json.loads(source)
            except (json.JSONDecodeError, RecursionError):
                raise SQLError("invalid JSON document", "22032") from None
        matches = _json_table_path(source, item.path)
        rows: list[dict] = []
        for index, match in enumerate(matches, start=1):
            rows.extend(self._expand_json_table(item.columns, match, {}, index, params))
            if len(rows) > MAX_TABLE_FUNCTION_ROWS:
                raise SQLError("JSON_TABLE returned too many rows", "54000")
        rows = [self._qualify_row(row, item.alias) for row in rows]
        return rows, self._json_table_source_columns(item.columns, item.alias)

    def _expand_json_table(
        self, columns: tuple, source, row: dict, ordinal: int, params
    ) -> list[dict]:
        base = dict(row)
        nested_columns = []
        for column in columns:
            if isinstance(column, JsonTableNested):
                nested_columns.append(column)
                continue
            if column.kind == "ordinality":
                base[column.name] = ordinal
            else:
                base[column.name] = self._json_table_value(
                    column, source, base, params
                )
        if not nested_columns:
            return [base]
        all_nulls = {}
        for column in nested_columns:
            all_nulls.update(self._json_table_null_values(column.columns))
        rows = []
        for column in nested_columns:
            matches = _json_table_path(source, column.path)
            for index, match in enumerate(matches, start=1):
                child = {**base, **all_nulls}
                rows.extend(
                    self._expand_json_table(
                        column.columns, match, child, index, params
                    )
                )
                if len(rows) > MAX_TABLE_FUNCTION_ROWS:
                    raise SQLError(
                        "JSON_TABLE returned too many rows", "54000"
                    )
        if not rows:
            rows.append({**base, **all_nulls})
        return rows

    def _json_table_value(
        self, column: JsonTableColumn, source, row: dict, params
    ):
        if column.kind == "exists":
            return 1 if _json_table_path(source, column.path) else 0
        matches = _json_table_path(source, column.path)
        if not matches:
            return self._json_table_fallback(
                column.on_empty, column, row, params, "empty"
            )
        value = matches[0]
        try:
            data_type = _json_table_coerce_type(column.data_type)
            if data_type == "json":
                return value
            if isinstance(value, (dict, list)):
                value = _json_text(value)
            return _coerce(value, data_type, "mysql", column.declared_type)
        except (SQLError, TypeError, ValueError):
            return self._json_table_fallback(
                column.on_error, column, row, params, "error"
            )

    def _json_table_fallback(
        self,
        mode: str,
        column: JsonTableColumn,
        row: dict,
        params,
        reason: str,
    ):
        if mode == "error":
            raise SQLError(
                f"JSON_TABLE column {column.name!r} failed on {reason}", "22023"
            )
        if mode == "default":
            expression = (
                column.default_empty if reason == "empty" else column.default_error
            )
            if expression is not None:
                return self._eval(expression, row, params, {})
        return None

    def _json_table_source_columns(
        self, columns: tuple, alias: str
    ) -> list[SourceColumn]:
        result = []
        for column in columns:
            if isinstance(column, JsonTableNested):
                result.extend(self._json_table_source_columns(column.columns, alias))
            else:
                result.append(
                    SourceColumn(alias, column.name, _json_table_oid(column))
                )
        return result

    def _json_table_null_values(self, columns: tuple) -> dict:
        result = {}
        for column in columns:
            if isinstance(column, JsonTableNested):
                result.update(self._json_table_null_values(column.columns))
            else:
                result[column.name] = None
        return result

    def _rows_from_source_columns(self, item: RowsFromRef):
        names, oids = [], []
        for entry in item.entries:
            for column in self._table_function_source_columns(entry):
                names.append(column.name)
                oids.append(column.oid)
        if item.ordinality:
            names.append("ordinality")
            oids.append(OID_INT8)
        alias = item.alias or item.entries[0].alias
        if item.columns:
            _check_alias_columns(alias, names, item.columns)
            names = list(item.columns)
        else:
            _check_rows_from_names(names)
        return [
            SourceColumn(alias, name, oid) for name, oid in zip(names, oids)
        ]

    def _rows_from_function_rows(self, item: RowsFromRef, params, outer_row=None):
        """Zip the functions row by row, padding a short one with NULL."""
        blocks = [
            self._table_function_rows(entry, params, outer_row)
            for entry in item.entries
        ]
        width = max((len(rows) for rows, _ in blocks), default=0)
        slots = [
            (index, column)
            for index, (_, columns) in enumerate(blocks)
            for column in columns
        ]
        names = [column.name for _, column in slots]
        oids = [column.oid for _, column in slots]
        if item.ordinality:
            names.append("ordinality")
            oids.append(OID_INT8)
        alias = item.alias or item.entries[0].alias
        if item.columns:
            _check_alias_columns(alias, names, item.columns)
            names = list(item.columns)
        else:
            _check_rows_from_names(names)
        rows = []
        for position in range(width):
            values = []
            for index, column in slots:
                block = blocks[index][0]
                source = block[position] if position < len(block) else {}
                values.append(source.get(_qualify(column.alias, column.name)))
            if item.ordinality:
                values.append(position + 1)
            row = {}
            for name, value in zip(names, values):
                row[name] = AMBIGUOUS if name in row else value
                row[_qualify(alias, name)] = value
            rows.append(row)
        return rows, [
            SourceColumn(alias, name, oid) for name, oid in zip(names, oids)
        ]

    def _rows_from_result(
        self, result: Result, alias: str, columns=()
    ) -> tuple[list[dict], list[SourceColumn]]:
        if columns:
            _check_alias_columns(alias, result.columns, columns)
        names = [
            name for name in columns
        ] or [column.name for column in result.columns]
        rows = []
        for values in result.rows:
            row = {}
            for name, value in zip(names, values):
                if name in row:
                    row[name] = AMBIGUOUS
                else:
                    row[name] = value
                row[_qualify(alias, name)] = value
            rows.append(row)
        return rows, [
            SourceColumn(alias, name, column.oid)
            for name, column in zip(names, result.columns)
        ]

    @staticmethod
    def _qualify_row(row: dict, alias: str) -> dict:
        qualified = dict(row)
        for key, value in row.items():
            if key.startswith(_QUALIFIED_PREFIX):
                continue
            qualified[_qualify(alias, key)] = value
        return qualified

    @staticmethod
    def _null_row(columns: list[SourceColumn]) -> dict:
        row = {}
        for column in columns:
            row[column.name] = None
            row[_qualify(column.alias, column.name)] = None
        return row

    @staticmethod
    def _merge_rows(left: dict, right: dict, using: tuple[str, ...]) -> dict:
        merged = dict(left)
        if not using:
            for key, value in right.items():
                if key.startswith(_QUALIFIED_PREFIX):
                    merged[key] = value
                elif key in merged:
                    merged[key] = AMBIGUOUS
                else:
                    merged[key] = value
            return merged
        using_names = {name.lower() for name in using}
        for key, value in right.items():
            if key.startswith(_QUALIFIED_PREFIX):
                merged[key] = value
                continue
            if key in merged:
                if key.lower() in using_names:
                    if merged[key] is None:
                        merged[key] = value
                else:
                    merged[key] = AMBIGUOUS
            else:
                merged[key] = value
        return merged

    def _join_order_needs_vector(self, statement, from_item, ctes) -> bool:
        """True when an ORDER BY expression reads a leaf table's vector column.

        The join path otherwise loads payloads only, so a non-indexed vector
        order (descending, non-L2, or without LIMIT) still needs the vectors.
        """
        if not statement.order:
            return False

        def walk(node) -> bool:
            if isinstance(node, Join):
                return walk(node.left) or walk(node.right)
            if not isinstance(node, TableRef):
                return False
            if (
                node.name.lower() in ctes
                or self._is_virtual(node.name)
                or self.catalog.has_view(node.name)
            ):
                return False
            try:
                table = self._table(node.name)
            except SQLError:
                return False
            if table.vector is None:
                return False
            name = table.vector.lower()
            return any(
                _mentions_column(item.expression, name)
                for item in statement.order
            )

        return walk(from_item)

    def _vector_join_plan(
        self, statement, from_item, params, ctes, limit, offset
    ) -> _VectorJoinPlan | None:
        """Return a vector-index plan for a two-table join, or None.

        Only the left side may drive, because the join emits rows in left-row
        order. The right side must be unique on its join keys, so each left row
        produces at most one output row and the first ``limit`` joined rows are
        a prefix of the left-side vector order.
        """
        if not isinstance(from_item, Join) or from_item.kind not in ("inner", "left"):
            return None
        if (
            statement.set_ops
            or statement.group_by
            or statement.having is not None
            or statement.distinct
            or statement.distinct_on
        ):
            return None
        if any(_is_aggregate(item.expression) for item in statement.items):
            return None
        if any(_is_aggregate(item.expression) for item in statement.order):
            return None
        if any(
            window
            for item in statement.items
            for window in _iter_windows(item.expression)
        ):
            return None
        if limit is None or limit <= 0:
            return None
        k = offset + limit
        if k <= 0 or k > MAX_VECTOR_JOIN_FETCH:
            return None
        left, right = from_item.left, from_item.right
        if not isinstance(left, TableRef) or not isinstance(right, TableRef):
            return None
        for node in (left, right):
            if (
                node.name.lower() in ctes
                or self._is_virtual(node.name)
                or self.catalog.has_view(node.name)
            ):
                return None
        left_table = self._table(left.name)
        right_table = self._table(right.name)
        left_alias = left.alias or _bare_name(left.name)
        right_alias = right.alias or _bare_name(right.name)
        if left_alias.lower() == right_alias.lower():
            return None
        ambiguous_vector = (
            left_table.vector is not None
            and right_table.vector is not None
            and left_table.vector.lower() == right_table.vector.lower()
        )
        left_columns = self._table_sources(left_table, left_alias)
        right_columns = self._table_sources(right_table, right_alias)
        vector_order = (
            find_vector_order(
                statement,
                left_table.vector,
                left_alias,
                qualified_only=ambiguous_vector,
            )
            if left_table.vector is not None
            else None
        )
        if vector_order is None:
            return None
        if vector_order.descending or vector_order.metric != "l2":
            return None
        pairs = self._equi_join_keys(from_item, left_columns, right_columns)
        if pairs is None:
            return None
        other_key_names = set()
        for _, other_key in pairs:
            column = self._source_column(right_columns, other_key)
            if column is None:
                return None
            other_key_names.add(column.name.lower())
        if not {name.lower() for name in right_table.primary_key()} <= other_key_names:
            return None
        driving_conjuncts = []
        for conjunct in self._split_conjuncts(statement.where):
            names = _columns_outside_aggregate(conjunct)
            if not names:
                return None
            aliases = set()
            for name in names:
                if "." not in name:
                    return None
                aliases.add(name.split(".", 1)[0].lower())
            if len(aliases) != 1:
                return None
            alias = next(iter(aliases))
            if alias == left_alias.lower():
                driving_conjuncts.append(conjunct)
            elif alias != right_alias.lower():
                return None
        where = None
        for conjunct in driving_conjuncts:
            translated = to_json_filter(
                conjunct, left_table, params, self.adapter
            )
            if translated is None:
                return None
            where = (
                translated
                if where is None
                else {"$and": [where, translated]}
            )
        db = left_table.db or self.db
        if not isinstance(db, MyceliumDB):
            return None
        needed = self._join_needed_columns(statement, from_item, ctes)
        select_plan = SelectPlan(
            strategy="vector_search",
            table=left.name,
            index=db.store.index_name,
            source=db.scanned,
            where=where,
            where_pushdown=where is not None,
            vector_order=vector_order,
            k=k,
            limit=limit,
            offset=offset,
            estimated_candidates=db._search_candidate_count(where),
            budget=self.budget.to_dict() if self.budget is not None else None,
            fallback=None,
        )
        return _VectorJoinPlan(
            join=from_item,
            table=left_table,
            db=db,
            driving_alias=left_alias,
            driving_columns=tuple(left_columns),
            other_item=right,
            other_alias=right_alias,
            vector_order=vector_order,
            where=where,
            driving_conjuncts=tuple(driving_conjuncts),
            k=k,
            needed=needed,
            select_plan=select_plan,
        )

    def _visible_search(self, table, db, vector, plan):
        """Search the store and keep only the rows that belong to the table.

        Every declared table shares one store, so a store-wide vector search
        can return another table's rows. Deepen the fetch until the table's own
        top-k is complete instead of silently returning short.
        """
        wanted = max(1, plan.k)
        fetch = wanted
        while True:
            result = _search_with_budget_refs(
                db,
                vector,
                k=fetch,
                where=plan.where,
                budget=self.budget,
                calibration=self.calibration_for(db),
            )
            matches = [
                match
                for match in result.matches
                if self._table_key_visible(table, match.key)
            ]
            if (
                len(matches) >= wanted
                or len(result.matches) < fetch
                or fetch >= len(db)
            ):
                return matches, result
            fetch = min(len(db), max(fetch + 1, fetch * 2))

    def _probe_relation_rows(
        self, plan, driving_rows, ctes, params, where, needed
    ):
        """Read only the right rows that the driving rows can join to."""
        table = self._table(plan.other_item.name)
        target_columns = self._table_sources(table, plan.other_alias)
        pairs = self._equi_join_keys(
            plan.join, list(plan.driving_columns), target_columns
        )
        if pairs is None:
            return None, []
        tuples = self._join_probe_values(pairs, driving_rows)
        if tuples is None:
            return None, []
        probe = self._join_probe(table, pairs, tuples, table.db or self.db)
        if probe is None:
            return None, []
        rows, columns = self._relation_rows(
            plan.other_item,
            ctes,
            params,
            where=where,
            include_vectors=False,
            needed=needed,
            extra_filter=list(probe.filters) or None,
            extra_keys=probe.keys or None,
        )
        return rows, columns

    def _vector_join_rows(
        self, statement, from_item, params, ctes, limit, offset
    ):
        plan = self._vector_join_plan(
            statement, from_item, params, ctes, limit, offset
        )
        if plan is None:
            return None
        db = plan.db
        vector = _as_vector(
            self._eval(plan.vector_order.expression, {}, params), plan.table.dim
        )
        needed = plan.needed
        other_table = self._table(plan.other_item.name)
        other_source = other_table.db or self.db
        probeable = (
            type(other_source) is MyceliumDB
            and len(other_source) > MAX_JOIN_INDEX_ROWS
        )
        other_rows = None
        other_columns = []
        if not probeable:
            other_rows, other_columns = self._relation_rows(
                plan.other_item,
                ctes,
                params,
                where=statement.where,
                include_vectors=False,
                needed=needed,
            )
        if plan.join.using:
            names = {name.lower() for name in plan.join.using}
            other_columns = [
                replace(column, visible=False)
                if column.name.lower() in names
                else column
                for column in other_columns
            ]
        fetch = plan.k
        rows = []
        where_predicate = None
        if statement.where is not None:
            where_predicate = self._compile_predicate(statement.where, params)
        while True:
            result = _search_with_budget_refs(
                db,
                vector,
                k=fetch,
                where=plan.where,
                budget=self.budget,
                calibration=self.calibration_for(db),
            )
            self._last_explain = result.explain.to_dict()
            # Every declared table shares one store, so drop the rows that
            # belong to another table.
            matches = [
                match
                for match in result.matches
                if self._table_key_visible(plan.table, match.key)
            ]
            include_vector = self._vector_join_needs_vector(
                statement, plan
            )
            driving_rows = [
                self._match_row(
                    match,
                    plan.table,
                    plan.driving_alias,
                    db,
                    include_vector=include_vector,
                )
                for match in matches
            ]
            if plan.driving_conjuncts:
                driving_rows = [
                    row
                    for row in driving_rows
                    if all(
                        self._truth(self._eval(conjunct, row, params))
                        for conjunct in plan.driving_conjuncts
                    )
                ]
            round_rows = other_rows
            if round_rows is None:
                round_rows, other_columns = self._probe_relation_rows(
                    plan, driving_rows, ctes, params, statement.where, needed
                )
                if round_rows is None:
                    round_rows, other_columns = self._relation_rows(
                        plan.other_item,
                        ctes,
                        params,
                        where=statement.where,
                        include_vectors=False,
                        needed=needed,
                    )
            rows = self._join_rows(
                driving_rows,
                round_rows,
                list(plan.driving_columns),
                other_columns,
                plan.join,
                params,
                stop_after=fetch,
            )
            if where_predicate is not None:
                rows = [row for row in rows if where_predicate(row)]
            elif statement.where is not None:
                rows = [
                    row
                    for row in rows
                    if self._truth(self._eval(statement.where, row, params))
                ]
            if len(rows) >= plan.k or len(result.matches) < fetch:
                break
            if fetch >= MAX_VECTOR_JOIN_FETCH:
                return None
            fetch = min(fetch * 2, MAX_VECTOR_JOIN_FETCH)
        return (
            rows,
            list(plan.driving_columns) + other_columns,
            plan.select_plan,
            plan,
        )

    def _join_payload_filter(self, table, key, values):
        field = _bare_name(key).lower()
        column = next(
            (item for item in table.columns if item.name.lower() == field),
            None,
        )
        if column is None:
            return None
        if field in {name.lower() for name in table.primary_key()}:
            return None
        if field == "rowid":
            return None
        if table.vector is not None and field == table.vector.lower():
            return None
        if not values:
            return None
        if any(isinstance(value, bool) for value in values):
            return None
        if column.data_type == "text":
            if not all(isinstance(value, str) for value in values):
                return None
            if not self.adapter.supports_text_pushdown():
                return None
        elif column.data_type in ("bigint", "double precision"):
            if not all(isinstance(value, (int, float)) for value in values):
                return None
        else:
            return None
        return {column.name: {"$in": values}}

    def _primary_key_probe(self, table, keys, tuples):
        """Return storage keys for primary-key join values in key order."""
        if isinstance(keys, str):
            keys = (keys,)
        primary_key = tuple(name.lower() for name in table.primary_key())
        names = tuple(_bare_name(key).lower() for key in keys)
        if len(names) != len(primary_key) or set(names) != set(primary_key):
            return None
        positions = [names.index(name) for name in primary_key]
        try:
            return [
                self._storage_key(
                    table,
                    self._key_from_values(
                        table, tuple(values[index] for index in positions)
                    ),
                )
                for values in tuples
            ]
        except (TypeError, ValueError):
            return None

    def _probe_entries(self, table, keys):
        source = table.db or self.db
        store = source.store
        reader = _payload_reader(store)
        for key in keys:
            if not self._table_key_visible(table, key):
                continue
            if key not in store:
                continue
            yield key, reader(key)

    @staticmethod
    def _combine_payload_filters(filters):
        filters = [item for item in filters if item is not None]
        if not filters:
            return None
        return filters[0] if len(filters) == 1 else {"$and": filters}

    def _pushdown_chunks(self, table, conjuncts, params, extra_filter):
        """Combine the alias predicate with each chunked join-key filter."""
        base = self._payload_filter(table, conjuncts, params, partial=True)
        if extra_filter is None:
            return [base] if base is not None else []
        chunks = (
            list(extra_filter)
            if isinstance(extra_filter, (list, tuple))
            else [extra_filter]
        )
        combined = []
        for chunk in chunks:
            if chunk is None:
                combined.append(base)
            elif base is None:
                combined.append(chunk)
            else:
                combined.append({"$and": [base, chunk]})
        return [item for item in combined if item is not None]

    def _join_index_probe(
        self, join, source_rows, source_columns, ctes, where, source_side="left"
    ):
        """Return a bounded probe of the other side of a join, or ``None``.

        A primary-key join column is probed by storage key, because the key is
        not in the payload. Other join columns are probed through the payload
        index in chunks of at most ``MAX_JOIN_INDEX_VALUES`` distinct key
        tuples. Either way the probe partitions the source keys, so the caller
        materializes only the rows that can match.
        """
        if source_side == "left":
            if join.kind not in ("inner", "left"):
                return None
            source, target = join.left, join.right
        else:
            if join.kind not in ("inner", "right"):
                return None
            source, target = join.right, join.left
        if not isinstance(source, TableRef) or not isinstance(target, TableRef):
            return None
        if not source_rows:
            return None
        source_alias = source.alias or _bare_name(source.name)
        target_alias = target.alias or _bare_name(target.name)
        if where is None:
            return None
        if not self._pushdown_for_alias(where, source_alias):
            return None
        target_filtered = bool(self._pushdown_for_alias(where, target_alias))
        if target.name.lower() in ctes:
            return None
        if self._is_virtual(target.name) or self.catalog.has_view(target.name):
            return None
        table = self._table(target.name)
        target_columns = self._table_sources(table, target_alias)
        if source_side == "left":
            left_columns, right_columns = source_columns, target_columns
        else:
            left_columns, right_columns = target_columns, source_columns
        pairs = self._equi_join_keys(join, left_columns, right_columns)
        if pairs is None:
            return None
        if source_side == "right":
            pairs = [(right_key, left_key) for left_key, right_key in pairs]
        tuples = self._join_probe_values(pairs, source_rows)
        if tuples is None:
            return None
        if target_filtered and len(tuples) > MAX_JOIN_INDEX_VALUES:
            return None
        target_source = table.db or self.db
        if not isinstance(target_source, MyceliumDB):
            return None
        return self._join_probe(table, pairs, tuples, target_source)

    def _join_probe_values(self, pairs, source_rows):
        """Return the distinct source key tuples, or ``None`` when unsupported."""
        limit = MAX_JOIN_INDEX_VALUES * MAX_JOIN_INDEX_CHUNKS
        tuples = []
        seen = set()
        for row in source_rows:
            values = []
            for source_key, _target_key in pairs:
                try:
                    value = self._side_value(row, source_key)
                except SQLError:
                    return None
                if value is None:
                    values = None
                    break
                if not isinstance(value, (str, int, float)) or isinstance(
                    value, bool
                ):
                    return None
                if isinstance(value, float) and not math.isfinite(value):
                    return None
                values.append(value)
            if values is None:
                continue
            token = tuple(self._value_key(value) for value in values)
            if token in seen:
                continue
            seen.add(token)
            tuples.append(tuple(values))
            if len(tuples) > limit:
                return None
        return tuples or None

    def _join_probe(self, table, pairs, tuples, target_source):
        """Return the bounded probe for ordered ``(source, target)`` pairs."""
        keys = [target_key for _, target_key in pairs]
        storage_keys = self._primary_key_probe(table, keys, tuples)
        if storage_keys is not None:
            return JoinProbe(keys=tuple(sorted(set(storage_keys))))
        chunked = len(tuples) > MAX_JOIN_INDEX_VALUES
        if chunked and len(target_source) <= MAX_JOIN_INDEX_ROWS:
            # One indexed scan of a small table beats several probe rounds.
            return None
        filters = []
        for start in range(0, len(tuples), MAX_JOIN_INDEX_VALUES):
            chunk = tuples[start : start + MAX_JOIN_INDEX_VALUES]
            if len(keys) == 1:
                filters.append(
                    self._join_payload_filter(
                        table, keys[0], [values[0] for values in chunk]
                    )
                )
                continue
            alternatives = []
            for values in chunk:
                parts = [
                    self._join_payload_filter(table, key, [value])
                    for key, value in zip(keys, values)
                ]
                alternatives.append(self._combine_payload_filters(parts))
            filters.append({"$or": alternatives})
        if any(item is None for item in filters):
            return None
        return JoinProbe(filters=tuple(filters))

    def _join_output_estimate(
        self, left_rows, right_rows, keys, join: Join
    ) -> int:
        """Estimate joined rows for the cap, keyed when the join is an equi-join.

        A cross product overcounts an equi-join by orders of magnitude: a fact
        table against a small dimension table has millions of pairs and one
        output row per fact row. Bucketing the right side gives the count the
        hash join will actually emit, so a legitimate join is not refused.
        """
        if keys is None:
            return max(
                len(left_rows) * len(right_rows),
                len(left_rows) + len(right_rows),
            )
        value_key = self._value_key
        side_value = self._side_value
        left_keys = [pair[0] for pair in keys]
        right_keys = [pair[1] for pair in keys]
        buckets: dict[object, int] = {}
        for right in right_rows:
            values = tuple(side_value(right, key) for key in right_keys)
            if any(value is None for value in values):
                continue
            bucket = tuple(value_key(value) for value in values)
            buckets[bucket] = buckets.get(bucket, 0) + 1
        keep_unmatched = join.kind in ("left", "full")
        estimated = 0
        for left in left_rows:
            values = tuple(side_value(left, key) for key in left_keys)
            if any(value is None for value in values):
                matched = 0
            else:
                matched = buckets.get(
                    tuple(value_key(value) for value in values), 0
                )
            estimated += max(matched, 1) if keep_unmatched else matched
        if join.kind in ("right", "full"):
            estimated += len(right_rows)
        return max(estimated, len(left_rows), len(right_rows))

    def _join_rows(
        self,
        left_rows: list[dict],
        right_rows: list[dict],
        left_columns: list[SourceColumn],
        right_columns: list[SourceColumn],
        join: Join,
        params,
        stop_after: int | None = None,
    ) -> list[dict]:
        keys = self._equi_join_keys(join, left_columns, right_columns)
        estimated = self._join_output_estimate(
            left_rows, right_rows, keys, join
        )
        if estimated > MAX_JOIN_ROWS and (
            stop_after is None or stop_after > MAX_JOIN_ROWS
        ):
            raise SQLError(
                f"join result would exceed {MAX_JOIN_ROWS} rows; add a WHERE or use a smaller relation",
                "54000",
            )
        if keys is not None:
            return self._hash_join(
                left_rows,
                right_rows,
                left_columns,
                right_columns,
                join,
                params,
                keys,
                stop_after,
            )
        rows = []
        matched_right: set[int] = set()
        for left in left_rows:
            matched = False
            for index, right in enumerate(right_rows):
                if self._join_match(left, right, join, params):
                    rows.append(self._merge_rows(left, right, join.using))
                    matched = True
                    matched_right.add(index)
                    if stop_after is not None and len(rows) >= stop_after:
                        return rows
            if not matched and join.kind in ("left", "full"):
                rows.append(
                    self._merge_rows(left, self._null_row(right_columns), join.using)
                )
                if stop_after is not None and len(rows) >= stop_after:
                    return rows
        if join.kind in ("right", "full"):
            for index, right in enumerate(right_rows):
                if index not in matched_right:
                    rows.append(
                        self._merge_rows(
                            self._null_row(left_columns), right, join.using
                        )
                    )
                    if stop_after is not None and len(rows) >= stop_after:
                        return rows
        return rows

    @staticmethod
    def _source_column(columns: list[SourceColumn], name: str):
        lowered = name.lower()
        if "." in lowered:
            alias, bare = lowered.split(".", 1)
            matches = [
                column
                for column in columns
                if column.alias.lower() == alias
                and column.name.lower() == bare
            ]
        else:
            matches = [
                column for column in columns if column.name.lower() == lowered
            ]
        return matches[0] if len(matches) == 1 else None

    def _equi_join_keys(
        self, join: Join, left_columns, right_columns
    ) -> list[tuple[str, str]] | None:
        if join.kind == "cross":
            return None
        if join.using:
            pairs = []
            for name in join.using:
                left = self._source_column(left_columns, name)
                right = self._source_column(right_columns, name)
                if left is None or right is None or left.oid != right.oid:
                    return None
                pairs.append((name, name))
            return pairs or None
        condition = join.condition
        if condition is None:
            return None
        left_aliases = {column.alias.lower() for column in left_columns}
        right_aliases = {column.alias.lower() for column in right_columns}

        def side(reference: ColumnRef):
            lowered = reference.name.lower()
            if "." in lowered:
                alias = lowered.split(".", 1)[0]
                if alias in left_aliases and alias not in right_aliases:
                    return "left"
                if alias in right_aliases and alias not in left_aliases:
                    return "right"
                return None
            in_left = any(
                column.name.lower() == lowered for column in left_columns
            )
            in_right = any(
                column.name.lower() == lowered for column in right_columns
            )
            if in_left and not in_right:
                return "left"
            if in_right and not in_left:
                return "right"
            return None

        def pairs(node) -> list[tuple[str, str]] | None:
            if not isinstance(node, Binary):
                return None
            op = node.op.lower()
            if op == "and":
                left_pairs = pairs(node.left)
                right_pairs = pairs(node.right)
                if left_pairs is None and right_pairs is None:
                    return None
                return (left_pairs or []) + (right_pairs or [])
            if op != "=":
                return None
            if not isinstance(node.left, ColumnRef) or not isinstance(
                node.right, ColumnRef
            ):
                return None
            left_side = side(node.left)
            right_side = side(node.right)
            if left_side is None or right_side is None or left_side == right_side:
                return None
            if left_side == "right":
                left_name, right_name = node.right.name, node.left.name
            else:
                left_name, right_name = node.left.name, node.right.name
            left = self._source_column(left_columns, left_name)
            right = self._source_column(right_columns, right_name)
            if left is None or right is None or left.oid != right.oid:
                return None
            return [(left_name, right_name)]

        found = pairs(condition)
        if not found:
            return None
        return list(dict.fromkeys(found))

    def _join_is_pure_equi(self, join, left_columns, right_columns, keys) -> bool:
        """True when the join condition is exactly the equality key pairs."""
        if join.kind == "cross" or not keys:
            return False
        if join.using:
            return join.condition is None and len(keys) == len(join.using)
        condition = join.condition
        if condition is None:
            return False
        left_aliases = {column.alias.lower() for column in left_columns}
        right_aliases = {column.alias.lower() for column in right_columns}
        pair_set = {
            (left.lower(), right.lower()) for left, right in keys
        }

        def side(reference):
            lowered = reference.name.lower()
            if "." in lowered:
                alias = lowered.split(".", 1)[0]
                if alias in left_aliases and alias not in right_aliases:
                    return "left"
                if alias in right_aliases and alias not in left_aliases:
                    return "right"
                return None
            in_left = any(
                column.name.lower() == lowered for column in left_columns
            )
            in_right = any(
                column.name.lower() == lowered for column in right_columns
            )
            if in_left and not in_right:
                return "left"
            if in_right and not in_left:
                return "right"
            return None

        def walk(node) -> bool:
            if not isinstance(node, Binary):
                return False
            operator = node.op.lower()
            if operator == "and":
                return walk(node.left) and walk(node.right)
            if operator != "=" or not isinstance(node.left, ColumnRef) or not isinstance(
                node.right, ColumnRef
            ):
                return False
            left_side = side(node.left)
            right_side = side(node.right)
            if left_side is None or right_side is None or left_side == right_side:
                return False
            if left_side == "right":
                left_name, right_name = node.right.name, node.left.name
            else:
                left_name, right_name = node.left.name, node.right.name
            return (left_name.lower(), right_name.lower()) in pair_set

        return walk(condition)

    def _limited_join_rows(
        self,
        statement,
        item,
        ctes,
        params,
        limit: int | None,
        offset: int,
        max_rows: int | None,
    ):
        """Stream a plain equi join with LIMIT instead of materializing both sides."""
        if not isinstance(item, Join) or item.kind not in ("inner", "left"):
            return None
        if limit is None or limit <= 0 or offset < 0:
            return None
        if (
            statement.where is not None
            or statement.order
            or statement.group_by
            or statement.having is not None
            or statement.distinct
            or statement.distinct_on
            or statement.set_ops
            or ctes
        ):
            return None
        if any(_is_aggregate(entry.expression) for entry in statement.items):
            return None
        if any(
            True
            for entry in statement.items
            for _window in _iter_windows(entry.expression)
        ):
            return None
        if not isinstance(item.left, TableRef) or not isinstance(item.right, TableRef):
            return None
        tables = []
        for reference in (item.left, item.right):
            name = reference.name.lower()
            if (
                name in ctes
                or self._is_virtual(reference.name)
                or self.catalog.has_view(reference.name)
            ):
                return None
            table = self._table(reference.name)
            if type(table.db or self.db) is not MyceliumDB:
                return None
            tables.append(table)
        left_table, right_table = tables
        left_alias = item.left.alias or _bare_name(item.left.name)
        right_alias = item.right.alias or _bare_name(item.right.name)
        if left_alias.lower() == right_alias.lower():
            return None
        left_columns = self._table_sources(left_table, left_alias)
        right_columns = self._table_sources(right_table, right_alias)
        pairs = self._equi_join_keys(item, left_columns, right_columns)
        if pairs is None or not self._join_is_pure_equi(
            item, left_columns, right_columns, pairs
        ):
            return None
        wanted_limit = limit if max_rows is None else min(limit, max_rows)
        if wanted_limit <= 0:
            return None
        wanted = offset + wanted_limit
        needed = self._join_needed_columns(statement, item, ctes)
        left_needed = (
            needed.get(left_alias.lower()) if needed is not None else None
        )
        left_source = left_table.db or self.db
        right_source = right_table.db or self.db
        build_left = self._row_builder(
            left_table, left_alias, fill_columns=True, needed=left_needed
        )
        display_key = self._display_storage_key
        prefix = left_table.prefix

        def left_rows():
            for key, payload in _payload_rows(left_source.store):
                if prefix:
                    if not key.startswith(prefix):
                        continue
                elif TABLE_SEPARATOR in key:
                    continue
                yield build_left(payload, display_key(left_table, key))

        right_cache = {}
        skip_check = getattr(self.adapter, "plain_compare", True)
        rows = []
        null_right = None
        for left in left_rows():
            values = []
            matches_any = True
            for source_key, _target_key in pairs:
                try:
                    value = self._side_value(left, source_key)
                except SQLError:
                    return None
                if value is None:
                    matches_any = False
                    break
                if (
                    isinstance(value, bool)
                    or not isinstance(value, (str, int, float))
                    or (isinstance(value, float) and not math.isfinite(value))
                ):
                    return None
                values.append(value)
            if matches_any:
                token = tuple((type(value), value) for value in values)
                if token in right_cache:
                    right_rows = right_cache[token]
                else:
                    probe = self._join_probe(
                        right_table, pairs, [tuple(values)], right_source
                    )
                    if probe is None:
                        return None
                    right_rows, _ = self._relation_rows(
                        item.right,
                        ctes,
                        params,
                        where=None,
                        include_vectors=False,
                        needed=needed,
                        extra_filter=probe.filters or None,
                        extra_keys=probe.keys or None,
                    )
                    right_cache[token] = right_rows
            else:
                right_rows = ()
            matched = False
            for right in right_rows:
                if not skip_check and not self._join_match(
                    left, right, item, params
                ):
                    continue
                rows.append(self._merge_rows(left, right, item.using))
                matched = True
                if len(rows) >= wanted:
                    break
            if not matched and item.kind == "left" and len(rows) < wanted:
                if null_right is None:
                    null_right = self._null_row(right_columns)
                rows.append(self._merge_rows(left, null_right, item.using))
            if len(rows) >= wanted:
                break
        if item.using:
            names = {name.lower() for name in item.using}
            right_columns = [
                replace(column, visible=False)
                if column.name.lower() in names
                else column
                for column in right_columns
            ]
        return rows, left_columns + right_columns

    def _hash_join(
        self,
        left_rows,
        right_rows,
        left_columns,
        right_columns,
        join,
        params,
        keys: list[tuple[str, str]],
        stop_after,
    ) -> list[dict]:
        buckets: dict[object, list[int]] = {}
        value_key = self._value_key
        side_value = self._side_value
        left_keys = [pair[0] for pair in keys]
        right_keys = [pair[1] for pair in keys]
        for index, right in enumerate(right_rows):
            values = tuple(side_value(right, key) for key in right_keys)
            if any(value is None for value in values):
                continue
            buckets.setdefault(
                tuple(value_key(value) for value in values), []
            ).append(index)
        rows = []
        track_matched = join.kind in ("right", "full")
        matched_right = set() if track_matched else None
        merge_rows = self._merge_rows
        using = join.using
        using_names = tuple(using) if using else ()
        condition = join.condition
        compiled_condition = None
        skip_check = self._join_is_pure_equi(
            join, left_columns, right_columns, keys
        ) and getattr(self.adapter, "plain_compare", True)
        if (
            not skip_check
            and condition is not None
            and not using_names
            and join.kind != "cross"
        ):
            compiled_condition = self._compile_scalar(condition, params)
        truth = self._truth
        compare_values = self.adapter.compare_values
        for left in left_rows:
            values = tuple(side_value(left, key) for key in left_keys)
            candidates = (
                ()
                if any(value is None for value in values)
                else buckets.get(
                    tuple(value_key(value) for value in values), ()
                )
            )
            matched = False
            for index in candidates:
                right = right_rows[index]
                if skip_check:
                    merged = merge_rows(left, right, using)
                elif using_names:
                    valid = True
                    for name in using_names:
                        left_value = side_value(left, name)
                        right_value = side_value(right, name)
                        if left_value is None or right_value is None:
                            valid = False
                            break
                        left_value, right_value = compare_values(
                            None, None, left_value, right_value
                        )
                        if left_value != right_value:
                            valid = False
                            break
                    if not valid:
                        continue
                    merged = merge_rows(left, right, using)
                elif condition is not None:
                    merged = merge_rows(left, right, using)
                    if compiled_condition is not None:
                        if not truth(compiled_condition(merged, None)):
                            continue
                    elif not truth(self._eval(condition, merged, params)):
                        continue
                else:
                    merged = merge_rows(left, right, using)
                rows.append(merged)
                matched = True
                if track_matched:
                    matched_right.add(index)
                if stop_after is not None and len(rows) >= stop_after:
                    return rows
            if not matched and join.kind in ("left", "full"):
                rows.append(
                    merge_rows(left, self._null_row(right_columns), using)
                )
                if stop_after is not None and len(rows) >= stop_after:
                    return rows
        if join.kind in ("right", "full"):
            for index, right in enumerate(right_rows):
                if index in matched_right:
                    continue
                rows.append(
                    merge_rows(
                        self._null_row(left_columns), right, using
                    )
                )
                if stop_after is not None and len(rows) >= stop_after:
                    return rows
        return rows

    def _join_match(
        self, left: dict, right: dict, join: Join, params
    ) -> bool:
        if join.kind == "cross":
            return True
        if join.using:
            for name in join.using:
                left_value = self._side_value(left, name)
                right_value = self._side_value(right, name)
                if left_value is None or right_value is None:
                    return False
                left_value, right_value = self.adapter.compare_values(
                    None, None, left_value, right_value
                )
                if left_value != right_value:
                    return False
            return True
        if join.condition is not None:
            merged = self._merge_rows(left, right, join.using)
            return self._truth(self._eval(join.condition, merged, params))
        return True

    def _side_value(self, row: dict, name: str):
        key = name.lower()
        if "." in key:
            qualified = _QUALIFIED_PREFIX + key
            if qualified in row:
                return row[qualified]
            raise SQLError(f"column does not exist: {name}", "42703")
        if key in row:
            value = row[key]
            if value is AMBIGUOUS:
                raise SQLError(f"column reference {name!r} is ambiguous", "42702")
            return value
        matches = [
            candidate
            for candidate in row
            if candidate.startswith(_QUALIFIED_PREFIX)
            and candidate.endswith("." + key)
        ]
        if len(matches) == 1:
            return row[matches[0]]
        if len(matches) > 1:
            raise SQLError(f"column reference {name!r} is ambiguous", "42702")
        raise SQLError(f"column does not exist: {name}", "42703")

    def _projection_items(self, statement, sources, params):
        """One list of evaluators per target item; a star yields several."""
        self._set_alias_orders(sources)
        per_item = []
        for item in statement.items:
            expression = item.expression
            if _is_srf(expression):
                # A set-returning item is expanded by _project_rows_raw; compiling
                # it here would evaluate it against a single row.
                per_item.append([])
                continue
            if isinstance(expression, Star):
                per_item.append(
                    [
                        lambda row, key=_qualify(source.alias, source.name): row.get(
                            key
                        )
                        for source in self._star_sources(sources, expression)
                    ]
                )
                continue
            alias_name = _alias_source_name(expression, sources)
            if alias_name is not None:
                per_item.append(
                    [
                        lambda row, alias_name=alias_name: self._alias_row(
                            row, alias_name
                        )
                    ]
                )
                continue
            compiled = self._compile_scalar(expression, params)
            if compiled is None:
                per_item.append(
                    [
                        lambda row, expression=expression: self._eval(
                            expression, row, params
                        )
                    ]
                )
            else:
                per_item.append([lambda row, compiled=compiled: compiled(row, None)])
        return per_item

    def _projection_evaluators(self, statement, sources, params):
        return [
            evaluator
            for item in self._projection_items(statement, sources, params)
            for evaluator in item
        ]

    def _target_srf_items(self, statement):
        """The target items that are single-column set-returning functions."""
        found = []
        for index, item in enumerate(statement.items):
            expression = item.expression
            if not _is_srf(expression):
                continue
            if not self.dialect.select_srf:
                raise SQLError(
                    f"function does not exist: {expression.name}", "42883"
                )
            name = expression.name.lower().split(".")[-1]
            if name in MULTI_COLUMN_SRF:
                raise SQLError(
                    f"{name} returns several columns, so it is only valid in "
                    "a FROM item",
                    "0A000",
                )
            found.append((index, expression))
        return found

    def _project_rows_raw(self, statement, rows, sources, params, limit=None):
        """Projected rows as engine values; a target-list SRF expands 1:N."""
        srf_items = self._target_srf_items(statement)
        per_item = self._projection_items(statement, sources, params)
        if not srf_items:
            return self._project_with(
                [evaluate for item in per_item for evaluate in item], rows, unwrap=False
            )
        for index, _ in srf_items:
            per_item[index] = []
        projected: list[tuple] = []
        for row in rows:
            expansions: dict[int, list] = {}
            for index, expression in srf_items:
                arguments = [
                    self._eval(argument, row, params)
                    for argument in expression.args
                ]
                remaining = (
                    None if limit is None else max(limit - len(projected), 0)
                )
                values, _, _ = self._table_function_values(
                    expression.name.lower().split(".")[-1],
                    arguments,
                    expression.name,
                    max_rows=remaining,
                )
                expansions[index] = [value[0] for value in values]
            width = max(len(column) for column in expansions.values())
            if width == 0:
                # A set-returning function with no rows drops the input row.
                continue
            shared = [
                [evaluate(row) for evaluate in evaluators] for evaluators in per_item
            ]
            for position in range(width):
                values = []
                for index, evaluator_values in enumerate(shared):
                    if index in expansions:
                        column = expansions[index]
                        values.append(
                            column[position] if position < len(column) else None
                        )
                    else:
                        values.extend(evaluator_values)
                projected.append(tuple(values))
                if limit is not None and len(projected) >= limit:
                    return projected
        return projected

    def _project_rows(self, statement, rows, sources, params, limit=None):
        return [
            tuple(_result_value(value) for value in row)
            for row in self._project_rows_raw(
                statement, rows, sources, params, limit=limit
            )
        ]

    @staticmethod
    def _project_with(evaluators, rows, unwrap: bool = True):
        if unwrap:
            return [
                tuple(
                    _result_value(evaluate(row)) for evaluate in evaluators
                )
                for row in rows
            ]
        return [
            tuple(evaluate(row) for evaluate in evaluators) for row in rows
        ]

    def _project_row(self, statement, row, sources, params):
        self._set_alias_orders(sources)
        values = []
        for item in statement.items:
            if isinstance(item.expression, Star):
                for source in self._star_sources(sources, item.expression):
                    values.append(
                        _result_value(
                            row.get(_qualify(source.alias, source.name))
                        )
                    )
            else:
                values.append(_result_value(self._eval(item.expression, row, params)))
        return tuple(values)

    def _project_key_row(self, statement, row, sources, params):
        values = []
        for item in statement.items:
            if isinstance(item.expression, Star):
                for source in self._star_sources(sources, item.expression):
                    values.append(row.get(_qualify(source.alias, source.name)))
            else:
                values.append(self._eval(item.expression, row, params))
        return tuple(values)

    def _returning_columns(self, table: Table, returning) -> tuple[ResultColumn, ...]:
        alias = _bare_name(table.name)
        sources = self._table_sources(table, alias)
        statement = SelectStatement(table=table.name, items=returning)
        return tuple(self._projection_columns(statement, sources))

    def _returning_result(
        self,
        table: Table,
        returning,
        rows: list[dict],
        params,
        tag: str,
        max_rows: int | None = None,
    ) -> Result:
        alias = _bare_name(table.name)
        sources = self._table_sources(table, alias)
        statement = SelectStatement(table=table.name, items=returning)
        columns = list(self._projection_columns(statement, sources))
        if max_rows is not None:
            rows = rows[:max_rows]
        projected = []
        qualified_rows = [
            self._qualify_row(
                {
                    **self._eval_row(table, row, alias),
                    **(
                        {"rowid": row.get(table.key)}
                        if self.adapter.has_rowid()
                        else {}
                    ),
                },
                alias,
            )
            for row in rows
        ]
        evaluators = self._projection_evaluators(statement, sources, params)
        projected = self._project_with(evaluators, qualified_rows)
        self._apply_result_oids(columns, projected)
        return Result(tuple(columns), tuple(projected), tag)

    @staticmethod
    def _apply_result_oids(columns, projected) -> None:
        if not projected:
            return
        for index, column in enumerate(columns):
            for row in projected:
                if row[index] is not None:
                    oid = _oid_for_value(row[index])
                    columns[index] = ResultColumn(column.name, oid, TYPE_SIZES[oid])
                    break

    def _validate_within_group(self, statement) -> None:
        """`WITHIN GROUP` names an ordered-set aggregate, and only those.

        The aggregate fast paths answer `count`/`sum`/`min`/`max` without
        reaching `_aggregate`, so this runs before plan selection: a clause the
        evaluator would reject cannot slip through a shortcut.
        """
        expressions = [item.expression for item in statement.items]
        expressions.extend(item.expression for item in statement.order)
        expressions.extend(statement.group_by)
        expressions.extend(statement.distinct_on)
        expressions.extend([statement.where, statement.having])
        for expression in expressions:
            if expression is None:
                continue
            for function in _functions_in(expression):
                name = function.name.lower().split(".")[-1]
                if function.within_group:
                    if name not in ORDERED_SET_AGGREGATES:
                        raise SQLError(
                            "WITHIN GROUP is not allowed with aggregate function"
                            f" {function.name}",
                            "42809",
                        )
                elif name in ORDERED_SET_AGGREGATES:
                    raise SQLError(
                        f"function {function.name} requires a WITHIN GROUP clause",
                        "42883",
                    )

    def _validate_locking(self, statement) -> None:
        """A locking clause parses and is a no-op under the single writer.

        The combinations PostgreSQL rejects are still rejected here, so a
        client that relies on the clause failing loudly in those shapes sees
        the same answer.
        """
        clause = statement.locking.upper()
        if statement.set_ops:
            raise SQLError(f"{clause} is not allowed with a set operation", "0A000")
        if any(
            _is_aggregate(item.expression)
            for item in statement.items + statement.order
        ) or _is_aggregate(statement.having):
            raise SQLError(f"{clause} is not allowed with aggregates", "0A000")
        if any(
            window
            for item in statement.items + statement.order
            for window in _iter_windows(item.expression)
        ):
            raise SQLError(
                f"{clause} is not allowed with window functions", "0A000"
            )
        if statement.distinct:
            raise SQLError(f"{clause} is not allowed with DISTINCT", "0A000")
        if statement.distinct_on:
            raise SQLError(f"{clause} is not allowed with DISTINCT ON", "0A000")
        if statement.locking_of:
            present = _relation_names(statement.from_item)
            for name in statement.locking_of:
                if name.lower() not in present:
                    raise SQLError(
                        f'relation "{name}" in FOR UPDATE clause not found in'
                        " FROM clause",
                        "42P01",
                    )

    def _resolved_group_expressions(self, statement, sources=None):
        """Every GROUP BY expression, flattened across grouping constructs."""
        resolved = []
        for expression in _grouping_leaves(statement.group_by):
            expression = self._resolve_group_expression(
                expression, statement, sources
            )
            if expression not in resolved:
                resolved.append(expression)
        return tuple(resolved)

    def _resolve_group_expression(self, expression, statement, sources=None):
        aliases = (
            {
                item.alias.lower(): item.expression
                for item in statement.items
                if item.alias is not None
            }
            if self.dialect.name in ("sqlite", "mysql")
            else {}
        )
        expression = self._positional_expression(
            expression, statement, sources, "GROUP BY"
        )
        if isinstance(expression, ColumnRef) and "." not in expression.name:
            lowered = expression.name.lower()
            if any(
                source.visible and source.name.lower() == lowered
                for source in (sources or ())
                if getattr(source, "name", None) is not None
            ):
                # SQLite and MySQL resolve a bare GROUP BY name to an input
                # column before a select alias that shadows it.
                return expression
            return aliases.get(lowered, expression)
        return expression

    def _grouping_sets(self, statement, sources=None):
        """The expanded grouping sets, or None when GROUP BY has no construct.

        Each element is one tuple of expressions. A plain `GROUP BY a, b` is a
        single set; `ROLLUP`, `CUBE`, and `GROUPING SETS` expand into several.
        """
        if not any(
            isinstance(item, GroupingConstruct) for item in statement.group_by
        ):
            return None
        sets: list[list[tuple]] = [[]]
        for item in statement.group_by:
            if isinstance(item, GroupingConstruct):
                options = [
                    tuple(
                        self._resolve_group_expression(member, statement, sources)
                        for member in group
                    )
                    for group in _construct_grouping_sets(item)
                ]
            else:
                options = [
                    (self._resolve_group_expression(item, statement, sources),)
                ]
            sets = [prefix + list(option) for prefix in sets for option in options]
        unique: list[tuple] = []
        for expressions in sets:
            if expressions not in unique:
                unique.append(expressions)
        return tuple(unique)

    def _validate_grouping(self, statement: SelectStatement, sources=None) -> None:
        if not statement.group_by and not any(
            _is_aggregate(item.expression) for item in statement.items
        ):
            return
        group_expressions = self._resolved_group_expressions(statement, sources)
        grouped_full = {
            expression.name.lower()
            for expression in group_expressions
            if isinstance(expression, ColumnRef)
        }
        grouped_bare = {_bare_name(name) for name in grouped_full}
        grouped_unqualified = {
            _bare_name(name) for name in grouped_full if "." not in name
        }
        for item in statement.items:
            for argument in _grouping_arguments(item.expression):
                if isinstance(argument, ColumnRef):
                    lowered = argument.name.lower()
                    if (
                        lowered in grouped_full
                        or _bare_name(lowered) in grouped_bare
                    ):
                        continue
                raise SQLError(
                    "arguments to GROUPING must appear in GROUP BY", "42803"
                )
            if isinstance(item.expression, Star):
                raise SQLError("* is not valid in an aggregate select list", "42601")
            if self.dialect.name == "sqlite":
                # SQLite allows a bare column in an aggregate select list and
                # evaluates it from an arbitrary row in the group.
                continue
            if any(item.expression == expression for expression in group_expressions):
                continue
            for name in _columns_outside_aggregate(item.expression):
                lowered = name.lower()
                if lowered in grouped_full:
                    continue
                if "." not in lowered and _bare_name(lowered) in grouped_bare:
                    continue
                if "." in lowered and _bare_name(lowered) in grouped_unqualified:
                    continue
                raise SQLError(
                    f"column {name!r} must appear in GROUP BY or be used in an aggregate",
                    "42803",
                )

    def _value_key(self, value):
        if isinstance(value, _Collated):
            return ("collated", _value_key(value.key))
        if isinstance(value, str):
            return ("str", self.adapter.collation_key(value))
        return _value_key(value)

    def _average_result(self, total, count, exact):
        if not count:
            return None
        value = total / count
        if self.dialect.name == "mysql" and exact:
            return _sql_round(value, 4)
        return value

    def _unique_values(self, values):
        seen = set()
        unique = []
        for value in values:
            key = self._value_key(value)
            if key in seen:
                continue
            seen.add(key)
            unique.append(value)
        return unique

    def _unique_rows(self, rows):
        seen = set()
        unique = []
        for row in rows:
            key = tuple(self._value_key(value) for value in row)
            if key in seen:
                continue
            seen.add(key)
            unique.append(row)
        return unique

    def _group_first(self, group_rows, present=None) -> dict:
        """The row a group's expressions read.

        For a grouping-set row, columns the set omits read as NULL and the set's
        column names are recorded so GROUPING() can report them.
        """
        first = dict(group_rows[0]) if group_rows else {}
        if present is None:
            return first
        if present is _ALL_GROUPED:
            first[_GROUPING_MARK] = present
            return first
        for key in list(first):
            name = key[len(_QUALIFIED_PREFIX) :] if key.startswith(_QUALIFIED_PREFIX) else key
            if name.rsplit(".", 1)[-1].lower() not in present:
                first[key] = None
        first[_GROUPING_MARK] = present
        return first

    def _grouped_sets(self, rows, grouping_sets, params) -> list:
        groups = []
        for expressions in grouping_sets:
            present = frozenset(
                _bare_name(expression.name).lower()
                for expression in expressions
                if isinstance(expression, ColumnRef)
            )
            for key, group in self._groups(rows, expressions, params):
                groups.append((key, group, present))
        return groups

    def _groups(self, rows, expressions, params):
        if not expressions:
            return [((), list(rows))]
        compiled = [self._compile_scalar(expression, params) for expression in expressions]
        if all(item is not None for item in compiled):
            evaluators = [lambda row, item=item: item(row, None) for item in compiled]
        else:
            evaluators = [
                lambda row, expression=expression: self._eval(
                    expression, row, params
                )
                for expression in expressions
            ]
        value_key = self._value_key
        groups: dict[tuple, list[dict]] = {}
        for row in rows:
            key = tuple(value_key(evaluate(row)) for evaluate in evaluators)
            groups.setdefault(key, []).append(row)
        return list(groups.items())

    @staticmethod
    def _output_expressions(statement, sources=None, outputs=None) -> list:
        if outputs is not None:
            return list(outputs)
        expressions = []
        for item in statement.items:
            if isinstance(item.expression, Star) and sources:
                expressions.extend(
                    ColumnRef(f"{source.alias}.{source.name}")
                    for source in sources
                    if source.visible
                )
            else:
                expressions.append(item.expression)
        if (
            not expressions
            and getattr(statement, "values", None) is not None
            and sources
        ):
            # A bare VALUES query has no target list; its generated column
            # names are the select list for positional ORDER BY.
            expressions = [
                ColumnRef(source.name) for source in sources if source.visible
            ]
        return expressions

    @classmethod
    def _positional_expression(
        cls, expression, statement, sources=None, clause="ORDER BY", outputs=None
    ):
        if (
            isinstance(expression, Literal)
            and isinstance(expression.value, int)
            and not isinstance(expression.value, bool)
        ):
            outputs = cls._output_expressions(statement, sources, outputs)
            if 1 <= expression.value <= len(outputs):
                return outputs[expression.value - 1]
            raise SQLError(
                f"{clause} position {expression.value} is not in select list",
                "42P10",
            )
        return expression

    def _order_nulls_first(self, item) -> bool:
        if item.nulls is not None:
            return item.nulls == "first"
        return (
            self.dialect.nulls_first
            if not item.descending
            else not self.dialect.nulls_first
        )

    def _sort_key(self, value, nulls_first: bool, descending: bool):
        null_rank = 0 if nulls_first else 1
        if descending:
            null_rank = 1 - null_rank
        if value is None:
            return (null_rank, 0, 0)
        if isinstance(value, _Collated):
            value = value.key
            if isinstance(value, (int, float, bool)):
                return (0, 1, value)
            return (0, 2, value)
        if isinstance(value, (int, float, bool)):
            return (0, 1, value)
        return (0, 2, self.adapter.collation_key(str(value)))

    def _ordered_groups(self, groups, order, params, statement, sources=None) -> list:
        for item in reversed(order):
            target = self._positional_expression(
                item.expression, statement, sources, "ORDER BY"
            )
            nulls_first = self._order_nulls_first(item)
            def key(group):
                _, group_rows, present = group
                first = self._group_first(group_rows, present)
                aliases = {
                    select_item.alias: self._eval(
                        select_item.expression,
                        first,
                        params,
                        group_rows=group_rows,
                    )
                    for select_item in statement.items
                    if select_item.alias is not None
                }
                value = self._eval(
                    target,
                    first,
                    params,
                    aliases,
                    group_rows=group_rows,
                )
                return self._sort_key(value, nulls_first, item.descending)

            groups = sorted(groups, key=key, reverse=item.descending)
        return groups

    def _join_side_reader(self, table: Table, columns, name: str):
        source = self._source_column(columns, name)
        if source is None:
            return None
        bare = source.name.lower()
        if bare == "rowid":
            return None
        primary_key = [item.lower() for item in table.primary_key()]
        if bare in primary_key:
            position = primary_key.index(bare)
            display = self._display_storage_key
            key_values = self._key_values

            def read_primary(key, payload):
                return key_values(table, display(table, key))[position]

            return read_primary
        payload_name = source.name
        missing = _MISSING

        def read_payload(key, payload):
            if not isinstance(payload, dict):
                return missing
            value = payload.get(bare, missing)
            if value is not missing:
                return value
            if payload_name != bare:
                value = payload.get(payload_name, missing)
                if value is not missing:
                    return value
            for payload_key, candidate in payload.items():
                if str(payload_key).lower() == bare:
                    return candidate
            return missing

        return read_payload

    def _join_filter_plan(self, table, columns, conjuncts, params):
        if not conjuncts:
            return [], {}
        safe_conjuncts = self._safe_pushdown_conjuncts(table, conjuncts)
        safe = {id(item) for item in safe_conjuncts}
        filters = []
        readers = {}
        for conjunct in conjuncts:
            compiled = self._compile_scalar(conjunct, params)
            if compiled is None:
                return None
            names = sorted(
                {name.lower() for name in _columns_outside_aggregate(conjunct)}
            )
            if not names:
                return None
            for name in names:
                if name not in readers:
                    reader = self._join_side_reader(table, columns, name)
                    if reader is None:
                        return None
                    readers[name] = reader
            filters.append((id(conjunct) in safe, compiled))
        return filters, readers

    def _fast_join_count_single(
        self,
        left_info,
        left_key,
        right_info,
        right_key,
        where,
        params,
    ):
        left_table, left_alias, left_columns = left_info
        right_table, right_alias, right_columns = right_info
        left_reader = self._join_side_reader(left_table, left_columns, left_key)
        right_reader = self._join_side_reader(
            right_table, right_columns, right_key
        )
        if left_reader is None or right_reader is None:
            return None
        conjuncts = self._split_conjuncts(where)
        left_conjuncts = (
            self._pushdown_for_alias(where, left_alias)
            if where is not None
            else []
        )
        right_conjuncts = (
            self._pushdown_for_alias(where, right_alias)
            if where is not None
            else []
        )
        if len(left_conjuncts) + len(right_conjuncts) != len(conjuncts):
            return None
        left_plan = self._join_filter_plan(
            left_table, left_columns, left_conjuncts, params
        )
        right_plan = self._join_filter_plan(
            right_table, right_columns, right_conjuncts, params
        )
        if left_plan is None or right_plan is None:
            return None
        left_filters, left_readers = left_plan
        right_filters, right_readers = right_plan
        missing = _MISSING
        qualified_prefix = _QUALIFIED_PREFIX
        value_key = self._value_key
        truth = self._truth

        def entries(table, conjuncts, extra_filter=None):
            source = table.db or self.db
            table_prefix = table.prefix
            pushdowns = self._pushdown_chunks(
                table, conjuncts, params, extra_filter
            )
            scan_ref = getattr(source, "_scan_ref_page", None)
            if pushdowns and scan_ref is not None:
                for pushdown in pushdowns:
                    after = None
                    while True:
                        page = scan_ref(
                            prefix=table_prefix or None,
                            where=pushdown,
                            limit=max(1, len(source)),
                            after=after,
                            include_vectors=False,
                        )
                        for item in page.items:
                            if not self._table_key_visible(table, item.key):
                                continue
                            yield item.key, item.payload
                        if not page.has_more or page.next_after is None:
                            break
                        after = page.next_after
                return
            if type(source) is not MyceliumDB and scan_ref is not None:
                page = scan_ref(
                    prefix=table_prefix or None,
                    limit=max(1, len(source)),
                    include_vectors=False,
                )
                for item in page.items:
                    if not self._table_key_visible(table, item.key):
                        continue
                    yield item.key, item.payload
                return
            for key, payload in _payload_rows(source.store):
                if table_prefix and not key.startswith(table_prefix):
                    continue
                if not self._table_key_visible(table, key):
                    continue
                yield key, payload

        def passes(key, payload, readers, filters):
            if not filters:
                return True
            probe = {}
            for name, reader in readers.items():
                value = reader(key, payload)
                if value is not missing:
                    probe[qualified_prefix + name] = value
            for prefilter, predicate in filters:
                result = predicate(probe, None)
                if prefilter and not result:
                    return False
            return all(
                truth(predicate(probe, None))
                for _, predicate in filters
            )

        prefilter_left = bool(left_conjuncts and not right_conjuncts)
        prefilter_right = bool(right_conjuncts and not left_conjuncts)
        limit = MAX_JOIN_INDEX_VALUES * MAX_JOIN_INDEX_CHUNKS
        if prefilter_left:
            left_source = left_table.db or self.db
            left_pushdown = self._payload_filter(
                left_table, left_conjuncts, params
            )
            if left_pushdown is not None and type(left_source) is MyceliumDB:
                candidates = left_source.store.payload_candidates(left_pushdown)
                if candidates is not None and len(candidates) > limit:
                    prefilter_left = False
        left_counts: dict[object, int] | None = None
        right_extra = None
        right_keys = None
        if prefilter_left:
            left_counts = {}
            values = []
            seen = set()
            for key, payload in entries(left_table, left_conjuncts):
                if not passes(key, payload, left_readers, left_filters):
                    continue
                value = left_reader(key, payload)
                if value is missing:
                    return None
                if value is None:
                    continue
                token = value_key(value)
                if left_counts is not None:
                    left_counts[token] = left_counts.get(token, 0) + 1
                    if len(left_counts) > limit:
                        left_counts = None
                if not isinstance(value, (str, int, float)) or isinstance(
                    value, bool
                ) or (isinstance(value, float) and not math.isfinite(value)):
                    values = None
                elif values is not None and token not in seen:
                    if len(values) > limit:
                        values = None
                    else:
                        seen.add(token)
                        values.append(value)
            if left_counts is not None:
                if not left_counts:
                    return 0
                if values is not None:
                    right_keys = self._primary_key_probe(
                        right_table, (right_key,), [(value,) for value in values]
                    )
                    if right_keys is None:
                        right_extra = [
                            self._join_payload_filter(
                                right_table,
                                right_key,
                                values[start : start + MAX_JOIN_INDEX_VALUES],
                            )
                            for start in range(
                                0, len(values), MAX_JOIN_INDEX_VALUES
                            )
                        ]
                        if any(item is None for item in right_extra):
                            right_extra = None

        right_counts: dict[object, int] = {}
        right_values = [] if prefilter_right else None
        right_seen = set()
        right_rows = 0
        right_scan = (
            entries(right_table, right_conjuncts, right_extra)
            if right_keys is None
            else self._probe_entries(right_table, right_keys)
        )
        for key, payload in right_scan:
            if not passes(key, payload, right_readers, right_filters):
                continue
            value = right_reader(key, payload)
            if value is missing:
                return None
            if value is None:
                continue
            item_key = value_key(value)
            right_counts[item_key] = right_counts.get(item_key, 0) + 1
            if right_values is not None:
                right_rows += 1
                if right_rows > MAX_JOIN_INDEX_ROWS:
                    right_values = None
                elif not isinstance(value, (str, int, float, bool)) or (
                    isinstance(value, float) and not math.isfinite(value)
                ):
                    right_values = None
                else:
                    token = value_key(value)
                    if token not in right_seen:
                        if len(right_values) >= MAX_JOIN_INDEX_VALUES:
                            right_values = None
                        else:
                            right_seen.add(token)
                            right_values.append(value)
        left_extra = None
        if prefilter_right:
            if not right_counts:
                return 0
            if right_values is not None:
                left_extra = self._join_payload_filter(
                    left_table, left_key, right_values
                )
        if left_counts is not None:
            return sum(
                right_counts.get(item, 0) * count
                for item, count in left_counts.items()
            )
        count = 0
        for key, payload in entries(left_table, left_conjuncts, left_extra):
            if not passes(key, payload, left_readers, left_filters):
                continue
            value = left_reader(key, payload)
            if value is missing:
                return None
            if value is None:
                continue
            count += right_counts.get(value_key(value), 0)
        return count

    def _fast_join_count_direct(
        self,
        left_info,
        left_keys,
        right_info,
        right_keys,
        where,
        params,
    ):
        if len(left_keys) == 1 and len(right_keys) == 1:
            return self._fast_join_count_single(
                left_info,
                left_keys[0],
                right_info,
                right_keys[0],
                where,
                params,
            )
        left_table, left_alias, left_columns = left_info
        right_table, right_alias, right_columns = right_info
        left_readers = [
            self._join_side_reader(left_table, left_columns, key)
            for key in left_keys
        ]
        right_readers = [
            self._join_side_reader(right_table, right_columns, key)
            for key in right_keys
        ]
        if any(reader is None for reader in left_readers + right_readers):
            return None
        conjuncts = self._split_conjuncts(where)
        left_conjuncts = (
            self._pushdown_for_alias(where, left_alias)
            if where is not None
            else []
        )
        right_conjuncts = (
            self._pushdown_for_alias(where, right_alias)
            if where is not None
            else []
        )
        if len(left_conjuncts) + len(right_conjuncts) != len(conjuncts):
            return None
        left_plan = self._join_filter_plan(
            left_table, left_columns, left_conjuncts, params
        )
        right_plan = self._join_filter_plan(
            right_table, right_columns, right_conjuncts, params
        )
        if left_plan is None or right_plan is None:
            return None
        left_filters, left_filter_readers = left_plan
        right_filters, right_filter_readers = right_plan
        missing = _MISSING
        qualified_prefix = _QUALIFIED_PREFIX
        value_key = self._value_key
        truth = self._truth

        def entries(table, conjuncts, extra_filter=None):
            source = table.db or self.db
            table_prefix = table.prefix
            pushdowns = self._pushdown_chunks(
                table, conjuncts, params, extra_filter
            )
            scan_ref = getattr(source, "_scan_ref_page", None)
            if pushdowns and scan_ref is not None:
                for pushdown in pushdowns:
                    after = None
                    while True:
                        page = scan_ref(
                            prefix=table_prefix or None,
                            where=pushdown,
                            limit=max(1, len(source)),
                            after=after,
                            include_vectors=False,
                        )
                        for item in page.items:
                            if not self._table_key_visible(table, item.key):
                                continue
                            yield item.key, item.payload
                        if not page.has_more or page.next_after is None:
                            break
                        after = page.next_after
                return
            if type(source) is not MyceliumDB and scan_ref is not None:
                page = scan_ref(
                    prefix=table_prefix or None,
                    limit=max(1, len(source)),
                    include_vectors=False,
                )
                for item in page.items:
                    if not self._table_key_visible(table, item.key):
                        continue
                    yield item.key, item.payload
                return
            for key, payload in _payload_rows(source.store):
                if table_prefix and not key.startswith(table_prefix):
                    continue
                if not self._table_key_visible(table, key):
                    continue
                yield key, payload

        def passes(key, payload, readers, filters):
            if not filters:
                return True
            probe = {}
            for name, reader in readers.items():
                value = reader(key, payload)
                if value is not missing:
                    probe[qualified_prefix + name] = value
            for prefilter, predicate in filters:
                result = predicate(probe, None)
                if prefilter and not result:
                    return False
            return all(
                truth(predicate(probe, None))
                for _, predicate in filters
            )

        def read_values(key, payload, readers):
            values = tuple(reader(key, payload) for reader in readers)
            if any(value is missing for value in values):
                return missing
            return values

        def value_lists(values):
            return [[] for _ in values]

        def add_values(lists, seen, values):
            for position, value in enumerate(values):
                if not isinstance(value, (str, int, float, bool)) or (
                    isinstance(value, float) and not math.isfinite(value)
                ):
                    return False
                token = value_key(value)
                if token in seen[position]:
                    continue
                if len(lists[position]) >= MAX_JOIN_INDEX_VALUES:
                    return False
                seen[position].add(token)
                lists[position].append(value)
            return True

        prefilter_left = bool(left_conjuncts and not right_conjuncts)
        prefilter_right = bool(right_conjuncts and not left_conjuncts)
        if prefilter_left:
            left_source = left_table.db or self.db
            left_pushdown = self._payload_filter(
                left_table, left_conjuncts, params
            )
            if left_pushdown is not None and type(left_source) is MyceliumDB:
                candidates = left_source.store.payload_candidates(left_pushdown)
                if candidates is None or len(candidates) > MAX_JOIN_INDEX_ROWS:
                    prefilter_left = False
            elif len(left_source) > MAX_JOIN_INDEX_ROWS:
                prefilter_left = False
        left_tokens = None
        right_extra = None
        if prefilter_left:
            left_tokens = []
            lists = value_lists(left_keys)
            seen = [set() for _ in left_keys]
            pushdown_ok = True
            for key, payload in entries(left_table, left_conjuncts):
                if not passes(
                    key, payload, left_filter_readers, left_filters
                ):
                    continue
                values = read_values(key, payload, left_readers)
                if values is missing:
                    return None
                if any(value is None for value in values):
                    continue
                left_tokens.append(
                    tuple(value_key(value) for value in values)
                )
                if len(left_tokens) > MAX_JOIN_INDEX_ROWS:
                    left_tokens = None
                    break
                if pushdown_ok:
                    pushdown_ok = add_values(lists, seen, values)
            if left_tokens is not None:
                if not left_tokens:
                    return 0
                if pushdown_ok:
                    right_extra = self._combine_payload_filters(
                        [
                            self._join_payload_filter(
                                right_table, key, values
                            )
                            for key, values in zip(right_keys, lists)
                        ]
                    )

        right_counts: dict[object, int] = {}
        right_lists = value_lists(right_keys) if prefilter_right else None
        right_seen = [set() for _ in right_keys]
        right_rows = 0
        right_pushdown_ok = True
        for key, payload in entries(
            right_table, right_conjuncts, right_extra
        ):
            if not passes(
                key, payload, right_filter_readers, right_filters
            ):
                continue
            values = read_values(key, payload, right_readers)
            if values is missing:
                return None
            if any(value is None for value in values):
                continue
            item_key = tuple(value_key(value) for value in values)
            right_counts[item_key] = right_counts.get(item_key, 0) + 1
            if right_lists is not None:
                right_rows += 1
                if right_rows > MAX_JOIN_INDEX_ROWS:
                    right_lists = None
                elif right_pushdown_ok:
                    right_pushdown_ok = add_values(
                        right_lists, right_seen, values
                    )
        left_extra = None
        if prefilter_right:
            if not right_counts:
                return 0
            if right_lists is not None and right_pushdown_ok:
                left_extra = self._combine_payload_filters(
                    [
                        self._join_payload_filter(
                            left_table, key, values
                        )
                        for key, values in zip(left_keys, right_lists)
                    ]
                )
        if left_tokens is not None:
            return sum(
                right_counts.get(token, 0) for token in left_tokens
            )
        count = 0
        for key, payload in entries(
            left_table, left_conjuncts, left_extra
        ):
            if not passes(key, payload, left_filter_readers, left_filters):
                continue
            values = read_values(key, payload, left_readers)
            if values is missing:
                return None
            if any(value is None for value in values):
                continue
            count += right_counts.get(
                tuple(value_key(value) for value in values), 0
            )
        return count

    def _fast_join_count(
        self, statement, from_item, ctes, params
    ) -> Result | None:
        if (
            statement.ctes
            or statement.set_ops
            or statement.group_by
            or statement.having is not None
            or statement.distinct
            or statement.distinct_on
            or statement.order
            or statement.limit is not None
            or statement.offset is not None
            or len(statement.items) != 1
            or not isinstance(from_item, Join)
            or from_item.kind != "inner"
            or not isinstance(from_item.left, TableRef)
            or not isinstance(from_item.right, TableRef)
        ):
            return None
        expression = statement.items[0].expression
        if (
            not isinstance(expression, Function)
            or expression.name.lower() != "count"
            or expression.distinct
            or expression.filter is not None
            or len(expression.args) != 1
        ):
            return None
        argument = expression.args[0]
        if not (
            isinstance(argument, Star)
            or (
                isinstance(argument, Literal)
                and not isinstance(argument.value, bool)
                and argument.value == 1
            )
        ):
            return None
        if not self._where_fully_pushable(statement.where, from_item):
            return None

        def simple_relation(item):
            name = item.name.lower()
            if (
                name in ctes
                or self._is_virtual(item.name)
                or self.catalog.has_view(item.name)
            ):
                return None
            table = self._table(item.name)
            alias = item.alias or _bare_name(item.name)
            return table, alias, self._table_sources(table, alias)

        left_info = simple_relation(from_item.left)
        right_info = simple_relation(from_item.right)
        if left_info is None or right_info is None:
            return None
        left_columns = left_info[2]
        right_columns = right_info[2]
        keys = self._equi_join_keys(
            from_item, left_columns, right_columns
        )
        if keys is None:
            return None
        direct = self._fast_join_count_direct(
            left_info,
            [pair[0] for pair in keys],
            right_info,
            [pair[1] for pair in keys],
            statement.where,
            params,
        )
        if direct is not None:
            columns = self._projection_columns(
                statement, left_columns + right_columns, ctes
            )
            projected = [(direct,)]
            self._apply_result_oids(columns, projected)
            return Result(tuple(columns), tuple(projected), "SELECT 1")
        left_rows, _ = self._relation_rows(
            from_item.left,
            ctes,
            params,
            where=statement.where,
            include_vectors=False,
        )
        right_rows, _ = self._relation_rows(
            from_item.right,
            ctes,
            params,
            where=statement.where,
            include_vectors=False,
        )
        value_key = self._value_key
        left_keys = [pair[0] for pair in keys]
        right_keys = [pair[1] for pair in keys]
        buckets: dict[object, int] = {}
        for right in right_rows:
            values = tuple(self._side_value(right, key) for key in right_keys)
            if any(value is None for value in values):
                continue
            key = tuple(value_key(value) for value in values)
            buckets[key] = buckets.get(key, 0) + 1
        count = 0
        for left in left_rows:
            values = tuple(self._side_value(left, key) for key in left_keys)
            if any(value is None for value in values):
                continue
            key = tuple(value_key(value) for value in values)
            count += buckets.get(key, 0)
        columns = self._projection_columns(
            statement, left_columns + right_columns, ctes
        )
        projected = [(count,)]
        self._apply_result_oids(columns, projected)
        return Result(tuple(columns), tuple(projected), "SELECT 1")

    @staticmethod
    def _table_index_keys(table: Table, index) -> set[str]:
        """Return the payload-index keys that belong to one table."""
        if not table.prefix:
            return set(index._keys)
        return {key for key in index._keys if key.startswith(table.prefix)}

    def _index_counts(self, table: Table, db, field: str, where):
        """Return ``(counts, candidates)`` from a loaded payload index.

        ``counts`` maps a canonical value to its row count; ``candidates`` is
        the exact filtered key set, or ``None`` when there is no filter.
        ``None`` means the index cannot answer exactly: it is not loaded, the
        table is not a plain single table, or the filter is not exact.
        """
        store = db.store
        index = getattr(store, "_payload_index", None)
        if index is None:
            return None
        if not table.prefix and self._store_has_separator(store):
            return None
        candidates = None
        if where is not None:
            _conservative, exact = store.payload_plan(where)
            if exact is None:
                return None
            candidates = exact
        if table.prefix:
            if candidates is None:
                candidates = self._table_index_keys(table, index)
            else:
                candidates = {
                    key for key in candidates if key.startswith(table.prefix)
                }
        values = index._values.get(field)
        if values is None:
            return {}, candidates
        if candidates is not None and values:
            # Counting walks one posting per distinct value, so a column with
            # more values than candidates costs more here than reading rows.
            if len(values) > 4 * max(len(candidates), 1):
                return None
        counts = {}
        for value, posting in values.items():
            if not value or value[0] not in {"null", "number", "string", "bool"}:
                # A list or an object value is not a scalar index answer.
                return None
            if candidates is None:
                counts[value] = len(posting)
            else:
                counts[value] = len(posting & candidates)
        return counts, candidates

    def _fast_aggregates(self, statement, table: Table, db, plan) -> Result | None:
        """Answer count/sum/avg/min/max items from the payload index.

        Every item must be one of those functions over a payload column (or
        ``count(*)``). Sums and averages need integer values so the answer does
        not depend on the order the rows are added.
        """
        if (
            statement.ctes
            or statement.set_ops
            or statement.group_by
            or statement.having is not None
            or statement.distinct
            or statement.distinct_on
            or statement.order
            or statement.limit is not None
            or statement.offset is not None
            or not statement.items
            or (statement.where is not None and plan.where is None)
            or not hasattr(db, "count")
        ):
            return None
        if getattr(db.store, "_payload_index", None) is None:
            return None
        if not table.prefix and self._store_has_separator(db.store):
            return None
        specs = []
        for position, item in enumerate(statement.items):
            expression = item.expression
            if (
                not isinstance(expression, Function)
                or expression.name.lower() not in {"count", "sum", "avg", "min", "max"}
                or expression.filter is not None
                or len(expression.args) != 1
            ):
                return None
            name = expression.name.lower()
            argument = expression.args[0]
            if isinstance(argument, Star) or (
                isinstance(argument, Literal)
                and not isinstance(argument.value, bool)
                and argument.value == 1
            ):
                if name != "count":
                    return None
                specs.append((position, name, expression.distinct, None))
                continue
            if not isinstance(argument, ColumnRef):
                return None
            try:
                column = table.column(argument.name)
            except (KeyError, TypeError):
                return None
            if column.name.lower() in {
                key.lower() for key in table.primary_key()
            } or (
                table.vector is not None
                and column.name.lower() == table.vector.lower()
            ):
                return None
            if expression.distinct and name != "count":
                return None
            specs.append((position, name, expression.distinct, column))
        for _position, name, _distinct, column in specs:
            if (
                column is not None
                and name in {"sum", "avg"}
                and column.data_type.lower() in _INDEX_FLOAT_TYPES
            ):
                return None
        total_rows = None
        per_column: dict[str, tuple] = {}
        for _position, name, _distinct, column in specs:
            if column is None:
                continue
            if column.name in per_column:
                continue
            counted = self._index_counts(table, db, column.name, plan.where)
            if counted is None:
                return None
            per_column[column.name] = counted
        if statement.where is None:
            if table.prefix:
                candidate_scope = (
                    next(iter(per_column.values()))[1]
                    if per_column
                    else None
                )
                if candidate_scope is not None:
                    total_rows = len(candidate_scope)
                else:
                    total_rows = sum(
                        1
                        for key in db.store._payload_index._keys
                        if key.startswith(table.prefix)
                    )
            else:
                total_rows = db.count()
        else:
            _counts, candidates = next(iter(per_column.values())) if per_column else (None, None)
            total_rows = len(candidates) if candidates is not None else None
            if total_rows is None:
                return None
        values = []
        for _position, name, distinct, column in specs:
            if name == "count" and column is None:
                values.append((total_rows,))
                continue
            counts, candidates = per_column[column.name]
            if name == "count":
                if distinct:
                    values.append(
                        (
                            sum(
                                1
                                for value, count in counts.items()
                                if count and value and value[0] != "null"
                            ),
                        )
                    )
                else:
                    values.append(
                        (
                            sum(
                                count
                                for value, count in counts.items()
                                if not value or value[0] != "null"
                            ),
                        )
                    )
                continue
            if name in ("min", "max"):
                extreme = ordered_extreme(
                    db.store._payload_index,
                    column.name,
                    name == "max",
                    candidates,
                )
                if extreme is EXTREME_UNKNOWN:
                    return None
                values.append((extreme,))
                continue
            total = 0
            rows_counted = 0
            for value, count in counts.items():
                if not value or value[0] == "null":
                    continue
                if value[0] != "number" or isinstance(value[1], bool):
                    return None
                if not isinstance(value[1], int):
                    # Float addition depends on order, so keep the row path.
                    return None
                total += value[1] * count
                rows_counted += count
            if name == "sum":
                values.append((total if rows_counted else None,))
            else:
                # MySQL rounds an all-integer average to four decimals.
                values.append(
                    (self._average_result(float(total), rows_counted, True),)
                )
        rows = [tuple(item[0] for item in values)]
        columns = self._projection_columns(
            statement, self._table_sources(table, _bare_name(table.name))
        )
        self._apply_result_oids(columns, rows)
        return Result(tuple(columns), tuple(rows), "SELECT 1")

    @staticmethod
    def _group_index_value(encoded):
        """Return ``(valid, value)`` for a scalar canonical index value."""
        if not encoded:
            return False, None
        kind = encoded[0]
        if kind == "null":
            return True, None
        if len(encoded) < 2:
            return False, None
        value = encoded[1]
        if kind == "number":
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return False, None
            return True, value
        if kind == "string":
            return (True, value) if isinstance(value, str) else (False, None)
        if kind == "bool":
            return (True, value) if isinstance(value, bool) else (False, None)
        return False, None

    @staticmethod
    def _group_column_ref(expression, table: Table, qualifiers):
        if not isinstance(expression, ColumnRef):
            return None
        name = expression.name
        if "." in name:
            qualifier, name = name.rsplit(".", 1)
            if qualifier.lower() not in qualifiers:
                return None
        try:
            return table.column(name)
        except (KeyError, TypeError):
            return None

    @staticmethod
    def _group_index_excluded(table: Table, column) -> bool:
        lowered = column.name.lower()
        if lowered in {name.lower() for name in table.primary_key()}:
            return True
        return table.vector is not None and lowered == table.vector.lower()

    def _group_aggregate_spec(self, expression, table: Table, qualifiers):
        name = expression.name.lower().split(".")[-1]
        if (
            name not in {"count", "sum", "avg", "min", "max"}
            or expression.filter is not None
            or expression.order_by
            or len(expression.args) != 1
        ):
            return None
        if expression.distinct and name != "count":
            return None
        argument = expression.args[0]
        if isinstance(argument, Star):
            if name != "count" or expression.distinct:
                return None
            return (
                ("count", False, "*"),
                {"name": name, "distinct": False, "column": None},
            )
        if isinstance(argument, Literal):
            if (
                name != "count"
                or expression.distinct
                or isinstance(argument.value, bool)
                or argument.value != 1
            ):
                return None
            return (
                ("count", False, "*"),
                {"name": name, "distinct": False, "column": None},
            )
        if not isinstance(argument, ColumnRef):
            return None
        column = self._group_column_ref(argument, table, qualifiers)
        if column is None or self._group_index_excluded(table, column):
            return None
        distinct = bool(expression.distinct)
        return (
            (name, distinct, column.name.lower()),
            {"name": name, "distinct": distinct, "column": column},
        )

    def _scan_group_expression(
        self, expression, table: Table, qualifiers, allowed, specs
    ) -> bool:
        """Collect supported aggregates and check every bare column."""
        if expression is None:
            return True
        if isinstance(expression, (Literal, Param, VariableRef)):
            return True
        if isinstance(expression, ColumnRef):
            return expression.name.lower() in allowed
        if isinstance(expression, (Star, Window, SubqueryExpr, Exists)):
            return False
        if isinstance(expression, Function):
            name = expression.name.lower().split(".")[-1]
            if name in AGGREGATES:
                parsed = self._group_aggregate_spec(expression, table, qualifiers)
                if parsed is None:
                    return False
                key, spec = parsed
                specs.setdefault(key, spec)
                return True
            if expression.distinct or expression.filter is not None or expression.order_by:
                return False
            return all(
                self._scan_group_expression(
                    argument, table, qualifiers, allowed, specs
                )
                for argument in expression.args
            )
        if isinstance(expression, Binary):
            if not self._scan_group_expression(
                expression.left, table, qualifiers, allowed, specs
            ) or not self._scan_group_expression(
                expression.right, table, qualifiers, allowed, specs
            ):
                return False
            return expression.escape is None or self._scan_group_expression(
                expression.escape, table, qualifiers, allowed, specs
            )
        if isinstance(expression, Unary):
            return self._scan_group_expression(
                expression.operand, table, qualifiers, allowed, specs
            )
        if isinstance(expression, (Cast, Collate)):
            return self._scan_group_expression(
                expression.expression, table, qualifiers, allowed, specs
            )
        if isinstance(expression, (ListExpr, TupleExpr)):
            return all(
                self._scan_group_expression(
                    value, table, qualifiers, allowed, specs
                )
                for value in expression.values
            )
        if isinstance(expression, CaseExpr):
            if expression.operand is not None and not self._scan_group_expression(
                expression.operand, table, qualifiers, allowed, specs
            ):
                return False
            for when, then in expression.branches:
                if not self._scan_group_expression(
                    when, table, qualifiers, allowed, specs
                ) or not self._scan_group_expression(
                    then, table, qualifiers, allowed, specs
                ):
                    return False
            return expression.otherwise is None or self._scan_group_expression(
                expression.otherwise, table, qualifiers, allowed, specs
            )
        return False

    def _rewrite_group_expression(
        self, expression, spec_values, table: Table, qualifiers
    ):
        """Replace supported aggregate calls with precomputed group values."""
        if expression is None:
            return None
        if isinstance(expression, (Literal, Param, VariableRef, ColumnRef)):
            return expression
        if isinstance(expression, Function):
            name = expression.name.lower().split(".")[-1]
            if name in AGGREGATES:
                parsed = self._group_aggregate_spec(expression, table, qualifiers)
                if parsed is None:
                    return None
                key, _spec = parsed
                if key not in spec_values:
                    return None
                return Literal(spec_values[key])
            arguments = []
            for argument in expression.args:
                rewritten = self._rewrite_group_expression(
                    argument, spec_values, table, qualifiers
                )
                if rewritten is None:
                    return None
                arguments.append(rewritten)
            filter_expression = expression.filter
            if filter_expression is not None:
                filter_expression = self._rewrite_group_expression(
                    filter_expression, spec_values, table, qualifiers
                )
                if filter_expression is None:
                    return None
            return replace(
                expression, args=tuple(arguments), filter=filter_expression
            )
        if isinstance(expression, Binary):
            left = self._rewrite_group_expression(
                expression.left, spec_values, table, qualifiers
            )
            right = self._rewrite_group_expression(
                expression.right, spec_values, table, qualifiers
            )
            escape = expression.escape
            if escape is not None:
                escape = self._rewrite_group_expression(
                    escape, spec_values, table, qualifiers
                )
                if escape is None:
                    return None
            if left is None or right is None:
                return None
            return replace(expression, left=left, right=right, escape=escape)
        if isinstance(expression, Unary):
            operand = self._rewrite_group_expression(
                expression.operand, spec_values, table, qualifiers
            )
            if operand is None:
                return None
            return replace(expression, operand=operand)
        if isinstance(expression, (Cast, Collate)):
            inner = self._rewrite_group_expression(
                expression.expression, spec_values, table, qualifiers
            )
            if inner is None:
                return None
            return replace(expression, expression=inner)
        if isinstance(expression, (ListExpr, TupleExpr)):
            values = []
            for value in expression.values:
                rewritten = self._rewrite_group_expression(
                    value, spec_values, table, qualifiers
                )
                if rewritten is None:
                    return None
                values.append(rewritten)
            return replace(expression, values=tuple(values))
        if isinstance(expression, CaseExpr):
            operand = expression.operand
            if operand is not None:
                operand = self._rewrite_group_expression(
                    operand, spec_values, table, qualifiers
                )
                if operand is None:
                    return None
            branches = []
            for when, then in expression.branches:
                when = self._rewrite_group_expression(
                    when, spec_values, table, qualifiers
                )
                then = self._rewrite_group_expression(
                    then, spec_values, table, qualifiers
                )
                if when is None or then is None:
                    return None
                branches.append((when, then))
            otherwise = expression.otherwise
            if otherwise is not None:
                otherwise = self._rewrite_group_expression(
                    otherwise, spec_values, table, qualifiers
                )
                if otherwise is None:
                    return None
            return replace(
                expression,
                operand=operand,
                branches=tuple(branches),
                otherwise=otherwise,
            )
        return None

    def _fast_group_counts(
        self,
        statement,
        table: Table,
        db,
        plan,
        params,
        sources,
        local_ctes=None,
        max_rows: int | None = None,
    ) -> Result | None:
        """Aggregate one-column groups from the payload index.

        Covers filtered groups, ``sum``/``avg``/``min``/``max``, ``HAVING``,
        grouped ``ORDER BY`` and ``count(DISTINCT col)``. Unsupported shapes
        return ``None`` so the row path answers them.
        """
        if (
            statement.ctes
            or statement.set_ops
            or statement.group_by is None
            or len(statement.group_by) != 1
            or statement.distinct
            or statement.distinct_on
            or not hasattr(db, "count")
        ):
            return None
        index = getattr(db.store, "_payload_index", None)
        if index is None:
            return None
        if not table.prefix and self._store_has_separator(db.store):
            return None
        if statement.where is not None and plan.where is None:
            return None
        group_expressions = self._resolved_group_expressions(statement, sources)
        if not group_expressions or len(group_expressions) != 1:
            return None
        group_expression = group_expressions[0]
        qualifiers = {source.alias.lower() for source in sources}
        group_column = self._group_column_ref(
            group_expression, table, qualifiers
        )
        if group_column is None or self._group_index_excluded(table, group_column):
            return None
        if group_column.data_type.lower() in _INDEX_FLOAT_TYPES:
            return None
        group_refs = {group_column.name.lower()}
        for source in sources:
            group_refs.add(
                f"{source.alias.lower()}.{group_column.name.lower()}"
            )
        specs_by_key: dict[tuple, dict] = {}
        alias_names = {
            item.alias.lower()
            for item in statement.items
            if item.alias is not None
        }
        for item in statement.items:
            if not self._scan_group_expression(
                item.expression, table, qualifiers, group_refs, specs_by_key
            ):
                return None
        if statement.having is not None and not self._scan_group_expression(
            statement.having,
            table,
            qualifiers,
            group_refs | alias_names,
            specs_by_key,
        ):
            return None
        for item in statement.order:
            if not self._scan_group_expression(
                item.expression,
                table,
                qualifiers,
                group_refs | alias_names,
                specs_by_key,
            ):
                return None
        specs = list(specs_by_key.items())
        for _key, spec in specs:
            column = spec["column"]
            if (
                column is not None
                and spec["name"] in {"sum", "avg", "min", "max"}
                and column.data_type.lower() in _INDEX_FLOAT_TYPES
            ):
                return None
        if statement.where is None:
            scope = None
        else:
            _conservative, exact = db.store.payload_plan(plan.where)
            if exact is None:
                return None
            scope = exact
        if table.prefix:
            if scope is None:
                scope = self._table_index_keys(table, index)
            else:
                scope = {
                    key for key in scope if key.startswith(table.prefix)
                }
        need_key_map = any(
            not (
                spec["name"] == "count"
                and (
                    spec["column"] is None
                    or spec["column"].name.lower()
                    == group_column.name.lower()
                )
            )
            for _key, spec in specs
        )
        field = group_column.name
        values_map = index._values.get(field, {})
        exists = index._exists.get(field, set())
        groups = []
        gid_by_key = {}
        key_to_gid = {} if need_key_map else None
        for canonical, posting in values_map.items():
            selected = posting if scope is None else posting & scope
            if not selected:
                continue
            valid, raw = self._group_index_value(canonical)
            if not valid:
                return None
            gkey = self._value_key(raw)
            gid = gid_by_key.get(gkey)
            first = min(selected)
            count_here = len(selected)
            if gid is None:
                gid = len(groups)
                gid_by_key[gkey] = gid
                groups.append(
                    [first, raw, count_here, 0 if raw is None else count_here]
                )
            else:
                state = groups[gid]
                state[2] += count_here
                if raw is not None:
                    state[3] += count_here
                if first < state[0]:
                    state[0] = first
                    state[1] = raw
            if key_to_gid is not None:
                for key in selected:
                    key_to_gid[key] = gid
        scope_keys = index._keys if scope is None else scope
        absent = scope_keys - exists
        if absent:
            first = min(absent)
            gkey = self._value_key(None)
            gid = gid_by_key.get(gkey)
            if gid is None:
                gid = len(groups)
                gid_by_key[gkey] = gid
                groups.append([first, None, len(absent), 0])
            else:
                state = groups[gid]
                state[2] += len(absent)
                if first < state[0]:
                    state[0] = first
                    state[1] = None
            if key_to_gid is not None:
                for key in absent:
                    key_to_gid[key] = gid
        ngroups = len(groups)
        spec_arrays = {}
        pending_by_field = {}
        pending_state = {}
        for spec_index, (spec_key, spec) in enumerate(specs):
            name = spec["name"]
            column = spec["column"]
            distinct = spec["distinct"]
            if name == "count" and column is None:
                spec_arrays[spec_key] = [state[2] for state in groups]
                continue
            if (
                name == "count"
                and column is not None
                and column.name.lower() == group_column.name.lower()
            ):
                if distinct:
                    spec_arrays[spec_key] = [
                        1 if state[1] is not None else 0 for state in groups
                    ]
                else:
                    spec_arrays[spec_key] = [state[3] for state in groups]
                continue
            if name == "count":
                pending_by_field.setdefault(column.name, []).append(spec_index)
                pending_state[spec_index] = [None] * ngroups if distinct else [0] * ngroups
            elif name == "sum":
                pending_by_field.setdefault(column.name, []).append(spec_index)
                pending_state[spec_index] = [None] * ngroups
            elif name == "avg":
                pending_by_field.setdefault(column.name, []).append(spec_index)
                pending_state[spec_index] = ([0] * ngroups, [0] * ngroups)
            else:
                pending_by_field.setdefault(column.name, []).append(spec_index)
                pending_state[spec_index] = [None] * ngroups
        for field_name, spec_indices in pending_by_field.items():
            has_minmax = any(
                specs[index][1]["name"] in {"min", "max"}
                for index in spec_indices
            )
            has_distinct = any(
                specs[index][1]["name"] == "count"
                and specs[index][1]["distinct"]
                for index in spec_indices
            )
            has_number = any(
                specs[index][1]["name"] in {"sum", "avg"}
                for index in spec_indices
            )
            seen_classes = set()
            field_values = index._values.get(field_name, {})
            for canonical, posting in field_values.items():
                valid, raw = self._group_index_value(canonical)
                if not valid:
                    return None
                if raw is None:
                    continue
                if has_number and (
                    isinstance(raw, bool) or not isinstance(raw, int)
                ):
                    return None
                if has_minmax:
                    if isinstance(raw, str):
                        seen_classes.add("string")
                    elif isinstance(raw, (int, float, bool)):
                        seen_classes.add("number")
                    else:
                        return None
                    if len(seen_classes) > 1 and self.dialect.name == "postgres":
                        return None
                counts = {}
                mins = {} if has_minmax else None
                for key in posting:
                    gid = key_to_gid.get(key)
                    if gid is None:
                        continue
                    counts[gid] = counts.get(gid, 0) + 1
                    if mins is not None:
                        previous = mins.get(gid)
                        if previous is None or key < previous:
                            mins[gid] = key
                if not counts:
                    continue
                distinct_key = self._value_key(raw) if has_distinct else None
                sort_key = self._sort_key(raw, False, False) if has_minmax else None
                for gid, count in counts.items():
                    for spec_index in spec_indices:
                        spec = specs[spec_index][1]
                        name = spec["name"]
                        if name == "count":
                            if spec["distinct"]:
                                seen = pending_state[spec_index][gid]
                                if seen is None:
                                    seen = set()
                                    pending_state[spec_index][gid] = seen
                                seen.add(distinct_key)
                            else:
                                pending_state[spec_index][gid] += count
                        elif name == "sum":
                            value = raw * count
                            current = pending_state[spec_index][gid]
                            pending_state[spec_index][gid] = (
                                value if current is None else current + value
                            )
                        elif name == "avg":
                            avg_totals, avg_counts = pending_state[spec_index]
                            avg_totals[gid] += raw * count
                            avg_counts[gid] += count
                        else:
                            current = pending_state[spec_index][gid]
                            first_key = mins[gid]
                            if current is None:
                                pending_state[spec_index][gid] = (
                                    sort_key,
                                    first_key,
                                    raw,
                                )
                            else:
                                current_key, current_first, _current_raw = current
                                if name == "min":
                                    better = sort_key < current_key
                                else:
                                    better = sort_key > current_key
                                if (
                                    sort_key == current_key
                                    and first_key < current_first
                                ):
                                    better = True
                                if better:
                                    pending_state[spec_index][gid] = (
                                        sort_key,
                                        first_key,
                                        raw,
                                    )
        for spec_index, (spec_key, spec) in enumerate(specs):
            if spec_key in spec_arrays:
                continue
            state = pending_state[spec_index]
            name = spec["name"]
            if name == "count":
                if spec["distinct"]:
                    spec_arrays[spec_key] = [
                        len(seen) if seen is not None else 0 for seen in state
                    ]
                else:
                    spec_arrays[spec_key] = state
            elif name == "sum":
                spec_arrays[spec_key] = state
            elif name == "avg":
                totals, counts = state
                spec_arrays[spec_key] = [
                    self._average_result(float(total), count, True)
                    if count
                    else None
                    for total, count in zip(totals, counts)
                ]
            else:
                spec_arrays[spec_key] = [
                    item[2] if item is not None else None for item in state
                ]
        if statement.having is None and not statement.order:
            direct = []
            for item in statement.items:
                expression = item.expression
                if isinstance(expression, ColumnRef):
                    direct.append(("group", None))
                elif isinstance(expression, Function):
                    parsed = self._group_aggregate_spec(
                        expression, table, qualifiers
                    )
                    if parsed is None or parsed[0] not in spec_arrays:
                        direct = None
                        break
                    direct.append(("value", parsed[0]))
                else:
                    direct = None
                    break
            if direct is not None:
                ordered_groups = sorted(
                    enumerate(groups), key=lambda pair: pair[1][0]
                )
                offset = (
                    self._limit_value(statement.offset, params, "OFFSET")
                    if statement.offset is not None
                    else 0
                )
                limit = (
                    self._limit_value(statement.limit, params, "LIMIT")
                    if statement.limit is not None
                    else None
                )
                ordered_groups = ordered_groups[offset or 0 :]
                if limit is not None:
                    ordered_groups = ordered_groups[:limit]
                if max_rows is not None:
                    ordered_groups = ordered_groups[:max_rows]
                output = []
                for gid, state in ordered_groups:
                    row = []
                    for kind, spec_key in direct:
                        if kind == "group":
                            row.append(state[1])
                        else:
                            row.append(spec_arrays[spec_key][gid])
                    output.append(tuple(row))
                columns = self._projection_columns(
                    statement, sources, local_ctes
                )
                self._apply_result_oids(columns, output)
                return Result(tuple(columns), tuple(output), f"SELECT {len(output)}")
        records = []
        for gid, state in enumerate(groups):
            group_value = state[1]
            row = {group_column.name: group_value, group_column.name.lower(): group_value}
            for source in sources:
                row[
                    _QUALIFIED_PREFIX
                    + f"{source.alias.lower()}.{group_column.name.lower()}"
                ] = group_value
            spec_values = {
                spec_key: arrays[gid] for spec_key, arrays in spec_arrays.items()
            }
            aliases = {}
            projected = []
            for item in statement.items:
                rewritten = self._rewrite_group_expression(
                    item.expression, spec_values, table, qualifiers
                )
                if rewritten is None:
                    return None
                raw_value = self._eval(rewritten, row, params, aliases={})
                if item.alias is not None:
                    aliases[item.alias] = raw_value
                projected.append(_result_value(raw_value))
            if statement.having is not None:
                rewritten = self._rewrite_group_expression(
                    statement.having, spec_values, table, qualifiers
                )
                if rewritten is None:
                    return None
                if not self._truth(self._eval(rewritten, row, params, aliases)):
                    continue
            records.append((state[0], gid, row, aliases, spec_values, projected))
        records.sort(key=lambda record: record[0])
        for item in reversed(statement.order):
            target = self._positional_expression(
                item.expression, statement, sources, "ORDER BY"
            )
            nulls_first = self._order_nulls_first(item)
            decorated = []
            for record in records:
                rewritten = self._rewrite_group_expression(
                    target, record[4], table, qualifiers
                )
                if rewritten is None:
                    return None
                value = self._eval(rewritten, record[2], params, record[3])
                decorated.append(
                    (
                        self._sort_key(value, nulls_first, item.descending),
                        record,
                    )
                )
            decorated.sort(key=lambda pair: pair[0], reverse=item.descending)
            records = [pair[1] for pair in decorated]
        offset = (
            self._limit_value(statement.offset, params, "OFFSET")
            if statement.offset is not None
            else 0
        )
        limit = (
            self._limit_value(statement.limit, params, "LIMIT")
            if statement.limit is not None
            else None
        )
        if offset:
            records = records[offset:]
        if limit is not None:
            records = records[:limit]
        if max_rows is not None:
            records = records[:max_rows]
        output = [record[5] for record in records]
        columns = self._projection_columns(statement, sources, local_ctes)
        self._apply_result_oids(columns, output)
        return Result(tuple(columns), tuple(output), f"SELECT {len(output)}")

    def _group_value(self, encoded):
        """Turn a canonical index value back into the SQL value."""
        if not encoded:
            return None
        kind = encoded[0]
        if kind == "null":
            return None
        return encoded[1]

    def _column_filter_mask(self, spec, columns):
        """Turn a pushed payload filter into an id mask, or None.

        The mask is built from column views, so every operator here has to be
        one the views represent exactly: equality and membership on one kind of
        scalar, and ordered comparisons on numbers. Anything else returns None
        and the caller runs the row path.
        """
        if not isinstance(spec, dict) or len(spec) != 1:
            return None
        ((field, condition),) = spec.items()
        if field in ("$and", "$or"):
            if not isinstance(condition, (list, tuple)) or not condition:
                return None
            masks = []
            for child in condition:
                mask = self._column_filter_mask(child, columns)
                if mask is None:
                    return None
                masks.append(mask)
            combined = masks[0]
            for mask in masks[1:]:
                combined = (
                    combined & mask if field == "$and" else combined | mask
                )
            return combined
        if not isinstance(field, str) or field.startswith("$"):
            return None
        name = _bare_name(field)
        if not isinstance(condition, dict):
            return self._column_compare(columns, name, "$eq", condition)
        mask = None
        for operator, value in condition.items():
            part = self._column_compare(columns, name, operator, value)
            if part is None:
                return None
            mask = part if mask is None else mask & part
        return mask

    def _column_compare(self, columns, field, operator, value):
        """Compare one column view against a literal, or return None."""
        if operator in ("$in", "$nin"):
            if not isinstance(value, (list, tuple)) or not value:
                return None
            if any(
                item is not None
                and (isinstance(item, bool) or not isinstance(item, (int, float, str)))
                for item in value
            ):
                return None
            wanted = [item for item in value if item is not None]
            if not wanted:
                return None
            if all(isinstance(item, str) for item in wanted):
                coded = columns.coded(field)
                if coded is None:
                    return None
                codes, uniques = coded
                positions = {item: index for index, item in enumerate(uniques)}
                keep = [
                    positions[item] for item in wanted if item in positions
                ]
                inside = np.isin(codes, keep) if keep else np.zeros(
                    codes.shape, dtype=bool
                )
                return inside if operator == "$in" else ~inside
            if any(isinstance(item, str) for item in wanted):
                return None
            numeric = columns.numeric(field)
            if numeric is None:
                return None
            data = numeric[0]
            inside = np.isin(data, np.asarray(wanted, dtype=np.float64))
            return inside if operator == "$in" else ~inside
        if value is None:
            if operator != "$ne":
                return None
            numeric = columns.numeric(field)
            if numeric is not None:
                return ~np.isnan(numeric[0])
            coded = columns.coded(field)
            if coded is None:
                return None
            return coded[0] >= 0
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            return None
        if isinstance(value, str):
            coded = columns.coded(field)
            if coded is None:
                return None
            codes, uniques = coded
            present = codes >= 0
            position = uniques.index(value) if value in uniques else -1
            if operator == "$eq":
                return codes == position if position >= 0 else ~present
            if operator == "$ne":
                return present if position < 0 else present & (codes != position)
            return None
        numeric = columns.numeric(field)
        if numeric is None:
            return None
        data = numeric[0]
        present = ~np.isnan(data)
        if operator == "$eq":
            return present & (data == value)
        if operator == "$ne":
            return present & (data != value)
        if operator == "$gt":
            return data > value
        if operator == "$gte":
            return data >= value
        if operator == "$lt":
            return data < value
        if operator == "$lte":
            return data <= value
        return None

    # ------------------------------------------------------------------
    # column-view join aggregate
    # ------------------------------------------------------------------

    def _join_side_of(self, reference, left_side, right_side):
        """Return ``("left"|"right", bare name)`` for a join column, or None."""
        name = reference.name.lower()
        if "." in name:
            qualifier, _, bare = name.partition(".")
            if qualifier == left_side[0]:
                return ("left", bare)
            if qualifier == right_side[0]:
                return ("right", bare)
            return None
        in_left = any(
            column.name.lower() == name for column in left_side[1].columns
        )
        in_right = any(
            column.name.lower() == name for column in right_side[1].columns
        )
        if in_left == in_right:
            return None
        return ("left", name) if in_left else ("right", name)

    def _join_column_coded(self, name, table, view):
        """Return ``(codes, uniques)`` for a join column, keys included.

        One store holds every table, so a payload view answers for a field name
        across the whole store and a same-named column of another table would
        leak in. A single-column primary key is read from the storage key,
        which is what the row builder uses for that column.
        """
        if [column.lower() for column in table.primary_key()] == [name]:
            try:
                column = table.column(name)
            except KeyError:
                return None
            integer = self._numeric_type(column.data_type)
            return view.key_coded(table.prefix, integer=bool(integer))
        return view.coded(name)

    @staticmethod
    def _join_conjuncts(expression):
        """Split an AND tree into its conjuncts."""
        if isinstance(expression, Binary) and expression.op == "AND":
            return Engine._join_conjuncts(
                expression.left
            ) + Engine._join_conjuncts(expression.right)
        return [expression]

    def _join_expression_sides(self, expression, left_side, right_side):
        """Return the set of sides an expression reads, or None."""
        sides = set()
        stack = [expression]
        while stack:
            node = stack.pop()
            if isinstance(node, ColumnRef):
                side = self._join_side_of(node, left_side, right_side)
                if side is None:
                    return None
                sides.add(side[0])
            elif isinstance(node, Binary):
                stack.append(node.left)
                stack.append(node.right)
            elif isinstance(node, (Literal, Param)):
                continue
            else:
                return None
        return sides

    def _join_strip_qualifiers(self, expression, left_side, right_side):
        """Rebuild an expression with bare column names, or return None."""
        if isinstance(expression, ColumnRef):
            side = self._join_side_of(expression, left_side, right_side)
            if side is None:
                return None
            return ColumnRef(side[1])
        if isinstance(expression, Binary):
            left = self._join_strip_qualifiers(
                expression.left, left_side, right_side
            )
            right = self._join_strip_qualifiers(
                expression.right, left_side, right_side
            )
            if left is None or right is None:
                return None
            return Binary(expression.op, left, right)
        if isinstance(expression, (Literal, Param)):
            return expression
        return None

    def _join_where_specs(self, where, left_side, right_side, params):
        """Split a join's WHERE into one pushed spec per side.

        Returns ``(ok, left_spec, right_spec)``. A conjunct that reads both
        sides, or that the payload filter cannot represent, reports not ok and
        the row path answers.
        """
        if where is None:
            return True, None, None
        left_specs: list = []
        right_specs: list = []
        for conjunct in self._join_conjuncts(where):
            sides = self._join_expression_sides(
                conjunct, left_side, right_side
            )
            if sides is None or len(sides) != 1:
                return False, None, None
            side = sides.pop()
            table = left_side[1] if side == "left" else right_side[1]
            bare = self._join_strip_qualifiers(
                conjunct, left_side, right_side
            )
            if bare is None:
                return False, None, None
            spec = to_json_filter(
                bare, table, params, self.adapter, allow_range=True
            )
            if spec is None:
                return False, None, None
            (left_specs if side == "left" else right_specs).append(spec)
        left_spec = (
            {"$and": left_specs}
            if len(left_specs) > 1
            else (left_specs[0] if left_specs else None)
        )
        right_spec = (
            {"$and": right_specs}
            if len(right_specs) > 1
            else (right_specs[0] if right_specs else None)
        )
        return True, left_spec, right_spec

    def _join_column_present(
        self, argument, ids, match, left_side, right_side
    ):
        """Return a per-matched-row non-null mask for ``count(col)``."""
        if not isinstance(argument, ColumnRef):
            return None
        side = self._join_side_of(argument, left_side, right_side)
        if side is None:
            return None
        table, view = (
            (left_side[1], left_side[2])
            if side[0] == "left"
            else (right_side[1], right_side[2])
        )
        index = ids if side[0] == "left" else match
        numeric = view.numeric(side[1])
        if numeric is not None:
            return ~np.isnan(numeric[0][index])
        coded = self._join_column_coded(side[1], table, view)
        if coded is None:
            return None
        return coded[0][index] >= 0

    def _join_column_values(
        self, expression, ids, match, left_side, right_side
    ):
        """Return ``(values, all_int)`` over matched rows, or None.

        ``ids`` are left store ids and ``match`` is the right store id each
        left row joins to, so a column reads from whichever side owns it.
        """
        if isinstance(expression, ColumnRef):
            side = self._join_side_of(expression, left_side, right_side)
            if side is None:
                return None
            view = left_side[2] if side[0] == "left" else right_side[2]
            numeric = view.numeric(side[1])
            if numeric is None:
                return None
            data, all_int = numeric
            return data[ids if side[0] == "left" else match], all_int
        if isinstance(expression, Literal):
            value = expression.value
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return None
            return np.full(ids.size, float(value)), isinstance(value, int)
        if isinstance(expression, Binary) and expression.op in ("+", "-", "*"):
            left = self._join_column_values(
                expression.left, ids, match, left_side, right_side
            )
            right = self._join_column_values(
                expression.right, ids, match, left_side, right_side
            )
            if left is None or right is None:
                return None
            (left_values, left_int), (right_values, right_int) = left, right
            if expression.op == "+":
                values = left_values + right_values
            elif expression.op == "-":
                values = left_values - right_values
            else:
                values = left_values * right_values
            return values, left_int and right_int
        return None

    def _column_join_aggregate(
        self, statement, join, local_ctes, params
    ) -> Result | None:
        """Answer a two-table equi-join aggregate from payload columns.

        The row path builds a dict per candidate, merges it with its match, and
        evaluates every aggregate expression per row. When both sides are
        declared tables in one store and the right side is unique on the join
        key, the same answer is a mask, a match array, and a few reductions.
        Every part of the shape has to be representable exactly; anything else
        returns None and the row path answers.
        """
        if (
            statement.ctes
            or statement.set_ops
            or statement.distinct
            or statement.distinct_on
            or statement.having is not None
            or join.kind != "inner"
            or join.using
            or not isinstance(join.left, TableRef)
            or not isinstance(join.right, TableRef)
        ):
            return None
        if any(
            window
            for item in statement.items
            for window in _iter_windows(item.expression)
        ):
            return None
        for reference in (join.left, join.right):
            if (
                reference.name.lower() in local_ctes
                or self._is_virtual(reference.name)
                or self.catalog.has_view(reference.name)
            ):
                return None
        try:
            left_table = self._table(join.left.name)
            right_table = self._table(join.right.name)
        except SQLError:
            return None
        left_db = left_table.db or self.db
        right_db = right_table.db or self.db
        if left_db is not right_db:
            return None
        left_store = getattr(left_db, "store", None)
        right_store = getattr(right_db, "store", None)
        if left_store is None or right_store is None:
            return None
        left_view = left_store.payload_columns()
        right_view = right_store.payload_columns()
        if (
            left_view is None
            or right_view is None
            or left_view.over_budget
            or right_view.over_budget
        ):
            return None
        left_alias = (join.left.alias or _bare_name(join.left.name)).lower()
        right_alias = (join.right.alias or _bare_name(join.right.name)).lower()
        if left_alias == right_alias:
            return None
        left_side = (left_alias, left_table, left_view)
        right_side = (right_alias, right_table, right_view)
        condition = join.condition
        if (
            not isinstance(condition, Binary)
            or condition.op != "="
            or not isinstance(condition.left, ColumnRef)
            or not isinstance(condition.right, ColumnRef)
        ):
            return None
        first = self._join_side_of(condition.left, left_side, right_side)
        second = self._join_side_of(condition.right, left_side, right_side)
        if first is None or second is None or first[0] == second[0]:
            return None
        left_key_name = first[1] if first[0] == "left" else second[1]
        right_key_name = second[1] if second[0] == "right" else first[1]
        sources = self._table_sources(
            left_table, left_alias
        ) + self._table_sources(right_table, right_alias)
        if statement.group_by:
            group_expressions = self._resolved_group_expressions(
                statement, sources
            )
            if not group_expressions:
                return None
        else:
            group_expressions = ()
        group_sides = []
        for expression in group_expressions:
            if not isinstance(expression, ColumnRef):
                return None
            side = self._join_side_of(expression, left_side, right_side)
            if side is None:
                return None
            group_sides.append(side)
        group_names = [name for _, name in group_sides]
        if len(set(group_names)) != len(group_names):
            return None
        if self.dialect.name == "mysql":
            for side, name in group_sides:
                table = left_table if side == "left" else right_table
                try:
                    column = table.column(name)
                except KeyError:
                    return None
                if _oid_for_type(column.data_type) in (OID_TEXT, OID_JSON):
                    return None
        select_values = {
            item.alias.lower(): index
            for index, item in enumerate(statement.items)
            if item.alias is not None
        }
        order = []
        for item in statement.order or ():
            target = self._positional_expression(
                item.expression, statement, sources, "ORDER BY"
            )
            index = None
            if isinstance(target, ColumnRef):
                index = select_values.get(target.name.lower())
            if index is None:
                for position, select_item in enumerate(statement.items):
                    if select_item.expression == target:
                        index = position
                        break
            if index is None:
                return None
            order.append((index, item))
        specs = []
        for item in statement.items:
            expression = item.expression
            if isinstance(expression, ColumnRef):
                side = self._join_side_of(expression, left_side, right_side)
                if side is None or side not in group_sides:
                    return None
                specs.append(("group", group_sides.index(side)))
                continue
            if (
                not isinstance(expression, Function)
                or expression.name.lower() not in AGGREGATES
                or expression.distinct
                or expression.filter is not None
                or expression.order_by
                or len(expression.args) != 1
            ):
                return None
            name = expression.name.lower()
            if name not in ("count", "sum", "avg", "min", "max"):
                return None
            argument = expression.args[0]
            if isinstance(argument, Star):
                if name != "count":
                    return None
                specs.append(("aggregate", name, None))
                continue
            if isinstance(argument, Literal):
                if name != "count" or argument.value != 1:
                    return None
                specs.append(("aggregate", name, None))
                continue
            specs.append(("aggregate", name, argument))
        if not any(spec[0] == "aggregate" for spec in specs):
            return None
        ok, left_spec, right_spec = self._join_where_specs(
            statement.where, left_side, right_side, params
        )
        if not ok:
            return None
        left_key = self._join_column_coded(
            left_key_name, left_table, left_view
        )
        right_key = self._join_column_coded(
            right_key_name, right_table, right_view
        )
        if left_key is None or right_key is None:
            return None
        left_codes, left_uniques = left_key
        right_codes, right_uniques = right_key
        left_mask = left_view.table_mask(left_table.prefix)
        if left_spec is not None:
            filtered = self._column_filter_mask(left_spec, left_view)
            if filtered is None:
                return None
            left_mask = left_mask & filtered
        right_mask = right_view.table_mask(right_table.prefix)
        if right_spec is not None:
            filtered = self._column_filter_mask(right_spec, right_view)
            if filtered is None:
                return None
            right_mask = right_mask & filtered
        right_ids = np.flatnonzero(right_mask)
        right_ids = right_ids[right_codes[right_ids] >= 0]
        right_selected = right_codes[right_ids]
        if (
            right_selected.size
            and np.unique(right_selected).size != right_selected.size
        ):
            # A duplicate join key fans out and changes the row count.
            return None
        left_code_of = {
            value: code for code, value in enumerate(left_uniques)
        }
        translate = np.full(len(right_uniques), -1, dtype=np.int64)
        for code, value in enumerate(right_uniques):
            mapped = left_code_of.get(value)
            if mapped is not None:
                translate[code] = mapped
        row_for_left_code = np.full(len(left_uniques), -1, dtype=np.int64)
        if right_ids.size:
            mapped = translate[right_codes[right_ids]]
            hit = mapped >= 0
            row_for_left_code[mapped[hit]] = right_ids[hit]
        left_ids = np.flatnonzero(left_mask)
        left_selected = left_codes[left_ids]
        matched = np.full(left_selected.size, -1, dtype=np.int64)
        present = left_selected >= 0
        if present.any():
            matched[present] = row_for_left_code[left_selected[present]]
        keep = matched >= 0
        ids = left_ids[keep]
        match = matched[keep]
        group_ids = np.zeros(ids.size, dtype=np.int64)
        group_uniques = []
        group_count = 1
        for side, name in group_sides:
            if side == "left":
                coded = self._join_column_coded(
                    name, left_table, left_view
                )
                index = ids
            else:
                coded = self._join_column_coded(
                    name, right_table, right_view
                )
                index = match
            if coded is None:
                return None
            codes, uniques = coded
            group_ids = group_ids * (len(uniques) + 1) + (
                codes[index].astype(np.int64) + 1
            )
            group_uniques.append(uniques)
            group_count *= len(uniques) + 1
            if group_count > _MAX_COLUMN_GROUPS:
                return None
        counts = (
            np.bincount(group_ids, minlength=group_count)
            if ids.size
            else np.zeros(group_count, dtype=np.int64)
        )
        computed = []
        for spec in specs:
            if spec[0] == "group":
                computed.append(None)
                continue
            name, argument = spec[1], spec[2]
            if argument is None:
                computed.append(counts)
                continue
            if name == "count":
                present = self._join_column_present(
                    argument, ids, match, left_side, right_side
                )
                if present is None:
                    return None
                computed.append(
                    np.bincount(
                        group_ids[present], minlength=group_count
                    )
                )
                continue
            values = self._join_column_values(
                argument, ids, match, left_side, right_side
            )
            if values is None:
                return None
            data, all_int = values
            valid = ~np.isnan(data)
            if not valid.any():
                computed.append(
                    (
                        np.zeros(group_count),
                        np.zeros(group_count, dtype=np.int64),
                        all_int,
                    )
                )
                continue
            if name in ("sum", "avg"):
                totals = np.bincount(
                    group_ids[valid],
                    weights=data[valid],
                    minlength=group_count,
                )
                seen = np.bincount(
                    group_ids[valid], minlength=group_count
                )
                computed.append((totals, seen, all_int))
                continue
            limit = np.inf if name == "min" else -np.inf
            extremes = np.full(group_count, limit, dtype=np.float64)
            ufunc = np.minimum if name == "min" else np.maximum
            ufunc.at(extremes, group_ids[valid], data[valid])
            seen = np.bincount(group_ids[valid], minlength=group_count)
            computed.append((extremes, seen, all_int))
        if order:
            rank_keys = [gid for gid in range(group_count) if counts[gid]]
        else:
            ranks = left_view.key_ranks()
            first_seen = np.full(
                group_count, np.iinfo(np.int64).max, dtype=np.int64
            )
            if ids.size:
                np.minimum.at(first_seen, group_ids, ranks[ids])
            rank_keys = [
                int(gid)
                for gid in np.argsort(first_seen, kind="stable")
                if counts[gid]
            ]
        if not group_names:
            rank_keys = [0]
        return self._column_group_result(
            statement,
            specs,
            computed,
            group_uniques,
            counts,
            rank_keys,
            order,
            params,
            sources,
            local_ctes,
        )

    def _column_group_aggregate(
        self, statement, table: Table, db, plan, params, sources, local_ctes
    ) -> Result | None:
        """Answer a grouped aggregate from payload columns instead of rows.

        The row path reads a payload dict, coerces a number, and takes an
        interpreter step per row, which is most of a scan over a table whose
        payloads already sit in memory. One table, a GROUP BY over plain
        columns, and count/sum/avg/min/max over one column are a mask plus a
        few array reductions. Every part of the shape has to be representable
        exactly; otherwise this returns None and the row path answers.
        """
        if (
            statement.ctes
            or statement.set_ops
            or statement.distinct
            or statement.distinct_on
            or statement.having is not None
        ):
            return None
        store = getattr(db, "store", None)
        if store is None or not hasattr(store, "payload_columns"):
            return None
        if any(
            window
            for item in statement.items
            for window in _iter_windows(item.expression)
        ):
            return None
        grouped = bool(statement.group_by)
        if grouped:
            group_expressions = self._resolved_group_expressions(
                statement, sources
            )
            if not group_expressions or not all(
                isinstance(expression, ColumnRef)
                for expression in group_expressions
            ):
                return None
        else:
            group_expressions = ()
        group_names = [
            expression.name.lower() for expression in group_expressions
        ]
        if len(set(group_names)) != len(group_names):
            return None
        if self.dialect.name == "mysql" and any(
            _oid_for_type(table.column(name).data_type) in (OID_TEXT, OID_JSON)
            for name in group_names
        ):
            return None
        specs = []
        for item in statement.items:
            expression = item.expression
            if (
                isinstance(expression, ColumnRef)
                and expression.name.lower() in group_names
            ):
                specs.append(("group", group_names.index(expression.name.lower())))
                continue
            if (
                not isinstance(expression, Function)
                or expression.name.lower() not in AGGREGATES
                or expression.distinct
                or expression.filter is not None
                or expression.order_by
                or len(expression.args) != 1
            ):
                return None
            name = expression.name.lower()
            if name not in ("count", "sum", "avg", "min", "max"):
                return None
            argument = expression.args[0]
            if isinstance(argument, Star):
                if name != "count":
                    return None
                specs.append(("aggregate", name, None))
                continue
            if isinstance(argument, Literal):
                if name != "count" or argument.value != 1:
                    return None
                specs.append(("aggregate", name, None))
                continue
            if not isinstance(argument, ColumnRef):
                return None
            try:
                column = table.column(argument.name)
            except KeyError:
                return None
            if name != "count" and not self._numeric_type(column.data_type):
                return None
            specs.append(("aggregate", name, column.name))
        select_values = {
            item.alias.lower(): index
            for index, item in enumerate(statement.items)
            if item.alias is not None
        }
        for index, item in enumerate(statement.items):
            if isinstance(item.expression, ColumnRef):
                select_values.setdefault(item.expression.name.lower(), index)
        order = []
        for item in statement.order:
            target = self._positional_expression(
                item.expression, statement, sources, "ORDER BY"
            )
            index = None
            if isinstance(target, ColumnRef):
                index = select_values.get(target.name.lower())
            if index is None:
                for position, select_item in enumerate(statement.items):
                    if select_item.expression == target:
                        index = position
                        break
            if index is None:
                return None
            order.append((index, item))
        if statement.where is not None:
            if plan.where is None:
                return None
            filter_spec = plan.where
        else:
            filter_spec = None
        columns = store.payload_columns()
        if columns is None or columns.over_budget:
            return None
        numeric_fields = [
            spec[2].lower()
            for spec in specs
            if spec[0] == "aggregate"
            and spec[2] is not None
            and spec[1] in ("sum", "avg", "min", "max")
        ]
        coded_fields = list(group_names)
        if filter_spec is not None:
            numeric_filter, coded_filter = _column_filter_roles(filter_spec)
            numeric_fields.extend(numeric_filter)
            coded_fields.extend(coded_filter)
        columns.ensure(numeric_fields, coded_fields)
        mask = columns.table_mask(table.prefix)
        if filter_spec is not None:
            filtered = self._column_filter_mask(filter_spec, columns)
            if filtered is None:
                return None
            mask = mask & filtered
        ids = np.flatnonzero(mask)
        group_ids = np.zeros(ids.size, dtype=np.int64)
        group_uniques = []
        group_count = 1
        for name in group_names:
            coded = columns.coded(name)
            if coded is None:
                return None
            codes, uniques = coded
            group_ids = group_ids * (len(uniques) + 1) + (
                codes[ids].astype(np.int64) + 1
            )
            group_uniques.append(uniques)
            group_count *= len(uniques) + 1
        if group_count > _MAX_COLUMN_GROUPS:
            return None
        counts = np.bincount(group_ids, minlength=group_count)
        computed = []
        for spec in specs:
            if spec[0] == "group":
                computed.append(None)
                continue
            name, field = spec[1], spec[2]
            if name == "count" and field is None:
                computed.append(counts)
                continue
            if name == "count":
                numeric = columns.numeric(field)
                if numeric is not None:
                    present = ~np.isnan(numeric[0])
                else:
                    coded = columns.coded(field)
                    if coded is None:
                        return None
                    present = coded[0] >= 0
                computed.append(
                    np.bincount(group_ids[present[ids]], minlength=group_count)
                )
                continue
            numeric = columns.numeric(field)
            if numeric is None:
                return None
            data, all_int = numeric
            values = data[ids]
            valid = ~np.isnan(values)
            if name in ("sum", "avg"):
                totals = np.bincount(
                    group_ids[valid], weights=values[valid], minlength=group_count
                )
                present = np.bincount(group_ids[valid], minlength=group_count)
                computed.append((totals, present, all_int))
                continue
            limit = np.inf if name == "min" else -np.inf
            extremes = np.full(group_count, limit, dtype=np.float64)
            ufunc = np.minimum if name == "min" else np.maximum
            ufunc.at(extremes, group_ids[valid], values[valid])
            present = np.bincount(group_ids[valid], minlength=group_count)
            computed.append((extremes, present, all_int))
        if order:
            rank_keys = [gid for gid in range(group_count) if counts[gid]]
        else:
            ranks = columns.key_ranks()
            first_seen = np.full(group_count, np.iinfo(np.int64).max, dtype=np.int64)
            if ids.size:
                np.minimum.at(first_seen, group_ids, ranks[ids])
            rank_keys = [
                int(gid)
                for gid in np.argsort(first_seen, kind="stable")
                if counts[gid]
            ]
        if not group_names:
            # An ungrouped aggregate answers one row even when nothing matched.
            rank_keys = [0]
        return self._column_group_result(
            statement,
            specs,
            computed,
            group_uniques,
            counts,
            rank_keys,
            order,
            params,
            sources,
            local_ctes,
        )

    def _column_group_result(
        self,
        statement,
        specs,
        computed,
        group_uniques,
        counts,
        rank_keys,
        order,
        params,
        sources,
        local_ctes,
    ) -> Result:
        """Decode reduced group arrays into result rows.

        The grouped reductions answer per-group arrays; this is the one place
        that turns a group id back into the group key values and an aggregate
        entry back into the scalar the row path would have produced.
        """
        output = []
        for gid in rank_keys:
            values = []
            for position, spec in enumerate(specs):
                if spec[0] == "group":
                    uniques = group_uniques[spec[1]]
                    radix = 1
                    for later in group_uniques[spec[1] + 1:]:
                        radix *= len(later) + 1
                    code = (gid // radix) % (len(uniques) + 1) - 1
                    values.append(None if code < 0 else uniques[code])
                    continue
                entry = computed[position]
                name = spec[1]
                if name == "count":
                    values.append(int(entry[gid]))
                elif name == "sum":
                    totals, present, all_int = entry
                    if not present[gid]:
                        values.append(None)
                    else:
                        values.append(
                            int(totals[gid]) if all_int else float(totals[gid])
                        )
                elif name == "avg":
                    totals, present, all_int = entry
                    values.append(
                        self._average_result(
                            float(totals[gid]), int(present[gid]), all_int
                        )
                    )
                else:
                    extremes, present, all_int = entry
                    if not present[gid]:
                        values.append(None)
                    else:
                        values.append(
                            int(extremes[gid])
                            if all_int
                            else float(extremes[gid])
                        )
            output.append(tuple(values))
        for index, item in reversed(order):
            nulls_first = self._order_nulls_first(item)
            output.sort(
                key=lambda row, index=index, nulls_first=nulls_first: self._sort_key(
                    row[index], nulls_first, item.descending
                ),
                reverse=item.descending,
            )
        offset = (
            self._limit_value(statement.offset, params, "OFFSET")
            if statement.offset is not None
            else 0
        )
        limit = (
            self._limit_value(statement.limit, params, "LIMIT")
            if statement.limit is not None
            else None
        )
        if offset:
            output = output[offset:]
        if limit is not None:
            output = output[:limit]
        columns_out = self._projection_columns(statement, sources, local_ctes)
        self._apply_result_oids(columns_out, output)
        return Result(tuple(columns_out), tuple(output), f"SELECT {len(output)}")

    def _fast_group_aggregate(
        self, statement, table: Table, db, plan, params, sources, local_ctes
    ) -> Result | None:
        """Evaluate grouped or plain aggregate rows from payloads and keys."""
        if (
            statement.ctes
            or statement.set_ops
            or statement.distinct
            or statement.distinct_on
            or statement.having is not None
            or not hasattr(db, "count")
        ):
            return None
        grouped = bool(statement.group_by)
        if grouped:
            group_expressions = self._resolved_group_expressions(
                statement, sources
            )
            if not group_expressions or not all(
                isinstance(expression, ColumnRef)
                for expression in group_expressions
            ):
                return None
        else:
            if (
                statement.order
                or statement.limit is not None
                or statement.offset is not None
            ):
                return None
            group_expressions = ()
        group_names = [
            expression.name.lower() for expression in group_expressions
        ]
        if len(set(group_names)) != len(group_names):
            return None
        if self.dialect.name == "mysql" and any(
            _oid_for_type(table.column(name).data_type) in (OID_TEXT, OID_JSON)
            for name in group_names
        ):
            return None
        specs = []
        for item in statement.items:
            expression = item.expression
            if (
                isinstance(expression, ColumnRef)
                and expression.name.lower() in group_names
            ):
                specs.append(("group", group_names.index(expression.name.lower())))
                continue
            if (
                not isinstance(expression, Function)
                or expression.name.lower() not in AGGREGATES
                or expression.distinct
                or expression.filter is not None
                or len(expression.args) != 1
            ):
                return None
            name = expression.name.lower()
            argument = expression.args[0]
            if isinstance(argument, Star):
                if name != "count":
                    return None
            elif isinstance(argument, Literal):
                if name != "count" or argument.value != 1:
                    return None
            elif isinstance(argument, ColumnRef):
                if argument.name.lower() not in {
                    column.name.lower() for column in table.columns
                }:
                    return None
                if name in ("sum", "avg") and self._refuses_non_numeric_aggregate():
                    try:
                        argument_column = table.column(_bare_name(argument.name))
                    except (KeyError, TypeError):
                        return None
                    if not self._numeric_type(argument_column.data_type):
                        return None
            else:
                return None
            specs.append(("aggregate", expression))
        select_values = {
            item.alias.lower(): index
            for index, item in enumerate(statement.items)
            if item.alias is not None
        }
        for index, item in enumerate(statement.items):
            if isinstance(item.expression, ColumnRef):
                select_values.setdefault(
                    item.expression.name.lower(), index
                )
        order = []
        for item in statement.order:
            target = self._positional_expression(
                item.expression, statement, sources, "ORDER BY"
            )
            index = None
            if isinstance(target, ColumnRef):
                index = select_values.get(target.name.lower())
            if index is None:
                for position, select_item in enumerate(statement.items):
                    if select_item.expression == target:
                        index = position
                        break
            if index is None:
                return None
            order.append((index, item))
        if statement.where is not None and plan.where is None:
            return None
        predicate = (
            compile_where(plan.where) if statement.where is not None else None
        )
        primary_key = table.primary_key()
        primary_keys = {
            name.lower(): position for position, name in enumerate(primary_key)
        }
        single_key = len(primary_key) == 1
        bigint_key = False
        if single_key:
            try:
                bigint_key = table.column(primary_key[0]).data_type == "bigint"
            except (KeyError, TypeError):
                pass
        group_bare = [_bare_name(name) for name in group_names]
        group_fields = [
            (bare, primary_keys.get(bare, -1)) for bare in group_bare
        ]
        aggregate_codes = {"sum": 3, "avg": 4, "min": 5, "max": 6}
        aggregate_specs = []
        accumulator_template = []
        for position, (kind, expression) in enumerate(specs):
            if kind == "group":
                accumulator_template.append(None)
                continue
            argument = expression.args[0]
            all_rows = isinstance(argument, Star) or (
                isinstance(argument, Literal) and argument.value == 1
            )
            name = expression.name.lower()
            if name == "count":
                code = 1 if all_rows else 2
                accumulator_template.append(0)
            elif name in aggregate_codes:
                if all_rows:
                    return None
                code = aggregate_codes[name]
                accumulator_template.append(
                    [0.0, 0, True] if name == "avg" else None
                )
            else:
                return None
            bare = None if all_rows else _bare_name(argument.name)
            pkpos = -1 if bare is None else primary_keys.get(bare, -1)
            aggregate_specs.append((position, code, bare, all_rows, pkpos))
        needs_key = any(pos >= 0 for _, pos in group_fields) or any(
            spec[4] >= 0 for spec in aggregate_specs
        )
        aggregate_number = self._aggregate_number
        aggregate_extreme = self._aggregate_extreme
        display_key = self._display_storage_key
        key_visible = self._table_key_visible
        groups: dict[tuple, list] = {}
        if not group_fields:
            groups[()] = [
                item[:] if type(item) is list else item
                for item in accumulator_template
            ]
        store = db.store
        reader = _payload_reader(store)
        check_predicate = predicate
        exact_keys = None
        if predicate is not None:
            _conservative, exact = store.payload_plan(plan.where)
            if exact is not None:
                exact_keys = exact
        if exact_keys is not None:
            if not exact_keys:
                source_rows = ()
            else:
                ordered = store.ordered_keys()
                if len(exact_keys) * 2 < len(ordered):
                    keys = sorted(exact_keys)
                else:
                    keys = (key for key in ordered if key in exact_keys)
                source_rows = ((key, reader(key)) for key in keys)
            check_predicate = None
        elif predicate is None and statement.order:
            source_rows = _payload_rows(store)
        else:
            source_rows = (
                (key, reader(key))
                for key in store.ordered_keys()
            )
        for key, payload in source_rows:
            if not key_visible(table, key):
                continue
            if check_predicate is not None and not check_predicate(payload):
                continue
            if needs_key:
                storage_key = display_key(table, key)
                if single_key:
                    try:
                        key_value = (
                            int(storage_key) if bigint_key else storage_key
                        )
                    except (TypeError, ValueError):
                        key_value = storage_key
                    key_values = (key_value,)
                else:
                    key_values = _decode_composite_key(str(storage_key))
            else:
                key_values = ()
            if not isinstance(payload, dict):
                payload = {}
            lookup = payload.get
            if len(group_fields) == 1:
                bare, pkpos = group_fields[0]
                if pkpos >= 0:
                    group_value = key_values[pkpos]
                else:
                    group_value = lookup(bare, _MISSING)
                    if group_value is _MISSING:
                        group_value = None
                        for payload_key, candidate in payload.items():
                            if str(payload_key).lower() == bare:
                                group_value = candidate
                                break
                group_key = (group_value,)
            else:
                group_parts = []
                for bare, pkpos in group_fields:
                    if pkpos >= 0:
                        group_parts.append(key_values[pkpos])
                        continue
                    value = lookup(bare, _MISSING)
                    if value is _MISSING:
                        value = None
                        for payload_key, candidate in payload.items():
                            if str(payload_key).lower() == bare:
                                value = candidate
                                break
                    group_parts.append(value)
                group_key = tuple(group_parts)
            try:
                accumulators = groups.get(group_key)
            except TypeError:
                return None
            if accumulators is None:
                accumulators = [
                    item[:] if type(item) is list else item
                    for item in accumulator_template
                ]
                groups[group_key] = accumulators
            for position, code, bare, all_rows, pkpos in aggregate_specs:
                if code == 1:
                    accumulators[position] += 1
                    continue
                if pkpos >= 0:
                    value = key_values[pkpos]
                else:
                    value = lookup(bare, _MISSING)
                    if value is _MISSING:
                        value = None
                        for payload_key, candidate in payload.items():
                            if str(payload_key).lower() == bare:
                                value = candidate
                                break
                if code == 2:
                    if value is not None:
                        accumulators[position] += 1
                    continue
                if value is None:
                    continue
                if code == 3:
                    number = aggregate_number(value)
                    current = accumulators[position]
                    accumulators[position] = (
                        number if current is None else current + number
                    )
                elif code == 4:
                    pair = accumulators[position]
                    pair[0] += float(aggregate_number(value))
                    pair[1] += 1
                    if not isinstance(value, int) or isinstance(value, bool):
                        pair[2] = False
                elif code == 5:
                    current = accumulators[position]
                    accumulators[position] = (
                        value
                        if current is None
                        else aggregate_extreme([current, value], "min")
                    )
                else:
                    current = accumulators[position]
                    accumulators[position] = (
                        value
                        if current is None
                        else aggregate_extreme([current, value], "max")
                    )

        output = []
        for group_key, accumulators in groups.items():
            values = []
            for position, (kind, expression) in enumerate(specs):
                if kind == "group":
                    values.append(
                        _result_value(group_key[expression])
                    )
                elif expression.name.lower() == "avg":
                    total, count, exact = accumulators[position]
                    values.append(self._average_result(total, count, exact))
                else:
                    values.append(
                        _result_value(accumulators[position])
                    )
            output.append(tuple(values))
        for index, item in reversed(order):
            nulls_first = self._order_nulls_first(item)
            output.sort(
                key=lambda row, index=index, nulls_first=nulls_first: self._sort_key(
                    row[index], nulls_first, item.descending
                ),
                reverse=item.descending,
            )
        offset = (
            self._limit_value(statement.offset, params, "OFFSET")
            if statement.offset is not None
            else 0
        )
        limit = (
            self._limit_value(statement.limit, params, "LIMIT")
            if statement.limit is not None
            else None
        )
        if offset:
            output = output[offset:]
        if limit is not None:
            output = output[:limit]
        columns = self._projection_columns(statement, sources, local_ctes)
        self._apply_result_oids(columns, output)
        return Result(tuple(columns), tuple(output), f"SELECT {len(output)}")

    def _counts_rows(self, statement, table: Table) -> bool:
        """True when the statement is one ``count(*)`` no clause can change.

        A primary-key column is never null, so ``count(key)`` counts rows too.
        """
        if (
            statement.ctes
            or statement.set_ops
            or statement.group_by
            or statement.having is not None
            or statement.distinct
            or statement.distinct_on
            or statement.order
            or statement.limit is not None
            or statement.offset is not None
            or len(statement.items) != 1
        ):
            return False
        expression = statement.items[0].expression
        if (
            not isinstance(expression, Function)
            or expression.name.lower() != "count"
            or expression.distinct
            or expression.filter is not None
            or len(expression.args) != 1
        ):
            return False
        argument = expression.args[0]
        if isinstance(argument, Star):
            return True
        if (
            isinstance(argument, Literal)
            and not isinstance(argument.value, bool)
            and argument.value == 1
        ):
            return True
        primary_keys = {name.lower() for name in table.primary_key()}
        return (
            isinstance(argument, ColumnRef)
            and argument.name.lower() in primary_keys
        )

    def _fast_count(self, statement, table: Table, db, plan) -> int | None:
        """Count a simple unfiltered/plannable aggregate without building rows."""
        if not self._counts_rows(statement, table):
            return None
        if not hasattr(db, "count"):
            # A transaction overlay stages rows the store key list cannot see.
            return None
        if statement.where is not None and plan.where is None:
            return None
        if plan.where is None:
            keys = db.store.ordered_keys()
            if table.prefix:
                return sum(1 for key in keys if key.startswith(table.prefix))
            if not self._store_has_separator(db.store):
                return len(keys)
            return sum(1 for key in keys if TABLE_SEPARATOR not in key)
        counted = self._exact_payload_count(table, db, plan.where)
        if counted is not None:
            return counted
        predicate = compile_where(plan.where)
        candidates = db.store.payload_candidates(plan.where)
        keys = candidates if candidates is not None else db.store.ordered_keys()
        reader = _payload_reader(db.store)
        return sum(
            1
            for key in keys
            if self._table_key_visible(table, key)
            and predicate(reader(key))
        )

    def _fast_extreme(self, statement, table: Table, db, plan, params):
        """Answer ``min(col)``/``max(col)`` from the key order or the index."""
        if (
            statement.ctes
            or statement.set_ops
            or statement.group_by
            or statement.having is not None
            or statement.distinct
            or statement.distinct_on
            or statement.order
            or statement.limit is not None
            or statement.offset is not None
            or len(statement.items) != 1
            or (statement.where is not None and plan.where is None)
            or not hasattr(db, "count")
        ):
            return None
        expression = statement.items[0].expression
        if (
            not isinstance(expression, Function)
            or expression.name.lower() not in ("min", "max")
            or expression.distinct
            or expression.filter is not None
            or len(expression.args) != 1
            or not isinstance(expression.args[0], ColumnRef)
        ):
            return None
        try:
            column = table.column(expression.args[0].name)
        except (KeyError, TypeError):
            return None
        highest = expression.name.lower() == "max"
        value = self._extreme_value(table, db, column, plan.where, highest)
        if value is EXTREME_UNKNOWN:
            return None
        columns = self._projection_columns(
            statement, self._table_sources(table, _bare_name(table.name))
        )
        projected = [(value,)]
        self._apply_result_oids(columns, projected)
        return Result(tuple(columns), tuple(projected), "SELECT 1")

    def _fast_distinct_values(
        self, statement, table: Table, db, plan, params, sources
    ) -> Result | None:
        """Answer ``SELECT DISTINCT col ... ORDER BY col`` from the index.

        The ordered list holds one entry per key, so the distinct values are its
        value sequence with consecutive duplicates skipped, and a ``LIMIT`` page
        stops the walk. The statement must order by the same column: without an
        ``ORDER BY`` the row path emits values in first-seen key order, which the
        index order would change.
        """
        if (
            statement.ctes
            or statement.set_ops
            or statement.group_by
            or statement.having is not None
            or statement.distinct_on
            or not statement.distinct
            or len(statement.items) != 1
            or len(statement.order) != 1
            or (statement.where is not None and plan.where is None)
            or not hasattr(db, "count")
        ):
            return None
        expression = statement.items[0].expression
        order_expression = statement.order[0].expression
        if not isinstance(expression, ColumnRef) or not isinstance(
            order_expression, ColumnRef
        ):
            return None
        name = expression.name.lower().split(".")[-1]
        if order_expression.name.lower().split(".")[-1] != name:
            return None
        try:
            column = table.column(name)
        except (KeyError, TypeError):
            return None
        if name in {key.lower() for key in table.primary_key()}:
            return None
        if table.vector is not None and name == table.vector.lower():
            return None
        store = db.store
        index = getattr(store, "_payload_index", None)
        if index is None or table.prefix or self._store_has_separator(store):
            return None
        field = None
        for candidate in (column.name, column.name.lower()):
            if candidate in index._ordered:
                field = candidate
                break
        if field is None:
            return None
        kinds = index._ordered[field]
        if len(kinds) != 1:
            return None
        kind = next(iter(kinds))
        if kind == "string" and not getattr(self.adapter, "plain_compare", True):
            return None
        scope = None
        if statement.where is not None:
            _conservative, exact = store.payload_plan(plan.where)
            if exact is None:
                return None
            scope = exact
        offset = (
            self._limit_value(statement.offset, params, "OFFSET")
            if statement.offset is not None
            else 0
        )
        limit = (
            self._limit_value(statement.limit, params, "LIMIT")
            if statement.limit is not None
            else None
        )
        if offset < 0 or (limit is not None and limit < 0):
            return None
        item = statement.order[0]
        nulls_first = self._order_nulls_first(item)
        descending = bool(item.descending)
        exists = index._exists.get(field, set())
        absent = index._keys - exists if len(exists) < len(index._keys) else set()
        values_map = index._values.get(field, {})
        present: list = []
        has_null = False
        for canonical, posting in values_map.items():
            if scope is not None and not (posting & scope):
                continue
            valid, raw = self._group_index_value(canonical)
            if not valid:
                return None
            if raw is None:
                has_null = True
                continue
            present.append(raw)
        if absent and (scope is None or absent & scope):
            has_null = True
        present.sort(reverse=descending)
        for left, right in zip(present, present[1:]):
            if left == right:
                # Two canonical values that compare equal: the row path decides
                # their order by first appearance, which the index cannot know.
                return None
        values = ([None] if nulls_first and has_null else []) + present
        if has_null and not nulls_first:
            values.append(None)
        page = values[offset:] if limit is None else values[offset : offset + limit]
        columns = self._projection_columns(statement, sources)
        projected = [(value,) for value in page]
        self._apply_result_oids(columns, projected)
        return Result(tuple(columns), tuple(projected), f"SELECT {len(projected)}")

    def _extreme_value(self, table: Table, db, column, where, highest: bool):
        """Return a column's smallest or largest value, or ``EXTREME_UNKNOWN``."""
        store = db.store
        primary_key = table.primary_key()
        if len(primary_key) == 1 and column.name.lower() == primary_key[0].lower():
            if where is not None or table.prefix or self._store_has_separator(store):
                return EXTREME_UNKNOWN
            keys = store.ordered_keys()
            if not keys:
                return None
            if column.data_type == "bigint":
                try:
                    numbers = [int(key) for key in keys]
                except (TypeError, ValueError):
                    return EXTREME_UNKNOWN
                return max(numbers) if highest else min(numbers)
            return keys[-1] if highest else keys[0]
        extreme = getattr(store, "payload_extreme", None)
        if extreme is None:
            return EXTREME_UNKNOWN
        return extreme(column.name, highest, where)

    def _exact_payload_count(self, table: Table, db, where) -> int | None:
        """Count a payload filter with the index when it answers it exactly.

        A transaction overlay has no ``count``: its staged rows are not in the
        store the index describes, so the row path has to see them.
        """
        store = getattr(db, "store", None)
        plan = getattr(store, "payload_plan", None)
        if plan is None or not hasattr(db, "count"):
            return None
        exact_count = getattr(store, "payload_exact_count", None)
        exact_range_count = getattr(store, "payload_exact_count_in_range", None)
        if table.prefix:
            upper = _key_prefix_upper(table.prefix)
            if exact_range_count is not None and upper is not None:
                bounds = getattr(store, "key_bounds", None)
                if bounds is not None and exact_count is not None:
                    lowest, highest = bounds()
                    if (
                        lowest is not None
                        and lowest >= table.prefix
                        and highest < upper
                    ):
                        # Every stored key is in this table, so the table window
                        # cannot remove a match and the plain count answers it.
                        counted = exact_count(where)
                        if counted is not None:
                            return counted
                counted = exact_range_count(where, table.prefix, upper)
                if counted is not None:
                    return counted
        elif exact_count is not None:
            counted = exact_count(where)
            if counted is not None and not self._store_has_separator(store):
                return counted
        _candidates, exact = plan(where)
        if exact is None:
            return None
        return self._visible_count(table, store, exact)

    def _visible_count(self, table: Table, store, keys) -> int:
        """Count the keys of ``table`` among ``keys``.

        A store that holds one table needs no per-key test: scanning its key
        list once is cheaper than a visibility test per match above the limit.
        """
        if table.prefix:
            return sum(1 for key in keys if key.startswith(table.prefix))
        if len(keys) >= EXACT_COUNT_VISIBILITY_LIMIT and not self._store_has_separator(
            store
        ):
            return len(keys)
        return sum(1 for key in keys if TABLE_SEPARATOR not in key)

    @staticmethod
    def _store_has_separator(store) -> bool:
        """Return True when any store key carries a table prefix separator."""
        has_separator = getattr(store, "has_key_separator", None)
        if has_separator is not None:
            return has_separator(TABLE_SEPARATOR)
        return any(TABLE_SEPARATOR in key for key in store.ordered_keys())

    @staticmethod
    def _contains_subquery(expression) -> bool:
        if isinstance(expression, (SubqueryExpr, Exists)):
            return True
        if isinstance(expression, (list, tuple)):
            return any(Engine._contains_subquery(item) for item in expression)
        if hasattr(expression, "__dataclass_fields__"):
            return any(
                Engine._contains_subquery(getattr(expression, field.name))
                for field in fields(expression)
            )
        return False

    @classmethod
    def _needs_qualified(cls, statement) -> bool:
        expressions = [item.expression for item in statement.items]
        expressions.extend(statement.group_by)
        expressions.extend(item.expression for item in statement.order)
        expressions.append(statement.where)
        expressions.append(statement.having)
        for expression in expressions:
            if expression is None:
                continue
            if isinstance(expression, Star) or cls._contains_subquery(expression):
                return True
            if any(
                "." in name
                for name in _columns_outside_aggregate(expression)
            ):
                return True
        return False

    def _select_needs_vector(self, statement: SelectStatement, table: Table) -> bool:
        if table.vector is None:
            return False
        name = table.vector.lower()
        for item in statement.items:
            if isinstance(item.expression, Star):
                return True
            if _mentions_column(item.expression, name):
                return True
        if _mentions_column(statement.where, name):
            return True
        if _mentions_column(statement.having, name):
            return True
        for expression in statement.group_by:
            if _mentions_column(expression, name):
                return True
        for expression in statement.distinct_on:
            if _mentions_column(expression, name):
                return True
        for item in statement.order:
            if _mentions_column(item.expression, name):
                return True
        return False

    @staticmethod
    def _vector_search_needs_vector(
        statement: SelectStatement, table: Table
    ) -> bool:
        """True when a vector-search row must expose its stored vector.

        The vector in ``ORDER BY ... <-> ...`` ranks the rows but the executor
        never reads it from the row. Only a projection, predicate, grouping,
        or distinct expression needs the vector itself. ``SELECT *`` includes
        the vector column.
        """
        if table.vector is None:
            return False
        name = table.vector.lower()
        for item in statement.items:
            if isinstance(item.expression, Star):
                return True
            if _mentions_column(item.expression, name):
                return True
        if _mentions_column(statement.where, name):
            return True
        if _mentions_column(statement.having, name):
            return True
        for expression in statement.group_by:
            if _mentions_column(expression, name):
                return True
        for expression in statement.distinct_on:
            if _mentions_column(expression, name):
                return True
        return False

    def _vector_join_needs_vector(self, statement, plan) -> bool:
        """True when a vector-join driving row must expose its vector."""
        if self._vector_search_needs_vector(statement, plan.table):
            return True
        if plan.table.vector is None:
            return False
        name = plan.table.vector.lower()

        def walk(node) -> bool:
            if isinstance(node, Join):
                if node.condition is not None and _mentions_column(
                    node.condition, name
                ):
                    return True
                if any(_bare_name(item).lower() == name for item in node.using):
                    return True
                return walk(node.left) or walk(node.right)
            return False

        return walk(plan.join)

    def _distinct_stop(self, statement, sources, params, wanted: int):
        """Stop a scan once ``wanted`` distinct projections have been seen.

        ``SELECT DISTINCT ... LIMIT n`` only needs the first ``n`` distinct
        projections, so the scan does not have to read every match.
        """
        if wanted <= 0:
            return None
        evaluators = self._projection_evaluators(statement, sources, params)
        value_key = self._value_key
        seen: set = set()

        def stop(row) -> bool:
            key = tuple(value_key(evaluate(row)) for evaluate in evaluators)
            if key in seen:
                return False
            seen.add(key)
            return len(seen) >= wanted

        return stop

    def _scan_rows(
        self,
        table: Table,
        plan,
        scan_all: bool,
        alias: str,
        db,
        qualify: bool = True,
        include_vectors: bool = True,
        needed: set[str] | None = None,
        reverse: bool = False,
        stop=None,
    ) -> list[dict]:
        if scan_all or plan.limit is None:
            wanted = None
        else:
            wanted = plan.offset + plan.limit
            if wanted == 0:
                return []
        scan_prefix = table.prefix or None
        build = self._row_builder(
            table,
            alias if qualify else None,
            fill_columns=True,
            needed=needed,
        )
        # A partial filter is a superset of the predicate, so it may only narrow
        # this scan: the caller still applies the compiled predicate to every
        # row, and `scan_all` keeps the limit and stop decisions off a superset.
        where = plan.where if plan.where is not None else plan.where_partial
        if where is None and type(db) is MyceliumDB:
            db._check_open()
            store = db.store
            keys = store.ordered_keys()
            if reverse:
                keys = keys[::-1]
            if scan_prefix:
                keys = [key for key in keys if key.startswith(scan_prefix)]
            rows = []
            reader = _payload_reader(store)
            for key in keys:
                if not self._table_key_visible(table, key):
                    continue
                rows.append(
                    build(
                        reader(key),
                        self._display_storage_key(table, key),
                        store.vector_for_key(key) if include_vectors else None,
                    )
                )
                if wanted is not None and len(rows) >= wanted:
                    break
                if stop is not None and stop(rows[-1]):
                    break
            return rows
        rows = []
        after = None
        before = None
        page_limit = max(1, len(db))
        if stop is not None:
            page_limit = min(page_limit, STOP_SCAN_CHUNK_ROWS)
        while True:
            page = _scan_ref_page(
                db,
                prefix=scan_prefix,
                where=where,
                limit=(
                    page_limit
                    if wanted is None
                    else max(1, wanted - len(rows))
                ),
                after=after,
                before=before,
                reverse=reverse,
                include_vectors=include_vectors,
            )
            stopped = False
            for item in page.items:
                if not self._table_key_visible(table, item.key):
                    continue
                rows.append(
                    build(
                        item.payload,
                        self._display_storage_key(table, item.key),
                        item.vector,
                    )
                )
                if stop is not None and stop(rows[-1]):
                    stopped = True
                    break
            if stopped or (wanted is not None and len(rows) >= wanted):
                break
            if stop is not None:
                page_limit = min(max(1, len(db)), page_limit * 2)
            if not page.has_more or page.next_after is None:
                break
            if reverse:
                before, after = page.next_after, None
            else:
                after, before = page.next_after, None
        return rows[:wanted] if wanted is not None else rows

    def _scan_filtered_rows_limited(
        self,
        table: Table,
        db,
        *,
        alias: str | None,
        qualify: bool,
        include_vectors: bool,
        needed: set[str] | None,
        predicate,
        wanted: int,
    ) -> list[dict]:
        """Scan key order until ``wanted`` rows match the SQL predicate.

        A simple single-table query without ORDER BY can stop after the offset
        and limit have enough matches even when the planner could not push its
        filter into the store. The caller still applies the same predicate to
        the returned rows. Only one scanned row per output row reaches here.
        """
        if wanted <= 0:
            return []
        scan_prefix = table.prefix or None
        build = self._row_builder(
            table,
            alias if qualify else None,
            fill_columns=True,
            needed=needed,
        )
        if type(db) is MyceliumDB:
            db._check_open()
            store = db.store
            keys = store.ordered_keys()
            if scan_prefix:
                keys = [
                    key for key in keys if key.startswith(scan_prefix)
                ]
            reader = _payload_reader(store)
            rows = []
            for key in keys:
                if not self._table_key_visible(table, key):
                    continue
                row = build(
                    reader(key),
                    self._display_storage_key(table, key),
                    store.vector_for_key(key) if include_vectors else None,
                )
                if predicate(row):
                    rows.append(row)
                    if len(rows) >= wanted:
                        break
            return rows
        rows = []
        after = None
        before = None
        page_limit = min(max(1, len(db)), STOP_SCAN_CHUNK_ROWS)
        while True:
            page = _scan_ref_page(
                db,
                prefix=scan_prefix,
                where=None,
                limit=page_limit,
                after=after,
                before=before,
                reverse=False,
                include_vectors=include_vectors,
            )
            for item in page.items:
                if not self._table_key_visible(table, item.key):
                    continue
                row = build(
                    item.payload,
                    self._display_storage_key(table, item.key),
                    item.vector,
                )
                if predicate(row):
                    rows.append(row)
                    if len(rows) >= wanted:
                        return rows
            if not page.has_more or page.next_after is None:
                break
            after = page.next_after
            page_limit = min(max(1, len(db)), page_limit * 2)
        return rows

    def _match_row(
        self,
        match,
        table: Table,
        alias: str,
        db,
        *,
        include_vector: bool = True,
    ) -> dict:
        """Build a row from a search match without re-reading its payload.

        ``match.payload`` is already an internal reference for searches that
        support one. Read the stored vector only when the row needs it; the
        vector that orders the search is not part of the row by itself.
        """
        payload = match.payload
        payload = payload if isinstance(payload, dict) else {}
        storage_key = self._display_storage_key(table, match.key)
        row = {**payload}
        self._apply_key(table, row, storage_key)
        if table.vector is not None:
            if include_vector:
                row[table.vector] = _get_vector_copy(db, match.key)
            else:
                row[table.vector] = None
        if self.adapter.has_rowid():
            row["rowid"] = self._rowid_value(table, storage_key)
        for column in table.columns:
            row.setdefault(column.name, None)
        return self._qualify_row(row, alias)

    def _explain(self, statement: ExplainStatement, params) -> Result:
        inner = statement.statement
        if not isinstance(inner, SelectStatement):
            raise SQLError("EXPLAIN supports SELECT statements only", "0A000")
        if statement.query_plan:
            return self._sqlite_query_plan(inner, params)
        cte_names = {cte.name.lower() for cte in inner.ctes}
        simple = (
            isinstance(inner.from_item, TableRef)
            and inner.table is not None
            and inner.table.lower() not in cte_names
            and not self._is_virtual(inner.table)
            and not inner.ctes
        )
        if simple:
            table = self._table(inner.table)
            db = table.db or self.db
            offset = (
                self._limit_value(inner.offset, params, "OFFSET")
                if inner.offset is not None
                else 0
            )
            limit = (
                self._limit_value(inner.limit, params, "LIMIT")
                if inner.limit is not None
                else None
            )
            plan = build_select_plan(
                db,
                inner,
                params,
                table,
                limit,
                offset,
                self.budget,
                self.adapter,
            ).to_dict()
        elif inner.values is not None:
            plan = {
                "version": 1,
                "strategy": "values",
                "table": None,
                "rows": len(inner.values),
                "fallback": None,
            }
        elif inner.from_item is None:
            plan = {
                "version": 1,
                "strategy": "constant",
                "table": None,
                "fallback": None,
            }
        elif isinstance(inner.from_item, Join):
            offset = (
                self._limit_value(inner.offset, params, "OFFSET")
                if inner.offset is not None
                else 0
            )
            limit = (
                self._limit_value(inner.limit, params, "LIMIT")
                if inner.limit is not None
                else None
            )
            vector_join = self._vector_join_plan(
                inner,
                inner.from_item,
                params,
                {name: None for name in cte_names},
                limit,
                offset,
            )
            if vector_join is not None:
                plan = vector_join.to_dict()
            else:
                plan = {
                    "version": 1,
                    "strategy": "nested_loop",
                    "table": inner.table,
                    "from": self._from_plan(inner.from_item),
                    "ctes": [cte.name for cte in inner.ctes],
                    "fallback": None,
                }
        else:
            plan = {
                "version": 1,
                "strategy": "scan",
                "table": inner.table,
                "from": self._from_plan(inner.from_item),
                "ctes": [cte.name for cte in inner.ctes],
                "fallback": None,
            }
        plan["execution"] = None
        if statement.analyze:
            started = time.perf_counter()
            result = self._select(inner, params, None)
            plan["execution"] = {
                "rows": len(result.rows),
                "latency_ms": (time.perf_counter() - started) * 1000.0,
                "tag": result.tag,
                "search": self._last_explain,
            }
        if statement.verbose:
            plan["verbose"] = True
        payload = json.dumps(plan, sort_keys=True, separators=(",", ":"))
        return Result(
            (ResultColumn("QUERY PLAN", OID_JSON, -1),),
            ((payload,),),
            "EXPLAIN",
        )

    def _sqlite_query_plan(self, statement: SelectStatement, params) -> Result:
        cte_names = {cte.name.lower() for cte in statement.ctes}
        simple = (
            isinstance(statement.from_item, TableRef)
            and statement.table is not None
            and statement.table.lower() not in cte_names
            and not self._is_virtual(statement.table)
            and not statement.ctes
        )
        if simple:
            table = self._table(statement.table)
            db = table.db or self.db
            offset = (
                self._limit_value(statement.offset, params, "OFFSET")
                if statement.offset is not None
                else 0
            )
            limit = (
                self._limit_value(statement.limit, params, "LIMIT")
                if statement.limit is not None
                else None
            )
            plan = build_select_plan(
                db,
                statement,
                params,
                table,
                limit,
                offset,
                self.budget,
                self.adapter,
            )
            if plan.strategy == "vector_search":
                details = [
                    f"SEARCH {table.name} USING INDEX {plan.index}"
                ]
            else:
                details = [f"SCAN {table.name}"]
        elif statement.from_item is None:
            details = ["SCAN CONSTANT ROW"]
        elif isinstance(statement.from_item, Join):
            offset = (
                self._limit_value(statement.offset, params, "OFFSET")
                if statement.offset is not None
                else 0
            )
            limit = (
                self._limit_value(statement.limit, params, "LIMIT")
                if statement.limit is not None
                else None
            )
            vector_join = self._vector_join_plan(
                statement,
                statement.from_item,
                params,
                {name: None for name in cte_names},
                limit,
                offset,
            )
            if vector_join is not None:
                details = [
                    f"SEARCH {vector_join.table.name} USING INDEX "
                    f"{vector_join.select_plan.index}",
                    f"SCAN {vector_join.other_item.name.split('.')[-1]}",
                ]
            else:
                details = self._sqlite_scan_details(statement.from_item)
        else:
            details = self._sqlite_scan_details(statement.from_item)
        rows = tuple(
            (index + 1, 0, 0, detail)
            for index, detail in enumerate(details)
        )
        return Result(
            (
                ResultColumn("id", OID_INT8, TYPE_SIZES[OID_INT8]),
                ResultColumn("parent", OID_INT8, TYPE_SIZES[OID_INT8]),
                ResultColumn("notused", OID_INT8, TYPE_SIZES[OID_INT8]),
                ResultColumn("detail", OID_TEXT, -1),
            ),
            rows,
            "EXPLAIN",
        )

    def _sqlite_scan_details(self, item) -> list[str]:
        if isinstance(item, TableRef):
            return [f"SCAN {item.name.split('.')[-1]}"]
        if isinstance(item, SubqueryRef):
            return [f"SCAN SUBQUERY {item.alias or 'subquery'}"]
        if isinstance(item, Join):
            return self._sqlite_scan_details(
                item.left
            ) + self._sqlite_scan_details(item.right)
        return ["SCAN"]

    @staticmethod
    def _from_plan(item):
        if isinstance(item, TableRef):
            return {"type": "table", "name": item.name, "alias": item.alias}
        if isinstance(item, SubqueryRef):
            return {"type": "subquery", "alias": item.alias}
        if isinstance(item, Join):
            return {
                "type": "join",
                "kind": item.kind,
                "left": Engine._from_plan(item.left),
                "right": Engine._from_plan(item.right),
                "using": list(item.using),
            }
        return None

    def _homogeneous_range_filter(self, table, db, where, params):
        """Translate a range predicate only when its payload field is one kind.

        The store's ``$gt`` is same-kind ordering; SQL orders across storage
        classes, so a same-kind slice is exact only when the field holds a
        single kind. A mixed field falls back to the full scan and the exact
        post-filter.
        """
        source = db or table.db or self.db
        if type(source) is not MyceliumDB:
            return None
        conjuncts = self._split_conjuncts(where)
        if not conjuncts:
            return None
        filters = []
        for conjunct in conjuncts:
            if not isinstance(conjunct, Binary):
                return None
            if conjunct.op not in ("<", "<=", ">", ">="):
                return None
            field, value = _field_and_value(
                conjunct, table, params, self.adapter
            )
            if field is None:
                return None
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                expected = "number"
            elif isinstance(value, str):
                expected = "string"
            else:
                return None
            if source.payload_field_kinds(field) != {expected}:
                return None
            translated = to_json_filter(
                conjunct, table, params, self.adapter, allow_range=True
            )
            if translated is None:
                return None
            filters.append(translated)
        return filters[0] if len(filters) == 1 else {"$and": filters}

    def _write_pushdown_filter(self, table, db, where, params):
        """Translate an UPDATE/DELETE predicate into an exact payload filter.

        The candidate scan is only a narrowing step: the caller still applies
        the compiled SQL predicate to every returned row. Return ``None`` for
        anything that is not provably a complete, exact filter so the existing
        full scan answers it unchanged. The point-key paths, UPDATE FROM /
        DELETE USING, triggers, foreign keys, key changes, and mixed-kind
        SQLite ranges stay on their existing paths.
        """
        if where is None:
            return None
        source = db or table.db or self.db
        store = getattr(source, "store", None)
        if type(source) is not MyceliumDB and store is None:
            return None
        # A qualified reference must name this single target table. Anything
        # else (another table, schema-qualified, or malformed) takes the full
        # scan so the general evaluator keeps its normal error behaviour.
        allowed = {table.name.lower(), _bare_name(table.name).lower()}
        for name in _columns_outside_aggregate(where):
            if "." in name:
                parts = name.split(".")
                if len(parts) != 2 or parts[0].lower() not in allowed:
                    return None
        allow_range = self.adapter.supports_payload_range_pushdown()
        if not allow_range and type(source) is MyceliumDB:
            # SQLite orders across storage classes. A range is exact only for
            # a field already holding one matching kind; transactions may have
            # staged rows outside the base index's kind set, so they wait for
            # the general scan.
            allow_range = range_pushdown_allowed(
                source, table, where, params, self.adapter
            )
        return to_json_filter(
            where, table, params, self.adapter, allow_range=allow_range
        )

    def _write_pushdown(self, table, db, where, params):
        """Return ``(filter, exact_keys)`` for an UPDATE/DELETE candidate scan.

        On a plain ``MyceliumDB`` an exact index plan becomes a key set so even
        multi-operator ranges skip the scan heuristic and read only matches; a
        broad set stays on the compiled-predicate full scan to avoid building
        a large candidate list. Other sources keep the exact payload filter and
        let their own scan apply it. ``None`` for both means a plain full scan.
        """
        pushdown = self._write_pushdown_filter(table, db, where, params)
        if pushdown is None:
            return None, None
        source = db or table.db or self.db
        if type(source) is not MyceliumDB:
            return pushdown, None
        plan = getattr(source.store, "payload_plan", None)
        if not callable(plan):
            return pushdown, None
        conservative, exact = plan(pushdown)
        if exact is None and conservative is None:
            return None, None
        visible = source.count(prefix=table.prefix or None)
        if exact is not None:
            if not exact:
                return None, set()
            if len(exact) * 2 < visible:
                return None, exact
            return None, None
        if conservative and len(conservative) * 2 < visible:
            return None, conservative
        return None, None

    def _like_prefix_filter(self, table, db, where, params, alias=None):
        """Translate a plain literal-prefix LIKE tree into an exact range filter.

        Only an already loaded payload index, a case-sensitive plain-compare
        dialect, a text column holding only strings or null, and the same
        wildcard/escape rules as the key LIKE path qualify. Any other shape
        returns ``None`` so the normal scan answers it unchanged.
        """
        if where is None or type(db) is not MyceliumDB:
            return None
        if not getattr(self.adapter, "plain_compare", True):
            return None
        if self.dialect.like_case_insensitive:
            return None
        store = db.store
        index = getattr(store, "_payload_index", None)
        if index is None or table.prefix or self._store_has_separator(store):
            return None
        qualifiers = self._key_qualifiers(table, alias)
        key_names = {name.lower() for name in table.primary_key()}
        found = False

        def translate(expression):
            nonlocal found
            if isinstance(expression, Binary) and expression.op in ("AND", "OR"):
                left = translate(expression.left)
                if left is None:
                    return None
                right = translate(expression.right)
                if right is None:
                    return None
                return {
                    "$and" if expression.op == "AND" else "$or": [left, right]
                }
            if isinstance(expression, Binary) and expression.op == "LIKE":
                translated = self._like_prefix_json_filter(
                    expression, table, store, params, qualifiers, key_names
                )
                if translated is None:
                    return None
                found = True
                return translated
            return to_json_filter(expression, table, params, self.adapter)

        translated = translate(where)
        return translated if found else None

    def _like_prefix_json_filter(
        self, conjunct, table, store, params, qualifiers, key_names
    ):
        if conjunct.escape is not None:
            return None
        if not isinstance(conjunct.left, ColumnRef):
            return None
        reference = conjunct.left.name.lower()
        if "." in reference:
            qualifier, reference = reference.split(".", 1)
            if qualifier not in qualifiers:
                return None
        try:
            column = table.column(reference)
        except KeyError:
            return None
        field = column.name
        lowered = field.lower()
        if lowered in key_names:
            return None
        if table.vector is not None and lowered == table.vector.lower():
            return None
        if not self._pattern_key_column(table, field):
            return None
        kinds = store.payload_field_kinds(field)
        if "string" not in kinds or not kinds <= {"string", "null"}:
            return None
        available, pattern = self._lookup_key_value(conjunct.right, params)
        if not available or not isinstance(pattern, str):
            return None
        split = _like_prefix_literal(pattern, self.dialect.like_default_escape)
        if split is None:
            return None
        literal, kind = split
        if kind == "exact":
            return {field: literal}
        upper = _like_prefix_upper(literal)
        if upper is None:
            return None
        return {field: {"$gte": literal, "$lt": upper}}

    def _payload_filter(self, table, conjuncts, params, partial=False):
        """Translate conjuncts to a payload filter.

        ``partial`` keeps the conjuncts that translate and drops the rest, for a
        caller that re-checks every row with the compiled predicate. Without it
        one untranslatable conjunct makes the whole filter unknown, because a
        count or a range bound reads the filter as the predicate.
        """
        if not conjuncts:
            return None
        filters = []
        for conjunct in conjuncts:
            translated = to_json_filter(conjunct, table, params, self.adapter)
            if translated is None:
                if partial:
                    continue
                return None
            filters.append(translated)
        if not filters:
            return None
        return filters[0] if len(filters) == 1 else {"$and": filters}

    @staticmethod
    def _safe_pushdown_conjuncts(table: Table, conjuncts) -> list:
        if not conjuncts:
            return []
        unavailable = {name.lower() for name in table.primary_key()}
        unavailable.add("rowid")
        if table.vector is not None:
            unavailable.add(table.vector.lower())
        for conjunct in conjuncts:
            for name in _columns_outside_aggregate(conjunct):
                if _bare_name(name) in unavailable:
                    return []
        return list(conjuncts)

    def _join_needed_columns(self, statement, from_item, ctes):
        if (
            statement.ctes
            or statement.set_ops
            or statement.having is not None
            or statement.group_by
            or statement.distinct_on
        ):
            return None
        leaves = []
        alias_keys = set()

        def collect(node) -> bool:
            if isinstance(node, Join):
                return collect(node.left) and collect(node.right)
            if isinstance(node, TableRef):
                alias = node.alias or _bare_name(node.name)
                key = alias.lower()
                if key in alias_keys:
                    return False
                if (
                    node.name.lower() in ctes
                    or self._is_virtual(node.name)
                    or self.catalog.has_view(node.name)
                ):
                    return False
                alias_keys.add(key)
                leaves.append((node, key))
                return True
            return False

        if not collect(from_item):
            return None
        parts = [item.expression for item in statement.items]
        parts.extend(item.expression for item in statement.order)
        parts.append(statement.where)

        def collect_join(node) -> None:
            if isinstance(node, Join):
                if node.condition is not None:
                    parts.append(node.condition)
                for name in node.using:
                    parts.append(name)
                collect_join(node.left)
                collect_join(node.right)

        collect_join(from_item)
        names: set[str] = set()
        qualified_names = set()
        for part in parts:
            if part is None:
                continue
            if isinstance(part, str):
                names.add(part.lower())
                continue
            if not self._needed_walk(part, names):
                return None
            qualified_names.update(
                name for name in names if "." in name
            )
        for name in qualified_names:
            qualifier, bare = name.rsplit(".", 1)
            if qualifier not in alias_keys and _bare_name(qualifier) not in alias_keys:
                return None
        if not names:
            return None
        if any("." not in name and name in alias_keys for name in names):
            return None
        needed = {}
        for _, key in leaves:
            selected = {name for name in names if "." not in name}
            for name in names:
                if "." in name:
                    qualifier, bare = name.rsplit(".", 1)
                    if key in (qualifier, _bare_name(qualifier)):
                        selected.add(bare)
            needed[key] = selected
        return needed

    @staticmethod
    def _names_a_table(names: set[str], statement) -> bool:
        item = statement.from_item
        if not isinstance(item, TableRef):
            return False
        alias = (item.alias or _bare_name(item.name)).lower()
        return alias in names and "." not in alias

    @classmethod
    def _needed_columns(cls, statement, table: Table):
        if (
            statement.ctes
            or statement.set_ops
            or statement.having is not None
            or statement.group_by
            or statement.distinct_on
        ):
            return None
        expressions = [item.expression for item in statement.items]
        expressions.extend(item.expression for item in statement.order)
        expressions.append(statement.where)
        names: set[str] = set()
        for expression in expressions:
            if expression is None:
                continue
            if not cls._needed_walk(expression, names):
                return None
        if not names:
            return None
        return names

    @classmethod
    def _needed_walk(cls, node, names: set[str]) -> bool:
        if node is None or isinstance(node, (str, int, float, bool, bytes)):
            return True
        if isinstance(node, ColumnRef):
            names.add(node.name.lower())
            return True
        if isinstance(node, (Star, SubqueryExpr, Exists, Window)):
            return False
        if isinstance(node, Function):
            if node.name.lower().split(".")[-1] in AGGREGATES:
                return False
        if isinstance(node, (list, tuple)):
            return all(cls._needed_walk(item, names) for item in node)
        if hasattr(node, "__dataclass_fields__"):
            for field in fields(node):
                if not cls._needed_walk(getattr(node, field.name), names):
                    return False
        return True

    def _row_builder(
        self,
        table: Table,
        alias: str | None = None,
        fill_columns: bool = False,
        needed: set[str] | None = None,
    ):
        primary_key = table.primary_key()
        single_key = len(primary_key) == 1
        bigint_key = False
        if single_key:
            try:
                bigint_key = table.column(primary_key[0]).data_type == "bigint"
            except (KeyError, TypeError):
                pass
        qualified = (
            _QUALIFIED_PREFIX + alias.lower() + "." if alias is not None else None
        )
        qualified_keys = (
            [qualified + name.lower() for name in primary_key]
            if qualified is not None
            else None
        )
        qualified_vector = (
            qualified + table.vector.lower()
            if qualified is not None and table.vector is not None
            else None
        )
        has_rowid = self.adapter.has_rowid()
        qualified_rowid = qualified + "rowid" if qualified is not None else None
        columns = tuple(column.name for column in table.columns)
        lowered_names: dict[str, str] = {}
        single_name = primary_key[0] if single_key else None
        key_needed = (
            needed is None
            or "rowid" in needed
            or any(name.lower() in needed for name in primary_key)
        )
        vector_needed = (
            needed is None
            or table.vector is None
            or table.vector.lower() in needed
        )
        rowid_needed = needed is None or "rowid" in needed
        columns_fill = (
            tuple(name for name in columns if name.lower() in needed)
            if fill_columns and needed is not None
            else columns
        )

        cached_keys = None
        cached_fields = None

        def build(payload, storage_key, vector=None):
            nonlocal cached_keys, cached_fields
            row = {}
            if isinstance(payload, dict):
                if qualified is None:
                    row.update(payload)
                elif needed is None:
                    for name, value in payload.items():
                        row[name] = value
                        lowered = lowered_names.get(name)
                        if lowered is None:
                            lowered = name.lower()
                            lowered_names[name] = lowered
                        row[qualified + lowered] = value
                else:
                    keys_view = payload.keys()
                    if keys_view != cached_keys:
                        fields = []
                        for name in payload:
                            lowered = lowered_names.get(name)
                            if lowered is None:
                                lowered = name.lower()
                                lowered_names[name] = lowered
                            if lowered in needed:
                                fields.append((name, qualified + lowered))
                        cached_keys = keys_view
                        cached_fields = tuple(fields)
                    for name, qualified_name in cached_fields:
                        value = payload[name]
                        row[name] = value
                        row[qualified_name] = value
            if key_needed:
                if single_key:
                    if bigint_key:
                        try:
                            key_value = int(storage_key)
                        except (TypeError, ValueError):
                            key_value = storage_key
                    else:
                        key_value = storage_key
                    row[single_name] = key_value
                    if qualified_keys is not None:
                        row[qualified_keys[0]] = key_value
                    rowid = key_value
                else:
                    values = _decode_composite_key(str(storage_key))
                    for index, (name, value) in enumerate(
                        zip(primary_key, values)
                    ):
                        row[name] = value
                        if qualified_keys is not None:
                            row[qualified_keys[index]] = value
                    rowid = values[0] if isinstance(values, tuple) else values
            else:
                rowid = None
            if (
                table.vector is not None
                and vector is not None
                and vector_needed
            ):
                row[table.vector] = vector
                if qualified_vector is not None:
                    row[qualified_vector] = vector
            if has_rowid and rowid_needed:
                row["rowid"] = rowid
                if qualified_rowid is not None:
                    row[qualified_rowid] = rowid
            if fill_columns:
                for name in columns_fill:
                    if name not in row:
                        row[name] = None
                    if qualified is not None:
                        qualified_name = qualified + name.lower()
                        if qualified_name not in row:
                            row[qualified_name] = None
            return row

        return build

    @staticmethod
    def _simple_equality(conjunct):
        if not isinstance(conjunct, Binary) or conjunct.op not in ("=", "=="):
            return None
        if isinstance(conjunct.left, ColumnRef) and isinstance(
            conjunct.right, Literal
        ):
            if conjunct.right.value is not None:
                return conjunct.left.name, conjunct.right.value
        if isinstance(conjunct.right, ColumnRef) and isinstance(
            conjunct.left, Literal
        ):
            if conjunct.left.value is not None:
                return conjunct.right.name, conjunct.left.value
        return None

    def _collection_rows(
        self,
        table: Table,
        db=None,
        include_vectors: bool = True,
        alias: str | None = None,
        conjuncts=None,
        params=None,
        needed: set[str] | None = None,
        extra_filter: dict | list | None = None,
        extra_keys: list | tuple | None = None,
        fill_columns: bool = False,
    ) -> list[dict]:
        source = db or table.db or self.db
        build = self._row_builder(
            table, alias, needed=needed, fill_columns=fill_columns
        )
        qualified = (
            _QUALIFIED_PREFIX + alias.lower() + "." if alias is not None else None
        )
        simple = None
        compiled_conjuncts = None
        if conjuncts:
            simple = [self._simple_equality(item) for item in conjuncts]
            if any(item is None for item in simple):
                simple = None
            compiled = [self._compile_scalar(item, params) for item in conjuncts]
            if all(item is not None for item in compiled):
                compiled_conjuncts = compiled
        missing = object()

        def keep(payload) -> bool:
            if not conjuncts:
                return True
            probe = payload if isinstance(payload, dict) else {}
            if simple is not None:
                fallback = False
                for name, value in simple:
                    actual = probe.get(name, missing)
                    if actual is missing and "." in name:
                        actual = probe.get(_bare_name(name), missing)
                    if actual is missing:
                        return False
                    numeric = (
                        isinstance(actual, (int, float))
                        and not isinstance(actual, bool)
                        and isinstance(value, (int, float))
                        and not isinstance(value, bool)
                    )
                    if (
                        type(actual) is type(value)
                        or numeric
                        or (
                            isinstance(actual, str)
                            and isinstance(value, str)
                        )
                    ):
                        if actual != value:
                            return False
                    else:
                        fallback = True
                        break
                if not fallback:
                    return True
            if qualified is not None:
                probe = {
                    **probe,
                    **{
                        qualified + name.lower(): value
                        for name, value in probe.items()
                    },
                }
            if compiled_conjuncts is not None:
                return all(
                    evaluate(probe, None) for evaluate in compiled_conjuncts
                )
            return all(
                self._eval(conjunct, probe, params) for conjunct in conjuncts
            )

        if extra_keys and type(source) is MyceliumDB:
            source._check_open()
            store = source.store
            reader = _payload_reader(store)
            rows = []
            for key in sorted(extra_keys):
                if not self._table_key_visible(table, key):
                    continue
                if key not in store:
                    continue
                payload = reader(key)
                if not keep(payload):
                    continue
                rows.append(
                    build(
                        payload,
                        self._display_storage_key(table, key),
                        store.vector_for_key(key) if include_vectors else None,
                    )
                )
            return rows
        if extra_keys:
            internal_many = getattr(source, "_get_many_refs", None)
            if internal_many is not None:
                ordered = [
                    key
                    for key in sorted(extra_keys)
                    if self._table_key_visible(table, key)
                ]
                rows = []
                for key, item in zip(ordered, internal_many(ordered)):
                    if not item.found:
                        continue
                    if not keep(item.payload):
                        continue
                    rows.append(
                        build(
                            item.payload,
                            self._display_storage_key(table, key),
                            item.vector if include_vectors else None,
                        )
                    )
                return rows

        pushdowns = self._pushdown_chunks(
            table, conjuncts, params, extra_filter
        )
        scan_ref = getattr(source, "_scan_ref_page", None)
        if pushdowns and scan_ref is not None:
            rows = []
            for pushdown in pushdowns:
                after = None
                while True:
                    page = scan_ref(
                        prefix=table.prefix or None,
                        where=pushdown,
                        limit=max(1, len(source)),
                        after=after,
                        include_vectors=include_vectors,
                    )
                    for item in page.items:
                        if not self._table_key_visible(table, item.key):
                            continue
                        if not keep(item.payload):
                            continue
                        rows.append(
                            build(
                                item.payload,
                                self._display_storage_key(table, item.key),
                                item.vector if include_vectors else None,
                            )
                        )
                    if not page.has_more or page.next_after is None:
                        break
                    after = page.next_after
            return rows

        if (
            not conjuncts
            and not extra_filter
            and not extra_keys
            and not include_vectors
            and type(source) is MyceliumDB
        ):
            source._check_open()
            store = source.store
            rows = []
            prefix = table.prefix
            if prefix:
                prefix_length = len(prefix)
                for key, payload in _payload_rows(store):
                    if key.startswith(prefix):
                        rows.append(build(payload, key[prefix_length:]))
            elif store.has_key_separator(TABLE_SEPARATOR):
                for key, payload in _payload_rows(store):
                    if TABLE_SEPARATOR in key:
                        continue
                    rows.append(build(payload, key))
            else:
                for key, payload in _payload_rows(store):
                    rows.append(build(payload, key))
            return rows
        if not include_vectors:
            if type(source) is not MyceliumDB and scan_ref is not None:
                page = scan_ref(
                    prefix=table.prefix or None,
                    limit=max(1, len(source)),
                    include_vectors=False,
                )
                rows = []
                for item in page.items:
                    if not self._table_key_visible(table, item.key):
                        continue
                    if not keep(item.payload):
                        continue
                    rows.append(
                        build(
                            item.payload,
                            self._display_storage_key(table, item.key),
                        )
                    )
                return rows
            rows = []
            for key, payload in _payload_rows(source.store):
                if table.prefix and not key.startswith(table.prefix):
                    continue
                if not self._table_key_visible(table, key):
                    continue
                if not keep(payload):
                    continue
                rows.append(
                    build(payload, self._display_storage_key(table, key))
                )
            return rows
        if type(source) is MyceliumDB:
            source._check_open()
            store = source.store
            reader = _payload_reader(store)
            keys = store.ordered_keys()
            if table.prefix:
                keys = [key for key in keys if key.startswith(table.prefix)]
            rows = []
            for key in keys:
                if not self._table_key_visible(table, key):
                    continue
                payload = reader(key)
                if not keep(payload):
                    continue
                rows.append(
                    build(
                        payload,
                        self._display_storage_key(table, key),
                        store.vector_for_key(key),
                    )
                )
            return rows
        page = _scan_ref_page(
            source,
            prefix=table.prefix or None,
            limit=max(1, len(source)),
            include_vectors=True,
        )
        rows = []
        for item in page.items:
            if not self._table_key_visible(table, item.key):
                continue
            if not keep(item.payload):
                continue
            rows.append(
                build(
                    item.payload,
                    self._display_storage_key(table, item.key),
                    item.vector,
                )
            )
        return rows

    def _projection_columns(
        self,
        statement: SelectStatement,
        sources: list[SourceColumn],
        ctes: dict[str, Materialized] | None = None,
    ) -> list[ResultColumn]:
        columns = []
        for item in statement.items:
            if isinstance(item.expression, Star):
                for source in self._star_sources(sources, item.expression):
                    oid = source.oid
                    columns.append(ResultColumn(source.name, oid, TYPE_SIZES[oid]))
            else:
                oid = self._expression_oid(item.expression, sources, ctes or {})
                columns.append(
                    ResultColumn(
                        item.alias or _name_of(item.expression), oid, TYPE_SIZES[oid]
                    )
                )
        return columns

    def _distinct_on(self, rows, expressions, params) -> list[dict]:
        compiled = [self._compile_scalar(expression, params) for expression in expressions]
        if all(item is not None for item in compiled):
            evaluators = [lambda row, item=item: item(row, None) for item in compiled]
        else:
            evaluators = [
                lambda row, expression=expression: self._eval(
                    expression, row, params
                )
                for expression in expressions
            ]
        value_key = self._value_key
        seen = set()
        unique = []
        for row in rows:
            key = tuple(value_key(evaluate(row)) for evaluate in evaluators)
            if key in seen:
                continue
            seen.add(key)
            unique.append(row)
        return unique

    def _apply_windows(self, windows, rows, params) -> None:
        for window in windows:
            values = self._window_values(window, rows, params)
            hidden = _WINDOW_PREFIX + str(id(window))
            for row, value in zip(rows, values):
                row[hidden] = value

    def _window_sort_key(self, value, nulls_first=None, descending=False):
        if nulls_first is None:
            nulls_first = self.dialect.nulls_first
        return self._sort_key(value, nulls_first, descending)

    def _window_values(self, window: Window, rows, params) -> list:
        function = window.function
        name = function.name.lower().split(".")[-1]
        spec = window.spec
        partitions: dict[tuple, list[dict]] = {}
        for row in rows:
            key = tuple(
                self._value_key(self._eval(expression, row, params))
                for expression in spec.partition_by
            )
            partitions.setdefault(key, []).append(row)
        results: dict[int, object] = {}
        for group in partitions.values():
            ordered = list(group)
            for item in reversed(spec.order):
                nulls_first = self._order_nulls_first(item)
                ordered.sort(
                    key=lambda row, item=item, nulls_first=nulls_first: (
                        self._window_sort_key(
                            self._eval(item.expression, row, params),
                            nulls_first,
                            item.descending,
                        )
                    ),
                    reverse=item.descending,
                )
            order_keys = [
                tuple(
                    self._value_key(self._eval(item.expression, row, params))
                    for item in spec.order
                )
                for row in ordered
            ]
            rank = 0
            dense = 0
            previous_key = None
            for index, row in enumerate(ordered):
                if spec.order and (index == 0 or order_keys[index] != previous_key):
                    rank = index + 1
                    dense += 1
                    previous_key = order_keys[index]
                if not spec.order:
                    rank = 1
                    dense = 1
                if name == "row_number":
                    value = index + 1
                elif name == "rank":
                    value = rank
                elif name == "dense_rank":
                    value = dense
                elif name in ("first_value", "last_value", "nth_value"):
                    if not function.args:
                        raise SQLError(f"{name} needs an argument", "42883")
                    if spec.order:
                        frame = ordered[: index + 1]
                    else:
                        frame = ordered
                    if name == "first_value":
                        value = self._eval(function.args[0], frame[0], params)
                    elif name == "last_value":
                        value = self._eval(function.args[0], frame[-1], params)
                    else:
                        offset = self._eval(function.args[1], row, params)
                        try:
                            offset = int(offset)
                        except (TypeError, ValueError):
                            raise SQLError("nth_value offset must be an integer", "22023") from None
                        value = (
                            self._eval(function.args[0], frame[offset - 1], params)
                            if 0 < offset <= len(frame)
                            else None
                        )
                elif name in ("lag", "lead"):
                    if not function.args:
                        raise SQLError(f"{name} needs an argument", "42883")
                    offset = 1
                    if len(function.args) > 1:
                        offset = int(self._eval(function.args[1], row, params))
                    target = index - offset if name == "lag" else index + offset
                    if 0 <= target < len(ordered):
                        value = self._eval(function.args[0], ordered[target], params)
                    elif len(function.args) > 2:
                        value = self._eval(function.args[2], row, params)
                    else:
                        value = None
                elif name in AGGREGATES:
                    if function.within_group:
                        raise SQLError(
                            "ordered-set aggregates are not supported as window"
                            " functions",
                            "0A000",
                        )
                    if spec.frame is not None and (
                        "UNBOUNDED PRECEDING" not in spec.frame
                        or "CURRENT ROW" not in spec.frame
                    ):
                        raise SQLError(
                            f"unsupported window frame: {spec.frame}", "0A000"
                        )
                    frame = ordered[: index + 1] if spec.order else ordered
                    if function.filter is not None:
                        frame = [
                            candidate
                            for candidate in frame
                            if self._truth(
                                self._eval(function.filter, candidate, params)
                            )
                        ]
                    if name in ("group_concat", "string_agg"):
                        value = self._string_aggregate(
                            function, name, params, {}, frame
                        )
                    elif function.args and isinstance(function.args[0], Star):
                        if name != "count":
                            raise SQLError(f"{name}(*) is not valid", "42883")
                        value = len(frame)
                    else:
                        if name == "json_group_object":
                            raise SQLError(
                                "json_group_object is not supported as a window"
                                " function",
                                "0A000",
                            )
                        if len(function.args) != 1:
                            raise SQLError(f"{name} takes one argument", "42883")
                        values = [
                            self._eval(function.args[0], candidate, params)
                            for candidate in frame
                        ]
                        if name == "json_group_array":
                            kept = (
                                self._unique_values(values)
                                if function.distinct
                                else values
                            )
                            results[id(row)] = [_unwrap_value(item) for item in kept]
                            continue
                        if name in ("array_agg", "json_agg", "jsonb_agg"):
                            kept = (
                                self._unique_values(values)
                                if function.distinct
                                else values
                            )
                            if not kept:
                                value = None
                            elif name == "array_agg":
                                value = [_unwrap_value(item) for item in kept]
                            else:
                                value = _JsonRaw(
                                    _json_dump([_json_encode(item) for item in kept])
                                )
                            results[id(row)] = value
                            continue
                        present = [item for item in values if item is not None]
                        if function.distinct:
                            present = self._unique_values(present)
                        if name == "count":
                            value = len(present)
                        elif not present:
                            value = None
                        elif name == "sum":
                            self._require_numeric_aggregate(name, present)
                            value = sum(
                                self._aggregate_number(item) for item in present
                            )
                        elif name == "avg":
                            self._require_numeric_aggregate(name, present)
                            exact = all(
                                isinstance(item, int)
                                and not isinstance(item, bool)
                                for item in present
                            )
                            value = self._average_result(
                                sum(
                                    float(self._aggregate_number(item))
                                    for item in present
                                ),
                                len(present),
                                exact,
                            )
                        elif name in ("min", "max"):
                            value = self._aggregate_extreme(present, name)
                else:
                    raise SQLError(
                        f"window function does not exist: {function.name}", "42883"
                    )
                results[id(row)] = value
        return [results[id(row)] for row in rows]

    def _ordered(
        self, rows, order, params, statement, sources=None, limit=None, outputs=None
    ) -> list[dict]:
        alias_items = [
            (item.alias, item.expression)
            for item in statement.items
            if item.alias is not None and not _is_srf(item.expression)
        ]
        expanded_aliases = {
            item.alias.lower()
            for item in statement.items
            if item.alias is not None and _is_srf(item.expression)
        }
        compiled_aliases = [
            (alias, self._compile_scalar(expression, params), expression)
            for alias, expression in alias_items
        ]
        sort_key = self._sort_key
        for item in reversed(order):
            target = self._positional_expression(
                item.expression, statement, sources, "ORDER BY", outputs=outputs
            )
            for reference in _column_refs(target):
                if reference.name.lower().split(".")[-1] in expanded_aliases:
                    raise SQLError(
                        f"cannot order by the expanded column {reference.name}",
                        "0A000",
                    )
            nulls_first = self._order_nulls_first(item)
            descending = item.descending
            compiled = self._compile_scalar(target, params)
            if compiled_aliases:

                def value_for(row, compiled=compiled, target=target):
                    aliases = {}
                    for alias, alias_compiled, alias_expression in compiled_aliases:
                        if alias_compiled is not None:
                            aliases[alias] = alias_compiled(row, None)
                        else:
                            aliases[alias] = self._eval(
                                alias_expression, row, params
                            )
                    if compiled is not None:
                        return compiled(row, aliases)
                    return self._eval(target, row, params, aliases)

            else:

                def value_for(row, compiled=compiled, target=target):
                    if compiled is not None:
                        return compiled(row, None)
                    return self._eval(target, row, params)

            def key(row, value_for=value_for, nulls_first=nulls_first, descending=descending):
                return sort_key(value_for(row), nulls_first, descending)

            if len(order) == 1 and limit is not None and 0 <= limit < len(rows):
                if descending:
                    rows = heapq.nlargest(limit, rows, key=key)
                else:
                    rows = heapq.nsmallest(limit, rows, key=key)
            else:
                rows = sorted(rows, key=key, reverse=descending)
        return rows

    def _limit_value(self, expression, params, label: str) -> int | None:
        value = self._eval(expression, {}, params)
        if isinstance(value, bool):
            raise SQLError(f"{label} must be an integer", "42601")
        try:
            number = int(value)
        except (TypeError, ValueError, OverflowError) as error:
            raise SQLError(f"{label} must be an integer", "42601") from error
        if isinstance(value, float) and not value.is_integer():
            raise SQLError(f"{label} must be an integer", "42601")
        if number < 0:
            if label == "LIMIT" and self.adapter.negative_limit_is_unbounded():
                return None
            raise SQLError(f"{label} must not be negative", "42601")
        return number

    def _truth(self, value) -> bool:
        return self.adapter.truth(value) is True

    def _bool3(self, value):
        return self.adapter.truth(value)

    def _not3(self, value):
        truth = self._bool3(value)
        return None if truth is None else not truth

    def _negate3(self, value):
        if value is None:
            return None
        if isinstance(value, _Interval):
            return _Interval(-value.months, -value.days, -value.seconds)
        if isinstance(value, _Temporal):
            raise SQLError(f"operator does not exist: - {value.kind}", "42883")
        return -self.adapter.numeric_operand(value)

    def _and3(self, left, right):
        left = self._bool3(left)
        if left is False:
            return False
        right = self._bool3(right)
        if right is False:
            return False
        if left is None or right is None:
            return None
        return True

    def _or3(self, left, right):
        left = self._bool3(left)
        if left is True:
            return True
        right = self._bool3(right)
        if right is True:
            return True
        if left is None or right is None:
            return None
        return False

    def _compare3(self, op, left_expr, right_expr, left, right):
        if left is None or right is None:
            return None
        if isinstance(left, _RowValue) or isinstance(right, _RowValue):
            return self._compare_rows(op, left_expr, right_expr, left, right)
        if isinstance(left, _Collated) or isinstance(right, _Collated):
            collated = left if isinstance(left, _Collated) else right
            left_key = (
                left.key
                if isinstance(left, _Collated)
                else self._collation_key(collated.collation, left)
            )
            right_key = (
                right.key
                if isinstance(right, _Collated)
                else self._collation_key(collated.collation, right)
            )
            left, right = left_key, right_key
        else:
            left, right = self.adapter.compare_values(
                left_expr,
                right_expr,
                left,
                right,
                self._expression_affinity,
            )
        if op == "=":
            return left == right
        if op in ("!=", "<>"):
            return left != right
        if op == "<":
            return left < right
        if op == "<=":
            return left <= right
        if op == ">":
            return left > right
        return left >= right

    @staticmethod
    def _reject_row_values(payload) -> None:
        if not isinstance(payload, dict):
            return
        for value in payload.values():
            if isinstance(value, _RowValue) or (
                isinstance(value, (list, tuple))
                and any(isinstance(item, _RowValue) for item in value)
            ):
                raise SQLError("cannot store a row value in a column", "42804")

    def _compare_rows(self, op, left_expr, right_expr, left, right):
        if not isinstance(left, _RowValue) or not isinstance(right, _RowValue):
            raise SQLError("cannot compare a row value with a non-row value", "42804")
        if len(left.values) != len(right.values):
            raise SQLError(
                "unequal number of entries in row expressions "
                f"({len(left.values)} and {len(right.values)})",
                "42601",
            )
        if op in ("=", "!=", "<>"):
            unknown = False
            for first, second in zip(left.values, right.values):
                verdict = self._compare3("=", left_expr, right_expr, first, second)
                if verdict is None:
                    unknown = True
                elif not verdict:
                    return op != "="
            return None if unknown else op == "="
        for first, second in zip(left.values, right.values):
            less = self._compare3("<", left_expr, right_expr, first, second)
            if less is None:
                return None
            if less:
                return op in ("<", "<=")
            greater = self._compare3(">", left_expr, right_expr, first, second)
            if greater is None:
                return None
            if greater:
                return op in (">", ">=")
        return op in ("<=", ">=")

    def _subquery_members(self, subquery: SubqueryExpr, row, params, purpose="IN"):
        """Run a subquery for the current row and return its rows as tuples."""
        previous_scope = self._cte_scope
        try:
            result = self._select(
                subquery.select,
                params,
                None,
                self._cte_scope,
                outer_row=row,
            )
        finally:
            self._cte_scope = previous_scope
        if not result.columns:
            raise SQLError(f"subquery has no columns for {purpose}", "42601")
        return [tuple(values) for values in result.rows]

    def _subquery_terms(
        self, subquery: SubqueryExpr, row, params, purpose: str, width: int = 1
    ):
        """Run a subquery for the current row and return one comparison term per row.

        A multi-column result is a row value per row under `Dialect.row_subquery`,
        which is how `(a, b) = ANY (SELECT x, y ...)` compares whole rows. A
        column count that does not match the left operand stays `42601`.
        """
        previous_scope = self._cte_scope
        try:
            result = self._select(
                subquery.select,
                params,
                None,
                self._cte_scope,
                outer_row=row,
            )
        finally:
            self._cte_scope = previous_scope
        if not result.columns:
            raise SQLError(f"subquery has no columns for {purpose}", "42601")
        if len(result.columns) == 1 and width == 1:
            return [values[0] for values in result.rows]
        if not self.dialect.row_subquery or len(result.columns) > width:
            raise SQLError(f"subquery has too many columns for {purpose}", "42601")
        if len(result.columns) != width:
            raise SQLError(
                f"unequal number of entries in row expressions "
                f"({width} and {len(result.columns)})",
                "42601",
            )
        names = tuple(column.name for column in result.columns)
        return [_RowValue(values, names) for values in result.rows]

    def _any_all3(self, op, kind, left_expr, array_expr, left, values):
        if values is None:
            return None
        if not isinstance(values, (list, tuple)):
            raise SQLError(
                "op ANY/ALL (array) requires an array on the right side", "42809"
            )
        # An empty set decides the quantified comparison on its own: the fold has
        # no element to compare, so the NULL test on the scalar never runs.
        if not values:
            return False if kind == "ANY" else True
        if left is None:
            return None
        unknown = False
        for value in values:
            verdict = self._compare3(op, left_expr, array_expr, left, value)
            if verdict is None:
                unknown = True
                continue
            if kind == "ANY" and verdict:
                return True
            if kind == "ALL" and not verdict:
                return False
        if unknown:
            return None
        return False if kind == "ANY" else True

    def _in3(self, left_expr, candidate_exprs, left, candidates):
        if not candidates:
            return False
        if left is None:
            return None
        present_exprs = [
            expr
            for expr, value in zip(candidate_exprs, candidates)
            if value is not None
        ]
        present = [value for value in candidates if value is not None]
        if isinstance(left, _Collated) or isinstance(left, _RowValue) or any(
            isinstance(value, (_Collated, _RowValue)) for value in present
        ):
            unknown = False
            for expr, value in zip(present_exprs, present):
                verdict = self._compare3("=", left_expr, expr, left, value)
                if verdict is True:
                    return True
                if verdict is None:
                    # A row comparison can be unknown even when the candidate
                    # tuple itself is not NULL. IN stays unknown unless a later
                    # member matches exactly.
                    unknown = True
            if unknown:
                return None
        elif self.adapter.contains(
            left_expr,
            present_exprs,
            left,
            present,
            self._expression_affinity,
        ):
            return True
        if len(present) != len(candidates):
            return None
        return False

    def _between3(self, left_expr, low_expr, high_expr, left, low, high):
        return self._and3(
            self._compare3(">=", left_expr, low_expr, left, low),
            self._compare3("<=", left_expr, high_expr, left, high),
        )

    def _column_affinity(self, name: str) -> str | None:
        if self._affinity_cache is None:
            self._affinity_cache = self._build_affinity_cache()
        return self._affinity_cache.get(name.lower())

    def _build_affinity_cache(self) -> dict[str, str]:
        """Map every column name to the affinity its declarations agree on.

        An untyped column from an implicit schema (the default ``documents``
        table) is a weaker claim than a declared one, so a declared affinity
        wins over it. Two declared affinities that disagree leave the bare name
        ambiguous, which is what an unqualified reference across those two
        tables is.
        """
        affinities: dict[str, str] = {}
        declared: dict[str, bool] = {}
        ambiguous: set[str] = set()
        for table in self.catalog.tables.values():
            for column in table.columns:
                affinity = affinity_for(column.declared_type or column.data_type)
                is_declared = bool(column.declared_type)
                for key in (
                    column.name.lower(),
                    f"{table.name.lower()}.{column.name.lower()}",
                ):
                    if key in ambiguous:
                        continue
                    previous = affinities.get(key)
                    if previous is None:
                        affinities[key] = affinity
                        declared[key] = is_declared
                    elif previous == affinity:
                        declared[key] = declared[key] or is_declared
                    elif is_declared and not declared[key]:
                        affinities[key] = affinity
                        declared[key] = True
                    elif declared[key] and not is_declared:
                        continue
                    else:
                        ambiguous.add(key)
                        affinities.pop(key, None)
                        declared.pop(key, None)
        return affinities

    def _expression_affinity(self, expression) -> str | None:
        if not isinstance(expression, ColumnRef):
            return None
        return self._column_affinity(expression.name)

    def _collation_kind(self, name: str) -> str:
        key = name.lower()
        if self.dialect.name == "sqlite":
            if key in ("nocase", "rtrim", "binary"):
                return key
        elif self.dialect.name == "postgres":
            if key in ("c", "posix", "default", "ucs_basic"):
                return "identity"
        elif self.dialect.name == "mysql":
            if key in ("binary",) or key.endswith("_bin"):
                return "identity"
            if key.endswith("_ci"):
                return "mysql_ci"
        raise SQLError(f"collation {name!r} does not exist", "42704")

    def _collation_key(self, name: str, value):
        if not isinstance(value, str):
            return value
        kind = self._collation_kind(name)
        if kind == "nocase":
            return value.casefold()
        if kind == "rtrim":
            return value.rstrip(" ")
        if kind == "mysql_ci":
            return self.adapter.collation_key(value)
        return value

    def _collation_like_key(self, name: str, value):
        if not isinstance(value, str):
            return value
        kind = self._collation_kind(name)
        if kind == "nocase":
            return value.lower()
        if kind == "rtrim":
            return value.rstrip(" ")
        if kind == "mysql_ci":
            return self.adapter.like_collation_key(value)
        return value

    def _collation_case_insensitive(self, name: str) -> bool:
        return self._collation_kind(name) in ("nocase", "mysql_ci")

    def _lookup_row(self, row: dict, name: str):
        if "." in name:
            key = _QUALIFIED_PREFIX + name
            if key in row:
                return True, row[key]
            return False, None
        if name in row:
            value = row[name]
            if value is AMBIGUOUS:
                raise SQLError(f"column reference {name!r} is ambiguous", "42702")
            return True, value
        matches = [
            candidate
            for candidate in row
            if candidate.startswith(_QUALIFIED_PREFIX)
            and candidate.endswith("." + name)
        ]
        if len(matches) == 1:
            return True, row[matches[0]]
        if len(matches) > 1:
            raise SQLError(f"column reference {name!r} is ambiguous", "42702")
        return False, None

    def _set_alias_orders(self, sources) -> None:
        orders: dict[str, list] = {}
        for source in sources:
            if not source.visible:
                continue
            orders.setdefault(source.alias.lower(), []).append(
                (source.name, (_qualify(source.alias, source.name), source.name.lower()))
            )
        self._alias_orders = orders

    def _alias_row(self, row: dict, name: str):
        """The row of a table alias, for ``ROW_TO_JSON(d)`` and bare ``d`` (D3)."""
        names, values = [], []
        for label, keys in self._alias_orders.get(name, ()):
            for key in keys:
                if key in row:
                    names.append(label)
                    values.append(row[key])
                    break
        if names:
            return _RowValue(values, names)
        prefix = f"{_QUALIFIED_PREFIX}{name}."
        pairs = [
            (key[len(prefix) :], value)
            for key, value in row.items()
            if key.startswith(prefix)
        ]
        if not pairs:
            return None
        return _RowValue([value for _, value in pairs], [key for key, _ in pairs])

    def _column_value(self, expression: ColumnRef, row: dict, aliases: dict):
        if expression.name in aliases:
            return aliases[expression.name]
        name = expression.name.lower()
        if name in aliases:
            return aliases[name]
        found, value = self._lookup_row(row, name)
        if found:
            return value
        for trigger_row in reversed(self._trigger_rows):
            found, value = self._lookup_row(trigger_row, name)
            if found:
                return value
        for outer in reversed(self._outer_rows):
            found, value = self._lookup_row(outer, name)
            if found:
                return value
        if name in (
            "current_date",
            "current_time",
            "current_timestamp",
            "localtime",
            "localtimestamp",
            "curdate",
            "curtime",
        ):
            return _current_temporal(name)
        if name in ("current_user", "session_user"):
            return "test"
        if name == "current_database":
            return "mycelium"
        alias_row = self._alias_row(row, name)
        if alias_row is not None:
            return alias_row
        raise SQLError(f"column does not exist: {expression.name}", "42703")

    def _eval_series(self, expression, rows, params, aliases):
        """Evaluate one expression across rows, resolving a column once.

        ``_eval`` resolves the column key on every row, which is most of the
        cost of an aggregate over a wide result. A plain column resolves to one
        row key, so it is found once and read directly; anything unusual (an
        alias, a trigger or outer row, an ambiguous name) falls back.
        """
        if (
            isinstance(expression, ColumnRef)
            and rows
            and not self._trigger_rows
            and not self._outer_rows
        ):
            name = expression.name.lower()
            if expression.name not in aliases and name not in aliases:
                first = rows[0]
                keys = (
                    (_QUALIFIED_PREFIX + name,) if "." in name else (name,)
                )
                if "." not in name:
                    suffix = "." + name
                    matches = [
                        candidate
                        for candidate in first
                        if candidate.startswith(_QUALIFIED_PREFIX)
                        and candidate.endswith(suffix)
                    ]
                    if len(matches) == 1:
                        keys = keys + (matches[0],)
                for key in keys:
                    if key not in first:
                        continue
                    values = [row.get(key, _MISSING) for row in rows]
                    if any(
                        value is _MISSING or value is AMBIGUOUS
                        for value in values
                    ):
                        break
                    return values
        return [self._eval(expression, row, params, aliases, rows) for row in rows]

    def _eval(
        self,
        expression,
        row: dict,
        params,
        aliases: dict | None = None,
        group_rows=None,
    ):
        aliases = aliases or {}
        if isinstance(expression, Literal):
            return expression.value
        if isinstance(expression, DefaultValue):
            raise SQLError("DEFAULT is not allowed in this context", "42601")
        if isinstance(expression, Cast):
            value = self._eval(
                expression.expression, row, params, aliases, group_rows
            )
            if value is None:
                return None
            data_type = self.adapter.cast_type(expression.data_type)
            if isinstance(value, _RowValue):
                if data_type.lower().split("(", 1)[0].strip() in _TEXT_TYPES:
                    return str(value)
                raise SQLError(
                    f"cannot cast a row value to {data_type}", "42804"
                )
            return self.adapter.cast_value(
                value, data_type, expression.data_type
            )
        if isinstance(expression, Collate):
            value = _unwrap_value(
                self._eval(
                    expression.expression, row, params, aliases, group_rows
                )
            )
            if value is None:
                return None
            self._collation_kind(expression.name)
            return _Collated(
                value,
                self._collation_key(expression.name, value),
                self._collation_like_key(expression.name, value),
                self._collation_case_insensitive(expression.name),
                expression.name,
            )
        if isinstance(expression, Param):
            return self._param(params, expression.name)
        if isinstance(expression, VariableRef):
            return self._variable(expression.name)
        if isinstance(expression, SubqueryExpr):
            previous_scope = self._cte_scope
            try:
                result = self._select(
                    expression.select,
                    params,
                    None,
                    self._cte_scope,
                    outer_row=row,
                )
            finally:
                self._cte_scope = previous_scope
            width = len(result.columns)
            if width > 1 and self.dialect.row_subquery:
                if len(result.rows) > 1:
                    raise SQLError(
                        "more than one row returned by a subquery used as an expression",
                        "21000",
                    )
                if not result.rows:
                    return None
                names = tuple(column.name for column in result.columns)
                return _RowValue(result.rows[0], names)
            if width != 1:
                raise SQLError("subquery must return only one column", "42601")
            if len(result.rows) > 1:
                raise SQLError(
                    "more than one row returned by a subquery used as an expression",
                    "21000",
                )
            return result.rows[0][0] if result.rows else None
        if isinstance(expression, CaseExpr):
            if expression.operand is not None:
                value = self._eval(
                    expression.operand, row, params, aliases, group_rows
                )
                for when, then in expression.branches:
                    candidate = self._eval(
                        when, row, params, aliases, group_rows
                    )
                    if (
                        self._compare3(
                            "=", expression.operand, when, value, candidate
                        )
                        is True
                    ):
                        return self._eval(
                            then, row, params, aliases, group_rows
                        )
            else:
                for when, then in expression.branches:
                    if self._truth(
                        self._eval(when, row, params, aliases, group_rows)
                    ):
                        return self._eval(
                            then, row, params, aliases, group_rows
                        )
            if expression.otherwise is None:
                return None
            return self._eval(
                expression.otherwise, row, params, aliases, group_rows
            )
        if isinstance(expression, Exists):
            previous_scope = self._cte_scope
            try:
                result = self._select(
                    expression.select,
                    params,
                    None,
                    self._cte_scope,
                    outer_row=row,
                )
            finally:
                self._cte_scope = previous_scope
            return bool(result.rows)
        if isinstance(expression, ArraySubscript):
            value = self._eval(expression.value, row, params, aliases, group_rows)
            lower = (
                None
                if expression.lower is None
                else self._eval(expression.lower, row, params, aliases, group_rows)
            )
            upper = (
                None
                if expression.upper is None
                else self._eval(expression.upper, row, params, aliases, group_rows)
            )
            return _subscript(expression.value, value, lower, upper, expression.is_slice)
        if isinstance(expression, ColumnRef):
            return self._column_value(expression, row, aliases)
        if isinstance(expression, Star):
            raise SQLError("* is only valid in a select list", "42601")
        if isinstance(expression, Unary):
            value = self._eval(expression.operand, row, params, aliases, group_rows)
            if expression.op == "NOT":
                return self._not3(value)
            if expression.op == "-":
                return self._negate3(value)
            if expression.op == "IS NULL":
                if isinstance(value, _RowValue):
                    return all(field is None for field in value.values)
                return value is None
            if expression.op == "IS NOT NULL":
                if isinstance(value, _RowValue):
                    return all(field is not None for field in value.values)
                return value is not None
            raise SQLError(f"unsupported unary operator: {expression.op}", "42883")
        if isinstance(expression, Binary):
            if expression.op == "IN" and isinstance(expression.right, SubqueryExpr):
                left = self._eval(
                    expression.left, row, params, aliases, group_rows
                )
                members = self._subquery_members(expression.right, row, params)
                if (
                    members
                    and len(members[0]) > 1
                    and not isinstance(left, _RowValue)
                ):
                    raise SQLError("subquery has too many columns for IN", "42601")
                if not members:
                    return False
                if len(members[0]) > 1 or isinstance(left, _RowValue):
                    names = getattr(left, "names", ())
                    candidates = [
                        _RowValue(member, names) if names else _RowValue(member)
                        for member in members
                    ]
                else:
                    candidates = [member[0] for member in members]
                return self._in3(
                    expression.left,
                    [None] * len(candidates),
                    left,
                    candidates,
                )
            if expression.op in ("AND", "OR"):
                left = self._eval(
                    expression.left, row, params, aliases, group_rows
                )
                if expression.op == "AND" and self._bool3(left) is False:
                    return False
                if expression.op == "OR" and self._bool3(left) is True:
                    return True
                right = self._eval(
                    expression.right, row, params, aliases, group_rows
                )
                return (
                    self._and3(left, right)
                    if expression.op == "AND"
                    else self._or3(left, right)
                )
            if expression.op == "<->":
                left = self._eval(expression.left, row, params, aliases, group_rows)
                right = self._eval(expression.right, row, params, aliases, group_rows)
                left_array = np.asarray(left, dtype=float)
                if isinstance(right, (str, list, tuple, np.ndarray)):
                    right = _as_vector(right, len(left_array))
                return _distance(left_array, right, "l2")
            if expression.op == "<=>":
                left = self._eval(expression.left, row, params, aliases, group_rows)
                right = self._eval(expression.right, row, params, aliases, group_rows)
                return _sql_null_safe_equal(
                    self.adapter, expression.left, expression.right, left, right
                )
            if expression.op in ("IS DISTINCT FROM", "IS NOT DISTINCT FROM"):
                left = self._eval(expression.left, row, params, aliases, group_rows)
                right = self._eval(expression.right, row, params, aliases, group_rows)
                equal = _sql_null_safe_equal(
                    self.adapter, expression.left, expression.right, left, right
                )
                return not equal if expression.op == "IS DISTINCT FROM" else equal
            if expression.op == "||":
                left = self._eval(expression.left, row, params, aliases, group_rows)
                right = self._eval(expression.right, row, params, aliases, group_rows)
                if self.dialect.pipe_operator == "or":
                    return self._or3(left, right)
                if isinstance(left, (list, tuple)) or isinstance(right, (list, tuple)):
                    return _array_concat(left, right)
                if left is None or right is None:
                    return None
                if self.dialect.pipe_requires_text and not all(
                    isinstance(value, (str, bytes)) for value in (left, right)
                ):
                    raise SQLError(
                        "operator does not exist: non-text || non-text", "42883"
                    )
                left_text = str(left)
                right_text = str(right)
                if len(left_text) + len(right_text) > _MAX_TEXT_RESULT:
                    raise SQLError("requested string is too large", "54000")
                return left_text + right_text
            left = self._eval(expression.left, row, params, aliases, group_rows)
            if isinstance(expression.right, AnyAll):
                target = expression.right.value
                values = (
                    self._subquery_terms(
                        target,
                        row,
                        params,
                        "ANY/ALL",
                        len(left.values) if isinstance(left, _RowValue) else 1,
                    )
                    if isinstance(target, SubqueryExpr)
                    else self._eval(target, row, params, aliases, group_rows)
                )
                return self._any_all3(
                    expression.op,
                    expression.right.kind,
                    expression.left,
                    target,
                    left,
                    values,
                )
            right = self._eval(expression.right, row, params, aliases, group_rows)
            if expression.op in ("=", "!=", "<>", "<", "<=", ">", ">="):
                return self._compare3(
                    expression.op,
                    expression.left,
                    expression.right,
                    left,
                    right,
                )
            if expression.op in ("LIKE", "ILIKE"):
                if left is None or right is None:
                    return None
                escape = (
                    self._eval(expression.escape, row, params, aliases, group_rows)
                    if expression.escape is not None
                    else self.dialect.like_default_escape
                )
                return self._like3(expression.op, left, right, escape)
            if expression.op == "GLOB":
                return self._glob3(left, right)
            if expression.op in ("->", "->>"):
                extracted = _json_extract(left, right)
                if expression.op == "->" and isinstance(extracted, (dict, list)):
                    return _json_text(extracted)
                return extracted
            if expression.op in ("#>", "#>>"):
                if left is None or right is None:
                    return None
                extracted = _json_path_lookup(left, _json_path_keys(right))
                return (
                    _json_scalar_text(extracted)
                    if expression.op == "#>>"
                    else extracted
                )
            if expression.op in ("@>", "<@"):
                if left is None or right is None:
                    return None
                return (
                    _json_contains(left, right)
                    if expression.op == "@>"
                    else _json_contains(right, left)
                )
            if expression.op in ("?", "?|", "?&"):
                if left is None or right is None:
                    return None
                keys = (
                    [right]
                    if expression.op == "?"
                    else _json_path_keys(right)
                )
                if expression.op == "?&":
                    return all(_json_exists(left, [key]) for key in keys)
                return _json_exists(left, keys)
            if expression.op == "IN":
                candidates = [
                    self._eval(value, row, params, aliases, group_rows)
                    for value in expression.right.values
                ]
                return self._in3(
                    expression.left,
                    expression.right.values,
                    left,
                    candidates,
                )
            if expression.op == "BETWEEN":
                low = self._eval(
                    expression.right.values[0], row, params, aliases, group_rows
                )
                high = self._eval(
                    expression.right.values[1], row, params, aliases, group_rows
                )
                return self._between3(
                    expression.left,
                    expression.right.values[0],
                    expression.right.values[1],
                    left,
                    low,
                    high,
                )
            if expression.op in ("+", "-", "*", "/", "%"):
                return self._arithmetic3(expression.op, left, right)
            raise SQLError(f"unsupported operator: {expression.op}", "42883")
        if isinstance(expression, RowExpr):
            return _RowValue(
                tuple(
                    self._eval(value, row, params, aliases, group_rows)
                    for value in expression.values
                )
            )
        if isinstance(expression, FieldAccess):
            value = self._eval(expression.row, row, params, aliases, group_rows)
            if value is None:
                return None
            if not isinstance(value, _RowValue):
                raise SQLError(
                    f"column notation .{expression.name} applied to type "
                    f"{_type_label(value)}, which is not a composite type",
                    "42809",
                )
            return value.field(expression.name)
        if isinstance(expression, RowField):
            value = self._eval(expression.row, row, params, aliases, group_rows)
            if not isinstance(value, _RowValue):
                raise SQLError(
                    "source for a multiple-column UPDATE item must be a "
                    "sub-SELECT or ROW() expression",
                    "42601",
                )
            if len(value.values) != expression.width:
                raise SQLError(
                    "number of columns does not match number of values "
                    f"for {expression.column} (expected {expression.width}, "
                    f"got {len(value.values)})",
                    "42601",
                )
            return value.values[expression.index]
        if isinstance(expression, ListExpr):
            return [
                self._eval(value, row, params, aliases, group_rows)
                for value in expression.values
            ]
        if isinstance(expression, TupleExpr):
            return tuple(
                self._eval(value, row, params, aliases, group_rows)
                for value in expression.values
            )
        if isinstance(expression, Window):
            hidden = _WINDOW_PREFIX + str(id(expression))
            if hidden in row:
                return row[hidden]
            raise SQLError(
                "window function is only valid in a SELECT list or ORDER BY", "42P20"
            )
        if isinstance(expression, Function):
            return self._function(expression, row, params, aliases, group_rows)
        raise SQLError(f"unsupported expression: {expression.__class__.__name__}", "42601")

    def _numeric_type(self, data_type) -> bool:
        return _oid_for_type(str(data_type or "")) in _NUMERIC_OIDS

    def _aggregate_number(self, value):
        if self.dialect.name in ("sqlite", "mysql"):
            if isinstance(value, (int, float)):
                return value
            if isinstance(value, str):
                return numeric_value(value)
            return 0
        return value

    def _refuses_non_numeric_aggregate(self) -> bool:
        """PostgreSQL has no sum(text) or avg(text); MySQL and SQLite coerce."""
        return self.dialect.name not in ("sqlite", "mysql")

    def _require_numeric_aggregate(self, name, present):
        """Name the offending type instead of concatenating or leaking a bound error."""
        if not self._refuses_non_numeric_aggregate():
            return
        for item in present:
            value = _unwrap_value(item)
            if isinstance(value, bool):
                kind = "boolean"
            elif isinstance(value, (int, float)):
                continue
            elif isinstance(value, str):
                kind = "text"
            elif isinstance(value, (bytes, bytearray, memoryview)):
                kind = "bytea"
            else:
                kind = type(value).__name__
            raise SQLError(f"function {name}({kind}) does not exist", "42883")

    def _aggregate_extreme(self, present, name):
        if self.dialect.name in ("sqlite", "mysql") or any(
            isinstance(value, _Collated) for value in present
        ):
            return (
                min(present, key=lambda value: self._sort_key(value, False, False))
                if name == "min"
                else max(
                    present,
                    key=lambda value: self._sort_key(value, False, False),
                )
            )
        try:
            return min(present) if name == "min" else max(present)
        except TypeError:
            raise SQLError(f"cannot compare values for {name}", "42883") from None

    def _string_aggregate(self, expression, name, params, aliases, group_rows):
        if name == "group_concat":
            if self.dialect.name not in ("mysql", "sqlite"):
                raise SQLError("function does not exist: group_concat", "42883")
            if self.dialect.name == "mysql":
                if not expression.args:
                    raise SQLError("group_concat takes at least one argument", "42883")
                arguments = tuple(expression.args)
                separator_expression = expression.separator
            else:
                if len(expression.args) not in (1, 2):
                    raise SQLError("group_concat takes one or two arguments", "42883")
                arguments = (expression.args[0],)
                separator_expression = (
                    expression.args[1]
                    if len(expression.args) == 2
                    else expression.separator
                )
        else:
            if self.dialect.name != "postgres":
                raise SQLError("function does not exist: string_agg", "42883")
            if len(expression.args) != 2:
                raise SQLError("string_agg takes two arguments", "42883")
            arguments = (expression.args[0],)
            separator_expression = expression.args[1]

        if any(_is_aggregate(argument) for argument in arguments) or any(
            _is_aggregate(item.expression) for item in expression.order_by
        ):
            raise SQLError("aggregate functions cannot be nested", "42803")
        if separator_expression is not None and _is_aggregate(separator_expression):
            raise SQLError("aggregate functions cannot be nested", "42803")
        ordered = bool(expression.order_by)
        records = []
        values = []
        seen = set() if expression.distinct else None
        total = 0
        separator = None
        for row in group_rows:
            row_values = tuple(
                self._eval(argument, row, params, aliases, group_rows)
                for argument in arguments
            )
            if all(value is None for value in row_values):
                continue
            if seen is not None:
                key = tuple(self._value_key(value) for value in row_values)
                if key in seen:
                    continue
                seen.add(key)
            text = "".join(
                str(_unwrap_value(value))
                for value in row_values
                if value is not None
            )
            if total + len(text) > _MAX_TEXT_RESULT:
                raise SQLError("string aggregate result is too large", "54000")
            total += len(text)
            if separator_expression is not None and separator is None:
                separator = self._eval(
                    separator_expression, row, params, aliases, group_rows
                )
            if not ordered:
                values.append(text)
                continue
            keys = tuple(
                self._eval(item.expression, row, params, aliases, group_rows)
                for item in expression.order_by
            )
            records.append((text, keys))
        if ordered:
            if not records:
                return None
            for index in range(len(expression.order_by) - 1, -1, -1):
                item = expression.order_by[index]
                nulls_first = self._order_nulls_first(item)

                def record_key(record, index=index, nulls_first=nulls_first, item=item):
                    return self._sort_key(
                        record[1][index], nulls_first, item.descending
                    )

                records.sort(key=record_key, reverse=item.descending)
            values = [record[0] for record in records]
        if not values:
            return None
        if separator_expression is None:
            separator = ","
        elif separator is None:
            separator = self._eval(
                separator_expression, group_rows[0], params, aliases, group_rows
            )
        separator = _unwrap_value(separator)
        if separator is None:
            return None
        separator_text = str(separator)
        if len(values) > 1 and separator_text:
            extra = len(separator_text) * (len(values) - 1)
            if total + extra > _MAX_TEXT_RESULT:
                raise SQLError("string aggregate result is too large", "54000")
        return separator_text.join(values)

    def _ordered_set_aggregate(
        self, expression: Function, name: str, params, aliases, group_rows
    ):
        """Evaluate `percentile_cont`, `percentile_disc`, or `mode`.

        The ordered input comes from `WITHIN GROUP (ORDER BY ...)`; the direct
        argument is a constant fraction (or an array of fractions). NULL inputs
        are ignored, as PostgreSQL does, and an empty group returns NULL.
        """
        if name not in ORDERED_SET_AGGREGATES:
            raise SQLError(
                f"WITHIN GROUP is not allowed with aggregate function {name}",
                "42809",
            )
        if expression.distinct:
            raise SQLError("DISTINCT is not supported with WITHIN GROUP", "0A000")
        if len(expression.within_group) != 1:
            raise SQLError(
                f"{name} takes exactly one WITHIN GROUP ordering expression",
                "42883",
            )
        expected = 0 if name == "mode" else 1
        if len(expression.args) != expected:
            raise SQLError(f"function does not exist: {name}", "42883")
        for argument in expression.args:
            if any(_column_refs(argument)):
                raise SQLError(
                    "direct arguments of an ordered-set aggregate cannot"
                    " reference columns",
                    "42803",
                )
            if _is_aggregate(argument):
                raise SQLError("aggregate functions cannot be nested", "42803")
        if expression.filter is not None:
            group_rows = [
                row
                for row in group_rows
                if self._truth(self._eval(expression.filter, row, params, aliases))
            ]
        item = expression.within_group[0]
        if _is_aggregate(item.expression):
            raise SQLError("aggregate functions cannot be nested", "42803")
        nulls_first = self._order_nulls_first(item)
        entries = []
        for row in group_rows:
            value = self._eval(item.expression, row, params, aliases, group_rows)
            if value is None:
                continue
            entries.append(
                (value, self._sort_key(value, nulls_first, item.descending))
            )
        entries.sort(key=lambda entry: entry[1], reverse=item.descending)
        values = [_unwrap_value(value) for value, _key in entries]
        if name == "mode":
            if not values:
                return None
            counts: dict = {}
            order: list = []
            for value in values:
                key = self._value_key(value)
                if key not in counts:
                    counts[key] = 0
                    order.append(key)
                counts[key] += 1
            best = order[0]
            for key in order[1:]:
                if counts[key] > counts[best]:
                    best = key
            return next(
                value for value in values if self._value_key(value) == best
            )
        if not values:
            return None
        fraction = self._eval(expression.args[0], group_rows[0], params, aliases)
        if isinstance(fraction, (list, tuple)):
            return [
                self._percentile(name, values, part)
                for part in fraction
            ]
        return self._percentile(name, values, fraction)

    def _percentile(self, name: str, values: list, fraction):
        fraction = _unwrap_value(fraction)
        if fraction is None:
            return None
        if isinstance(fraction, bool) or not isinstance(fraction, (int, float)):
            raise SQLError(
                f"percentile fraction must be a number, not {type(fraction).__name__}",
                "42883",
            )
        if not 0.0 <= float(fraction) <= 1.0:
            raise SQLError(
                f"percentile value {fraction} is not between 0 and 1", "22003"
            )
        if name == "percentile_disc":
            position = math.ceil(float(fraction) * len(values)) - 1
            return values[max(0, min(position, len(values) - 1))]
        numbers = []
        for value in values:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise SQLError(
                    "percentile_cont requires a numeric WITHIN GROUP expression",
                    "42883",
                )
            numbers.append(float(value))
        position = float(fraction) * (len(numbers) - 1)
        lower = math.floor(position)
        if lower >= len(numbers) - 1:
            return numbers[-1]
        weight = position - lower
        return numbers[lower] + weight * (numbers[lower + 1] - numbers[lower])

    def _grouping_value(self, expression: Function, row: dict) -> int:
        """The GROUPING() bitmask for one grouping-set row.

        Each argument reports 1 when the current set omits that column and 0
        when it groups by it, packed left to right like PostgreSQL.
        """
        if not self.adapter.supports_grouping_sets():
            raise self.adapter.unsupported("GROUPING()")
        present = row.get(_GROUPING_MARK)
        if present is None:
            raise SQLError(
                "GROUPING is only allowed with GROUPING SETS, ROLLUP, or CUBE",
                "42803",
            )
        mask = 0
        for argument in expression.args:
            if not isinstance(argument, ColumnRef):
                raise SQLError("GROUPING argument must be a column", "42803")
            missing = (
                present is not _ALL_GROUPED
                and _bare_name(argument.name).lower() not in present
            )
            mask = (mask << 1) | (1 if missing else 0)
        return mask

    def _aggregate(self, expression: Function, name: str, params, aliases, group_rows):
        if self.dialect.select_srf and any(
            _srf_names_in(argument) for argument in expression.args
        ):
            raise SQLError(
                "aggregate function calls cannot contain set-returning function calls",
                "42803",
            )
        if group_rows is None:
            raise SQLError(
                f"aggregate function {name} used outside an aggregate query", "42803"
            )
        if expression.within_group:
            return self._ordered_set_aggregate(
                expression, name, params, aliases, group_rows
            )
        if name in ORDERED_SET_AGGREGATES:
            raise SQLError(
                f"function {name} requires a WITHIN GROUP clause", "42883"
            )
        if len(expression.args) != 1 and name not in (
            "group_concat",
            "string_agg",
            "json_group_object",
        ):
            raise SQLError(f"{name} takes exactly one argument", "42883")
        if expression.filter is not None:
            group_rows = [
                row
                for row in group_rows
                if self._truth(
                    self._eval(expression.filter, row, params, aliases)
                )
            ]
        if name in ("group_concat", "string_agg"):
            return self._string_aggregate(
                expression, name, params, aliases, group_rows
            )
        if name in (
            "array_agg",
            "json_agg",
            "jsonb_agg",
            "json_group_array",
            "json_group_object",
        ) and expression.order_by:
            if any(_is_aggregate(item.expression) for item in expression.order_by):
                raise SQLError("aggregate functions cannot be nested", "42803")
            for item in reversed(expression.order_by):
                group_rows = sorted(
                    group_rows,
                    key=lambda row, item=item: _sort_key(
                        self._eval(item.expression, row, params, aliases, group_rows)
                    ),
                    reverse=bool(item.descending),
                )
        if name == "json_group_object":
            if len(expression.args) != 2:
                raise SQLError("json_group_object takes exactly two arguments", "42883")
            pairs = [
                (
                    self._eval(expression.args[0], row, params, aliases, group_rows),
                    self._eval(expression.args[1], row, params, aliases, group_rows),
                )
                for row in group_rows
            ]
            if expression.distinct:
                kept, seen = [], set()
                for key, value in pairs:
                    marker = (self._value_key(key), self._value_key(value))
                    if marker in seen:
                        continue
                    seen.add(marker)
                    kept.append((key, value))
                pairs = kept
            # SQLite renders a NULL key as the empty string. The result is a JSON
            # object, so a repeated key keeps the last value instead of repeating
            # the pair the way SQLite's own text output does.
            return {
                "" if key is None else str(_unwrap_value(key)): _unwrap_value(value)
                for key, value in pairs
            }
        argument = expression.args[0]
        if isinstance(argument, Star):
            if name != "count" or expression.distinct:
                raise SQLError(f"{name}(*) is not valid", "42883")
            return len(group_rows)
        if _is_aggregate(argument):
            raise SQLError("aggregate functions cannot be nested", "42803")
        values = self._eval_series(argument, group_rows, params, aliases)
        if name == "array_agg":
            # PostgreSQL keeps NULL elements in an array, unlike the other
            # aggregates, so this runs before the None filter below.
            if not values:
                return None
            if not expression.distinct:
                return [_unwrap_value(value) for value in values]
            kept, seen = [], set()
            for value in values:
                key = self._value_key(value)
                if key in seen:
                    continue
                seen.add(key)
                kept.append(_unwrap_value(value))
            return kept
        if name == "json_group_array":
            if expression.distinct:
                kept, seen = [], set()
                for value in values:
                    key = self._value_key(value)
                    if key in seen:
                        continue
                    seen.add(key)
                    kept.append(value)
                values = kept
            return [_unwrap_value(value) for value in values]
        if name in ("json_agg", "jsonb_agg"):
            if not values:
                return None
            if expression.distinct:
                kept, seen = [], set()
                for value in values:
                    key = self._value_key(value)
                    if key in seen:
                        continue
                    seen.add(key)
                    kept.append(value)
                values = kept
            return _JsonRaw(_json_dump([_json_encode(value) for value in values]))
        present = [value for value in values if value is not None]
        if expression.distinct:
            present = self._unique_values(present)
        if name in ("min", "max") and present:
            return _unwrap_value(self._aggregate_extreme(present, name))
        present = [_unwrap_value(value) for value in present]
        if name == "count":
            return len(present)
        if not present:
            return None
        if name == "sum":
            self._require_numeric_aggregate(name, present)
            return sum(self._aggregate_number(value) for value in present)
        if name == "avg":
            self._require_numeric_aggregate(name, present)
            exact = all(
                isinstance(value, int) and not isinstance(value, bool)
                for value in present
            )
            return self._average_result(
                sum(float(self._aggregate_number(value)) for value in present),
                len(present),
                exact,
            )
        if name in ("min", "max"):
            return self._aggregate_extreme(present, name)
        raise SQLError(f"aggregate function does not exist: {name}", "42883")

    def _function(self, expression: Function, row: dict, params, aliases, group_rows=None):
        name = expression.name.lower().split(".")[-1]
        if name == "grouping":
            return self._grouping_value(expression, row)
        if name in ("values", "new") and len(expression.args) == 1:
            argument = expression.args[0]
            if isinstance(argument, ColumnRef):
                key = f"excluded.{argument.name}"
                if key in aliases:
                    return aliases[key]
                key = key.lower()
                if key in aliases:
                    return aliases[key]
        if self.dialect.select_srf and (
            name in SRF_NAMES or name in MULTI_COLUMN_SRF
        ):
            raise SQLError(
                f"set-returning function {name} is only valid in a FROM item or "
                "as a top-level SELECT item",
                "0A000",
            )
        if name in (
            "json_agg",
            "jsonb_agg",
            "row_to_json",
            "json_group_array",
            "json_group_object",
        ) and not self.dialect.supports_function(name):
            raise SQLError(f"function does not exist: {expression.name}", "42883")
        if name in AGGREGATES:
            return self._aggregate(expression, name, params, aliases, group_rows)
        if expression.distinct:
            raise SQLError(
                f"DISTINCT is only valid in an aggregate function: {name}", "42601"
            )
        if expression.filter is not None:
            raise SQLError(
                f"FILTER is only valid in an aggregate function: {name}", "42601"
            )
        if not self.dialect.supports_function(name):
            raise SQLError(f"function does not exist: {expression.name}", "42883")
        args = [
            self._eval(value, row, params, aliases, group_rows)
            for value in expression.args
        ]
        if name == "abs" and len(args) == 1:
            return None if args[0] is None else abs(self.adapter.numeric_operand(args[0]))
        if name in ("ceil", "ceiling") and len(args) == 1:
            if args[0] is None:
                return None
            number = self.adapter.numeric_operand(args[0])
            if not math.isfinite(number):
                return float(number)
            value = math.ceil(number)
            if self.dialect.ceil_floor_returns_integer:
                return value
            return float(value)
        if name == "floor" and len(args) == 1:
            if args[0] is None:
                return None
            number = self.adapter.numeric_operand(args[0])
            if not math.isfinite(number):
                return float(number)
            value = math.floor(number)
            if self.dialect.ceil_floor_returns_integer:
                return value
            return float(value)
        if name == "round" and len(args) in (1, 2):
            if args[0] is None:
                return None
            digits = int(args[1]) if len(args) == 2 and args[1] is not None else 0
            return _sql_round(
                self.adapter.numeric_operand(args[0]), digits, self.dialect.name
            )
        if name == "sqrt" and len(args) == 1:
            if args[0] is None:
                return None
            value = self.adapter.numeric_operand(args[0])
            if value < 0:
                if self.dialect.name == "postgres":
                    raise SQLError(
                        "cannot take square root of a negative number", "2201F"
                    )
                return None
            return math.sqrt(value)
        if name in ("power", "pow") and len(args) == 2:
            if args[0] is None or args[1] is None:
                return None
            left = self.adapter.numeric_operand(args[0])
            right = self.adapter.numeric_operand(args[1])
            try:
                return math.pow(left, right)
            except OverflowError:
                if self.dialect.name == "mysql":
                    raise SQLError("DOUBLE value is out of range", "22003") from None
                return math.inf if left >= 0 else -math.inf
            except ValueError:
                raise SQLError("invalid argument for power", "2201F") from None
        if name == "mod" and len(args) == 2:
            if args[0] is None or args[1] is None:
                return None
            left = self.adapter.numeric_operand(args[0])
            right = self.adapter.numeric_operand(args[1])
            if right == 0:
                if self.dialect.name == "postgres":
                    raise SQLError("division by zero", "22012")
                return None
            if not math.isfinite(left) or not math.isfinite(right):
                if self.dialect.name == "postgres":
                    return math.nan
                return None
            value = math.fmod(left, right)
            if isinstance(left, int) and isinstance(right, int):
                return int(value)
            return value
        if name == "sign" and len(args) == 1:
            if args[0] is None:
                return None
            value = self.adapter.numeric_operand(args[0])
            result = (value > 0) - (value < 0)
            return float(result) if self.dialect.name == "postgres" else result
        if name in ("greatest", "least") and args:
            if self.dialect.name == "mysql" and any(value is None for value in args):
                return None
            present = [value for value in args if value is not None]
            if not present:
                return None
            try:
                return max(present) if name == "greatest" else min(present)
            except TypeError:
                raise SQLError(f"cannot compare values for {name}", "42883") from None
        if name in ("substr", "substring") and len(args) in (2, 3):
            if args[0] is None or args[1] is None:
                return None
            start = int(self.adapter.numeric_operand(args[1]))
            length = (
                int(self.adapter.numeric_operand(args[2]))
                if len(args) == 3 and args[2] is not None
                else None
            )
            return _sql_substr(args[0], start, length, self.dialect.name)
        if name in ("left", "right") and len(args) == 2:
            if args[0] is None or args[1] is None:
                return None
            text = str(args[0])
            count = int(self.adapter.numeric_operand(args[1]))
            if count < 0:
                if self.dialect.name == "mysql":
                    return ""
                count = -count
                return text[:-count] if name == "left" else text[count:]
            return text[:count] if name == "left" else text[-count:] if count else ""
        if name in ("lpad", "rpad") and len(args) == 3:
            if any(value is None for value in args):
                return None
            text, length_value, pad = str(args[0]), int(
                self.adapter.numeric_operand(args[1])
            ), str(args[2])
            if length_value <= 0:
                return ""
            if len(text) >= length_value:
                return text[:length_value]
            if not pad:
                return text
            needed = length_value - len(text)
            if needed > _MAX_TEXT_RESULT:
                raise SQLError("requested string is too large", "54000")
            fill = (pad * (needed // len(pad) + 1))[:needed]
            return fill + text if name == "lpad" else text + fill
        if name == "repeat" and len(args) == 2:
            if args[0] is None or args[1] is None:
                return None
            text = str(args[0])
            count = int(self.adapter.numeric_operand(args[1]))
            if count <= 0 or not text:
                return ""
            if len(text) * count > _MAX_TEXT_RESULT:
                raise SQLError("requested string is too large", "54000")
            return text * count
        if name == "reverse" and len(args) == 1:
            return None if args[0] is None else str(args[0])[::-1]
        if name == "space" and len(args) == 1:
            if args[0] is None:
                return None
            count = int(self.adapter.numeric_operand(args[0]))
            if count <= 0:
                return ""
            if count > _MAX_TEXT_RESULT:
                raise SQLError("requested string is too large", "54000")
            return " " * count
        if name == "ascii" and len(args) == 1:
            if args[0] is None:
                return None
            text = str(args[0])
            return ord(text[0]) if text else 0
        if name == "char" and args:
            if any(value is None for value in args):
                return None
            try:
                return "".join(
                    chr(int(self.adapter.numeric_operand(value))) for value in args
                )
            except (ValueError, OverflowError):
                raise SQLError("invalid character code", "22023") from None
        if name in ("char_length", "character_length") and len(args) == 1:
            return None if args[0] is None else len(str(args[0]))
        if name == "octet_length" and len(args) == 1:
            if args[0] is None:
                return None
            if isinstance(args[0], (bytes, bytearray, memoryview)):
                return len(bytes(args[0]))
            return len(str(args[0]).encode("utf-8"))
        if name in ("trim", "btrim", "ltrim", "rtrim") and len(args) in (1, 2):
            if args[0] is None:
                return None
            if len(args) == 2 and self.dialect.name == "mysql":
                raise SQLError(f"{name} takes one argument", "1582")
            chars = None if len(args) == 1 else args[1]
            if chars is not None:
                chars = str(chars)
            text = str(args[0])
            if name in ("trim", "btrim"):
                return text.strip(chars)
            if name == "ltrim":
                return text.lstrip(chars)
            return text.rstrip(chars)
        if name == "replace" and len(args) == 3:
            if any(value is None for value in args):
                return None
            text = str(args[0])
            needle = str(args[1])
            replacement = str(args[2])
            if not needle:
                return text
            occurrences = text.count(needle)
            output_length = (
                len(text) + occurrences * (len(replacement) - len(needle))
            )
            if output_length > _MAX_TEXT_RESULT:
                raise SQLError("requested string is too large", "54000")
            return text.replace(needle, replacement)
        if name in ("instr", "strpos") and len(args) == 2:
            if args[0] is None or args[1] is None:
                return None
            position = str(args[0]).find(str(args[1]))
            return position + 1 if position >= 0 else 0
        if name == "concat_ws":
            if not args:
                raise SQLError("concat_ws takes at least one argument", "42883")
            return _sql_concat_ws(args[0], args[1:])
        if name in ("printf", "format") and args:
            if self.dialect.name == "mysql" and name == "format" and len(args) in (2, 3):
                return _mysql_number_format(args[0], args[1])
            return _printf_format(args[0], args[1:])
        if name == "split_part" and len(args) == 3:
            return _split_part(args[0], args[1], args[2])
        if name == "regexp_replace" and len(args) in (3, 4):
            replacement = args[2]
            if self.dialect.name == "mysql" and isinstance(replacement, str):
                replacement = re.sub(r"\$(\d+)", r"\\\1", replacement)
            return _regexp_replace(args[0], args[1], replacement, args[3] if len(args) == 4 else None)
        if name == "translate" and len(args) == 3:
            return _translate(args[0], args[1], args[2])
        if name == "initcap" and len(args) == 1:
            return _initcap(args[0])
        if name == "md5" and len(args) == 1:
            return _hash_hex(args[0], "md5")
        if name == "sha1" and len(args) == 1:
            return _hash_hex(args[0], "sha1")
        if name == "sha2" and len(args) == 2:
            bits = int(args[1] or 256)
            if bits not in (224, 256, 384, 512):
                raise SQLError(f"unsupported SHA-2 length: {bits}", "22023")
            return _hash_hex(args[0], f"sha{bits}")
        if name == "to_hex" and len(args) == 1:
            return None if args[0] is None else format(int(args[0]), "x")
        if name == "hex" and len(args) == 1:
            return _hex_value(args[0], self.dialect.name == "mysql")
        if name == "unhex" and len(args) == 1:
            return _unhex_value(args[0])
        if name == "to_base64" and len(args) == 1:
            if args[0] is None:
                return None
            data = args[0] if isinstance(args[0], bytes) else str(args[0]).encode("utf-8")
            return base64.b64encode(data).decode("ascii")
        if name == "from_base64" and len(args) == 1:
            if args[0] is None:
                return None
            try:
                return base64.b64decode(str(args[0]))
            except (ValueError, TypeError):
                return None
        if name == "encode" and len(args) == 2:
            if args[0] is None or args[1] is None:
                return None
            data = args[0] if isinstance(args[0], bytes) else str(args[0]).encode("utf-8")
            kind = str(args[1]).lower()
            if kind == "hex":
                return data.hex()
            if kind == "base64":
                return base64.b64encode(data).decode("ascii")
            raise SQLError(f"unsupported encode format: {args[1]}", "22023")
        if name == "decode" and len(args) == 2:
            if args[0] is None or args[1] is None:
                return None
            kind = str(args[1]).lower()
            try:
                if kind == "hex":
                    return bytes.fromhex(str(args[0]))
                if kind == "base64":
                    return base64.b64decode(str(args[0]))
            except (ValueError, TypeError):
                return None
            raise SQLError(f"unsupported decode format: {args[1]}", "22023")
        if name == "quote" and len(args) == 1:
            return _sql_quote(args[0])
        if name == "quote_ident" and len(args) == 1:
            return _sql_quote_ident(args[0])
        if name == "quote_literal" and len(args) == 1:
            return _sql_quote(args[0])
        if name == "locate" and len(args) in (2, 3):
            if args[0] is None or args[1] is None:
                return None
            start = max(0, int(args[2]) - 1) if len(args) == 3 and args[2] is not None else 0
            position = str(args[1]).find(str(args[0]), start)
            return position + 1 if position >= 0 else 0
        if name == "field" and len(args) >= 2:
            if args[0] is None:
                return 0
            for index, value in enumerate(args[1:], start=1):
                if value is not None and value == args[0]:
                    return index
            return 0
        if name == "elt" and len(args) >= 1:
            if args[0] is None:
                return None
            index = int(args[0])
            return args[index] if 1 <= index < len(args) else None
        if name == "unicode" and len(args) == 1:
            if not args[0]:
                return None
            return ord(str(args[0])[0])
        if name == "iif" and len(args) == 3:
            return args[1] if self._truth(args[0]) else args[2]
        if name in ("likely", "unlikely") and len(args) == 1:
            return args[0]
        if name == "zeroblob" and len(args) == 1:
            if args[0] is None:
                return None
            try:
                length = max(0, int(args[0]))
            except (ValueError, OverflowError):
                raise SQLError("invalid blob length", "22023") from None
            if length > _MAX_BLOB_RESULT:
                raise SQLError("requested blob is too large", "54000")
            return bytes(length)
        if name == "if" and len(args) == 3:
            return args[1] if self._truth(args[0]) else args[2]
        if name in ("now", "current_timestamp", "localtimestamp", "sysdate"):
            return _current_temporal("current_timestamp")
        if name in ("current_date", "curdate"):
            return _current_temporal("current_date")
        if name in ("current_time", "curtime", "localtime"):
            return _current_temporal("current_time")
        if name in ("extract", "date_part") and len(args) == 2:
            return _extract_field(args[0], args[1])
        if name == "date_trunc" and len(args) == 2:
            if args[0] is None or args[1] is None:
                return None
            field = str(args[0]).strip().lower()
            value = _parse_temporal(args[1])
            if value is None:
                raise SQLError("invalid timestamp value", "22007")
            if field in ("microseconds", "milliseconds"):
                precision = 6 if field == "microseconds" else 3
                fraction = f"{value.microsecond:06d}"[:precision].rstrip("0")
                base = _format_temporal(value, "datetime")
                return f"{base}.{fraction}" if fraction else base
            if field == "second":
                value = value.replace(microsecond=0)
            elif field == "minute":
                value = value.replace(second=0, microsecond=0)
            elif field == "hour":
                value = value.replace(minute=0, second=0, microsecond=0)
            elif field == "day":
                value = value.replace(hour=0, minute=0, second=0, microsecond=0)
            elif field == "week":
                value = (value - _timedelta(days=value.weekday())).replace(
                    hour=0, minute=0, second=0, microsecond=0
                )
            elif field == "month":
                value = value.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            elif field == "quarter":
                month = ((value.month - 1) // 3) * 3 + 1
                value = value.replace(
                    month=month, day=1, hour=0, minute=0, second=0, microsecond=0
                )
            elif field == "year":
                value = value.replace(
                    month=1, day=1, hour=0, minute=0, second=0, microsecond=0
                )
            else:
                raise SQLError(f"unit not recognized: {field}", "22023")
            return _format_temporal(value, "datetime")
        if name in ("date", "time", "datetime", "julianday", "unixepoch"):
            return _sqlite_temporal(name, args)
        if name == "strftime" and len(args) >= 1:
            return _sqlite_strftime(args[0], args[1:])
        if name in ("version", "pg_version"):
            return self.adapter.version_string()
        if name == "sqlite_version":
            return "3.45.0-mycelium"
        if name == "last_insert_rowid":
            if args:
                raise SQLError("last_insert_rowid takes no arguments", "42883")
            return self._last_insert_rowid
        if name == "changes":
            if args:
                raise SQLError("changes takes no arguments", "42883")
            return self._last_changes
        if name == "typeof" and len(args) == 1:
            value = args[0]
            if value is None:
                return "null"
            if isinstance(value, bool):
                return "integer"
            if isinstance(value, int):
                return "integer"
            if isinstance(value, float):
                return "real"
            if isinstance(value, (bytes, bytearray, memoryview, np.ndarray)):
                return "blob"
            return "text"
        if name == "current_schema":
            return "public"
        if name in ("current_database", "database"):
            return "mycelium"
        if name in ("user", "current_user"):
            return "mycelium@localhost"
        if name == "connection_id":
            return 1
        if name == "current_setting" and len(args) >= 1:
            key = str(args[0]).lower()
            settings = {
                "server_version": "16.0",
                "server_encoding": "UTF8",
                "client_encoding": "UTF8",
                "search_path": "public",
                "transaction_isolation": "read committed",
            }
            if key not in settings:
                raise SQLError(f"unrecognized configuration parameter: {key}", "42704")
            return settings[key]
        if name == "set_config" and len(args) >= 2:
            return args[1]
        if name in ("pg_backend_pid", "pg_postmaster_start_time"):
            return 1 if name == "pg_backend_pid" else "2026-01-01 00:00:00+00"
        if name == "pg_is_in_recovery":
            return False
        if name == "pg_get_userbyid" and len(args) == 1:
            return "mycelium"
        if name == "pg_table_is_visible" and len(args) == 1:
            return self.catalog.is_table_visible(args[0])
        if name == "format_type" and args:
            if args[0] is None:
                return None
            return TYPE_NAMES.get(int(args[0]), "text")
        if name == "has_table_privilege":
            return True
        if name == "current_schemas":
            return ["public"]
        if name == "vector_distance":
            if len(args) not in (2, 3):
                raise SQLError("vector_distance takes 2 or 3 arguments", "42883")
            metric = str(args[2]).lower() if len(args) == 3 else "l2"
            if metric not in ("l2", "cosine"):
                raise SQLError(f"unsupported vector metric: {metric}", "42883")
            left = np.asarray(args[0], dtype=float)
            right = _as_vector(args[1], len(left)) if isinstance(args[1], str) else args[1]
            return _distance(left, right, metric)
        if name == "lower" and len(args) == 1:
            return None if args[0] is None else str(args[0]).lower()
        if name == "upper" and len(args) == 1:
            return None if args[0] is None else str(args[0]).upper()
        if name == "length" and len(args) == 1:
            if args[0] is None:
                return None
            if isinstance(args[0], (bytes, bytearray, memoryview)):
                return len(bytes(args[0]))
            text = str(args[0])
            if self.dialect.length_counts_bytes:
                return len(text.encode("utf-8"))
            return len(text)
        if name in _MYSQL_DATE_PART and len(args) == 1:
            stamp = _parse_temporal(args[0])
            return None if stamp is None else getattr(stamp, _MYSQL_DATE_PART[name])
        if name == "datediff" and len(args) == 2:
            return _sql_datediff(args[0], args[1])
        if name == "date_format" and len(args) == 2:
            return _mysql_date_format(args[0], args[1])
        if name in ("date_add", "date_sub", "adddate", "subdate") and len(args) in (2, 3):
            stamp = _parse_temporal(args[0])
            if stamp is None:
                return None
            if len(args) == 2:
                amount, unit = args[1], "day"
            else:
                amount, unit = args[1], args[2]
            if amount is None or unit is None:
                return None
            sign = -1 if name in ("date_sub", "subdate") else 1
            result = _mysql_add_interval(stamp, amount, unit, sign)
            if result is None:
                return None
            date_only = isinstance(args[0], str) and len(args[0].strip()) == 10
            return _format_temporal(result, "date" if date_only else "datetime")
        if name == "str_to_date" and len(args) == 2:
            stamp = _mysql_str_to_date(args[0], args[1])
            return None if stamp is None else _format_temporal(stamp, "datetime")
        if name == "timestampdiff" and len(args) == 3:
            start = _parse_temporal(args[1])
            end = _parse_temporal(args[2])
            if args[0] is None or start is None or end is None:
                return None
            return _mysql_timestamp_diff(str(args[0]), start, end)
        if name == "unix_timestamp" and len(args) in (0, 1):
            stamp = _now_utc() if not args else _parse_temporal(args[0])
            if stamp is None:
                return None
            return int((stamp - _datetime(1970, 1, 1)).total_seconds())
        if name == "from_unixtime" and len(args) in (1, 2):
            stamp = _postgres_epoch_to_datetime(args[0])
            if stamp is None:
                return None
            if len(args) == 2:
                if args[1] is None:
                    return None
                return _mysql_date_format_stamp(stamp, args[1])
            return _format_temporal(stamp, "datetime")
        if name == "substring_index" and len(args) == 3:
            if args[0] is None or args[1] is None or args[2] is None:
                return None
            try:
                count = int(args[2])
            except (TypeError, ValueError):
                raise SQLError("SUBSTRING_INDEX: count must be an integer", "22007")
            return _mysql_substring_index(args[0], args[1], count)
        if name == "find_in_set" and len(args) == 2:
            return _mysql_find_in_set(args[0], args[1])
        if name == "isnull" and len(args) == 1:
            return 1 if args[0] is None else 0
        if name == "truncate" and len(args) == 2:
            return _mysql_truncate_number(args[0], args[1])
        if name == "bit_length" and len(args) == 1:
            return _mysql_bit_length(args[0])
        if name == "bin" and len(args) == 1:
            return _mysql_bin(args[0])
        if name == "conv" and len(args) == 3:
            return _mysql_conv(args[0], args[1], args[2])
        if name in ("dayofweek", "dayofyear", "last_day") and len(args) == 1:
            stamp = _parse_temporal(args[0])
            if stamp is None:
                return None
            if name == "dayofweek":
                return _mysql_day_of_week(stamp)
            if name == "dayofyear":
                return _mysql_day_of_year(stamp)
            return _mysql_last_day(stamp)
        if name == "to_char" and len(args) == 2:
            stamp = _parse_temporal(args[0])
            if stamp is None or args[1] is None:
                return None
            return _postgres_to_char(stamp, args[1])
        if name == "to_timestamp" and len(args) == 1:
            if args[0] is None:
                return None
            stamp = _parse_temporal(args[0]) or _postgres_epoch_to_datetime(args[0])
            return None if stamp is None else _format_temporal(stamp, "datetime")
        if name == "interval" and len(args) in (1, 2):
            qualifier = args[1] if len(args) == 2 else None
            if args[0] is None:
                return None
            return _postgres_parse_interval(args[0], qualifier or None)
        if name == "to_date" and len(args) == 2:
            stamp = _postgres_to_date(args[0], args[1])
            return None if stamp is None else _format_temporal(stamp, "date")
        if name == "age" and len(args) in (1, 2):
            start = _parse_temporal(args[0])
            end = _now_utc() if len(args) == 1 else _parse_temporal(args[1])
            if start is None or end is None:
                return None
            return _postgres_age(start, end)
        if name == "array":
            if any(isinstance(value, _RowValue) for value in args):
                raise SQLError("an array element cannot be a row value", "42804")
            return list(args)
        if name == "string_to_array" and len(args) in (2, 3):
            if args[0] is None or args[1] is None:
                return None
            parts = str(args[0]).split(str(args[1]))
            if len(args) == 3 and args[2] is not None:
                null_text = str(args[2])
                parts = [None if part == null_text else part for part in parts]
            return parts
        if name == "array_length" and len(args) == 2:
            if args[0] is None or args[1] is None:
                return None
            if not isinstance(args[0], (list, tuple)):
                raise SQLError("ARRAY_LENGTH expects an array", "42804")
            return len(args[0]) if int(args[1]) == 1 else None
        if name in ("json_build_object", "jsonb_build_object"):
            if len(args) % 2:
                raise SQLError(
                    "argument list must have even number of elements", "22023"
                )
            pairs = {}
            for index in range(0, len(args), 2):
                key = args[index]
                if key is None:
                    raise SQLError(
                        "null value not allowed for object key", "22004"
                    )
                pairs[str(_unwrap_value(key))] = _json_encode(args[index + 1])
            return _JsonRaw(_json_dump(pairs))
        if name in ("json_build_array", "jsonb_build_array"):
            return _JsonRaw(_json_dump([_json_encode(value) for value in args]))
        if name in ("row_to_json", "jsonb_row_to_json", "json_row"):
            if len(args) != 1:
                raise SQLError("row_to_json takes exactly one argument", "42883")
            if not isinstance(args[0], _RowValue):
                raise SQLError("row_to_json requires a row value", "42883")
            return _JsonRaw(_json_dump(_json_encode(args[0])))
        if name in ("to_json", "to_jsonb"):
            if len(args) != 1:
                raise SQLError(f"{name} takes exactly one argument", "42883")
            value = args[0]
            if isinstance(value, (list, tuple)):
                value = [_json_encode(item) for item in value]
            return _JsonRaw(_json_dump(_json_encode(value)))
        if name == "array_to_json" and len(args) == 1:
            return list(args[0]) if isinstance(args[0], (list, tuple)) else None
        if name == "pg_typeof" and len(args) == 1:
            return _postgres_type_name(args[0])
        if name == "gen_random_uuid" and not args:
            return str(_uuid.uuid4())
        if name == "clock_timestamp" and not args:
            return _format_temporal(_now_utc(), "datetime")
        if name == "coalesce":
            for value in args:
                if value is not None:
                    return value
            return None
        if name in ("greatest", "least"):
            if not args:
                raise SQLError(f"{name} takes at least one argument", "42883")
            if self.dialect.greatest_nulls == "propagate":
                if any(value is None for value in args):
                    return None
                values = list(args)
            else:
                # PostgreSQL and the SQL standard ignore NULL arguments.
                values = [value for value in args if value is not None]
                if not values:
                    return None
            best = values[0]
            want_greater = name == "greatest"
            for value in values[1:]:
                try:
                    better = value > best if want_greater else value < best
                except TypeError:
                    # Mixed types have no ordering; compare their text form so a
                    # text column against an integer literal still answers.
                    left, right = str(value), str(best)
                    better = left > right if want_greater else left < right
                if better:
                    best = value
            return best
        if name == "concat":
            return _sql_concat(args, self.dialect.concat_nulls_propagate)
        if name == "ifnull" and len(args) == 2:
            return args[0] if args[0] is not None else args[1]
        if name == "nullif" and len(args) == 2:
            return None if args[0] == args[1] else args[0]
        if name in (
            "json_extract",
            "json_extract_path",
            "json_extract_path_text",
            "jsonb_extract_path",
            "jsonb_extract_path_text",
        ):
            if len(args) < 2:
                raise SQLError(f"{name} takes a value and a path", "42883")
            value = args[0]
            for path in args[1:]:
                value = _json_extract(value, path)
            if name.endswith("_text"):
                return _json_as_text(value)
            return value
        if name in ("json_type", "jsonb_typeof"):
            if not args:
                raise SQLError(f"{name} takes a value", "42883")
            value = _json_extract(args[0], args[1] if len(args) > 1 else None)
            return _json_type(value)
        if name in ("json_valid", "jsonb_valid"):
            if len(args) != 1:
                raise SQLError(f"{name} takes one argument", "42883")
            if isinstance(args[0], (dict, list)):
                return True
            if not isinstance(args[0], str):
                return False
            try:
                json.loads(args[0])
            except json.JSONDecodeError:
                return False
            return True
        if name in ("json_array_length", "json_length", "jsonb_array_length"):
            if not args:
                raise SQLError(f"{name} takes a value", "42883")
            if len(args) == 1:
                value = _json_load(args[0])
            else:
                value = _json_extract(args[0], args[1])
            return len(value) if isinstance(value, (list, dict)) else None
        if name == "json_set" and len(args) >= 3 and len(args) % 2 == 1:
            document = _json_load(args[0])
            if document is None:
                return None
            for position in range(1, len(args) - 1, 2):
                document = _json_set_path(
                    document, _json_parse_path(args[position]), args[position + 1]
                )
            return document
        if name == "json_remove" and len(args) >= 2:
            document = _json_load(args[0])
            if document is None:
                return None
            for path in args[1:]:
                document = _json_remove_path(document, _json_parse_path(path))
            return document
        if name == "json_keys" and len(args) in (1, 2):
            document = _json_load(args[0])
            if document is None:
                return None
            if len(args) == 2:
                found = _json_extract(document, args[1])
                if found is None:
                    return None
                document = _json_load(found)
            return _json_keys_at(document)
        if name == "json_quote" and len(args) == 1:
            return _json_text(args[0])
        if name == "json_unquote" and len(args) == 1:
            value = args[0]
            if isinstance(value, str):
                try:
                    return json.loads(value)
                except json.JSONDecodeError:
                    return value
            return value
        if name in ("json_object", "jsonb_object"):
            if self.dialect.json_object_form == "array":
                return _postgres_json_object(name, args)
            if name == "jsonb_object":
                raise SQLError(f"function does not exist: {name}", "42883")
            if len(args) % 2:
                raise SQLError("json_object needs key/value pairs", "42883")
            return {
                str(args[index]): args[index + 1]
                for index in range(0, len(args), 2)
            }
        if name == "json_array":
            return list(args)
        if name in JSON_RECORD_SRFS:
            raise SQLError(
                RECORD_LIST_REQUIRED,
                "42601",
            )
        raise SQLError(f"function does not exist: {expression.name}", "42883")

    @staticmethod
    def _pragma_columns(name: str) -> tuple[ResultColumn, ...]:
        key = name.lower().split(".")[-1]
        if key == "table_info":
            return (
                ResultColumn("cid", OID_INT8, TYPE_SIZES[OID_INT8]),
                ResultColumn("name", OID_TEXT, -1),
                ResultColumn("type", OID_TEXT, -1),
                ResultColumn("notnull", OID_INT8, TYPE_SIZES[OID_INT8]),
                ResultColumn("dflt_value", OID_TEXT, -1),
                ResultColumn("pk", OID_INT8, TYPE_SIZES[OID_INT8]),
            )
        if key == "index_list":
            return (
                ResultColumn("seq", OID_INT8, TYPE_SIZES[OID_INT8]),
                ResultColumn("name", OID_TEXT, -1),
                ResultColumn("unique", OID_INT8, TYPE_SIZES[OID_INT8]),
                ResultColumn("origin", OID_TEXT, -1),
                ResultColumn("partial", OID_INT8, TYPE_SIZES[OID_INT8]),
            )
        if key == "database_list":
            return (
                ResultColumn("seq", OID_INT8, TYPE_SIZES[OID_INT8]),
                ResultColumn("name", OID_TEXT, -1),
                ResultColumn("file", OID_TEXT, -1),
            )
        if key == "table_xinfo":
            return (
                ResultColumn("cid", OID_INT8, TYPE_SIZES[OID_INT8]),
                ResultColumn("name", OID_TEXT, -1),
                ResultColumn("type", OID_TEXT, -1),
                ResultColumn("notnull", OID_INT8, TYPE_SIZES[OID_INT8]),
                ResultColumn("dflt_value", OID_TEXT, -1),
                ResultColumn("pk", OID_INT8, TYPE_SIZES[OID_INT8]),
                ResultColumn("hidden", OID_INT8, TYPE_SIZES[OID_INT8]),
            )
        if key == "foreign_key_list":
            return (
                ResultColumn("id", OID_INT8, TYPE_SIZES[OID_INT8]),
                ResultColumn("seq", OID_INT8, TYPE_SIZES[OID_INT8]),
                ResultColumn("table", OID_TEXT, -1),
                ResultColumn("from", OID_TEXT, -1),
                ResultColumn("to", OID_TEXT, -1),
                ResultColumn("on_update", OID_TEXT, -1),
                ResultColumn("on_delete", OID_TEXT, -1),
                ResultColumn("match", OID_TEXT, -1),
            )
        if key == "foreign_key_check":
            return (
                ResultColumn("table", OID_TEXT, -1),
                ResultColumn("rowid", OID_TEXT, -1),
                ResultColumn("parent", OID_TEXT, -1),
                ResultColumn("fkid", OID_INT8, TYPE_SIZES[OID_INT8]),
            )
        scalar_pragmas = {
            "foreign_keys",
            "journal_mode",
            "synchronous",
            "legacy_alter_table",
            "recursive_triggers",
            "user_version",
            "schema_version",
            "application_id",
            "page_size",
            "page_count",
            "freelist_count",
            "encoding",
            "integrity_check",
        }
        if key in scalar_pragmas:
            return (ResultColumn(key, OID_TEXT, -1),)
        if key == "compile_options":
            return (ResultColumn("compile_options", OID_TEXT, -1),)
        raise SQLError(f"unsupported PRAGMA: {name}", "0A000")

    def _pragma_table(self, name: str | None) -> Table | None:
        if name is None:
            raise SQLError("PRAGMA needs a table name", "42601")
        try:
            return self.catalog.table(name)
        except KeyError:
            return None

    def _pragma_catalog(self, name: str) -> Catalog:
        if "." not in name:
            return self.catalog
        schema = name.rsplit(".", 1)[0].lower()
        if schema in ("main", "public"):
            return self.catalog
        attached = self.catalog.attached.get(schema)
        if attached is None:
            raise SQLError(f"unknown database: {schema}", "1")
        return attached.catalog

    def _wal_path(self) -> Path:
        return Path(f"{self._base_db.path}.wal")

    def _configure_wal(self) -> None:
        store = self._base_db.store
        if not store.log_enabled:
            store.log_enabled = True
            if store.log_path is None:
                store.log_path = self._wal_path()
        store.auto_flush = False

    def _configure_checkpoint(self, mode: str) -> None:
        store = self._base_db.store
        wal = Path(store.log_path) if store.log_path else self._wal_path()
        if store.log_enabled:
            self._base_db.flush()
        store.log_enabled = False
        store.log_path = None
        store.auto_flush = True
        if mode in ("delete", "memory", "off"):
            wal.unlink(missing_ok=True)
        elif mode in ("truncate", "persist"):
            wal.write_bytes(b"")

    def _apply_journal_mode(self) -> None:
        if getattr(self._base_db, "readonly", False):
            return
        if self._journal_mode == "wal":
            self._configure_wal()
        else:
            self._configure_checkpoint(self._journal_mode)

    def _set_journal_mode(self, value: str) -> None:
        if self._transaction is not None:
            raise SQLError(
                "PRAGMA journal_mode is not supported in a transaction", "0A000"
            )
        self._write_check("PRAGMA journal_mode")
        if value == self._journal_mode:
            self._apply_journal_mode()
        elif value == "wal":
            self._configure_wal()
        else:
            self._configure_checkpoint(value)
        self._journal_mode = value
        self.catalog.set_pragma("journal_mode", value)

    @staticmethod
    def _fsync_for_synchronous(value: int) -> bool:
        # Mycelium has one durability switch, so NORMAL is conservative (FULL).
        return value != 0

    def _set_synchronous(self, value: int) -> None:
        if value == 0 and not self._allow_unsafe_fsync:
            raise SQLError(
                "PRAGMA synchronous=OFF requires "
                "MYCELIUM_SQL_ALLOW_UNSAFE_FSYNC=1",
                "0A000",
            )
        self._synchronous = value
        self._base_db.store.fsync = self._fsync_for_synchronous(value)

    def _set_foreign_keys(self, value: int) -> None:
        if self._transaction is not None:
            raise SQLError(
                "PRAGMA foreign_keys is not supported in a transaction", "0A000"
            )
        self._foreign_keys = value
        self._invalidate_schema_plans()

    def _pragma_set(
        self,
        name: str,
        value_expression,
        params,
        catalog: Catalog,
    ) -> Result:
        if "." in name:
            schema = name.rsplit(".", 1)[0].lower()
            if schema not in ("main", "public"):
                raise SQLError(
                    "PRAGMA setters are limited to the primary database", "0A000"
                )
        name = name.rsplit(".", 1)[-1]
        value = self._eval(value_expression, {}, params)
        if name in ("user_version", "application_id"):
            if self._transaction is not None:
                raise SQLError(
                    "PRAGMA setters are not supported in a transaction", "0A000"
                )
            self._write_check("PRAGMA")
            if not isinstance(value, int) or isinstance(value, bool):
                raise SQLError(f"PRAGMA {name} needs an integer", "22023")
            if not -(2**31) <= value < 2**31:
                raise SQLError(f"PRAGMA {name} is out of range", "22003")
            catalog.set_pragma(name, value)
            return Result((), (), "PRAGMA")
        if name == "journal_mode":
            if not isinstance(value, str):
                raise SQLError("PRAGMA journal_mode needs a string", "22023")
            value = value.lower()
            if value not in JOURNAL_MODES:
                raise SQLError(f"unsupported journal_mode: {value}", "22023")
            self._set_journal_mode(value)
            return Result(self._pragma_columns(name), ((value,),), "PRAGMA")
        if name == "synchronous":
            if isinstance(value, str):
                modes = {"off": 0, "normal": 1, "full": 2, "extra": 3}
                value = modes.get(value.lower(), value)
            if (
                not isinstance(value, int)
                or isinstance(value, bool)
                or not 0 <= value <= 3
            ):
                raise SQLError(
                    "PRAGMA synchronous needs 0, 1, 2, 3, or a mode name", "22023"
                )
            self._set_synchronous(value)
            return Result((), (), "PRAGMA")
        if name == "foreign_keys":
            if isinstance(value, str):
                modes = {
                    "off": 0,
                    "on": 1,
                    "false": 0,
                    "true": 1,
                    "no": 0,
                    "yes": 1,
                }
                value = modes.get(value.lower(), value)
            if (
                not isinstance(value, int)
                or isinstance(value, bool)
                or value not in (0, 1)
            ):
                raise SQLError(
                    "PRAGMA foreign_keys needs 0, 1, ON, or OFF", "22023"
                )
            self._set_foreign_keys(value)
            return Result((), (), "PRAGMA")
        if name == "legacy_alter_table":
            if isinstance(value, str):
                modes = {
                    "off": 0,
                    "on": 1,
                    "false": 0,
                    "true": 1,
                    "no": 0,
                    "yes": 1,
                }
                value = modes.get(value.lower(), value)
            if (
                not isinstance(value, int)
                or isinstance(value, bool)
                or value not in (0, 1)
            ):
                raise SQLError(
                    "PRAGMA legacy_alter_table needs 0, 1, ON, or OFF",
                    "22023",
                )
            self._legacy_alter_table = value
            return Result((), (), "PRAGMA")
        if name == "recursive_triggers":
            if isinstance(value, str):
                modes = {
                    "off": 0,
                    "on": 1,
                    "false": 0,
                    "true": 1,
                    "no": 0,
                    "yes": 1,
                }
                value = modes.get(value.lower(), value)
            if (
                not isinstance(value, int)
                or isinstance(value, bool)
                or value not in (0, 1)
            ):
                raise SQLError(
                    "PRAGMA recursive_triggers needs 0, 1, ON, or OFF",
                    "22023",
                )
            self._recursive_triggers = value
            return Result((), (), "PRAGMA")
        raise SQLError(f"PRAGMA {name} is read-only", "0A000")

    def _pragma(self, statement: PragmaStatement, params) -> Result:
        full_name = statement.name.lower()
        name = full_name.split(".")[-1]
        catalog = self._pragma_catalog(full_name)
        if statement.setter:
            return self._pragma_set(full_name, statement.value, params, catalog)
        columns = self._pragma_columns(name)
        if name == "table_info":
            table = self._pragma_table(statement.table)
            if table is None:
                return Result(columns, (), "PRAGMA")
            primary = {
                name.lower(): position
                for position, name in enumerate(table.primary_key(), start=1)
            }
            rows = tuple(
                (
                    index,
                    column.name,
                    _sqlite_declared_type(column),
                    0 if column.nullable else 1,
                    None,
                    primary.get(column.name.lower(), 0),
                )
                for index, column in enumerate(table.columns)
            )
            return Result(columns, rows, "PRAGMA")
        if name == "index_list":
            table = self._pragma_table(statement.table)
            if table is None:
                return Result(columns, (), "PRAGMA")
            rows = [(0, f"{table.name}_pkey", 1, "pk", 0)]
            for position, index in enumerate(table.indexes, start=1):
                rows.append(
                    (position, index.name, 1 if index.unique else 0, "c", 0)
                )
            return Result(columns, tuple(rows), "PRAGMA")
        if name == "database_list":
            rows = [(0, "main", str(self._base_db.path))]
            for position, attached in enumerate(self.catalog.attached.values(), 1):
                rows.append((position, attached.schema, str(attached.path)))
            return Result(columns, tuple(rows), "PRAGMA")
        if name == "foreign_key_list":
            table = self._pragma_table(statement.table)
            if table is None:
                return Result(columns, (), "PRAGMA")
            rows = []
            for position, foreign_key in enumerate(table.foreign_keys):
                parent, parent_columns = self._foreign_key_parent_columns(
                    table, foreign_key
                )
                if parent is None:
                    parent_columns = foreign_key.parent_columns
                for sequence, column in enumerate(foreign_key.columns):
                    to_column = (
                        parent_columns[sequence]
                        if sequence < len(parent_columns)
                        else None
                    )
                    rows.append(
                        (
                            position,
                            sequence,
                            foreign_key.parent,
                            column,
                            to_column,
                            foreign_key.on_update,
                            foreign_key.on_delete,
                            "NONE",
                        )
                    )
            return Result(columns, tuple(rows), "PRAGMA")
        if name == "foreign_key_check":
            table = (
                self._pragma_table(statement.table)
                if statement.table is not None
                else None
            )
            if statement.table is not None and table is None:
                return Result(columns, (), "PRAGMA")
            return Result(
                columns, tuple(self._foreign_key_violations(table)), "PRAGMA"
            )
        if name == "table_xinfo":
            table = self._pragma_table(statement.table)
            if table is None:
                return Result(columns, (), "PRAGMA")
            primary = {
                name.lower(): position
                for position, name in enumerate(table.primary_key(), start=1)
            }
            rows = tuple(
                (
                    index,
                    column.name,
                    _sqlite_declared_type(column),
                    0 if column.nullable else 1,
                    None,
                    primary.get(column.name.lower(), 0),
                    0,
                )
                for index, column in enumerate(table.columns)
            )
            return Result(columns, rows, "PRAGMA")
        scalar_values = {
            "foreign_keys": self._foreign_keys,
            "journal_mode": self._journal_mode,
            "synchronous": self._synchronous,
            "legacy_alter_table": self._legacy_alter_table,
            "recursive_triggers": self._recursive_triggers,
            "user_version": catalog.pragma(
                "user_version", PRAGMA_DEFAULTS["user_version"]
            ),
            "schema_version": 1,
            "application_id": catalog.pragma(
                "application_id", PRAGMA_DEFAULTS["application_id"]
            ),
            "page_size": 4096,
            "page_count": max(1, len(self._base_db)),
            "freelist_count": 0,
            "encoding": "UTF-8",
            "integrity_check": "ok",
        }
        if name in scalar_values:
            return Result(columns, ((scalar_values[name],),), "PRAGMA")
        if name == "compile_options":
            return Result(columns, (("ENABLE_JSON1",),), "PRAGMA")
        raise SQLError(f"unsupported PRAGMA: {name}", "0A000")

    def _show_columns(self, statement: ShowStatement) -> tuple[ResultColumn, ...]:
        name = statement.name.lower()
        if name == "tables":
            return (ResultColumn("Tables_in_mycelium", OID_TEXT, -1),)
        if name == "variables":
            return (
                ResultColumn("Variable_name", OID_TEXT, -1),
                ResultColumn("Value", OID_TEXT, -1),
            )
        if name in ("warnings", "errors"):
            return (
                ResultColumn("Level", OID_TEXT, -1),
                ResultColumn("Code", OID_INT8, TYPE_SIZES[OID_INT8]),
                ResultColumn("Message", OID_TEXT, -1),
            )
        if name in ("columns", "fields"):
            return (
                ResultColumn("Field", OID_TEXT, -1),
                ResultColumn("Type", OID_TEXT, -1),
                ResultColumn("Null", OID_TEXT, -1),
                ResultColumn("Key", OID_TEXT, -1),
                ResultColumn("Default", OID_TEXT, -1),
                ResultColumn("Extra", OID_TEXT, -1),
            )
        return (ResultColumn(statement.name, OID_TEXT, -1),)

    def _show(self, statement: ShowStatement) -> Result:
        name = statement.name.lower()
        columns = self._show_columns(statement)
        if name == "tables" and self.dialect.show_tables:
            rows = tuple(
                (table.name,)
                for table in sorted(
                    self.catalog.tables.values(), key=lambda item: item.name
                )
            )
            return Result(columns, rows, "SHOW")
        if name == "variables" and self.adapter.supports_show_variables():
            rows = tuple(
                (key, value)
                for key, value in sorted(self.adapter.show_variables().items())
                if _like_matches(key, statement.pattern)
            )
            return Result(columns, rows, "SHOW")
        if name in ("warnings", "errors") and self.adapter.supports_show_warnings():
            return Result(columns, (), "SHOW")
        if name in ("columns", "fields") and self.adapter.supports_show_columns():
            if statement.table is None:
                raise SQLError("SHOW COLUMNS requires a table", "42601")
            table = self._table(statement.table)
            rows = []
            for column in table.columns:
                if not _like_matches(column.name, statement.pattern):
                    continue
                rows.append(
                    (
                        column.name,
                        column.data_type,
                        "YES" if column.nullable else "NO",
                        "PRI" if column.name in table.primary_key() else "",
                        None,
                        "",
                    )
                )
            return Result(columns, tuple(rows), "SHOW")
        values = {
            "server_version": "16.0",
            "server_version_num": "160000",
            "transaction_isolation": "read committed",
            "client_encoding": "UTF8",
            "standard_conforming_strings": "on",
            "timezone": "UTC",
            "search_path": "public",
        }
        if name not in values:
            raise SQLError(f"unrecognized configuration parameter: {name}", "42704")
        return Result(columns, ((values[name],),), "SHOW")
