"""JSON HTTP API connector."""

from __future__ import annotations

from .base import Connector, ConnectorSpec


class HttpApiConnector(Connector):
    spec = ConnectorSpec(
        "http.api",
        1,
        "http",
        "http",
        8765,
        None,
        "Stage-2 JSON query and collection API; adapter-agnostic",
    )

    def create_server(self, engine, host: str = "127.0.0.1", port: int = 0, **options):
        from ..http_api import HttpApiServer

        return HttpApiServer(engine.db, engine=engine, host=host, port=port, **options)
