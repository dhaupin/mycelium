"""PostgreSQL adapter metadata."""

from __future__ import annotations

import math

from .dialect import POSTGRES
from .base import SqlAdapter
from .errors import SQLError


class PostgresAdapter(SqlAdapter):
    def integer_modulo(self) -> bool:
        return False

    def cast_value(self, value, data_type: str, declared_type: str | None = None):
        if value is None:
            return None
        if data_type.lower() in ("bigint", "integer", "smallint"):
            number = self.numeric_operand(value)
            if isinstance(number, float):
                if not math.isfinite(number):
                    raise SQLError("integer out of range", "22003")
                number = (
                    math.floor(number + 0.5)
                    if number >= 0
                    else math.ceil(number - 0.5)
                )
            number = int(number)
            if not -(2**63) <= number <= 2**63 - 1:
                raise SQLError("integer out of range", "22003")
            return number
        return super().cast_value(value, data_type, declared_type)

    def supports_on_conflict(self) -> bool:
        return True

    def supports_ilike(self) -> bool:
        return True

    def supports_distinct_on(self) -> bool:
        return True

    def supports_create_view(self) -> bool:
        return True


ADAPTER = PostgresAdapter(
    "sql.postgres",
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
        "ddl": True,
        "create_index": True,
        "alter_table": True,
        "truncate": True,
        "on_conflict": True,
        "ilike": True,
        "distinct_on": True,
        "json_arrow": True,
        "window_functions": True,
        "aggregate_filter": True,
    },
    {},
    POSTGRES,
)
