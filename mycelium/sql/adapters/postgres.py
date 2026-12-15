"""PostgreSQL adapter metadata."""

from __future__ import annotations

from ..dialect import POSTGRES
from .base import Adapter

ADAPTER = Adapter(
    "postgres",
    1,
    POSTGRES,
    {
        "returning": True,
        "transactions": True,
        "savepoints": True,
        "prepared_statements": True,
        "catalog_views": True,
        "binary_results": False,
        "vector_order": True,
    },
)
