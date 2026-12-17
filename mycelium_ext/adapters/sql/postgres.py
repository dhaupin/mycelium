"""PostgreSQL adapter metadata."""

from __future__ import annotations

import math
import re

from .dialect import POSTGRES
from .base import SqlAdapter
from .errors import SQLError

_INTEGER_TEXT = re.compile(r"[+-]?\d+\Z")


class PostgresAdapter(SqlAdapter):
    def integer_modulo(self) -> bool:
        return False

    def truth(self, value):
        if value is None:
            return None
        if isinstance(value, bool):
            return value
        raise SQLError(
            "argument of a boolean expression must be type boolean", "42804"
        )

    def compare_values(
        self,
        left_expr,
        right_expr,
        left,
        right,
        expression_affinity=None,
    ):
        if (
            left is not None
            and right is not None
            and isinstance(left, bool) != isinstance(right, bool)
        ):
            raise SQLError(
                "operator does not exist: boolean = non-boolean", "42883"
            )
        return super().compare_values(
            left_expr, right_expr, left, right, expression_affinity
        )

    def cast_value(self, value, data_type: str, declared_type: str | None = None):
        if value is None:
            return None
        if data_type.lower() in ("bigint", "integer", "smallint"):
            if isinstance(value, str):
                text = value.strip()
                if not _INTEGER_TEXT.fullmatch(text):
                    raise SQLError(
                        f'invalid input syntax for type integer: "{value}"',
                        "22P02",
                    )
                number = int(text)
            elif isinstance(value, bool):
                number = int(value)
            else:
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
