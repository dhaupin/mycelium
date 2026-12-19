"""Engine connectors: extensible protocol and transport surfaces.

Built-in SQL and HTTP connectors load on first use. The base contract stays
importable without importing the SQL engine.
"""

from __future__ import annotations

import importlib
import threading

from .base import (
    Binding,
    Connector,
    ConnectorSpec,
    Principal,
    Session,
    validate_connector,
    validate_connector_spec,
)

_LOCK = threading.RLock()
_SQL_NAMES = {
    "D1Connector",
    "D1Mixin",
    "EmbeddedSqlConnector",
    "EmbeddedSqlSession",
    "MySqlWireConnector",
    "PgWireConnector",
    "SQL_ALIASES",
    "SQL_CONNECTORS",
    "SchemaBinding",
}
_HTTP_NAMES = {"HttpApiConnector", "HttpApiServer"}


def _ensure_loaded() -> None:
    if "CONNECTORS" in globals():
        return
    with _LOCK:
        if "CONNECTORS" in globals():
            return
        sql = importlib.import_module(".sql", __name__)
        http_api = importlib.import_module(".http_api", __name__)
        connectors = dict(sql.SQL_CONNECTORS)
        connectors["http.api"] = http_api.HttpApiConnector()
        aliases = dict(sql.SQL_ALIASES)
        aliases.update({"http": "http.api", "http_api": "http.api"})
        globals()["CONNECTORS"] = connectors
        globals()["_ALIASES"] = aliases


def _normalize_alias(alias) -> str:
    if not isinstance(alias, str) or not alias.strip():
        raise ValueError("connector alias must be a non-empty string")
    return alias.strip().lower()


def register_connector(
    connector: Connector, *, replace: bool = False, aliases=()
) -> Connector:
    if not isinstance(connector, Connector):
        raise TypeError("connector must be a Connector")
    validate_connector(connector)
    _ensure_loaded()
    connectors = globals()["CONNECTORS"]
    alias_map = globals()["_ALIASES"]
    if connector.id in connectors and not replace:
        raise ValueError(f"connector already registered: {connector.id!r}")
    if isinstance(aliases, (str, bytes)):
        raise TypeError("aliases must be an iterable of strings")
    normalized = [_normalize_alias(alias) for alias in aliases]
    for alias in normalized:
        if alias == connector.id:
            raise ValueError(f"connector alias must differ from id: {alias!r}")
        if alias in connectors and alias != connector.id:
            raise ValueError(f"connector alias conflicts with connector id: {alias!r}")
        existing = alias_map.get(alias)
        if existing is not None and existing != connector.id and not replace:
            raise ValueError(f"connector alias already registered: {alias!r}")
    if replace and connector.id in connectors:
        previous = connectors[connector.id]
        for name, existing in list(alias_map.items()):
            if existing == previous.id:
                alias_map.pop(name, None)
    connectors[connector.id] = connector
    for alias in normalized:
        alias_map[alias] = connector.id
    return connector


def get_connector(value: str) -> Connector:
    _ensure_loaded()
    connectors = globals()["CONNECTORS"]
    alias_map = globals()["_ALIASES"]
    name = str(value).strip().lower()
    name = alias_map.get(name, name)
    connector = connectors.get(name)
    if connector is None:
        known = ", ".join(sorted(connectors))
        raise ValueError(f"unknown connector: {value!r}; expected one of {known}")
    return connector


def connector_families() -> list[str]:
    _ensure_loaded()
    return sorted({connector.family for connector in globals()["CONNECTORS"].values()})


def connector_manifest() -> list[dict]:
    _ensure_loaded()
    connectors = globals()["CONNECTORS"]
    return [connectors[key].describe() for key in sorted(connectors)]


def connector_matrix() -> list[dict]:
    from ..adapters import ADAPTERS

    _ensure_loaded()
    rows = []
    for connector in globals()["CONNECTORS"].values():
        supported_adapters = getattr(connector, "supported_adapters", None)
        for adapter in ADAPTERS.values():
            if supported_adapters is not None:
                supported = adapter.id in supported_adapters
            else:
                supported = (
                    connector.default_adapter is None
                    or connector.default_adapter == adapter.id
                )
            rows.append(
                {
                    "connector": connector.id,
                    "connector_family": connector.family,
                    "adapter": adapter.id,
                    "adapter_family": adapter.family,
                    "status": "supported" if supported else "not-supported",
                    "default": connector.default_adapter == adapter.id,
                }
            )
    return rows


def __getattr__(name: str):
    if name in ("CONNECTORS", "_ALIASES"):
        _ensure_loaded()
        return globals()[name]
    if name in _SQL_NAMES:
        sql = importlib.import_module(".sql", __name__)
        value = getattr(sql, name)
        globals()[name] = value
        return value
    if name in _HTTP_NAMES:
        http_api = importlib.import_module(".http_api", __name__)
        value = getattr(http_api, name)
        globals()[name] = value
        return value
    raise AttributeError(name)


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))


__all__ = [
    "Binding",
    "CONNECTORS",
    "Connector",
    "ConnectorSpec",
    "D1Connector",
    "D1Mixin",
    "EmbeddedSqlConnector",
    "EmbeddedSqlSession",
    "HttpApiConnector",
    "HttpApiServer",
    "MySqlWireConnector",
    "PgWireConnector",
    "Principal",
    "SQL_CONNECTORS",
    "SchemaBinding",
    "Session",
    "connector_families",
    "connector_manifest",
    "connector_matrix",
    "get_connector",
    "register_connector",
    "validate_connector",
    "validate_connector_spec",
]
