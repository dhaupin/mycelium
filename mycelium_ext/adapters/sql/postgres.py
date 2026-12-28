"""PostgreSQL adapter metadata."""

from __future__ import annotations

import calendar

import json
import math
import re

from datetime import date, datetime, timedelta, timezone

from .dialect import POSTGRES
from .base import SqlAdapter
from .errors import SQLError
from .values import RowValue

_INTEGER_TEXT = re.compile(r"[+-]?\d+\Z")


class PostgresAdapter(SqlAdapter):
    def supports_locking_clause(self) -> bool:
        return True

    def supports_locking_of(self) -> bool:
        return True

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

    def cast_type(self, declared_type: str) -> str:
        lowered = declared_type.lower().strip()
        if lowered.endswith("[]"):
            return self.cast_type(lowered[:-2]) + "[]"
        base_name = lowered.split("(", 1)[0].strip()
        if base_name == "date":
            return "date"
        if base_name in (
            "timestamp",
            "timestamp without time zone",
            "timestamp with time zone",
            "timestamptz",
        ):
            return "timestamp"
        return super().cast_type(declared_type)

    def cast_value(self, value, data_type: str, declared_type: str | None = None):
        if value is None:
            return None
        if isinstance(value, RowValue):
            raise SQLError("cannot store a row value in a column", "42804")
        lowered = data_type.lower()
        if lowered.endswith("[]"):
            element = lowered[:-2].strip()
            items = value if isinstance(value, (list, tuple)) else parse_array_literal(value)
            if items is None:
                raise SQLError(
                    f'malformed array literal: "{value}"', "22P02"
                )
            return [self.cast_value(item, element) for item in items]
        if lowered in ("date", "timestamp", "timestamp without time zone"):
            stamp = parse_temporal_text(value)
            if stamp is None:
                raise SQLError(
                    f'invalid input syntax for type {lowered}: "{value}"', "22007"
                )
            return Temporal(stamp, "date" if lowered == "date" else "timestamp")
        if lowered in ("boolean", "bool"):
            if isinstance(value, bool):
                return value
            text = str(value).strip().casefold()
            if text in ("t", "true", "yes", "on", "1"):
                return True
            if text in ("f", "false", "no", "off", "0"):
                return False
            raise SQLError(
                f'invalid input syntax for type boolean: "{value}"', "22P02"
            )
        if lowered in ("json", "jsonb"):
            if isinstance(value, (dict, list)):
                return value
            try:
                return json.loads(str(value))
            except json.JSONDecodeError:
                raise SQLError(
                    f'invalid input syntax for type json: "{value}"', "22P02"
                ) from None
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
    if isinstance(value, RowValue):
        return "record"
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
        # Borrow from the earlier date's month, not from a fixed 28 days:
        # a Jan 31 to Mar 1 span is 1 mon 1 day, not 1 mon 2 days.
        days += calendar.monthrange(start.year, start.month)[1]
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


_INTERVAL_UNITS = {
    "year": 12, "years": 12, "yr": 12, "yrs": 12, "y": 12,
    "mon": 1, "mons": 1, "month": 1, "months": 1,
    "week": 0, "weeks": 0,
    "day": 0, "days": 0, "d": 0,
    "hour": 0, "hours": 0, "hr": 0, "hrs": 0, "h": 0,
    "min": 0, "mins": 0, "minute": 0, "minutes": 0, "m": 0,
    "sec": 0, "secs": 0, "second": 0, "seconds": 0, "s": 0,
}


class Interval(str):
    """A PostgreSQL interval. The text is the PostgreSQL rendering, so a bare
    `SELECT INTERVAL '1 day'` serializes without a special output path."""

    __slots__ = ("months", "days", "seconds")

    def __new__(cls, months: int, days: int, seconds: int):
        days, seconds = _justify_days(days, seconds)
        obj = super().__new__(cls, format_interval(months, days, seconds))
        obj.months = months
        obj.days = days
        obj.seconds = seconds
        return obj


def _justify_days(days: int, seconds: int) -> tuple[int, int]:
    """One sign for days and time, with the time under a day.

    PostgreSQL normalizes at input: `1 day -2 hours` is `22:00:00` and
    `-25 hours` is `-1 day -01:00:00`. Formatting alone cannot recover that,
    because two components with opposite signs print as a different value.
    """
    total = days * 86400 + seconds
    if total == 0:
        return 0, 0
    sign = 1 if total > 0 else -1
    whole, rest = divmod(abs(total), 86400)
    return sign * whole, sign * rest


def format_interval(months: int, days: int, seconds: int) -> str:
    sign = "-" if months < 0 or days < 0 or seconds < 0 else ""
    months, days, seconds = abs(months), abs(days), abs(seconds)
    years, months = divmod(months, 12)
    parts = []
    if years:
        parts.append(f"{years} year" + ("" if years == 1 else "s"))
    if months:
        parts.append(f"{months} mon" + ("" if months == 1 else "s"))
    if days:
        parts.append(f"{days} day" + ("" if days == 1 else "s"))
    if seconds or not parts:
        hours, rest = divmod(seconds, 3600)
        minutes, secs = divmod(rest, 60)
        parts.append(f"{hours:02d}:{minutes:02d}:{secs:02d}")
    return sign + " ".join(parts)


def parse_interval(text, qualifier: str | None = None) -> Interval:
    """`1 day 02:30:00`, `1-2` (year-month), or a number with a unit qualifier."""
    if text is None:
        raise SQLError("INTERVAL requires a value", "22007")
    raw = str(text).strip()
    if qualifier:
        try:
            amount = int(raw)
        except ValueError:
            raise SQLError(f"invalid input syntax for type interval: {raw!r}", "22007") from None
        return _interval_from_parts(amount, str(qualifier).casefold())
    sign = 1
    if raw.startswith("-"):
        sign, raw = -1, raw[1:].strip()
    elif raw.startswith("+"):
        raw = raw[1:].strip()
    months = days = seconds = 0
    tokens = raw.replace(",", " ").split()
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if ":" in token:
            pieces = token.split(":")
            if len(pieces) != 3:
                raise SQLError(f"invalid input syntax for type interval: {raw!r}", "22007")
            try:
                hours, minutes, secs = (int(piece) for piece in pieces)
            except ValueError:
                raise SQLError(f"invalid input syntax for type interval: {raw!r}", "22007") from None
            seconds += hours * 3600 + minutes * 60 + secs
            index += 1
            continue
        # `1-2` is year-month; `-24` is a signed amount for the next unit.
        if token.count("-") == 1 and all(part.isdigit() for part in token.split("-")):
            years, _, month_text = token.partition("-")
            months += int(years) * 12 + int(month_text)
            index += 1
            continue
        try:
            amount = float(token) if "." in token else int(token)
        except ValueError:
            raise SQLError(f"invalid input syntax for type interval: {raw!r}", "22007") from None
        if index + 1 >= len(tokens):
            # PostgreSQL reads a bare number as seconds: `interval '90'`.
            months, days, seconds = _accumulate(months, days, seconds, amount, "seconds")
            index += 1
            continue
        unit = tokens[index + 1].casefold()
        if unit not in _INTERVAL_UNITS:
            raise SQLError(f"unknown interval unit {unit!r}", "22007")
        months, days, seconds = _accumulate(months, days, seconds, amount, unit)
        index += 2
    return Interval(sign * months, sign * days, sign * seconds)


def _accumulate(months, days, seconds, amount, unit):
    if unit in ("year", "years", "yr", "yrs", "y"):
        return months + int(amount) * 12, days, seconds
    if unit in ("mon", "mons", "month", "months"):
        return months + int(amount), days, seconds
    if unit in ("week", "weeks"):
        total = float(amount) * 7
        whole = int(total)
        return months, days + whole, seconds + int(round((total - whole) * 86400))
    if unit in ("day", "days", "d"):
        whole, fraction = _split_amount(amount)
        return months, days + whole, seconds + int(round(fraction * 86400))
    if unit in ("hour", "hours", "hr", "hrs", "h"):
        return months, days, seconds + int(round(float(amount) * 3600))
    if unit in ("min", "mins", "minute", "minutes", "m"):
        return months, days, seconds + int(round(float(amount) * 60))
    return months, days, seconds + int(round(float(amount)))


def _split_amount(amount) -> tuple[int, float]:
    whole = int(amount)
    return whole, float(amount) - whole


def _interval_from_parts(amount: int, unit: str) -> Interval:
    if unit not in _INTERVAL_UNITS:
        raise SQLError(f"unknown interval unit {unit!r}", "22007")
    months, days, seconds = _accumulate(0, 0, 0, amount, unit)
    return Interval(months, days, seconds)


def shift_temporal(stamp: datetime.datetime, interval: Interval, sign: int = 1):
    """Move a timestamp by an interval, clamping month ends like PostgreSQL."""
    months = interval.months * sign
    total = stamp.month - 1 + months
    year = stamp.year + total // 12
    month = total % 12 + 1
    day = min(stamp.day, calendar.monthrange(year, month)[1])
    stamp = stamp.replace(year=year, month=month, day=day)
    delta = timedelta(days=interval.days * sign, seconds=interval.seconds * sign)
    return stamp + delta


class Temporal(str):
    """A date or timestamp value that remembers it is temporal.

    The engine has no temporal type, so dates travel as text. Casting is where
    that knowledge is created, and `Temporal` carries it far enough for
    subtraction to know it may produce an interval.
    """

    __slots__ = ("stamp", "kind")

    def __new__(cls, stamp: datetime, kind: str):
        text = stamp.strftime("%Y-%m-%d" if kind == "date" else "%Y-%m-%d %H:%M:%S")
        obj = super().__new__(cls, text)
        obj.stamp = stamp
        obj.kind = kind
        return obj


def parse_temporal_text(value) -> datetime | None:
    if isinstance(value, Temporal):
        return value.stamp
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    if not isinstance(value, str):
        return None
    text = value.strip()
    for pattern in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d",
        "%Y/%m/%d",
    ):
        try:
            return datetime.strptime(text, pattern)
        except ValueError:
            continue
    return None


def parse_array_literal(text: str) -> list | None:
    """`{1,2,NULL}` to `['1', '2', None]`; element typing happens after."""
    raw = text.strip()
    if not (raw.startswith("{") and raw.endswith("}")):
        return None
    body = raw[1:-1]
    if not body.strip():
        return []
    items, current, quoted = [], [], False
    index = 0
    while index < len(body):
        char = body[index]
        if char == '"':
            quoted = not quoted
            index += 1
            continue
        if char == "\\" and quoted and index + 1 < len(body):
            current.append(body[index + 1])
            index += 2
            continue
        if char == "," and not quoted:
            items.append("".join(current))
            current = []
            index += 1
            continue
        current.append(char)
        index += 1
    items.append("".join(current))
    return [None if item.strip().upper() == "NULL" else item.strip() for item in items]


def interval_between(start: datetime, end: datetime) -> Interval:
    """The calendar difference, which is what `timestamp - timestamp` returns."""
    return parse_interval(age(end, start))
