"""SQL connector family: PostgreSQL, MySQL, and D1 surfaces."""

from __future__ import annotations

from .base import SchemaBinding
from .d1_http import D1Connector, D1Mixin
from .mysql_wire import MySqlWireConnector
from .pgwire import PgWireConnector

SQL_CONNECTORS = {
    "sql.pgwire": PgWireConnector(),
    "sql.mysql_wire": MySqlWireConnector(),
    "sql.d1_http": D1Connector(),
}
SQL_ALIASES = {
    "pgwire": "sql.pgwire",
    "postgres": "sql.pgwire",
    "postgresql": "sql.pgwire",
    "mysql": "sql.mysql_wire",
    "mysql_wire": "sql.mysql_wire",
    "d1": "sql.d1_http",
    "d1_http": "sql.d1_http",
    "sqlite": "sql.d1_http",
}

__all__ = [
    "D1Connector",
    "D1Mixin",
    "MySqlWireConnector",
    "PgWireConnector",
    "SQL_ALIASES",
    "SQL_CONNECTORS",
    "SchemaBinding",
]
