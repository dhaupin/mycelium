"""Shared SQL value types that are not dialect-specific."""

from __future__ import annotations

from .errors import SQLError


class JsonRaw(str):
    """JSON text that is already serialized, so nesting does not quote it."""


def _row_text(value) -> str:
    if value is None:
        return ""
    return str(value)


class RowValue(str):
    """A PostgreSQL row value.

    Deliberately not a tuple or a list: arrays are lists, so a sequence-shaped
    row would be quietly accepted by ARRAY_LENGTH, unnest, and ARRAY_AGG. It is
    a ``str`` subclass for the same reason ``Temporal`` is: the engine has no
    record type, so a row that reaches the output boundary leaves as PostgreSQL
    record text, ``(1,a)``. Row values are transient and are never stored; see
    labs/PRD_SQL_ROW_VALUES.md.
    """

    __slots__ = ("names", "values")

    def __new__(cls, values, names=()):
        values = tuple(values)
        text = "(" + ",".join(_row_text(value) for value in values) + ")"
        obj = super().__new__(cls, text)
        obj.values = values
        obj.names = tuple(names) or tuple(
            f"f{index + 1}" for index in range(len(values))
        )
        return obj

    def field(self, name: str):
        key = name.lower()
        for index, label in enumerate(self.names):
            if label.lower() == key:
                return self.values[index]
        raise SQLError(f'column "{name}" does not exist in row value', "42703")

    def __repr__(self) -> str:
        return str(self)
