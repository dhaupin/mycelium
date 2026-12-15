"""SQL adapter family: PostgreSQL, MySQL, SQLite, and future dialects."""

from __future__ import annotations

from ...sql.dialect import Dialect
from ..base import Adapter
from .base import SqlAdapter
from .mysql import ADAPTER as MYSQL_ADAPTER
from .postgres import ADAPTER as POSTGRES_ADAPTER
from .sqlite import ADAPTER as SQLITE_ADAPTER

SQL_ADAPTERS = {
    "sql.postgres": POSTGRES_ADAPTER,
    "sql.mysql": MYSQL_ADAPTER,
    "sql.sqlite": SQLITE_ADAPTER,
}
SQL_ALIASES = {
    "postgres": POSTGRES_ADAPTER,
    "postgresql": POSTGRES_ADAPTER,
    "pg": POSTGRES_ADAPTER,
    "mysql": MYSQL_ADAPTER,
    "mariadb": MYSQL_ADAPTER,
    "sqlite": SQLITE_ADAPTER,
    "sqlite3": SQLITE_ADAPTER,
}


def get_sql_adapter(value=None) -> SqlAdapter:
    if value is None:
        return POSTGRES_ADAPTER
    if isinstance(value, Adapter):
        return value
    if isinstance(value, Dialect):
        return SQL_ADAPTERS[f"sql.{value.name}"]
    name = str(value).strip().lower()
    adapter = (
        SQL_ADAPTERS.get(name)
        or SQL_ADAPTERS.get(f"sql.{name}")
        or SQL_ALIASES.get(name)
    )
    if adapter is None:
        known = ", ".join(sorted(SQL_ADAPTERS))
        raise ValueError(f"unknown SQL adapter: {value!r}; expected one of {known}")
    return adapter


__all__ = [
    "MYSQL_ADAPTER",
    "POSTGRES_ADAPTER",
    "SQLITE_ADAPTER",
    "SQL_ADAPTERS",
    "SQL_ALIASES",
    "SqlAdapter",
    "get_sql_adapter",
]
