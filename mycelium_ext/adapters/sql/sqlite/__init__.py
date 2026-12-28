"""SQLite/D1 adapter metadata and affinity rules."""

from __future__ import annotations

from ..dialect import SQLITE
from ..base import SqlAdapter, blob_value, numeric_value
from ..errors import SQLError
from .affinity import (
    BLOB,
    INTEGER,
    NUMERIC,
    REAL,
    TEXT,
    affinity_coercer,
    affinity_for,
    apply_sqlite_affinity,
    sqlite_cast,
    sqlite_compare,
)


class SQLiteAdapter(SqlAdapter):
    def supports_grouping_sets(self) -> bool:
        return False

    def supports_with_rollup(self) -> bool:
        return False

    def supports_glob(self) -> bool:
        return True

    def supports_replace_into(self) -> bool:
        return True

    def supports_truncate(self) -> bool:
        return False

    def supports_without_rowid(self) -> bool:
        return True

    def supports_autoincrement(self) -> bool:
        return True

    def named_parameter_prefixes(self) -> frozenset[str]:
        return frozenset({":", "$", "@"})

    def supports_create_table(self) -> bool:
        return True

    def supports_create_view(self) -> bool:
        return True

    def supports_create_trigger(self) -> bool:
        return True

    def supports_attach_database(self) -> bool:
        return True

    def supports_drop_table(self) -> bool:
        return True

    def supports_pragma(self) -> bool:
        return True

    def supports_explain_query_plan(self) -> bool:
        return True

    def supports_insert_or(self) -> bool:
        return True

    def supports_on_conflict(self) -> bool:
        return True

    def has_rowid(self) -> bool:
        return True

    def is_sqlite_master(self, name: str) -> bool:
        return name.lower() in ("sqlite_master", "sqlite_schema")

    def negative_limit_is_unbounded(self) -> bool:
        return True

    def supports_payload_range_pushdown(self) -> bool:
        return False

    def truth(self, value):
        if value is None:
            return None
        return bool(numeric_value(value))

    def numeric_operand(self, value):
        return numeric_value(value)

    def coerce_value(self, value, data_type: str, declared_type: str | None = None):
        if value is None:
            return None
        if data_type.lower() == "vector":
            raise SQLError("vector values are handled separately", "22000")
        return apply_sqlite_affinity(value, declared_type or data_type)

    def coerce_plan(self, data_type: str, declared_type: str | None = None):
        if data_type.lower() == "vector":
            return None
        return affinity_coercer(declared_type or data_type)

    def cast_value(self, value, data_type: str, declared_type: str | None = None):
        if value is None:
            return None
        declared = (declared_type or "").lower().split("(", 1)[0].strip()
        if declared in {"blob", "bytea", "binary", "varbinary"}:
            return blob_value(value)
        if data_type.lower() == "vector":
            raise SQLError("vector values are handled separately", "22000")
        return sqlite_cast(value, declared_type or data_type)

    def compare_values(
        self,
        left_expr,
        right_expr,
        left,
        right,
        expression_affinity=None,
    ):
        if expression_affinity is None:
            return super().compare_values(left_expr, right_expr, left, right)
        return sqlite_compare(
            left_expr,
            right_expr,
            left,
            right,
            expression_affinity,
        )

    def contains(
        self,
        left_expr,
        candidate_exprs,
        left,
        candidates,
        expression_affinity=None,
    ):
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
        left_expr,
        low_expr,
        high_expr,
        left,
        low,
        high,
        expression_affinity=None,
    ):
        low_pair = self.compare_values(
            left_expr,
            low_expr,
            left,
            low,
            expression_affinity,
        )
        high_pair = self.compare_values(
            left_expr,
            high_expr,
            left,
            high,
            expression_affinity,
        )
        return low_pair[1] <= low_pair[0] and high_pair[0] <= high_pair[1]


ADAPTER = SQLiteAdapter(
    "sql.sqlite",
    1,
    "sql",
    {
        "returning": True,
        "transactions": True,
        "savepoints": True,
        "prepared_statements": True,
        "catalog_views": True,
        "binary_results": False,
        "vector_order": True,
        "type_affinity": True,
        "ddl": True,
        "create_index": True,
        "alter_table": True,
        "json_arrow": True,
        "window_functions": True,
        "without_rowid": True,
        "autoincrement": True,
        "pragma_extended": True,
    },
    {},
    SQLITE,
)

__all__ = [
    "ADAPTER",
    "BLOB",
    "INTEGER",
    "NUMERIC",
    "REAL",
    "TEXT",
    "affinity_coercer",
    "affinity_for",
    "apply_sqlite_affinity",
]
