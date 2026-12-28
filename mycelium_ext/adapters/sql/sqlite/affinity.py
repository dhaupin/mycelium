"""SQLite type-affinity rules.

SQLite stores values in five classes: NULL, INTEGER, REAL, TEXT, and BLOB. A
declared column type selects an affinity, and the affinity decides whether an
inserted value is converted before it is stored. The rules are intentionally
permissive: a non-numeric string inserted into an INTEGER column stays text.

This module is shared by the executor and the planner so a pushed-down filter
coerces its literal the same way a write does.
"""

from __future__ import annotations

import math
import re
from functools import lru_cache

from ..base import numeric_value

INTEGER = "INTEGER"
REAL = "REAL"
TEXT = "TEXT"
BLOB = "BLOB"
NUMERIC = "NUMERIC"

_INT_RE = re.compile(r"^[+-]?\d+$")
_REAL_RE = re.compile(
    r"^[+-]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?$"
)
_MIN_INT = -(2**63)
_MAX_INT = 2**63 - 1
INTEGER_MIN = _MIN_INT
INTEGER_MAX = _MAX_INT

# Exact-type fast kinds returned by coercer_fast_kind(). A value already in
# the target class and range passes through the coercer unchanged.
FAST_TEXT = 1
FAST_INTEGER = 2
FAST_REAL = 3


@lru_cache(maxsize=256)
def affinity_for(declared_type: str) -> str:
    """Return the SQLite affinity for a declared column type."""
    upper = (declared_type or "").upper()
    if "INT" in upper:
        return INTEGER
    if any(token in upper for token in ("CHAR", "CLOB", "TEXT")):
        return TEXT
    if "BLOB" in upper or not upper.strip():
        return BLOB
    if any(token in upper for token in ("REAL", "FLOA", "DOUB")):
        return REAL
    return NUMERIC


def _numeric_text(value: str):
    text = value.strip()
    if not text:
        return None
    if _INT_RE.fullmatch(text):
        try:
            return int(text)
        except ValueError:
            return None
    if _REAL_RE.fullmatch(text):
        try:
            number = float(text)
        except ValueError:
            return None
        return number if math.isfinite(number) else None
    return None


def _fit_integer(value: int):
    return value if _MIN_INT <= value <= _MAX_INT else float(value)


def _integer_value(value):
    # A batch insert presents values that already have the column's class, so
    # the exact-type check keeps the common case off the isinstance ladder.
    if type(value) is int and _MIN_INT <= value <= _MAX_INT:
        return value
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return _fit_integer(value)
    if isinstance(value, float):
        if math.isfinite(value) and value.is_integer():
            return _fit_integer(int(value))
        return value
    if isinstance(value, str):
        number = _numeric_text(value)
        if number is None:
            return value
        if isinstance(number, float) and number.is_integer():
            return _fit_integer(int(number))
        return _fit_integer(number) if isinstance(number, int) else number
    return value


def _real_value(value):
    if type(value) is float:
        return value
    if isinstance(value, bool):
        return float(int(value))
    if isinstance(value, str):
        number = _numeric_text(value)
        return value if number is None else float(number)
    if isinstance(value, (int, float)):
        return float(value)
    return value


def _numeric_value(value):
    if type(value) is int and _MIN_INT <= value <= _MAX_INT:
        return value
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, str):
        number = _numeric_text(value)
        if number is None:
            return value
        value = number
    if isinstance(value, float):
        if math.isfinite(value) and value.is_integer():
            return _fit_integer(int(value))
        return value
    if isinstance(value, int):
        return _fit_integer(value)
    return value


def _text_value(value):
    if type(value) is str:
        return value
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return value
    return str(value)


def _blob_value(value):
    return int(value) if isinstance(value, bool) else value


def affinity_coercer(declared_type: str):
    """Return the one-argument coercer for a declared column type.

    An INSERT resolves this once per column instead of lowering the type name
    and dispatching for every value. The caller passes None through, so these
    functions never see a NULL.
    """
    affinity = affinity_for(declared_type)
    if affinity == TEXT:
        return _text_value
    if affinity == INTEGER:
        return _integer_value
    if affinity == REAL:
        return _real_value
    if affinity == BLOB:
        return _blob_value
    return _numeric_value


def coercer_fast_kind(coercer):
    """Name the exact-type passthrough a coercer supports, or 0 for none."""
    if coercer is _text_value:
        return FAST_TEXT
    if coercer is _integer_value:
        return FAST_INTEGER
    if coercer is _real_value:
        return FAST_REAL
    return 0


def apply_sqlite_affinity(value, declared_type: str):
    """Apply SQLite affinity to one value before it is stored."""
    if value is None:
        return None
    affinity = affinity_for(declared_type)
    if affinity == BLOB:
        return int(value) if isinstance(value, bool) else value
    if affinity == TEXT:
        return _text_value(value)
    if affinity == INTEGER:
        return _integer_value(value)
    if affinity == REAL:
        return _real_value(value)
    return _numeric_value(value)


def _cast_integer(value):
    number = numeric_value(value)
    if isinstance(number, float):
        if not math.isfinite(number):
            return _MAX_INT if number > 0 else _MIN_INT if number < 0 else 0
        number = int(number)
    if isinstance(number, int):
        return max(_MIN_INT, min(_MAX_INT, number))
    return 0


def _cast_real(value):
    number = numeric_value(value)
    if isinstance(number, bool):
        return float(int(number))
    if isinstance(number, (int, float)):
        return float(number)
    return 0.0


def _cast_numeric(value):
    number = numeric_value(value)
    if isinstance(number, float):
        if not math.isfinite(number):
            return number
        if number.is_integer():
            return _fit_integer(int(number))
        return number
    if isinstance(number, int):
        return _fit_integer(number)
    return 0


def sqlite_cast(value, declared_type: str):
    """Apply SQLite CAST semantics, which differ from column affinity."""
    if value is None:
        return None
    affinity = affinity_for(declared_type)
    if affinity == BLOB:
        return value
    if affinity == TEXT:
        return _text_value(value)
    if affinity == INTEGER:
        return _cast_integer(value)
    if affinity == REAL:
        return _cast_real(value)
    return _cast_numeric(value)


def sqlite_order(value):
    """Return the SQLite storage-class sort key for one value."""
    if value is None:
        return (0, 0)
    if isinstance(value, bool):
        value = int(value)
    if isinstance(value, (int, float)):
        return (1, float(value))
    if isinstance(value, str):
        return (2, value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return (3, bytes(value))
    return (2, str(value))


def sqlite_compare(
    left_expr,
    right_expr,
    left,
    right,
    expression_affinity,
):
    """Compare two values using SQLite storage-class and column affinity."""
    if type(left) is type(right) and isinstance(
        left, (str, int, float, bytes)
    ):
        return left, right
    left_affinity = expression_affinity(left_expr)
    right_affinity = expression_affinity(right_expr)
    if left_affinity is None and right_affinity is None:
        return sqlite_order(left), sqlite_order(right)
    if left_affinity is None:
        left = apply_sqlite_affinity(left, right_affinity)
    elif right_affinity is None:
        right = apply_sqlite_affinity(right, left_affinity)
    elif left_affinity in (INTEGER, REAL, NUMERIC) and right_affinity in (
        TEXT,
        BLOB,
    ):
        right = apply_sqlite_affinity(right, left_affinity)
    elif right_affinity in (INTEGER, REAL, NUMERIC) and left_affinity in (
        TEXT,
        BLOB,
    ):
        left = apply_sqlite_affinity(left, right_affinity)
    return sqlite_order(left), sqlite_order(right)
