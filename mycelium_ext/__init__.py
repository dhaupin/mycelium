"""Optional Mycelium extension surfaces: adapters, connectors, and /srv.

The core ``mycelium`` package never imports this package. Applications that
need SQL, wire protocols, the JSON HTTP API, or typed sidecar calls import from
``mycelium_ext`` explicitly. Each surface loads on first attribute access so a
custom adapter or connector family does not pay for the SQL engine up front.
"""

from __future__ import annotations

import importlib

_LAZY = {
    "ADAPTERS": ".adapters",
    "Adapter": ".adapters",
    "adapter_manifest": ".adapters",
    "get_adapter": ".adapters",
    "get_sql_adapter": ".adapters",
    "register_adapter": ".adapters",
    "validate_adapter": ".adapters",
    "CONNECTORS": ".connectors",
    "Binding": ".connectors",
    "Connector": ".connectors",
    "ConnectorSpec": ".connectors",
    "Principal": ".connectors",
    "Session": ".connectors",
    "connector_matrix": ".connectors",
    "get_connector": ".connectors",
    "register_connector": ".connectors",
    "validate_connector": ".connectors",
    "validate_connector_spec": ".connectors",
    "HttpApiConnector": ".connectors.http_api",
    "HttpApiServer": ".connectors.http_api",
    "HttpReplicaCluster": ".connectors.http_replicas",
    "ReplicaError": ".connectors.http_replicas",
    "SRV_CONTRACT_VERSION": ".srv",
    "EfiFunction": ".srv",
    "EfiRegistry": ".srv",
    "SrvError": ".srv",
    "SrvFunction": ".srv",
    "SrvRegistry": ".srv",
    "builtin_registry": ".srv",
    "validate_srv_function": ".srv",
}


def __getattr__(name: str):
    module_name = _LAZY.get(name)
    if module_name is None:
        raise AttributeError(name)
    module = importlib.import_module(module_name, __name__)
    value = getattr(module, name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))


__all__ = list(_LAZY)
