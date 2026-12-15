"""PostgreSQL adapter metadata."""

from __future__ import annotations

from ...sql.dialect import POSTGRES
from .base import SqlAdapter

ADAPTER = SqlAdapter(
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
    },
    {},
    POSTGRES,
)
