"""SQLite/D1 adapter metadata and affinity rules."""

from __future__ import annotations

from ....sql.dialect import SQLITE
from ..base import SqlAdapter
from .affinity import (
    BLOB,
    INTEGER,
    NUMERIC,
    REAL,
    TEXT,
    affinity_for,
    apply_sqlite_affinity,
)

ADAPTER = SqlAdapter(
    "sql.sqlite",
    1,
    "sql",
    {
        "returning": True,
        "transactions": False,
        "savepoints": False,
        "prepared_statements": True,
        "catalog_views": True,
        "binary_results": False,
        "vector_order": True,
        "type_affinity": True,
    },
    {},
    SQLITE,
)

__all__ = [
    "ADAPTER",
    "BLOB",
    "INTEGER",
    "NUMERIC",
    "REAL",
    "TEXT",
    "affinity_for",
    "apply_sqlite_affinity",
]
