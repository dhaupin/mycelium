"""MySQL adapter metadata and system-variable surface."""

from __future__ import annotations

import math
import re
import unicodedata

from .dialect import MYSQL
from .base import SqlAdapter, numeric_value

_INTEGER_PREFIX = re.compile(r"\s*([+-]?\d+)")


def _fold_mysql_text(value: str) -> str:
    decomposed = unicodedata.normalize("NFD", value)
    return "".join(
        char for char in decomposed if not unicodedata.combining(char)
    ).casefold()


def mysql_collation_key(value: str, pad_space: bool = True) -> str:
    text = _fold_mysql_text(value)
    return text.rstrip(" ") if pad_space else text


def mysql_like_key(value: str) -> str:
    decomposed = unicodedata.normalize("NFD", value)
    # MySQL LIKE is case- and accent-insensitive, but it does not expand
    # characters such as ß to "ss" the way a comparison collation can.
    return "".join(
        char for char in decomposed if not unicodedata.combining(char)
    ).lower()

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
    plain_compare = False

    def column_type(self, declared_type: str) -> str:
        name = declared_type.lower().split("(", 1)[0].strip()
        if name in ("signed", "unsigned"):
            return "bigint"
        return super().column_type(declared_type)

    def supports_replace_into(self) -> bool:
        return True

    def supports_create_view(self) -> bool:
        return True

    def cast_value(self, value, data_type: str, declared_type: str | None = None):
        if value is None:
            return None
        if data_type.lower() in ("bigint", "integer", "smallint"):
            if isinstance(value, str):
                match = _INTEGER_PREFIX.match(value)
                number = int(match.group(1)) if match else 0
            elif isinstance(value, bool):
                number = int(value)
            elif isinstance(value, float):
                if not math.isfinite(value):
                    return 0
                number = (
                    math.floor(value + 0.5)
                    if value >= 0
                    else math.ceil(value - 0.5)
                )
            elif isinstance(value, int):
                number = value
            else:
                number = 0
            return max(-(2**63), min(2**63 - 1, number))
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

    def collation_key(self, value: str, pad_space: bool = True) -> str:
        return mysql_collation_key(value, pad_space)

    def like_collation_key(self, value: str) -> str:
        return mysql_like_key(value)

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
            return self.collation_key(left), self.collation_key(right)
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
