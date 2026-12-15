"""PostgreSQL wire connector."""

from __future__ import annotations

from .pgwire_server import PgServer
from ..base import Connector, ConnectorSpec


class PgWireConnector(Connector):
    spec = ConnectorSpec(
        "sql.pgwire",
        1,
        "sql",
        "tcp",
        5432,
        "sql.postgres",
        "PostgreSQL frontend/backend protocol",
    )

    def create_server(self, engine, host: str = "127.0.0.1", port: int = 5432, **options):
        return PgServer(engine, host, port)
