"""PostgreSQL adapter metadata."""

from __future__ import annotations

from .dialect import POSTGRES
from .base import SqlAdapter

class PostgresAdapter(SqlAdapter):
    def supports_on_conflict(self) -> bool:
        return True

    def supports_ilike(self) -> bool:
        return True

    def supports_distinct_on(self) -> bool:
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
