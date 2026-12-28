"""MySQL adapter metadata and system-variable surface."""

from __future__ import annotations

import calendar
import math
import re
import unicodedata
from datetime import date, datetime, timedelta

from .dialect import MYSQL
from .base import SqlAdapter, numeric_value
from .errors import SQLError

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

    def supports_drop_temporary_table(self) -> bool:
        return True

    def supports_with_rollup(self) -> bool:
        return True

    def supports_grouping_sets(self) -> bool:
        return False

    def supports_locking_clause(self) -> bool:
        return True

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



# --- scalar helpers -------------------------------------------------------
# MySQL specifiers mapped to strftime. `%i` is minutes in MySQL and `%s` is
# seconds, which strftime spells differently, so the table translates instead of
# passing the pattern through.
DATE_FORMAT_TOKENS = {
    "Y": "%Y", "y": "%y", "m": "%m", "d": "%d", "H": "%H", "h": "%I",
    "I": "%I", "i": "%M", "s": "%S", "S": "%S", "f": "%f", "p": "%p",
    "M": "%B", "b": "%b", "W": "%A", "a": "%a", "j": "%j",
    "T": "%H:%M:%S", "r": "%I:%M:%S %p",
}

# MySQL leaves these unpadded; strftime zero-pads, so they are formatted here.
DATE_FORMAT_UNPADDED = {
    "c": lambda stamp: stamp.month,
    "e": lambda stamp: stamp.day,
    "k": lambda stamp: stamp.hour,
    "l": lambda stamp: stamp.hour % 12 or 12,
}

_MONTH_NAMES = {
    name.casefold(): index
    for index, name in enumerate(
        ("January", "February", "March", "April", "May", "June", "July",
         "August", "September", "October", "November", "December"),
        start=1,
    )
}

_STR_TO_DATE_PATTERNS = {
    "Y": r"(?P<Y>\d{4})",
    "y": r"(?P<y>\d{2})",
    "m": r"(?P<m>\d{1,2})",
    "c": r"(?P<c>\d{1,2})",
    "d": r"(?P<d>\d{1,2})",
    "e": r"(?P<e>\d{1,2})",
    "H": r"(?P<H>\d{1,2})",
    "k": r"(?P<k>\d{1,2})",
    "h": r"(?P<h>\d{1,2})",
    "I": r"(?P<I>\d{1,2})",
    "i": r"(?P<i>\d{1,2})",
    "s": r"(?P<s>\d{1,2})",
    "S": r"(?P<S>\d{1,2})",
    "f": r"(?P<f>\d{1,6})",
    "p": r"(?P<p>[AaPp][Mm])",
    "b": r"(?P<b>[A-Za-z]{3})",
    "M": r"(?P<M>[A-Za-z]+)",
    "T": r"(?P<TH>\d{1,2}):(?P<TI>\d{1,2}):(?P<TS>\d{1,2})",
}


def _ordinal_suffix(day: int) -> str:
    if 10 <= day % 100 <= 20:
        return "th"
    return {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")


def date_format(stamp: datetime, pattern) -> str:
    out = []
    index = 0
    text = str(pattern)
    while index < len(text):
        char = text[index]
        if char != "%":
            out.append(char)
            index += 1
            continue
        if index + 1 >= len(text):
            raise SQLError("DATE_FORMAT: trailing %", "22007")
        token = text[index + 1]
        index += 2
        if token == "%":
            out.append("%")
        elif token == "D":
            out.append(f"{stamp.day}{_ordinal_suffix(stamp.day)}")
        elif token in DATE_FORMAT_UNPADDED:
            out.append(str(DATE_FORMAT_UNPADDED[token](stamp)))
        elif token in DATE_FORMAT_TOKENS:
            out.append(stamp.strftime(DATE_FORMAT_TOKENS[token]))
        else:
            raise SQLError(f"DATE_FORMAT: unknown specifier %{token}", "22007")
    return "".join(out)


def str_to_date(text, pattern) -> datetime | None:
    if text is None or pattern is None:
        return None
    pieces = []
    index = 0
    raw = str(pattern)
    while index < len(raw):
        char = raw[index]
        if char != "%":
            pieces.append(re.escape(char))
            index += 1
            continue
        if index + 1 >= len(raw):
            raise SQLError("STR_TO_DATE: trailing %", "22007")
        token = raw[index + 1]
        index += 2
        if token == "%":
            pieces.append("%")
        elif token in _STR_TO_DATE_PATTERNS:
            pieces.append(_STR_TO_DATE_PATTERNS[token])
        else:
            raise SQLError(f"STR_TO_DATE: unknown specifier %{token}", "22007")
    match = re.fullmatch("".join(pieces), str(text).strip())
    if match is None:
        return None
    found = match.groupdict()
    year = int(found["Y"]) if found.get("Y") else (
        2000 + int(found["y"]) if found.get("y") else 1900
    )
    month = int(found.get("m") or found.get("c") or 1)
    if found.get("b"):
        month = _month_from_name(found["b"])
    elif found.get("M"):
        month = _month_from_name(found["M"])
    day = int(found.get("d") or found.get("e") or 1)
    hour = int(found.get("H") or found.get("k") or found.get("h") or found.get("I") or 0)
    if found.get("p"):
        meridian = found["p"].casefold()
        if meridian == "pm" and hour < 12:
            hour += 12
        elif meridian == "am" and hour == 12:
            hour = 0
    minute = int(found.get("i") or found.get("TI") or 0)
    second = int(found.get("s") or found.get("S") or found.get("TS") or 0)
    micro = int((found.get("f") or "0").ljust(6, "0"))
    try:
        return datetime(year, month, day, hour, minute, second, micro)
    except ValueError:
        return None


def _month_from_name(name: str) -> int:
    key = name.casefold()
    for full, index in _MONTH_NAMES.items():
        if key == full or key == full[:3]:
            return index
    raise SQLError(f"STR_TO_DATE: unknown month name {name!r}", "22007")


_INTERVAL_SECONDS = {
    "microsecond": 1e-6,
    "second": 1,
    "minute": 60,
    "hour": 3600,
    "day": 86400,
    "week": 604800,
}


def timestamp_diff(unit: str, start: datetime, end: datetime) -> int:
    unit = unit.casefold()
    if unit in _INTERVAL_SECONDS:
        seconds = (end - start).total_seconds()
        return int(seconds // _INTERVAL_SECONDS[unit]) if unit != "microsecond" else int(seconds * 1e6)
    if unit in ("month", "quarter", "year"):
        months = (end.year - start.year) * 12 + (end.month - start.month)
        # MySQL counts complete units, so a partial month does not count.
        if (end.day, end.hour, end.minute, end.second) < (
            start.day, start.hour, start.minute, start.second
        ):
            months -= 1
        if unit == "month":
            return months
        if unit == "quarter":
            return months // 3
        return months // 12
    raise SQLError(f"TIMESTAMPDIFF: unknown unit {unit!r}", "42000")


def substring_index(text, delimiter, count):
    if text is None or delimiter is None or count is None:
        return None
    text = str(text)
    delimiter = str(delimiter)
    count = int(count)
    if delimiter == "":
        return ""
    parts = text.split(delimiter)
    if count > 0:
        return delimiter.join(parts[:count]) if count < len(parts) else text
    if count < 0:
        keep = -count
        return delimiter.join(parts[-keep:]) if keep < len(parts) else text
    return ""


def find_in_set(needle, haystack):
    if needle is None or haystack is None:
        return None
    parts = str(haystack).split(",")
    target = str(needle)
    for position, part in enumerate(parts, start=1):
        if part == target:
            return position
    return 0


def truncate_number(value, digits):
    if value is None or digits is None:
        return None
    digits = int(digits)
    factor = 10 ** digits
    scaled = math.trunc(float(value) * factor) / factor
    return int(scaled) if digits <= 0 else scaled


def bit_length(value) -> int | None:
    if value is None:
        return None
    if isinstance(value, (bytes, bytearray, memoryview)):
        return len(bytes(value)) * 8
    return len(str(value).encode("utf-8")) * 8


def bin_string(value):
    if value is None:
        return None
    return format(int(float(value)), "b")


def conv(number, from_base, to_base):
    if number is None or from_base is None or to_base is None:
        return None
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    source = int(from_base)
    target = int(to_base)
    if not 2 <= source <= 36 or not 2 <= target <= 36:
        return None
    text = str(number).strip().lower()
    negative = text.startswith("-")
    text = text.lstrip("+-") or "0"
    value = 0
    for char in text:
        position = digits.find(char)
        if position < 0 or position >= source:
            return None
        value = value * source + position
    if value == 0:
        return "0"
    out = []
    while value:
        value, remainder = divmod(value, target)
        out.append(digits[remainder])
    result = "".join(reversed(out))
    return "-" + result if negative else result


def day_of_week(stamp: datetime) -> int:
    # MySQL counts Sunday as 1.
    return (stamp.weekday() + 1) % 7 + 1


def day_of_year(stamp: datetime) -> int:
    return stamp.timetuple().tm_yday


def last_day(stamp: datetime) -> str:
    if stamp.month == 12:
        last = date(stamp.year, 12, 31)
    else:
        last = date(stamp.year, stamp.month + 1, 1) - timedelta(days=1)
    return last.isoformat()


_INTERVAL_UNITS = frozenset(
    {"second", "minute", "hour", "day", "week", "month", "quarter", "year"}
)


def _add_months(stamp: datetime, months: int) -> datetime:
    total = stamp.month - 1 + months
    year = stamp.year + total // 12
    month = total % 12 + 1
    day = min(stamp.day, calendar.monthrange(year, month)[1])
    return stamp.replace(year=year, month=month, day=day)


def add_interval(stamp: datetime, amount, unit, sign: int = 1) -> datetime | None:
    unit = str(unit).casefold()
    if unit not in _INTERVAL_UNITS:
        raise SQLError(f"DATE_ADD: unknown interval unit {unit!r}", "42000")
    try:
        count = int(amount) * sign
    except (TypeError, ValueError):
        return None
    if unit == "second":
        return stamp + timedelta(seconds=count)
    if unit == "minute":
        return stamp + timedelta(minutes=count)
    if unit == "hour":
        return stamp + timedelta(hours=count)
    if unit == "day":
        return stamp + timedelta(days=count)
    if unit == "week":
        return stamp + timedelta(weeks=count)
    if unit == "month":
        return _add_months(stamp, count)
    if unit == "quarter":
        return _add_months(stamp, count * 3)
    return _add_months(stamp, count * 12)
