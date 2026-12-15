"""Engine adapters: extensible semantics families such as SQL."""

from __future__ import annotations

from .base import Adapter, validate_adapter
from .sql import (
    MYSQL_ADAPTER,
    POSTGRES_ADAPTER,
    SQLITE_ADAPTER,
    SQL_ADAPTERS,
    SQL_ALIASES,
    SqlAdapter,
    get_sql_adapter,
)

ADAPTERS = dict(SQL_ADAPTERS)
_ALIASES = dict(SQL_ALIASES)


def register_adapter(adapter: Adapter, *, replace: bool = False) -> Adapter:
    if not isinstance(adapter, Adapter):
        raise TypeError("adapter must be an Adapter")
    validate_adapter(adapter)
    if adapter.id in ADAPTERS and not replace:
        raise ValueError(f"adapter already registered: {adapter.id!r}")
    ADAPTERS[adapter.id] = adapter
    return adapter


def get_adapter(value=None) -> Adapter:
    if value is None:
        return get_sql_adapter()
    if isinstance(value, Adapter):
        return value
    if not isinstance(value, str):
        return get_sql_adapter(value)
    name = str(value).strip().lower()
    adapter = ADAPTERS.get(name) or _ALIASES.get(name)
    if adapter is not None:
        return adapter
    try:
        return get_sql_adapter(name)
    except ValueError:
        known = ", ".join(sorted(ADAPTERS))
        raise ValueError(
            f"unknown adapter: {value!r}; expected one of {known}"
        ) from None


def adapter_for(value=None) -> Adapter:
    return get_adapter(value)


def adapter_families() -> list[str]:
    return sorted({adapter.family for adapter in ADAPTERS.values()})


def adapter_manifest() -> list[dict]:
    return [ADAPTERS[key].describe() for key in sorted(ADAPTERS)]


__all__ = [
    "ADAPTERS",
    "Adapter",
    "MYSQL_ADAPTER",
    "POSTGRES_ADAPTER",
    "SQLITE_ADAPTER",
    "SQL_ADAPTERS",
    "SqlAdapter",
    "adapter_families",
    "adapter_for",
    "adapter_manifest",
    "get_adapter",
    "get_sql_adapter",
    "register_adapter",
    "validate_adapter",
]
