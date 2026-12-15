"""MySQL adapter metadata."""

from __future__ import annotations

from ...sql.dialect import MYSQL
from .base import SqlAdapter

ADAPTER = SqlAdapter(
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
        "vector_order": True,
    },
    {},
    MYSQL,
)
