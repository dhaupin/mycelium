"""JSON HTTP API connector."""

from __future__ import annotations

from .base import ConnectorSpec


class HttpApiConnector:
    id = "http_api"
    version = 1
    default_adapter = "postgres"
    default_port = 0
    spec = ConnectorSpec(
        id,
        version,
        default_adapter,
        "http",
        default_port,
        "Stage-2 JSON query and collection API",
    )

    def create_server(self, engine, host: str = "127.0.0.1", port: int = 0, **options):
        from ...http_api import HttpApiServer

        return HttpApiServer(engine.db, engine=engine, host=host, port=port, **options)
