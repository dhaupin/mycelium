"""Engine adapters: extensible semantics families such as SQL.

The built-in SQL family loads on first use. Importing this module alone stays
cheap, and custom adapter families can register without importing SQL internals.
"""

from __future__ import annotations

import importlib
import threading

from .base import Adapter, validate_adapter

_LOCK = threading.RLock()
_SQL_NAMES = {
    "MYSQL_ADAPTER",
    "POSTGRES_ADAPTER",
    "SQLITE_ADAPTER",
    "SQL_ADAPTERS",
    "SQL_ALIASES",
    "SqlAdapter",
    "get_sql_adapter",
}


def _ensure_loaded() -> None:
    if "ADAPTERS" in globals():
        return
    with _LOCK:
        if "ADAPTERS" in globals():
            return
        sql = importlib.import_module(".sql", __name__)
        globals()["ADAPTERS"] = dict(sql.SQL_ADAPTERS)
        globals()["_ALIASES"] = dict(sql.SQL_ALIASES)


def _normalize_alias(alias) -> str:
    if not isinstance(alias, str) or not alias.strip():
        raise ValueError("adapter alias must be a non-empty string")
    return alias.strip().lower()


def register_adapter(adapter: Adapter, *, replace: bool = False, aliases=()) -> Adapter:
    """Register an in-process adapter, optionally with lookup aliases.

    Aliases are descriptive names only. No snapshot, manifest, or request data
    can load code by name.
    """
    if not isinstance(adapter, Adapter):
        raise TypeError("adapter must be an Adapter")
    validate_adapter(adapter)
    _ensure_loaded()
    adapters = globals()["ADAPTERS"]
    alias_map = globals()["_ALIASES"]
    if adapter.id in adapters and not replace:
        raise ValueError(f"adapter already registered: {adapter.id!r}")
    if isinstance(aliases, (str, bytes)):
        raise TypeError("aliases must be an iterable of strings")
    normalized = [_normalize_alias(alias) for alias in aliases]
    for alias in normalized:
        if alias == adapter.id:
            raise ValueError(f"adapter alias must differ from id: {alias!r}")
        if alias in adapters and alias != adapter.id:
            raise ValueError(f"adapter alias conflicts with adapter id: {alias!r}")
        existing = alias_map.get(alias)
        if existing is not None and existing is not adapter and not replace:
            raise ValueError(f"adapter alias already registered: {alias!r}")
    if replace and adapter.id in adapters:
        previous = adapters[adapter.id]
        for name, existing in list(alias_map.items()):
            if existing is previous:
                alias_map.pop(name, None)
    adapters[adapter.id] = adapter
    for alias in normalized:
        alias_map[alias] = adapter
    return adapter


def get_adapter(value=None) -> Adapter:
    _ensure_loaded()
    adapters = globals()["ADAPTERS"]
    alias_map = globals()["_ALIASES"]
    sql = None
    if value is None or not isinstance(value, (str, Adapter)):
        sql = importlib.import_module(".sql", __name__)
        return sql.get_sql_adapter() if value is None else sql.get_sql_adapter(value)
    if isinstance(value, Adapter):
        return value
    name = str(value).strip().lower()
    adapter = adapters.get(name) or alias_map.get(name)
    if adapter is not None:
        return adapter
    try:
        sql = sql or importlib.import_module(".sql", __name__)
        return sql.get_sql_adapter(name)
    except ValueError:
        known = ", ".join(sorted(adapters))
        raise ValueError(
            f"unknown adapter: {value!r}; expected one of {known}"
        ) from None


def adapter_for(value=None) -> Adapter:
    return get_adapter(value)


def adapter_families() -> list[str]:
    _ensure_loaded()
    return sorted({adapter.family for adapter in globals()["ADAPTERS"].values()})


def adapter_manifest() -> list[dict]:
    _ensure_loaded()
    adapters = globals()["ADAPTERS"]
    return [adapters[key].describe() for key in sorted(adapters)]


def __getattr__(name: str):
    if name in ("ADAPTERS", "_ALIASES"):
        _ensure_loaded()
        return globals()[name]
    if name in _SQL_NAMES:
        sql = importlib.import_module(".sql", __name__)
        value = getattr(sql, name)
        globals()[name] = value
        return value
    raise AttributeError(name)


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))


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
