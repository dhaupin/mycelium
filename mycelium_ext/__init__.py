"""Optional Mycelium extension surfaces: adapters, connectors, and /srv.

The core ``mycelium`` package never imports this package. Applications that
need SQL, wire protocols, the JSON HTTP API, or typed sidecar calls import from
``mycelium_ext`` explicitly.
"""

from __future__ import annotations

from .adapters import (
    ADAPTERS,
    Adapter,
    adapter_manifest,
    get_adapter,
    get_sql_adapter,
    register_adapter,
    validate_adapter,
)
from .connectors import (
    CONNECTORS,
    Binding,
    Connector,
    ConnectorSpec,
    Principal,
    Session,
    connector_matrix,
    get_connector,
    register_connector,
    validate_connector,
    validate_connector_spec,
)
from .connectors.http_api import HttpApiConnector
from .connectors.http_api_server import HttpApiServer
from .connectors.http_replicas import HttpReplicaCluster, ReplicaError
from .srv import (
    SRV_CONTRACT_VERSION,
    EfiFunction,
    EfiRegistry,
    SrvError,
    SrvFunction,
    SrvRegistry,
    builtin_registry,
    validate_srv_function,
)

__all__ = [
    "ADAPTERS",
    "Adapter",
    "adapter_manifest",
    "get_adapter",
    "get_sql_adapter",
    "register_adapter",
    "validate_adapter",
    "CONNECTORS",
    "Binding",
    "Connector",
    "ConnectorSpec",
    "Principal",
    "Session",
    "connector_matrix",
    "get_connector",
    "register_connector",
    "validate_connector",
    "validate_connector_spec",
    "HttpApiConnector",
    "HttpApiServer",
    "HttpReplicaCluster",
    "ReplicaError",
    "SRV_CONTRACT_VERSION",
    "EfiFunction",
    "EfiRegistry",
    "SrvError",
    "SrvFunction",
    "SrvRegistry",
    "builtin_registry",
    "validate_srv_function",
]
