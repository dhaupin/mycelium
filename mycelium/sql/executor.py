"""SQL execution over a Mycelium collection.

The read slice supports one table, SELECT with payload predicates, one vector
ordering expression, LIMIT/OFFSET, aggregates, GROUP BY/HAVING, and a small
catalog. The L1 write slice adds single-table INSERT, UPDATE, and DELETE with
the same predicate evaluator. It still does not support joins, subqueries,
SELECT DISTINCT, DDL, or multi-statement transactions; those fail with a clear
error rather than being approximated.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass

import numpy as np

from .. import __version__
from ..db import MyceliumDB
from ..planner import build_select_plan
from ..search_budget import SearchBudget
from .catalog import Catalog, Table
from .parser import (
    Binary,
    ColumnRef,
    DeleteStatement,
    ExplainStatement,
    Function,
    InsertStatement,
    ListExpr,
    Literal,
    Param,
    SavepointStatement,
    SelectStatement,
    ShowStatement,
    SQLSyntaxError,
    Star,
    TransactionStatement,
    TupleExpr,
    Unary,
    UpdateStatement,
    parse,
)

OID_BOOL = 16
OID_INT8 = 20
OID_INT4 = 23
OID_TEXT = 25
OID_JSON = 114
OID_FLOAT8 = 701

AGGREGATES = {"count", "sum", "avg", "min", "max"}

TYPE_SIZES = {
    OID_BOOL: 1,
    OID_INT8: 8,
    OID_INT4: 4,
    OID_TEXT: -1,
    OID_JSON: -1,
    OID_FLOAT8: 8,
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


def _oid_for_type(data_type: str) -> int:
    lowered = data_type.lower()
    if lowered in ("boolean", "bool"):
        return OID_BOOL
    if lowered in ("bigint", "integer", "smallint"):
        return OID_INT8
    if lowered in ("double precision", "real", "numeric", "float"):
        return OID_FLOAT8
    if lowered == "json":
        return OID_JSON
    return OID_TEXT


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
        return [expression.name.split(".")[-1]]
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


def _coerce(value, data_type: str):
    if value is None:
        return None
    lowered = data_type.lower()
    if lowered == "vector":
        raise SQLError("vector values are handled separately", "22000")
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


def _like(value, pattern) -> bool:
    if value is None or pattern is None:
        return False
    value = str(value)
    pattern = str(pattern)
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
    def __init__(self, db: MyceliumDB, catalog: Catalog, budget=None):
        self._base_db = db
        self.db = db
        self.catalog = catalog
        self.budget = SearchBudget.from_dict(budget) if budget is not None else None
        self._last_plan = None
        self._last_explain = None
        self._transaction = None
        self._transaction_failed = False

    def fork(self) -> "Engine":
        """Return a connection-local engine; the base database stays shared."""
        clone = Engine(self._base_db, self.catalog)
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
            statement = parse(sql)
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
        if statement.__class__.__name__ == "SetStatement":
            return Result((), (), "SET")
        if statement.__class__.__name__ == "DiscardStatement":
            return Result((), (), f"DISCARD {statement.what.upper()}")
        raise SQLError(f"unsupported statement: {statement.__class__.__name__}")

    def describe(self, sql: str) -> tuple[ResultColumn, ...]:
        statement = parse(sql)
        if isinstance(statement, SelectStatement):
            return self._select_columns(statement)
        if isinstance(statement, (InsertStatement, UpdateStatement, DeleteStatement)):
            return ()
        if isinstance(statement, ExplainStatement):
            return (ResultColumn("QUERY PLAN", OID_JSON, -1),)
        if isinstance(statement, ShowStatement):
            return (ResultColumn(statement.name, OID_TEXT, -1),)
        return ()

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

    def _table(self, name: str) -> Table:
        try:
            return self.catalog.table(name)
        except KeyError as error:
            raise SQLError(f"relation does not exist: {name}", "42P01") from error

    def _write_check(self, statement: str) -> None:
        if getattr(self.db, "readonly", False):
            raise SQLError(
                f"cannot execute {statement} in a read-only transaction", "25006"
            )

    def _column(self, table: Table, name: str):
        try:
            return table.column(name)
        except KeyError:
            raise SQLError(f"column does not exist: {name}", "42703") from None

    def _insert(self, statement: InsertStatement, params) -> Result:
        self._write_check("INSERT")
        table = self._table(statement.table)
        columns = (
            [self._column(table, name) for name in statement.columns]
            if statement.columns is not None
            else list(table.columns)
        )
        if not columns:
            raise SQLError("INSERT needs at least one column", "42601")
        if len({column.name.lower() for column in columns}) != len(columns):
            raise SQLError("INSERT has duplicate columns", "42701")
        for values in statement.rows:
            if len(values) != len(columns):
                raise SQLError("INSERT has the wrong number of values", "42601")
            row = {}
            for column, expression in zip(columns, values):
                value = self._eval(expression, {}, params)
                row[column.name] = (
                    value
                    if column.data_type.lower() == "vector"
                    else _coerce(value, column.data_type)
                )
            if table.key not in row or row[table.key] is None:
                raise SQLError(f"INSERT needs a {table.key} value", "23502")
            if table.vector not in row or row[table.vector] is None:
                raise SQLError(f"INSERT needs an {table.vector} value", "23502")
            key = row.pop(table.key)
            if not isinstance(key, str):
                key = str(key)
            if key in self.db:
                raise SQLError(
                    f"duplicate key value violates unique constraint: {key}", "23505"
                )
            vector = _as_vector(row.pop(table.vector), table.dim)
            payload = {
                name: value
                for name, value in row.items()
                if name not in (table.key, table.vector)
            }
            self.db.put(key, vector, payload)
        return Result((), (), f"INSERT 0 {len(statement.rows)}")

    def _update(self, statement: UpdateStatement, params) -> Result:
        self._write_check("UPDATE")
        table = self._table(statement.table)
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
        updated = 0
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
            }
            for column, expression in assignments:
                value = self._eval(expression, row, params)
                if column.name == table.vector:
                    vector = _as_vector(value, table.dim)
                else:
                    payload[column.name] = _coerce(value, column.data_type)
            self.db.put(key, vector, payload)
            updated += 1
        return Result((), (), f"UPDATE {updated}")

    def _delete(self, statement: DeleteStatement, params) -> Result:
        self._write_check("DELETE")
        table = self._table(statement.table)
        keys = []
        for row in self._collection_rows(table):
            if statement.where is not None and not self._truth(
                self._eval(statement.where, row, params)
            ):
                continue
            keys.append(row[table.key])
        delete_many = getattr(self.db, "delete_many_count", None)
        deleted = (
            delete_many(keys) if delete_many is not None else self.db.delete_many(keys)
        )
        return Result((), (), f"DELETE {deleted}")

    def _virtual(self, name: str):
        lowered = name.lower()
        if lowered in ("information_schema.tables", "tables"):
            columns, rows = self.catalog.information_schema_tables()
            return columns, rows
        if lowered in ("information_schema.columns", "columns"):
            columns, rows = self.catalog.information_schema_columns()
            return columns, rows
        raise SQLError(f"relation does not exist: {name}", "42P01")

    def _select_columns(self, statement: SelectStatement) -> tuple[ResultColumn, ...]:
        names = []
        column_types: dict[str, str] = {}
        if statement.table:
            if statement.table.lower().startswith("information_schema."):
                names, _ = self._virtual(statement.table)
                column_types = {
                    "ordinal_position": "bigint",
                }
            else:
                table = self._table(statement.table)
                names = [column.name for column in table.columns]
                column_types = {
                    column.name.lower(): column.data_type for column in table.columns
                }
        columns = []
        for item in statement.items:
            if isinstance(item.expression, Star):
                for name in names:
                    oid = _oid_for_type(column_types.get(name.lower(), "text"))
                    columns.append(ResultColumn(name, oid, TYPE_SIZES[oid]))
            else:
                oid = self._expression_oid(item.expression, column_types)
                columns.append(
                    ResultColumn(
                        item.alias or _name_of(item.expression), oid, TYPE_SIZES[oid]
                    )
                )
        return tuple(columns)

    def _expression_oid(self, expression, column_types: dict[str, str]) -> int:
        if isinstance(expression, ColumnRef):
            name = expression.name.split(".")[-1].lower()
            return _oid_for_type(column_types.get(name, "text"))
        if isinstance(expression, Literal):
            return _oid_for_value(expression.value)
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
            if name == "count":
                return OID_INT8
            if name in ("sum", "avg", "min", "max", "vector_distance"):
                return OID_FLOAT8
            if name in ("length", "pg_backend_pid"):
                return OID_INT8
            if name in ("pg_is_in_recovery",):
                return OID_BOOL
            return OID_TEXT
        return OID_TEXT

    def _select(self, statement: SelectStatement, params, max_rows: int | None) -> Result:
        table = None
        virtual = None
        if statement.table:
            if statement.table.lower().startswith("information_schema."):
                virtual = self._virtual(statement.table)
            else:
                table = self._table(statement.table)

        column_types: dict[str, str] = {}
        plan = None
        rows = []
        if table is not None:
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
                self.db, statement, params, table, limit, offset, self.budget
            )
            self._last_plan = plan.to_dict()
            self._last_explain = None
            if plan.strategy == "vector_search":
                vector = _as_vector(
                    self._eval(plan.vector_order.expression, {}, params), table.dim
                )
                result = self.db.search_with_budget(
                    vector,
                    k=plan.k,
                    where=plan.where,
                    budget=self.budget,
                )
                self._last_explain = result.explain.to_dict()
                rows = [self._match_row(match, table) for match in result.matches]
            else:
                rows = self._scan_rows(table, plan, bool(statement.order))
            source_names = [column.name for column in table.columns]
            column_types = {
                column.name.lower(): column.data_type for column in table.columns
            }
        elif virtual is not None:
            names, raw_rows = virtual
            source_names = list(names)
            rows = [dict(zip(names, row)) for row in raw_rows]
            column_types = {"ordinal_position": "bigint"}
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
        else:
            source_names = []
            rows = [{}]
            offset = 0
            limit = None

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
            columns = self._projection_columns(statement, source_names, column_types)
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
        columns = self._projection_columns(statement, source_names, column_types)
        if statement.distinct:
            projected = []
            seen = set()
            for row in rows:
                values = self._project_row(statement, row, source_names, params)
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
            self._project_row(statement, row, source_names, params) for row in rows
        ]
        self._apply_result_oids(columns, projected)
        return Result(tuple(columns), tuple(projected), f"SELECT {len(projected)}")

    def _project_row(self, statement, row, source_names, params):
        values = []
        for item in statement.items:
            if isinstance(item.expression, Star):
                values.extend(row.get(name) for name in source_names)
            else:
                values.append(self._eval(item.expression, row, params))
        return tuple(values)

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
        grouped = {
            expression.name.split(".")[-1].lower()
            for expression in statement.group_by
            if isinstance(expression, ColumnRef)
        }
        for item in statement.items:
            if isinstance(item.expression, Star):
                raise SQLError("* is not valid in an aggregate select list", "42601")
            for name in _columns_outside_aggregate(item.expression):
                if name.lower() not in grouped:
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
                    return (1, 0)
                if isinstance(value, (int, float, bool)):
                    return (0, value)
                return (0, str(value))

            groups = sorted(groups, key=key, reverse=item.descending)
        return groups

    def _scan_rows(self, table: Table, plan, scan_all: bool) -> list[dict]:
        if scan_all or plan.where is None:
            limit = max(1, len(self.db))
        elif plan.limit is not None:
            limit = max(1, plan.offset + plan.limit)
        else:
            limit = max(1, len(self.db))
        page = self.db.scan(where=plan.where, limit=limit, include_vectors=True)
        rows = []
        for item in page.items:
            payload = item.payload if isinstance(item.payload, dict) else {}
            rows.append(
                {
                    **payload,
                    table.key: item.key,
                    table.vector: item.vector,
                }
            )
        return rows

    def _match_row(self, match, table: Table) -> dict:
        vector, payload = self.db.get(match.key)
        payload = payload if isinstance(payload, dict) else {}
        return {**payload, table.key: match.key, table.vector: vector}

    def _explain(self, statement: ExplainStatement, params) -> Result:
        inner = statement.statement
        if not isinstance(inner, SelectStatement):
            raise SQLError("EXPLAIN supports SELECT statements only", "0A000")
        table = None
        if inner.table and not inner.table.lower().startswith("information_schema."):
            table = self._table(inner.table)
        if table is None:
            plan = {
                "version": 1,
                "strategy": "constant",
                "table": inner.table,
                "fallback": None,
            }
        else:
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
                self.db, inner, params, table, limit, offset, self.budget
            ).to_dict()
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

    def _collection_rows(self, table: Table) -> list[dict]:
        page = self.db.scan(limit=max(1, len(self.db)), include_vectors=True)
        rows = []
        for item in page.items:
            payload = item.payload if isinstance(item.payload, dict) else {}
            row = {**payload, table.key: item.key, table.vector: item.vector}
            rows.append(row)
        return rows

    def _projection_columns(
        self,
        statement: SelectStatement,
        source_names: list[str],
        column_types: dict[str, str] | None = None,
    ) -> list[ResultColumn]:
        column_types = column_types or {}
        columns = []
        for item in statement.items:
            if isinstance(item.expression, Star):
                for name in source_names:
                    oid = _oid_for_type(column_types.get(name.lower(), "text"))
                    columns.append(ResultColumn(name, oid, TYPE_SIZES[oid]))
            else:
                oid = self._expression_oid(item.expression, column_types)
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
                    return (1, 0)
                if isinstance(value, (int, float, bool)):
                    return (0, value)
                return (0, str(value))
            rows = sorted(rows, key=key, reverse=item.descending)
        return rows

    def _limit_value(self, expression, params, label: str) -> int:
        value = self._eval(expression, {}, params)
        if isinstance(value, bool):
            raise SQLError(f"{label} must be an integer", "42601")
        try:
            number = int(value)
        except (TypeError, ValueError, OverflowError) as error:
            raise SQLError(f"{label} must be an integer", "42601") from error
        if number < 0:
            raise SQLError(f"{label} must not be negative", "42601")
        return number

    def _truth(self, value) -> bool:
        return bool(value) if value is not None else False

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
        if isinstance(expression, ColumnRef):
            name = expression.name.split(".")[-1]
            if name in aliases:
                return aliases[name]
            if name in row:
                return row[name]
            if name in ("current_user", "session_user"):
                return "test"
            if name == "current_database":
                return "mycelium"
            raise SQLError(f"column does not exist: {expression.name}", "42703")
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
                return _like(left, right)
            if expression.op == "IN":
                return left in [
                    self._eval(value, row, params, aliases, group_rows)
                    for value in expression.right.values
                ]
            if expression.op == "BETWEEN":
                low = self._eval(
                    expression.right.values[0], row, params, aliases, group_rows
                )
                high = self._eval(
                    expression.right.values[1], row, params, aliases, group_rows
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
        args = [
            self._eval(value, row, params, aliases, group_rows)
            for value in expression.args
        ]
        if name in ("version", "pg_version"):
            return f"MyceliumDB {__version__} on PostgreSQL-compatible wire 3.0"
        if name == "current_schema":
            return "public"
        if name == "current_database":
            return "mycelium"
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
        raise SQLError(f"function does not exist: {expression.name}", "42883")

    def _show(self, statement: ShowStatement) -> Result:
        name = statement.name.lower()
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
        return Result((ResultColumn(name, OID_TEXT, -1),), ((values[name],),), "SHOW")
