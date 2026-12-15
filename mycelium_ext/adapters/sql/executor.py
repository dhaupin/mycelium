"""SQL execution over a Mycelium collection.

The read slice supports SELECT with payload predicates, vector ordering,
LIMIT/OFFSET, aggregates, GROUP BY/HAVING, joins, derived tables, CTEs, and
scalar/IN/EXISTS subqueries. The write slice is single-table INSERT, UPDATE, and
DELETE with RETURNING, plus SQLite DDL. Recursive CTEs and LATERAL are still
rejected with a clear error rather than being approximated.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, replace

import numpy as np

from mycelium import __version__
from mycelium.db import MyceliumDB
from .planner import build_select_plan
from mycelium.search_budget import SearchBudget
from .sqlite.affinity import affinity_for, apply_sqlite_affinity
from .catalog import Catalog, Column, Table
from .types import (
    OID_BOOL,
    OID_FLOAT8,
    OID_INT8,
    OID_JSON,
    OID_TEXT,
    TYPE_NAMES,
    TYPE_SIZES,
    type_oid,
)
from .dialect import get_dialect
from .parser import (
    Binary,
    CaseExpr,
    CTE,
    ColumnRef,
    CreateTableStatement,
    DeleteStatement,
    DropTableStatement,
    Exists,
    ExplainStatement,
    Function,
    InsertStatement,
    Join,
    ListExpr,
    Literal,
    Param,
    PragmaStatement,
    SavepointStatement,
    SelectStatement,
    ShowStatement,
    SQLSyntaxError,
    Star,
    SubqueryExpr,
    SubqueryRef,
    TableRef,
    TransactionStatement,
    TupleExpr,
    Unary,
    UpdateStatement,
    VariableRef,
    parse,
)

AGGREGATES = {"count", "sum", "avg", "min", "max"}

MYSQL_VARIABLES = {
    "autocommit": "ON",
    "character_set_client": "utf8mb4",
    "character_set_connection": "utf8mb4",
    "character_set_database": "utf8mb4",
    "character_set_results": "utf8mb4",
    "character_set_server": "utf8mb4",
    "collation_connection": "utf8mb4_general_ci",
    "collation_database": "utf8mb4_general_ci",
    "collation_server": "utf8mb4_general_ci",
    "init_connect": "",
    "interactive_timeout": "28800",
    "license": "MIT",
    "lower_case_table_names": "0",
    "max_allowed_packet": "16777216",
    "sql_mode": (
        "ONLY_FULL_GROUP_BY,STRICT_TRANS_TABLES,NO_ZERO_IN_DATE,NO_ZERO_DATE,"
        "ERROR_FOR_DIVISION_BY_ZERO,NO_ENGINE_SUBSTITUTION"
    ),
    "system_time_zone": "UTC",
    "time_zone": "+00:00",
    "transaction_isolation": "READ-COMMITTED",
    "version": "8.0.36-mycelium",
    "version_comment": "MyceliumDB MySQL-compatible wire",
    "wait_timeout": "28800",
}


class SQLError(ValueError):
    def __init__(self, message: str, code: str = "42000"):
        super().__init__(message)
        self.code = code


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


_QUALIFIED_PREFIX = "\x00q:"
MAX_JOIN_ROWS = 1_000_000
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
    if isinstance(expression, Function):
        return expression.name.split(".")[-1]
    if isinstance(expression, VariableRef):
        return expression.name
    return "?column?"


def _is_aggregate(expression) -> bool:
    if isinstance(expression, Function):
        if expression.name.lower().split(".")[-1] in AGGREGATES:
            return True
        return any(_is_aggregate(argument) for argument in expression.args)
    if isinstance(expression, Binary):
        return _is_aggregate(expression.left) or _is_aggregate(expression.right)
    if isinstance(expression, Unary):
        return _is_aggregate(expression.operand)
    if isinstance(expression, (ListExpr, TupleExpr)):
        return any(_is_aggregate(value) for value in expression.values)
    if isinstance(expression, CaseExpr):
        return any(
            _is_aggregate(when) or _is_aggregate(then)
            for when, then in expression.branches
        ) or (expression.otherwise is not None and _is_aggregate(expression.otherwise))
    return False


def _value_key(value):
    if isinstance(value, np.ndarray):
        return ("ndarray", value.dtype.str, value.shape, value.tobytes())
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True)
    try:
        hash(value)
    except TypeError:
        return (type(value).__name__, repr(value))
    return (type(value).__name__, value)


def _unique_values(values):
    seen = set()
    unique = []
    for value in values:
        key = _value_key(value)
        if key in seen:
            continue
        seen.add(key)
        unique.append(value)
    return unique


def _unique_rows(rows):
    seen = set()
    unique = []
    for row in rows:
        key = tuple(_value_key(value) for value in row)
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)
    return unique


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


def _sqlite_type(data_type: str) -> str:
    name = data_type.lower().split("(", 1)[0].strip()
    if name in {"text", "varchar", "char", "character", "clob", "string"}:
        return "text"
    if name in {"integer", "int", "bigint", "smallint", "tinyint"}:
        return "bigint"
    if name in {
        "real",
        "double",
        "double precision",
        "float",
        "numeric",
        "decimal",
    }:
        return "double precision"
    if name in {"blob", "vector"}:
        return "vector"
    if name in {"boolean", "bool"}:
        return "boolean"
    if name == "json":
        return "json"
    raise SQLError(f"unsupported SQLite column type: {data_type}", "0A000")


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
    for column in table.columns:
        if column.name == table.key:
            declaration = "TEXT PRIMARY KEY"
        elif column.name == table.vector:
            declaration = "BLOB"
        else:
            declaration = _sqlite_declared_type(column)
            if not column.nullable:
                declaration += " NOT NULL"
        definitions.append(f'"{column.name}" {declaration}')
    return f'CREATE TABLE "{table.name}" ({", ".join(definitions)})'


def _coerce(
    value,
    data_type: str,
    dialect: str = "postgres",
    declared_type: str | None = None,
):
    if value is None:
        return None
    lowered = data_type.lower()
    if lowered == "vector":
        raise SQLError("vector values are handled separately", "22000")
    if dialect == "sqlite":
        return apply_sqlite_affinity(value, declared_type or data_type)
    if lowered in ("boolean", "bool"):
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value.strip().lower() in ("t", "true", "1", "yes", "on"):
            return True
        if isinstance(value, str) and value.strip().lower() in ("f", "false", "0", "no", "off"):
            return False
        raise SQLError(f"invalid boolean value: {value!r}", "22P02")
    if lowered in ("bigint", "integer", "smallint"):
        try:
            number = float(value) if isinstance(value, str) else value
            if isinstance(number, float) and not number.is_integer():
                raise ValueError
            return int(number)
        except (TypeError, ValueError, OverflowError):
            raise SQLError(f"invalid integer value: {value!r}", "22P02") from None
    if lowered in ("double precision", "real", "numeric", "float"):
        try:
            return float(value)
        except (TypeError, ValueError, OverflowError):
            raise SQLError(f"invalid numeric value: {value!r}", "22P02") from None
    if lowered == "json":
        if isinstance(value, str):
            try:
                return json.loads(value)
            except json.JSONDecodeError:
                raise SQLError(f"invalid JSON value: {value!r}", "22P02") from None
        return value
    return value if isinstance(value, str) else str(value)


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


def _like(value, pattern, case_insensitive: bool = False) -> bool:
    if value is None or pattern is None:
        return False
    value = str(value)
    pattern = str(pattern)
    if case_insensitive:
        value = value.translate(_ASCII_LOWER)
        pattern = pattern.translate(_ASCII_LOWER)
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


def _compare(left, right):
    if isinstance(left, (int, float)) and isinstance(right, str):
        try:
            return left, float(right)
        except ValueError:
            return str(left), right
    if isinstance(right, (int, float)) and isinstance(left, str):
        try:
            return float(left), right
        except ValueError:
            return left, str(right)
    return left, right


class Engine:
    def __init__(self, db: MyceliumDB, catalog: Catalog, budget=None, dialect=None):
        self._base_db = db
        self.db = db
        self.catalog = catalog
        self.dialect = get_dialect(dialect)
        self.budget = SearchBudget.from_dict(budget) if budget is not None else None
        self._last_plan = None
        self._last_explain = None
        self._transaction = None
        self._transaction_failed = False
        self._last_insert_rowid = 0
        self._last_changes = 0
        self._outer_rows: list[dict] = []
        self._cte_scope: dict[str, Materialized] = {}
        self._affinity_cache: dict[str, str] | None = None

    def fork(self) -> "Engine":
        """Return a connection-local engine; the base database stays shared."""
        clone = Engine(self._base_db, self.catalog, dialect=self.dialect)
        clone.budget = self.budget
        return clone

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
            statement = parse(sql, self.dialect)
            return self._run_statement(statement, params, max_rows)
        except Exception:
            nested_begin = (
                isinstance(statement, TransactionStatement)
                and statement.kind == "BEGIN"
            )
            if self._transaction is not None and not nested_begin:
                self._transaction_failed = True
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
        if isinstance(statement, SelectStatement):
            return self._select(statement, params, max_rows)
        if isinstance(statement, CreateTableStatement):
            return self._create_table(statement)
        if isinstance(statement, DropTableStatement):
            return self._drop_table(statement)
        if isinstance(statement, InsertStatement):
            return self._insert(statement, params)
        if isinstance(statement, UpdateStatement):
            return self._update(statement, params)
        if isinstance(statement, DeleteStatement):
            return self._delete(statement, params)
        if isinstance(statement, ExplainStatement):
            return self._explain(statement, params)
        if isinstance(statement, ShowStatement):
            return self._show(statement)
        if isinstance(statement, PragmaStatement):
            return self._pragma(statement)
        if statement.__class__.__name__ == "SetStatement":
            return Result((), (), "SET")
        if statement.__class__.__name__ == "DiscardStatement":
            return Result((), (), f"DISCARD {statement.what.upper()}")
        raise SQLError(f"unsupported statement: {statement.__class__.__name__}")

    def describe(self, sql: str) -> tuple[ResultColumn, ...]:
        statement = parse(sql, self.dialect)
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
        if self.dialect.name != "mysql":
            raise SQLError(f"unknown system variable: {name}", "42704")
        key = name.lower()
        for prefix in ("session.", "global.", "local."):
            if key.startswith(prefix):
                key = key[len(prefix) :]
                break
        if key not in MYSQL_VARIABLES:
            raise SQLError(f"unknown system variable: {key}", "42704")
        return MYSQL_VARIABLES[key]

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
        if self.dialect.name == "sqlite":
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

    def _write_table(self, name: str) -> Table:
        table = self._table(name)
        if table.db is not None and table.db is not self.db:
            raise SQLError(
                "writes are limited to the primary collection", "0A000"
            )
        return table

    def _primary_table(self) -> Table | None:
        for table in self.catalog.tables.values():
            if table.db is None:
                return table
        return None

    def _create_table(self, statement: CreateTableStatement) -> Result:
        self._write_check("CREATE TABLE")
        if self._transaction is not None:
            raise SQLError(
                "DDL is not supported inside a transaction", "0A000"
            )
        name = statement.table.split(".")[-1]
        existing = self.catalog.tables.get(name.lower())
        primary = self._primary_table()
        if existing is not None and existing.db is not None:
            raise SQLError(
                f"table {existing.name} is read-only in this catalog", "0A000"
            )
        if existing is not None and existing.declared:
            if statement.if_not_exists:
                return Result((), (), "CREATE TABLE")
            raise SQLError(f"table {existing.name} already exists", "42P07")
        if existing is None and primary is not None:
            raise SQLError(
                "CREATE TABLE is limited to the primary collection", "0A000"
            )
        columns = []
        key = None
        vector = None
        seen = set()
        for definition in statement.columns:
            if definition.name.lower() in seen:
                raise SQLError(
                    f"duplicate column name: {definition.name}", "42701"
                )
            seen.add(definition.name.lower())
            data_type = _sqlite_type(definition.data_type)
            nullable = not definition.not_null
            if definition.primary_key:
                if key is not None:
                    raise SQLError("table has more than one primary key", "42601")
                if data_type != "text":
                    raise SQLError(
                        "SQLite primary key must be TEXT", "0A000"
                    )
                key = definition.name
                nullable = False
            if data_type == "vector":
                if vector is not None:
                    raise SQLError(
                        "table has more than one BLOB vector column", "42601"
                    )
                vector = definition.name
                nullable = False
            columns.append(
                Column(definition.name, data_type, nullable, definition.data_type)
            )
        if key is None:
            raise SQLError("CREATE TABLE needs a TEXT PRIMARY KEY", "42601")
        if vector is None:
            raise SQLError(
                "CREATE TABLE needs a BLOB vector column", "42601"
            )
        table = Table(
            statement.table.split(".")[-1],
            key,
            vector,
            self._base_db.dim,
            columns,
            declared=True,
        )
        self.catalog.add(table)
        self.catalog.save_schema()
        self._affinity_cache = None
        return Result((), (), "CREATE TABLE")

    def _drop_table(self, statement: DropTableStatement) -> Result:
        self._write_check("DROP TABLE")
        if self._transaction is not None:
            raise SQLError(
                "DDL is not supported inside a transaction", "0A000"
            )
        name = statement.table.split(".")[-1]
        table = self.catalog.tables.get(name.lower())
        if table is None:
            if statement.if_exists:
                return Result((), (), "DROP TABLE")
            raise SQLError(f"relation does not exist: {statement.table}", "42P01")
        if table.db is not None:
            raise SQLError(
                f"table {table.name} is read-only in this catalog", "0A000"
            )
        page = self._base_db.scan(limit=max(1, len(self._base_db)))
        keys = [item.key for item in page.items]
        if keys:
            self._base_db.delete_many(keys)
        self.catalog.remove(table.name)
        return Result((), (), "DROP TABLE")

    def _column(self, table: Table, name: str):
        try:
            return table.column(name)
        except KeyError:
            raise SQLError(f"column does not exist: {name}", "42703") from None

    def _existing_row(self, table: Table, key: str) -> dict | None:
        try:
            vector, payload = self.db.get(key)
        except KeyError:
            return None
        payload = payload if isinstance(payload, dict) else {}
        return {**payload, table.key: key, table.vector: vector}

    def _conflict_target(self, table: Table, columns) -> None:
        if columns is None:
            return
        target = tuple(self._column(table, name).name for name in columns)
        if target != (table.key,):
            raise SQLError("ON CONFLICT target must be the primary key", "0A000")

    def _insert(self, statement: InsertStatement, params) -> Result:
        self._write_check("INSERT")
        table = self._write_table(statement.table)
        if statement.replace_existing and statement.on_conflict is not None:
            raise SQLError(
                "INSERT OR REPLACE cannot be combined with ON CONFLICT", "42601"
            )
        columns = (
            [self._column(table, name) for name in statement.columns]
            if statement.columns is not None
            else list(table.columns)
        )
        if not columns:
            raise SQLError("INSERT needs at least one column", "42601")
        if len({column.name.lower() for column in columns}) != len(columns):
            raise SQLError("INSERT has duplicate columns", "42701")
        self._conflict_target(table, statement.conflict_columns)
        conflict_assignments = []
        if statement.on_conflict == "update":
            if not statement.conflict_assignments:
                raise SQLError(
                    "ON CONFLICT DO UPDATE needs at least one assignment", "42601"
                )
            for name, expression in statement.conflict_assignments:
                column = self._column(table, name)
                if column.name == table.key:
                    raise SQLError(
                        "primary key updates are not supported", "0A000"
                    )
                conflict_assignments.append((column, expression))
        elif statement.on_conflict not in (None, "nothing"):
            raise SQLError(
                f"unsupported ON CONFLICT action: {statement.on_conflict}", "42601"
            )
        prepared = []
        pending: dict[str, dict] = {}
        for values in statement.rows:
            if len(values) != len(columns):
                raise SQLError("INSERT has the wrong number of values", "42601")
            row = {}
            for column, expression in zip(columns, values):
                value = self._eval(expression, {}, params)
                row[column.name] = (
                    value
                    if column.data_type.lower() == "vector"
                    else _coerce(
                        value,
                        column.data_type,
                        self.dialect.name,
                        column.declared_type,
                    )
                )
            if table.declared:
                for column in table.columns:
                    if not column.nullable and row.get(column.name) is None:
                        raise SQLError(
                            f"NOT NULL constraint failed: {table.name}.{column.name}",
                            "23502",
                        )
            if table.key not in row or row[table.key] is None:
                raise SQLError(f"INSERT needs a {table.key} value", "23502")
            if table.vector not in row or row[table.vector] is None:
                raise SQLError(f"INSERT needs an {table.vector} value", "23502")
            key = row[table.key]
            if not isinstance(key, str):
                key = str(key)
            existing = pending.get(key)
            if existing is None:
                if statement.on_conflict == "update":
                    existing = self._existing_row(table, key)
                elif key in self.db:
                    existing = True
            if existing is not None:
                if statement.on_conflict == "nothing":
                    continue
                if not statement.replace_existing and statement.on_conflict != "update":
                    raise SQLError(
                        f"duplicate key value violates unique constraint: {key}",
                        "23505",
                    )
            if existing is not None and statement.on_conflict == "update":
                excluded = {column.name: None for column in table.columns}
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
                vector = np.asarray(existing[table.vector], dtype=float)
                payload = {
                    name: value
                    for name, value in existing.items()
                    if name not in (table.key, table.vector)
                }
                for column, expression in conflict_assignments:
                    value = self._eval(
                        expression, existing, params, aliases=aliases
                    )
                    if column.name == table.vector:
                        vector = _as_vector(value, table.dim)
                    else:
                        payload[column.name] = _coerce(
                            value,
                            column.data_type,
                            self.dialect.name,
                            column.declared_type,
                        )
            else:
                vector = _as_vector(row[table.vector], table.dim)
                payload = {
                    name: value
                    for name, value in row.items()
                    if name not in (table.key, table.vector)
                }
            result_row = {**payload, table.key: key, table.vector: vector}
            prepared.append((key, vector, payload, result_row))
            pending[key] = result_row
        tag = f"INSERT 0 {len(prepared)}"
        result = None
        if statement.returning is not None:
            result = self._returning_result(
                table,
                statement.returning,
                [row for _, _, _, row in prepared],
                params,
                tag,
            )
        for key, vector, payload, _ in prepared:
            self.db.put(key, vector, payload)
        if prepared:
            self._last_insert_rowid = prepared[-1][0]
        self._last_changes = len(prepared)
        if result is not None:
            return result
        return Result((), (), tag)

    def _update(self, statement: UpdateStatement, params) -> Result:
        self._write_check("UPDATE")
        table = self._write_table(statement.table)
        assignments = []
        for name, expression in statement.assignments:
            column = self._column(table, name)
            if column.name == table.key:
                raise SQLError("primary key updates are not supported", "0A000")
            assignments.append((column, expression))
        if not assignments:
            raise SQLError("UPDATE needs at least one assignment", "42601")
        if len({column.name.lower() for column, _ in assignments}) != len(assignments):
            raise SQLError("UPDATE has duplicate columns", "42701")
        prepared = []
        for row in self._collection_rows(table):
            if statement.where is not None and not self._truth(
                self._eval(statement.where, row, params)
            ):
                continue
            key = row[table.key]
            vector = np.asarray(row[table.vector], dtype=float)
            payload = {
                name: value
                for name, value in row.items()
                if name not in (table.key, table.vector)
                and not (self.dialect.name == "sqlite" and name == "rowid")
            }
            for column, expression in assignments:
                value = self._eval(expression, row, params)
                if column.name == table.vector:
                    vector = _as_vector(value, table.dim)
                else:
                    payload[column.name] = _coerce(
                        value,
                        column.data_type,
                        self.dialect.name,
                        column.declared_type,
                    )
            if table.declared:
                for column in table.columns:
                    if column.name == table.key:
                        continue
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
            prepared.append(
                (key, vector, payload, {**payload, table.key: key, table.vector: vector})
            )
        result = None
        if statement.returning is not None:
            result = self._returning_result(
                table,
                statement.returning,
                [row for _, _, _, row in prepared],
                params,
                f"UPDATE {len(prepared)}",
            )
        for key, vector, payload, _ in prepared:
            self.db.put(key, vector, payload)
        self._last_changes = len(prepared)
        if result is not None:
            return result
        return Result((), (), f"UPDATE {len(prepared)}")

    def _delete(self, statement: DeleteStatement, params) -> Result:
        self._write_check("DELETE")
        table = self._write_table(statement.table)
        rows = []
        keys = []
        for row in self._collection_rows(table):
            if statement.where is not None and not self._truth(
                self._eval(statement.where, row, params)
            ):
                continue
            rows.append(row)
            keys.append(row[table.key])
        result = None
        if statement.returning is not None:
            result = self._returning_result(
                table, statement.returning, rows, params, f"DELETE {len(keys)}"
            )
        delete_many = getattr(self.db, "delete_many_count", None)
        deleted = (
            delete_many(keys) if delete_many is not None else self.db.delete_many(keys)
        )
        self._last_changes = deleted
        if result is not None:
            return replace(result, tag=f"DELETE {deleted}")
        return Result((), (), f"DELETE {deleted}")

    def _virtual(self, name: str):
        lowered = name.lower()
        if lowered in ("sqlite_master", "sqlite_schema"):
            if self.dialect.name != "sqlite":
                raise SQLError(f"relation does not exist: {name}", "42P01")
            return self._sqlite_master()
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

    def _sqlite_master(self) -> tuple[tuple[str, ...], list[tuple]]:
        names = ("type", "name", "tbl_name", "rootpage", "sql")
        rows = []
        primary = [
            table
            for table in self.catalog.tables.values()
            if table.db is None
        ]
        for table in sorted(primary, key=lambda item: item.name):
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
        return names, rows

    def _select_columns(
        self, statement: SelectStatement, ctes: dict[str, tuple[ResultColumn, ...]] | None = None
    ) -> tuple[ResultColumn, ...]:
        local = self._cte_columns(statement.ctes, ctes or {})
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
        if isinstance(item, SubqueryRef):
            columns = self._select_columns(item.select, ctes)
            return [
                SourceColumn(item.alias, column.name, column.oid)
                for column in columns
            ]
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

    @staticmethod
    def _star_sources(sources: list[SourceColumn], star: Star) -> list[SourceColumn]:
        if star.qualifier:
            selected = [
                source
                for source in sources
                if source.alias.lower() == star.qualifier.lower()
            ]
            if not selected:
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

    def _select_impl(
        self,
        statement: SelectStatement,
        params,
        max_rows: int | None,
        ctes: dict[str, Materialized],
    ) -> Result:
        local_ctes = self._materialize_ctes(statement.ctes, params, ctes)
        self._cte_scope = local_ctes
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
        plan = None
        from_item = statement.from_item
        sources: list[SourceColumn] = []
        rows: list[dict] = []
        if (
            isinstance(from_item, TableRef)
            and from_item.name.lower() not in local_ctes
            and not self._is_virtual(from_item.name)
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
                self.dialect.name,
            )
            self._last_plan = plan.to_dict()
            if plan.strategy == "vector_search":
                vector = _as_vector(
                    self._eval(plan.vector_order.expression, {}, params), table.dim
                )
                result = db.search_with_budget(
                    vector,
                    k=plan.k,
                    where=plan.where,
                    budget=self.budget,
                )
                self._last_explain = result.explain.to_dict()
                rows = [
                    self._match_row(match, table, alias, db)
                    for match in result.matches
                ]
            else:
                rows = self._scan_rows(
                    table, plan, bool(statement.order), alias, db
                )
        elif from_item is not None:
            rows, sources = self._relation_rows(from_item, local_ctes, params)
        else:
            rows = [{}]

        if statement.where is not None:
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
        if statement.distinct and plan is not None and plan.strategy == "vector_search":
            raise SQLError("SELECT DISTINCT cannot use vector ordering", "0A000")
        if aggregate:
            if plan is not None and plan.strategy == "vector_search":
                raise SQLError(
                    "aggregate queries cannot use vector ordering", "0A000"
                )
            self._validate_grouping(statement)
            groups = self._groups(rows, statement.group_by, params)
            if statement.having is not None:
                filtered = []
                for key, group in groups:
                    first = group[0] if group else {}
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
                        filtered.append((key, group))
                groups = filtered
            if statement.order:
                groups = self._ordered_groups(
                    groups, statement.order, params, statement
                )
            if offset:
                groups = groups[offset:]
            if limit is not None:
                groups = groups[:limit]
            if max_rows is not None:
                groups = groups[:max_rows]
            columns = self._projection_columns(statement, sources, local_ctes)
            projected = []
            for _, group in groups:
                first = group[0] if group else {}
                values = []
                for item in statement.items:
                    if isinstance(item.expression, Star):
                        raise SQLError(
                            "* is not valid in an aggregate select list", "42601"
                        )
                    values.append(
                        self._eval(
                            item.expression,
                            first,
                            params,
                            group_rows=group,
                        )
                    )
                projected.append(tuple(values))
            if statement.distinct:
                projected = _unique_rows(projected)
            self._apply_result_oids(columns, projected)
            return Result(tuple(columns), tuple(projected), f"SELECT {len(projected)}")

        if plan is None or plan.strategy != "vector_search":
            if statement.order:
                rows = self._ordered(rows, statement.order, params, statement)
        columns = self._projection_columns(statement, sources, local_ctes)
        if statement.distinct:
            projected = []
            seen = set()
            for row in rows:
                values = self._project_row(statement, row, sources, params)
                key = tuple(_value_key(value) for value in values)
                if key in seen:
                    continue
                seen.add(key)
                projected.append(values)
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

        if offset:
            rows = rows[offset:]
        if limit is not None:
            rows = rows[:limit]
        if max_rows is not None:
            rows = rows[:max_rows]

        projected = [
            self._project_row(statement, row, sources, params) for row in rows
        ]
        self._apply_result_oids(columns, projected)
        return Result(tuple(columns), tuple(projected), f"SELECT {len(projected)}")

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
        return key.startswith(("information_schema.", "pg_catalog.")) or key in _VIRTUAL_NAMES

    def _relation_rows(
        self,
        item,
        ctes: dict[str, Materialized],
        params,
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
            table = self._table(item.name)
            db = table.db or self.db
            rows = [
                self._qualify_row(row, alias)
                for row in self._collection_rows(table, db)
            ]
            return rows, self._table_sources(table, alias)
        if isinstance(item, SubqueryRef):
            previous_scope = self._cte_scope
            try:
                result = self._select(item.select, params, None, ctes)
            finally:
                self._cte_scope = previous_scope
            return self._rows_from_result(result, item.alias)
        if isinstance(item, Join):
            left_rows, left_columns = self._relation_rows(item.left, ctes, params)
            right_rows, right_columns = self._relation_rows(
                item.right, ctes, params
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
            )
            return rows, left_columns + right_columns
        raise SQLError(f"unsupported FROM item: {type(item).__name__}", "42601")

    def _rows_from_result(
        self, result: Result, alias: str
    ) -> tuple[list[dict], list[SourceColumn]]:
        rows = []
        for values in result.rows:
            row = {}
            for column, value in zip(result.columns, values):
                name = column.name
                if name in row:
                    row[name] = AMBIGUOUS
                else:
                    row[name] = value
                row[_qualify(alias, name)] = value
            rows.append(row)
        return rows, [
            SourceColumn(alias, column.name, column.oid)
            for column in result.columns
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

    def _join_rows(
        self,
        left_rows: list[dict],
        right_rows: list[dict],
        left_columns: list[SourceColumn],
        right_columns: list[SourceColumn],
        join: Join,
        params,
    ) -> list[dict]:
        estimated = max(
            len(left_rows) * len(right_rows), len(left_rows) + len(right_rows)
        )
        if estimated > MAX_JOIN_ROWS:
            raise SQLError(
                "join result would exceed 1000000 rows; add a WHERE or use a smaller relation",
                "54000",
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
            if not matched and join.kind in ("left", "full"):
                rows.append(
                    self._merge_rows(left, self._null_row(right_columns), join.using)
                )
        if join.kind in ("right", "full"):
            for index, right in enumerate(right_rows):
                if index not in matched_right:
                    rows.append(
                        self._merge_rows(
                            self._null_row(left_columns), right, join.using
                        )
                    )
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
                left_value, right_value = _compare(left_value, right_value)
                if left_value != right_value:
                    return False
            return True
        if join.condition is not None:
            merged = self._merge_rows(left, right, join.using)
            return self._truth(self._eval(join.condition, merged, params))
        return True

    def _side_value(self, row: dict, name: str):
        key = name.lower()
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

    def _project_row(self, statement, row, sources, params):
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
        self, table: Table, returning, rows: list[dict], params, tag: str
    ) -> Result:
        alias = _bare_name(table.name)
        sources = self._table_sources(table, alias)
        statement = SelectStatement(table=table.name, items=returning)
        columns = list(self._projection_columns(statement, sources))
        projected = [
            self._project_row(
                statement,
                self._qualify_row(
                    {
                        **row,
                        **(
                            {"rowid": row.get(table.key)}
                            if self.dialect.name == "sqlite"
                            else {}
                        ),
                    },
                    alias,
                ),
                sources,
                params,
            )
            for row in rows
        ]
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

    def _validate_grouping(self, statement: SelectStatement) -> None:
        if not statement.group_by and not any(
            _is_aggregate(item.expression) for item in statement.items
        ):
            return
        grouped_full = {
            expression.name.lower()
            for expression in statement.group_by
            if isinstance(expression, ColumnRef)
        }
        grouped_bare = {_bare_name(name) for name in grouped_full}
        grouped_unqualified = {
            _bare_name(name) for name in grouped_full if "." not in name
        }
        for item in statement.items:
            if isinstance(item.expression, Star):
                raise SQLError("* is not valid in an aggregate select list", "42601")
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

    def _groups(self, rows, expressions, params):
        if not expressions:
            return [((), list(rows))]
        groups: dict[tuple, list[dict]] = {}
        for row in rows:
            key = tuple(self._eval(expression, row, params) for expression in expressions)
            groups.setdefault(key, []).append(row)
        return list(groups.items())

    def _ordered_groups(self, groups, order, params, statement) -> list:
        for item in reversed(order):
            def key(group):
                _, group_rows = group
                first = group_rows[0] if group_rows else {}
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
                    item.expression,
                    first,
                    params,
                    aliases,
                    group_rows=group_rows,
                )
                if value is None:
                    return (0 if self.dialect.nulls_first else 1, 0, 0)
                if isinstance(value, (int, float, bool)):
                    return (1 if self.dialect.nulls_first else 0, 1, value)
                return (1 if self.dialect.nulls_first else 0, 2, str(value))

            groups = sorted(groups, key=key, reverse=item.descending)
        return groups

    def _scan_rows(
        self, table: Table, plan, scan_all: bool, alias: str, db
    ) -> list[dict]:
        if scan_all or plan.where is None:
            limit = max(1, len(db))
        elif plan.limit is not None:
            limit = max(1, plan.offset + plan.limit)
        else:
            limit = max(1, len(db))
        page = db.scan(where=plan.where, limit=limit, include_vectors=True)
        rows = []
        for item in page.items:
            payload = item.payload if isinstance(item.payload, dict) else {}
            row = {
                **payload,
                table.key: item.key,
                table.vector: item.vector,
            }
            if self.dialect.name == "sqlite":
                row["rowid"] = item.key
            rows.append(self._qualify_row(row, alias))
        return rows

    def _match_row(self, match, table: Table, alias: str, db) -> dict:
        vector, payload = db.get(match.key)
        payload = payload if isinstance(payload, dict) else {}
        row = {
            **payload,
            table.key: match.key,
            table.vector: vector,
        }
        if self.dialect.name == "sqlite":
            row["rowid"] = match.key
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
                self.dialect.name,
            ).to_dict()
        elif inner.from_item is None:
            plan = {
                "version": 1,
                "strategy": "constant",
                "table": None,
                "fallback": None,
            }
        else:
            plan = {
                "version": 1,
                "strategy": (
                    "nested_loop"
                    if isinstance(inner.from_item, Join)
                    else "scan"
                ),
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
                self.dialect.name,
            )
            if plan.strategy == "vector_search":
                details = [
                    f"SEARCH {table.name} USING INDEX {plan.index}"
                ]
            else:
                details = [f"SCAN {table.name}"]
        elif statement.from_item is None:
            details = ["SCAN CONSTANT ROW"]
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

    def _collection_rows(self, table: Table, db=None) -> list[dict]:
        source = db or table.db or self.db
        page = source.scan(limit=max(1, len(source)), include_vectors=True)
        rows = []
        for item in page.items:
            payload = item.payload if isinstance(item.payload, dict) else {}
            row = {
                **payload,
                table.key: item.key,
                table.vector: item.vector,
            }
            if self.dialect.name == "sqlite":
                row["rowid"] = item.key
            rows.append(row)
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

    def _ordered(self, rows, order, params, statement) -> list[dict]:
        for item in reversed(order):
            def key(row):
                aliases = {
                    item.alias: self._eval(item.expression, row, params)
                    for item in statement.items
                    if item.alias is not None
                }
                value = self._eval(item.expression, row, params, aliases)
                if value is None:
                    return (0 if self.dialect.nulls_first else 1, 0, 0)
                if isinstance(value, (int, float, bool)):
                    return (1 if self.dialect.nulls_first else 0, 1, value)
                return (1 if self.dialect.nulls_first else 0, 2, str(value))
            rows = sorted(rows, key=key, reverse=item.descending)
        return rows

    def _limit_value(self, expression, params, label: str) -> int | None:
        value = self._eval(expression, {}, params)
        if isinstance(value, bool):
            raise SQLError(f"{label} must be an integer", "42601")
        try:
            number = int(value)
        except (TypeError, ValueError, OverflowError) as error:
            raise SQLError(f"{label} must be an integer", "42601") from error
        if number < 0:
            if label == "LIMIT" and self.dialect.name == "sqlite":
                return None
            raise SQLError(f"{label} must not be negative", "42601")
        return number

    def _truth(self, value) -> bool:
        return bool(value) if value is not None else False

    def _column_affinity(self, name: str) -> str | None:
        if self._affinity_cache is None:
            affinities: dict[str, str] = {}
            ambiguous: set[str] = set()
            for table in self.catalog.tables.values():
                for column in table.columns:
                    affinity = affinity_for(
                        column.declared_type or column.data_type
                    )
                    for key in (
                        column.name.lower(),
                        f"{table.name.lower()}.{column.name.lower()}",
                    ):
                        previous = affinities.get(key)
                        if previous is not None and previous != affinity:
                            ambiguous.add(key)
                        else:
                            affinities[key] = affinity
            for key in ambiguous:
                affinities.pop(key, None)
            self._affinity_cache = affinities
        return self._affinity_cache.get(name.lower())

    def _expression_affinity(self, expression) -> str | None:
        if not isinstance(expression, ColumnRef):
            return None
        return self._column_affinity(expression.name)

    @staticmethod
    def _sqlite_order(value):
        if value is None:
            return (0, 0)
        if isinstance(value, bool):
            value = int(value)
        if isinstance(value, (int, float)):
            return (1, float(value))
        if isinstance(value, str):
            return (2, value)
        if isinstance(value, (bytes, bytearray, memoryview)):
            return (3, bytes(value))
        return (2, str(value))

    def _sqlite_compare(self, left_expr, right_expr, left, right):
        left_affinity = self._expression_affinity(left_expr)
        right_affinity = self._expression_affinity(right_expr)
        if left_affinity is None and right_affinity is None:
            return self._sqlite_order(left), self._sqlite_order(right)
        if left_affinity is None:
            left = apply_sqlite_affinity(left, right_affinity)
        elif right_affinity is None:
            right = apply_sqlite_affinity(right, left_affinity)
        elif left_affinity in ("INTEGER", "REAL", "NUMERIC") and right_affinity in (
            "TEXT",
            "BLOB",
        ):
            right = apply_sqlite_affinity(right, left_affinity)
        elif right_affinity in ("INTEGER", "REAL", "NUMERIC") and left_affinity in (
            "TEXT",
            "BLOB",
        ):
            left = apply_sqlite_affinity(left, right_affinity)
        return self._sqlite_order(left), self._sqlite_order(right)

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

    def _column_value(self, expression: ColumnRef, row: dict, aliases: dict):
        if expression.name in aliases:
            return aliases[expression.name]
        name = expression.name.lower()
        if name in aliases:
            return aliases[name]
        found, value = self._lookup_row(row, name)
        if found:
            return value
        for outer in reversed(self._outer_rows):
            found, value = self._lookup_row(outer, name)
            if found:
                return value
        if name in ("current_user", "session_user"):
            return "test"
        if name == "current_database":
            return "mycelium"
        raise SQLError(f"column does not exist: {expression.name}", "42703")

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
            if len(result.columns) != 1:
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
                    if value is None or candidate is None:
                        continue
                    if self.dialect.name == "sqlite":
                        left, right = self._sqlite_compare(
                            expression.operand, when, value, candidate
                        )
                    else:
                        left, right = _compare(value, candidate)
                    if left == right:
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
        if isinstance(expression, ColumnRef):
            return self._column_value(expression, row, aliases)
        if isinstance(expression, Star):
            raise SQLError("* is only valid in a select list", "42601")
        if isinstance(expression, Unary):
            value = self._eval(expression.operand, row, params, aliases, group_rows)
            if expression.op == "NOT":
                return not self._truth(value)
            if expression.op == "-":
                return -value
            if expression.op == "IS NULL":
                return value is None
            if expression.op == "IS NOT NULL":
                return value is not None
            raise SQLError(f"unsupported unary operator: {expression.op}", "42883")
        if isinstance(expression, Binary):
            if expression.op == "IN" and isinstance(expression.right, SubqueryExpr):
                left = self._eval(
                    expression.left, row, params, aliases, group_rows
                )
                previous_scope = self._cte_scope
                try:
                    result = self._select(
                        expression.right.select,
                        params,
                        None,
                        self._cte_scope,
                        outer_row=row,
                    )
                finally:
                    self._cte_scope = previous_scope
                if len(result.columns) != 1:
                    raise SQLError(
                        "subquery has too many columns for IN", "42601"
                    )
                return left in [values[0] for values in result.rows]
            if expression.op in ("AND", "OR"):
                left = self._truth(
                    self._eval(expression.left, row, params, aliases, group_rows)
                )
                if expression.op == "AND" and not left:
                    return False
                if expression.op == "OR" and left:
                    return True
                return self._truth(
                    self._eval(expression.right, row, params, aliases, group_rows)
                )
            if expression.op == "<->":
                left = self._eval(expression.left, row, params, aliases, group_rows)
                right = self._eval(expression.right, row, params, aliases, group_rows)
                left_array = np.asarray(left, dtype=float)
                if isinstance(right, (str, list, tuple, np.ndarray)):
                    right = _as_vector(right, len(left_array))
                return _distance(left_array, right, "l2")
            left = self._eval(expression.left, row, params, aliases, group_rows)
            right = self._eval(expression.right, row, params, aliases, group_rows)
            if expression.op in ("=", "!=", "<>", "<", "<=", ">", ">="):
                if left is None or right is None:
                    return False
                if self.dialect.name == "sqlite":
                    left, right = self._sqlite_compare(
                        expression.left, expression.right, left, right
                    )
                else:
                    left, right = _compare(left, right)
                if expression.op == "=":
                    return left == right
                if expression.op in ("!=", "<>"):
                    return left != right
                if expression.op == "<":
                    return left < right
                if expression.op == "<=":
                    return left <= right
                if expression.op == ">":
                    return left > right
                return left >= right
            if expression.op == "LIKE":
                return _like(left, right, self.dialect.like_case_insensitive)
            if expression.op == "IN":
                candidates = [
                    self._eval(value, row, params, aliases, group_rows)
                    for value in expression.right.values
                ]
                if self.dialect.name == "sqlite":
                    for candidate, candidate_expr in zip(
                        candidates, expression.right.values
                    ):
                        pair = self._sqlite_compare(
                            expression.left,
                            candidate_expr,
                            left,
                            candidate,
                        )
                        if pair[0] == pair[1]:
                            return True
                    return False
                return left in candidates
            if expression.op == "BETWEEN":
                low = self._eval(
                    expression.right.values[0], row, params, aliases, group_rows
                )
                high = self._eval(
                    expression.right.values[1], row, params, aliases, group_rows
                )
                if self.dialect.name == "sqlite":
                    low_pair = self._sqlite_compare(
                        expression.left,
                        expression.right.values[0],
                        left,
                        low,
                    )
                    high_pair = self._sqlite_compare(
                        expression.left,
                        expression.right.values[1],
                        left,
                        high,
                    )
                    return (
                        low_pair[1] <= low_pair[0]
                        and high_pair[0] <= high_pair[1]
                    )
                return low <= left <= high
            if expression.op == "+":
                return left + right
            if expression.op == "-":
                return left - right
            if expression.op == "*":
                return left * right
            if expression.op == "/":
                return left / right
            raise SQLError(f"unsupported operator: {expression.op}", "42883")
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
        if isinstance(expression, Function):
            return self._function(expression, row, params, aliases, group_rows)
        raise SQLError(f"unsupported expression: {expression.__class__.__name__}", "42601")

    def _aggregate(self, expression: Function, name: str, params, aliases, group_rows):
        if group_rows is None:
            raise SQLError(
                f"aggregate function {name} used outside an aggregate query", "42803"
            )
        if len(expression.args) != 1:
            raise SQLError(f"{name} takes exactly one argument", "42883")
        argument = expression.args[0]
        if isinstance(argument, Star):
            if name != "count" or expression.distinct:
                raise SQLError(f"{name}(*) is not valid", "42883")
            return len(group_rows)
        if _is_aggregate(argument):
            raise SQLError("aggregate functions cannot be nested", "42803")
        values = [
            self._eval(argument, row, params, aliases, group_rows)
            for row in group_rows
        ]
        present = [value for value in values if value is not None]
        if expression.distinct:
            present = _unique_values(present)
        if name == "count":
            return len(present)
        if not present:
            return None
        if name == "sum":
            return sum(present)
        if name == "avg":
            return sum(float(value) for value in present) / len(present)
        if name == "min":
            return min(present)
        if name == "max":
            return max(present)
        raise SQLError(f"aggregate function does not exist: {name}", "42883")

    def _function(self, expression: Function, row: dict, params, aliases, group_rows=None):
        name = expression.name.lower().split(".")[-1]
        if name in AGGREGATES:
            return self._aggregate(expression, name, params, aliases, group_rows)
        if expression.distinct:
            raise SQLError(
                f"DISTINCT is only valid in an aggregate function: {name}", "42601"
            )
        if not self.dialect.supports_function(name):
            raise SQLError(f"function does not exist: {expression.name}", "42883")
        args = [
            self._eval(value, row, params, aliases, group_rows)
            for value in expression.args
        ]
        if name in ("version", "pg_version"):
            if self.dialect.name == "mysql":
                return MYSQL_VARIABLES["version"]
            return f"MyceliumDB {__version__} on PostgreSQL-compatible wire 3.0"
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
            return str(args[0]).lower()
        if name == "upper" and len(args) == 1:
            return str(args[0]).upper()
        if name == "length" and len(args) == 1:
            return len(str(args[0]))
        if name == "coalesce":
            for value in args:
                if value is not None:
                    return value
            return None
        if name == "concat":
            if any(value is None for value in args):
                return None
            return "".join(str(value) for value in args)
        if name == "ifnull" and len(args) == 2:
            return args[0] if args[0] is not None else args[1]
        if name == "nullif" and len(args) == 2:
            return None if args[0] == args[1] else args[0]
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
        raise SQLError(f"unsupported PRAGMA: {name}", "0A000")

    def _pragma_table(self, name: str | None) -> Table | None:
        if name is None:
            raise SQLError("PRAGMA needs a table name", "42601")
        try:
            return self.catalog.table(name)
        except KeyError:
            return None

    def _pragma(self, statement: PragmaStatement) -> Result:
        name = statement.name.lower().split(".")[-1]
        columns = self._pragma_columns(name)
        if name == "table_info":
            table = self._pragma_table(statement.table)
            if table is None:
                return Result(columns, (), "PRAGMA")
            rows = tuple(
                (
                    index,
                    column.name,
                    _sqlite_declared_type(column),
                    0 if column.nullable else 1,
                    None,
                    1 if column.name == table.key else 0,
                )
                for index, column in enumerate(table.columns)
            )
            return Result(columns, rows, "PRAGMA")
        if name == "index_list":
            table = self._pragma_table(statement.table)
            if table is None:
                return Result(columns, (), "PRAGMA")
            return Result(
                columns,
                ((0, f"{table.name}_pkey", 1, "pk", 0),),
                "PRAGMA",
            )
        if name == "database_list":
            return Result(
                columns,
                ((0, "main", str(self._base_db.path)),),
                "PRAGMA",
            )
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
        if name == "variables" and self.dialect.name == "mysql":
            rows = tuple(
                (key, value)
                for key, value in sorted(MYSQL_VARIABLES.items())
                if _like_matches(key, statement.pattern)
            )
            return Result(columns, rows, "SHOW")
        if name in ("warnings", "errors") and self.dialect.name == "mysql":
            return Result(columns, (), "SHOW")
        if name in ("columns", "fields") and self.dialect.name == "mysql":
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
                        "PRI" if column.name == table.key else "",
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
