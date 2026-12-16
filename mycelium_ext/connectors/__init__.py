"""Engine connectors: extensible protocol and transport surfaces."""

from __future__ import annotations

from .base import (
    Binding,
    Connector,
    ConnectorSpec,
    Principal,
    Session,
    validate_connector,
    validate_connector_spec,
)
from .http_api import HttpApiConnector, HttpApiServer
from .sql import (
    D1Connector,
    D1Mixin,
    EmbeddedSqlConnector,
    EmbeddedSqlSession,
    MySqlWireConnector,
    PgWireConnector,
    SQL_ALIASES,
    SQL_CONNECTORS,
    SchemaBinding,
)

CONNECTORS = dict(SQL_CONNECTORS)
CONNECTORS["http.api"] = HttpApiConnector()
_ALIASES = dict(SQL_ALIASES)
_ALIASES.update({"http": "http.api", "http_api": "http.api"})


def register_connector(connector: Connector, *, replace: bool = False) -> Connector:
    if not isinstance(connector, Connector):
        raise TypeError("connector must be a Connector")
    validate_connector(connector)
    if connector.id in CONNECTORS and not replace:
        raise ValueError(f"connector already registered: {connector.id!r}")
    CONNECTORS[connector.id] = connector
    return connector


def get_connector(value: str) -> Connector:
    name = str(value).strip().lower()
    name = _ALIASES.get(name, name)
    connector = CONNECTORS.get(name)
    if connector is None:
        known = ", ".join(sorted(CONNECTORS))
        raise ValueError(f"unknown connector: {value!r}; expected one of {known}")
    return connector


def connector_families() -> list[str]:
    return sorted({connector.family for connector in CONNECTORS.values()})


def connector_manifest() -> list[dict]:
    return [CONNECTORS[key].describe() for key in sorted(CONNECTORS)]


def connector_matrix() -> list[dict]:
    from ..adapters import ADAPTERS

    rows = []
    for connector in CONNECTORS.values():
        for adapter in ADAPTERS.values():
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
