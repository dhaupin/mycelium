"""Connectors: protocol, principal, schema binding, and session state."""

from __future__ import annotations

from .base import ConnectorSpec, Principal, SchemaBinding, Session
from .d1_http import D1Connector, D1Mixin
from .http_api import HttpApiConnector
from .mysql_wire import MySqlWireConnector
from .pgwire import PgWireConnector

CONNECTORS = {
    "pgwire": PgWireConnector(),
    "mysql_wire": MySqlWireConnector(),
    "http_api": HttpApiConnector(),
    "d1_http": D1Connector(),
}
_ALIASES = {
    "postgres": "pgwire",
    "postgresql": "pgwire",
    "mysql": "mysql_wire",
    "http": "http_api",
    "d1": "d1_http",
}


def get_connector(value: str) -> object:
    name = str(value).strip().lower()
    name = _ALIASES.get(name, name)
    connector = CONNECTORS.get(name)
    if connector is None:
        known = ", ".join(sorted(CONNECTORS))
        raise ValueError(f"unknown connector: {value!r}; expected one of {known}")
    return connector


def connector_matrix() -> list[dict]:
    from ..adapters import ADAPTERS

    rows = []
    for connector in CONNECTORS.values():
        for adapter in ADAPTERS.values():
            supported = (
                connector.id == "http_api"
                or connector.default_adapter == adapter.id
            )
            rows.append(
                {
                    "connector": connector.id,
                    "adapter": adapter.id,
                    "status": "supported" if supported else "not-supported",
                    "default": connector.default_adapter == adapter.id,
                }
            )
    return rows


__all__ = [
    "CONNECTORS",
    "ConnectorSpec",
    "D1Connector",
    "D1Mixin",
    "HttpApiConnector",
    "MySqlWireConnector",
    "PgWireConnector",
    "Principal",
    "SchemaBinding",
    "Session",
    "connector_matrix",
    "get_connector",
]
