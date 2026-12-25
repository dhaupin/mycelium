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


_TO_DATE_PATTERNS = {
    "YYYY": r"(?P<Y>\d{4})",
    "YYY": r"(?P<Y>\d{4})",
    "YY": r"(?P<y>\d{2})",
    "MM": r"(?P<M>\d{1,2})",
    "DD": r"(?P<D>\d{1,2})",
    "HH24": r"(?P<H>\d{1,2})",
    "HH12": r"(?P<h>\d{1,2})",
    "HH": r"(?P<h>\d{1,2})",
    "MI": r"(?P<i>\d{1,2})",
    "SS": r"(?P<s>\d{1,2})",
    "MON": r"(?P<mon>[A-Za-z]{3})",
    "MONTH": r"(?P<month>[A-Za-z]+)",
    "AM": r"(?P<mer>[AaPp][Mm])",
    "PM": r"(?P<mer>[AaPp][Mm])",
}

_TO_DATE_ORDER = sorted(_TO_DATE_PATTERNS, key=len, reverse=True)


def to_date(text, pattern) -> datetime | None:
    """The inverse of the documented `TO_CHAR` subset."""
    if text is None or pattern is None:
        return None
    pieces = []
    index = 0
    raw = str(pattern)
    while index < len(raw):
        char = raw[index]
        if char == '"':
            end = raw.find('"', index + 1)
            if end < 0:
                raise SQLError("TO_DATE: unterminated quoted literal", "22007")
            pieces.append(re.escape(raw[index + 1:end]))
            index = end + 1
            continue
        upper = raw[index:].upper()
        token = next((name for name in _TO_DATE_ORDER if upper.startswith(name)), None)
        if token is None:
            pieces.append(re.escape(char))
            index += 1
            continue
        pieces.append(_TO_DATE_PATTERNS[token])
        index += len(token)
    match = re.fullmatch("".join(pieces), str(text).strip(), re.IGNORECASE)
    if match is None:
        return None
    found = match.groupdict()
    year = int(found["Y"]) if found.get("Y") else (
        2000 + int(found["y"]) if found.get("y") else 1900
    )
    month = int(found.get("M") or 1)
    if found.get("mon") or found.get("month"):
        name = (found.get("mon") or found.get("month")).casefold()
        for number, full in enumerate(
            ("january", "february", "march", "april", "may", "june", "july",
             "august", "september", "october", "november", "december"),
            start=1,
        ):
            if name == full or name == full[:3]:
                month = number
                break
        else:
            return None
    day = int(found.get("D") or 1)
    hour = int(found.get("H") or found.get("h") or 0)
    meridian = (found.get("mer") or "").casefold()
    if meridian == "pm" and hour < 12:
        hour += 12
    elif meridian == "am" and hour == 12:
        hour = 0
    minute = int(found.get("i") or 0)
    second = int(found.get("s") or 0)
    try:
        return datetime(year, month, day, hour, minute, second)
    except ValueError:
        return None


def age(start, end) -> str:
    """PostgreSQL-style interval text between two timestamps."""
    if start is None or end is None:
        return None
    if end < start:
        start, end = end, start
        sign = "-"
    else:
        sign = ""
    years = end.year - start.year
    months = end.month - start.month
    days = end.day - start.day
    seconds = (
        (end.hour - start.hour) * 3600
        + (end.minute - start.minute) * 60
        + (end.second - start.second)
    )
    if seconds < 0:
        seconds += 86400
        days -= 1
    if days < 0:
        days += 28
        months -= 1
    if months < 0:
        months += 12
        years -= 1
    parts = []
    if years:
        parts.append(f"{abs(years)} year" + ("" if abs(years) == 1 else "s"))
    if months:
        parts.append(f"{abs(months)} mon" + ("" if abs(months) == 1 else "s"))
    if days:
        parts.append(f"{abs(days)} day" + ("" if abs(days) == 1 else "s"))
    if seconds:
        hours, rest = divmod(abs(seconds), 3600)
        minutes, secs = divmod(rest, 60)
        parts.append(f"{hours:02d}:{minutes:02d}:{secs:02d}")
    if not parts:
        return "00:00:00"
    return sign + " ".join(parts)
