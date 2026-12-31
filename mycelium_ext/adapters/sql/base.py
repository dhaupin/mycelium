"""SQL adapter contract layered over the generic engine adapter."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import partial
from typing import Any, Callable

from mycelium import __version__

from .dialect import Dialect
from .errors import SQLError, SQLSyntaxError
from .values import RowValue
from ..base import Adapter


@dataclass(frozen=True)
class SqlAdapter(Adapter):
    """An adapter that owns one SQL grammar and value-semantics dialect."""

    dialect: Dialect

    def describe(self) -> dict:
        described = super().describe()
        described["dialect"] = self.dialect.name
        return described

    def named_parameter_prefixes(self) -> frozenset[str]:
        return frozenset({":"})

    def supports_named_parameter(self, prefix: str) -> bool:
        return prefix in self.named_parameter_prefixes()

    def supports_create_table(self) -> bool:
        return True

    def supports_drop_table(self) -> bool:
        return True

    def supports_create_index(self) -> bool:
        return True

    def supports_create_view(self) -> bool:
        return False

    def supports_create_trigger(self) -> bool:
        return False

    def supports_attach_database(self) -> bool:
        return False

    def supports_alter_table(self) -> bool:
        return True

    def supports_truncate(self) -> bool:
        return True

    def supports_replace_into(self) -> bool:
        return False

    def supports_insert_ignore(self) -> bool:
        return False

    def supports_on_duplicate_key_update(self) -> bool:
        return False

    def supports_ilike(self) -> bool:
        return False

    def supports_glob(self) -> bool:
        return False

    def supports_distinct_on(self) -> bool:
        return False

    def supports_json_arrow(self) -> bool:
        return True

    def supports_window(self) -> bool:
        return True

    def unsupported(self, feature: str) -> SQLSyntaxError:
        """The error a dialect raises for a feature it does not implement."""
        return SQLSyntaxError(
            f"{feature} is not supported by the {self.dialect.name} dialect"
        )

    def supports_grouping_sets(self) -> bool:
        return True

    def supports_with_rollup(self) -> bool:
        return False

    def supports_temporary_table(self) -> bool:
        return True

    def supports_drop_temporary_table(self) -> bool:
        return False

    def supports_locking_clause(self) -> bool:
        return False

    def supports_locking_of(self) -> bool:
        return False

    def supports_aggregate_filter(self) -> bool:
        return True

    def supports_without_rowid(self) -> bool:
        return False

    def supports_autoincrement(self) -> bool:
        return False

    def cast_type(self, declared_type: str) -> str:
        """The storage type a CAST targets. Dialects with real temporal or
        array types override this without changing DDL storage mapping."""
        return self.column_type(declared_type)

    def column_type(self, declared_type: str) -> str:
        name = declared_type.lower().split("(", 1)[0].strip()
        if name in {
            "text",
            "varchar",
            "char",
            "character",
            "character varying",
            "clob",
            "string",
            "uuid",
            "date",
            "time",
            "time with time zone",
            "time without time zone",
            "timestamp",
            "timestamp with time zone",
            "timestamp without time zone",
            "timestamptz",
            "datetime",
        }:
            return "text"
        if name in {"integer", "int", "bigint", "smallint", "tinyint", "serial", "bigserial"}:
            return "bigint"
        if name in {"real", "double", "double precision", "float", "numeric", "decimal"}:
            return "double precision"
        if name in {"blob", "bytea", "vector"}:
            return "vector"
        if name in {"boolean", "bool"}:
            return "boolean"
        if name in {"json", "jsonb"}:
            return "json"
        raise SQLError(f"unsupported column type: {declared_type}", "0A000")

    def supports_pragma(self) -> bool:
        return False

    def supports_explain_query_plan(self) -> bool:
        return False

    def supports_insert_or(self) -> bool:
        return False

    def supports_on_conflict(self) -> bool:
        return False

    def has_rowid(self) -> bool:
        return False

    def is_sqlite_master(self, name: str) -> bool:
        return False

    def negative_limit_is_unbounded(self) -> bool:
        return False

    def supports_system_variables(self) -> bool:
        return False

    def system_variable(self, name: str) -> str | None:
        return None

    def supports_show_variables(self) -> bool:
        return False

    def supports_show_warnings(self) -> bool:
        return False

    def supports_show_columns(self) -> bool:
        return False

    def show_variables(self) -> dict[str, str]:
        return {}

    def supports_payload_range_pushdown(self) -> bool:
        return True

    def supports_text_pushdown(self) -> bool:
        return True

    def version_string(self) -> str:
        return f"MyceliumDB {__version__} on PostgreSQL-compatible wire 3.0"

    def truth(self, value):
        if value is None:
            return None
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return value != 0
        raise SQLError(
            "argument of a boolean expression must be type boolean", "42804"
        )

    def numeric_operand(self, value):
        if value is None:
            return None
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, (int, float)):
            return value
        if isinstance(value, str):
            try:
                return int(value)
            except ValueError:
                try:
                    return float(value)
                except ValueError:
                    raise SQLError(
                        f"invalid input syntax for numeric: {value!r}", "22P02"
                    ) from None
        raise SQLError(f"invalid input syntax for numeric: {value!r}", "22P02")

    def integer_division(self) -> bool:
        return True

    def integer_modulo(self) -> bool:
        return True

    def coerce_plan(self, data_type: str, declared_type: str | None = None):
        """Return a one-argument coercer for a column, resolved once per plan.

        An INSERT coerces every value it writes. Lowering the type name and
        dispatching per value is measurable, so the plan asks the dialect once.
        A dialect with fixed rules returns the bound function; the default keeps
        the general path. ``None`` never reaches the returned coercer.
        """
        return partial(self.coerce_value, data_type=data_type, declared_type=declared_type)

    def coerce_value(self, value, data_type: str, declared_type: str | None = None):
        if isinstance(value, RowValue):
            raise SQLError("cannot store a row value in a column", "42804")
        if value is None:
            return None
        lowered = data_type.lower()
        if lowered == "vector":
            raise SQLError("vector values are handled separately", "22000")
        if lowered in ("boolean", "bool"):
            if isinstance(value, bool):
                return value
            if isinstance(value, str) and value.strip().lower() in (
                "t",
                "true",
                "1",
                "yes",
                "on",
            ):
                return True
            if isinstance(value, str) and value.strip().lower() in (
                "f",
                "false",
                "0",
                "no",
                "off",
            ):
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
                    raise SQLError(
                        f"invalid JSON value: {value!r}", "22P02"
                    ) from None
            return value
        return value if isinstance(value, str) else str(value)

    def cast_value(self, value, data_type: str, declared_type: str | None = None):
        if value is None:
            return None
        if isinstance(value, RowValue):
            raise SQLError("cannot store a row value in a column", "42804")
        declared = (declared_type or "").lower().split("(", 1)[0].strip()
        if declared in {"blob", "bytea", "binary", "varbinary"}:
            return blob_value(value)
        return self.coerce_value(value, data_type, declared_type)

    def collation_key(self, value: str, pad_space: bool = True) -> str:
        return value

    def like_collation_key(self, value: str) -> str:
        return value

    #: True when ``compare_values`` keeps the operands, so a same-typed set is
    #: an exact membership test. Adapters that fold text (collation, case) set
    #: this to False and keep the per-candidate comparison.
    plain_compare = True

    def compare_values(
        self,
        left_expr: Any,
        right_expr: Any,
        left: Any,
        right: Any,
        expression_affinity: Callable[[Any], str | None] | None = None,
    ) -> tuple[Any, Any]:
        return _compare(left, right)

    def contains(
        self,
        left_expr: Any,
        candidate_exprs: tuple[Any, ...],
        left: Any,
        candidates: list[Any],
        expression_affinity: Callable[[Any], str | None] | None = None,
    ) -> bool:
        for candidate, candidate_expr in zip(candidates, candidate_exprs):
            pair = self.compare_values(
                left_expr,
                candidate_expr,
                left,
                candidate,
                expression_affinity,
            )
            if pair[0] == pair[1]:
                return True
        return False

    def between(
        self,
        left_expr: Any,
        low_expr: Any,
        high_expr: Any,
        left: Any,
        low: Any,
        high: Any,
        expression_affinity: Callable[[Any], str | None] | None = None,
    ) -> bool:
        low_pair = self.compare_values(
            left_expr, low_expr, left, low, expression_affinity
        )
        high_pair = self.compare_values(
            left_expr, high_expr, left, high, expression_affinity
        )
        return low_pair[1] <= low_pair[0] and high_pair[0] <= high_pair[1]


_NUMERIC_PREFIX = re.compile(
    r"^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?"
)


def blob_value(value):
    """Return the bytes a BLOB/bytea cast produces."""
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value)
    if isinstance(value, bool):
        return b"1" if value else b"0"
    if isinstance(value, str):
        return value.encode("utf-8")
    return str(value).encode("utf-8")


def numeric_value(value):
    """SQLite/MySQL-style numeric coercion: non-numeric text becomes zero."""
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        match = _NUMERIC_PREFIX.match(value.strip())
        if match is None:
            return 0
        text = match.group(0)
        if any(marker in text.lower() for marker in (".", "e")):
            try:
                return float(text)
            except ValueError:
                return 0
        try:
            return int(text)
        except ValueError:
            return 0
    return value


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


def resolve_sql_adapter(value=None) -> SqlAdapter:
    # The registry imports this module, so resolve it only when called.
    from . import get_sql_adapter

    adapter = get_sql_adapter(value)
    if not isinstance(adapter, SqlAdapter):
        raise TypeError("expected a SqlAdapter")
    return adapter


__all__ = ["SqlAdapter", "numeric_value", "resolve_sql_adapter"]
