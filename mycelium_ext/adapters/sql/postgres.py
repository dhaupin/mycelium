"""PostgreSQL adapter metadata."""

from __future__ import annotations

import math
import re

from datetime import date, datetime, timezone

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



# --- scalar helpers -------------------------------------------------------
# A documented subset of PostgreSQL's to_char patterns. Each entry maps a
# pattern token to (strftime format, unpadded form used with FM).
TO_CHAR_TOKENS = {
    "YYYY": ("%Y", None),
    "YYY": ("%Y", None),
    "YY": ("%y", None),
    "MONTH": ("%B", None),
    "MON": ("%b", None),
    "MM": ("%m", lambda stamp: stamp.month),
    "DDD": ("%j", None),
    "DD": ("%d", lambda stamp: stamp.day),
    "DAY": ("%A", None),
    "DY": ("%a", None),
    "HH24": ("%H", lambda stamp: stamp.hour),
    "HH12": ("%I", lambda stamp: stamp.hour % 12 or 12),
    "HH": ("%I", lambda stamp: stamp.hour % 12 or 12),
    "MI": ("%M", lambda stamp: stamp.minute),
    "SS": ("%S", lambda stamp: stamp.second),
    "MS": (None, None),
    "US": (None, None),
    "AM": ("%p", None),
    "PM": ("%p", None),
    "D": (None, None),
    "Q": (None, None),
    "CC": (None, None),
}

_TOKEN_ORDER = sorted(TO_CHAR_TOKENS, key=len, reverse=True)


def to_char(stamp: datetime, pattern) -> str:
    out = []
    text = str(pattern)
    index = 0
    while index < len(text):
        char = text[index]
        if char == '"':
            end = text.find('"', index + 1)
            if end < 0:
                raise SQLError("TO_CHAR: unterminated quoted literal", "22007")
            out.append(text[index + 1:end])
            index = end + 1
            continue
        fill_mode = False
        probe = index
        if text[probe:probe + 2].upper() == "FM":
            fill_mode = True
            probe += 2
        upper = text[probe:].upper()
        token = next((name for name in _TOKEN_ORDER if upper.startswith(name)), None)
        if token is None:
            out.append(char)
            index += 1
            continue
        index = probe + len(token)
        padded, unpadded = TO_CHAR_TOKENS[token]
        if token == "MS":
            out.append(str(stamp.microsecond // 1000))
            continue
        if token == "US":
            out.append(str(stamp.microsecond))
            continue
        if token == "D":
            out.append(str((stamp.weekday() + 1) % 7 + 1))
            continue
        if token == "Q":
            out.append(str((stamp.month - 1) // 3 + 1))
            continue
        if token == "CC":
            out.append(str((stamp.year - 1) // 100 + 1))
            continue
        if fill_mode and unpadded is not None:
            out.append(str(unpadded(stamp)))
        else:
            out.append(stamp.strftime(padded))
    return "".join(out)


_TYPE_NAMES = (
    (bool, "boolean"),
    (int, "integer"),
    (float, "double precision"),
    (str, "text"),
    (bytes, "bytea"),
    (datetime, "timestamp without time zone"),
    (date, "date"),
    (list, "jsonb"),
    (dict, "jsonb"),
)


def type_name(value) -> str:
    if value is None:
        return "unknown"
    for python_type, name in _TYPE_NAMES:
        if isinstance(value, python_type):
            return name
    return "unknown"


def epoch_to_datetime(value) -> datetime | None:
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None
    try:
        return datetime.fromtimestamp(seconds, tz=timezone.utc).replace(tzinfo=None)
    except (OverflowError, OSError, ValueError):
        return None
