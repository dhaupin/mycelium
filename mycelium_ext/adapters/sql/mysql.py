"""MySQL adapter metadata and system-variable surface."""

from __future__ import annotations

import math

from .dialect import MYSQL
from .base import SqlAdapter, numeric_value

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


class MySQLAdapter(SqlAdapter):
    def supports_replace_into(self) -> bool:
        return True

    def supports_create_view(self) -> bool:
        return True

    def cast_value(self, value, data_type: str, declared_type: str | None = None):
        if value is None:
            return None
        if data_type.lower() in ("bigint", "integer", "smallint"):
            number = numeric_value(value)
            if isinstance(number, float):
                if not math.isfinite(number):
                    return 0
                number = (
                    math.floor(number + 0.5)
                    if number >= 0
                    else math.ceil(number - 0.5)
                )
            if isinstance(number, int):
                return max(-(2**63), min(2**63 - 1, number))
            return 0
        return super().cast_value(value, data_type, declared_type)

    def supports_insert_ignore(self) -> bool:
        return True

    def supports_on_duplicate_key_update(self) -> bool:
        return True

    def supports_aggregate_filter(self) -> bool:
        return False

    def truth(self, value):
        if value is None:
            return None
        return bool(numeric_value(value))

    def numeric_operand(self, value):
        return numeric_value(value)

    def compare_values(
        self,
        left_expr,
        right_expr,
        left,
        right,
        expression_affinity=None,
    ):
        if isinstance(left, (int, float)) and isinstance(right, str):
            right = numeric_value(right)
        elif isinstance(right, (int, float)) and isinstance(left, str):
            left = numeric_value(left)
        if isinstance(left, str) and isinstance(right, str):
            return left.casefold(), right.casefold()
        return left, right

    def supports_text_pushdown(self) -> bool:
        return False

    def integer_division(self) -> bool:
        return False

    def integer_modulo(self) -> bool:
        return False

    def supports_autoincrement(self) -> bool:
        return True

    def supports_system_variables(self) -> bool:
        return True

    def system_variable(self, name: str) -> str | None:
        key = name.lower()
        for prefix in ("session.", "global.", "local."):
            if key.startswith(prefix):
                key = key[len(prefix) :]
                break
        return MYSQL_VARIABLES.get(key)

    def supports_show_variables(self) -> bool:
        return True

    def supports_show_warnings(self) -> bool:
        return True

    def supports_show_columns(self) -> bool:
        return True

    def show_variables(self) -> dict[str, str]:
        return MYSQL_VARIABLES

    def version_string(self) -> str:
        return MYSQL_VARIABLES["version"]


ADAPTER = MySQLAdapter(
    "sql.mysql",
    1,
    "sql",
    {
        "returning": False,
        "transactions": True,
        "savepoints": True,
        "prepared_statements": True,
        "catalog_views": True,
        "binary_results": True,
        "ddl": True,
        "create_index": True,
        "alter_table": True,
        "truncate": True,
        "on_duplicate_key_update": True,
        "replace_into": True,
        "insert_ignore": True,
        "json_arrow": True,
        "window_functions": True,
        "autoincrement": True,
        "vector_order": True,
    },
    {},
    MYSQL,
)
