"""MySQL wire connector."""

from __future__ import annotations

from .mysql_wire_server import MySqlServer
from ..base import Connector, ConnectorSpec


class MySqlWireConnector(Connector):
    spec = ConnectorSpec(
        "sql.mysql_wire",
        1,
        "sql",
        "tcp",
        3306,
        "sql.mysql",
        "MySQL client/server protocol",
    )

    def create_server(self, engine, host: str = "127.0.0.1", port: int = 3306, **options):
        return MySqlServer(engine, host, port)
