"""MySQL wire connector."""

from __future__ import annotations

from ..mysql_wire import MySqlServer
from .base import ConnectorSpec


class MySqlWireConnector:
    id = "mysql_wire"
    version = 1
    default_adapter = "mysql"
    default_port = 3306
    spec = ConnectorSpec(
        id,
        version,
        default_adapter,
        "tcp",
        default_port,
        "MySQL client/server protocol",
    )

    def create_server(self, engine, host: str = "127.0.0.1", port: int = 3306, **options):
        return MySqlServer(engine, host, port)
