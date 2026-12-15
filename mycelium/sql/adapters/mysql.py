"""MySQL adapter metadata."""

from __future__ import annotations

from ..dialect import MYSQL
from .base import Adapter

ADAPTER = Adapter(
    "mysql",
    1,
    MYSQL,
    {
        "returning": False,
        "transactions": True,
        "savepoints": True,
        "prepared_statements": True,
        "catalog_views": True,
        "binary_results": True,
        "vector_order": True,
    },
)
