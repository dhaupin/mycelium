"""SQL adapters: dialect semantics without protocol or session state."""

from __future__ import annotations

from ..dialect import Dialect
from .base import Adapter, adapter_for
from .mysql import ADAPTER as MYSQL_ADAPTER
from .postgres import ADAPTER as POSTGRES_ADAPTER
from .sqlite import ADAPTER as SQLITE_ADAPTER

ADAPTERS = {
    "postgres": POSTGRES_ADAPTER,
    "mysql": MYSQL_ADAPTER,
    "sqlite": SQLITE_ADAPTER,
}
_ALIASES = {
    "postgresql": POSTGRES_ADAPTER,
    "mariadb": MYSQL_ADAPTER,
    "sqlite3": SQLITE_ADAPTER,
}


def get_adapter(value=None) -> Adapter:
    if value is None:
        return POSTGRES_ADAPTER
    if isinstance(value, Adapter):
        return value
    if isinstance(value, Dialect):
        return ADAPTERS[value.name]
    name = str(value).strip().lower()
    adapter = ADAPTERS.get(name) or _ALIASES.get(name)
    if adapter is None:
        known = ", ".join(sorted(ADAPTERS))
        raise ValueError(f"unknown SQL adapter: {value!r}; expected one of {known}")
    return adapter


__all__ = [
    "ADAPTERS",
    "Adapter",
    "MYSQL_ADAPTER",
    "POSTGRES_ADAPTER",
    "SQLITE_ADAPTER",
    "adapter_for",
    "get_adapter",
]
