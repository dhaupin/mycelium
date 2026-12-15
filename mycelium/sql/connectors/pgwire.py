"""PostgreSQL wire connector."""

from __future__ import annotations

from ..pgwire import PgServer
from .base import ConnectorSpec


class PgWireConnector:
    id = "pgwire"
    version = 1
    default_adapter = "postgres"
    default_port = 5432
    spec = ConnectorSpec(
        id,
        version,
        default_adapter,
        "tcp",
        default_port,
        "PostgreSQL frontend/backend protocol",
    )

    def create_server(self, engine, host: str = "127.0.0.1", port: int = 5432, **options):
        return PgServer(engine, host, port)
