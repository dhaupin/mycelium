"""Compatibility import for the SQLite affinity adapter.

The rules now live in ``mycelium.adapters.sql.sqlite.affinity``. This module
keeps the old import path stable for downstream callers.
"""

from __future__ import annotations

from ..adapters.sql.sqlite.affinity import (
    BLOB,
    INTEGER,
    NUMERIC,
    REAL,
    TEXT,
    affinity_for,
    apply_sqlite_affinity,
)

__all__ = [
    "BLOB",
    "INTEGER",
    "NUMERIC",
    "REAL",
    "TEXT",
    "affinity_for",
    "apply_sqlite_affinity",
]
