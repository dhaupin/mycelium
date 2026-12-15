"""SQL surface over Mycelium collections."""

from .adapters import ADAPTERS, Adapter, get_adapter
from .catalog import Catalog, Column, Table
from .connectors import (
    CONNECTORS,
    ConnectorSpec,
    Principal,
    SchemaBinding,
    Session,
    connector_matrix,
    get_connector,
)
from .dialect import DIALECTS, MYSQL, POSTGRES, Dialect, get_dialect
from .executor import Engine, Result, ResultColumn, SQLError
from .mysql_wire import MySqlConnection, MySqlServer
from .pgwire import PgServer
from .parser import SQLSyntaxError, parse, split_statements

__all__ = [
    "ADAPTERS",
    "CONNECTORS",
    "Adapter",
    "Catalog",
    "Column",
    "ConnectorSpec",
    "DIALECTS",
    "Dialect",
    "Engine",
    "MYSQL",
    "MySqlConnection",
    "MySqlServer",
    "POSTGRES",
    "Principal",
    "PgServer",
    "SchemaBinding",
    "Session",
    "Result",
    "ResultColumn",
    "SQLError",
    "SQLSyntaxError",
    "Table",
    "connector_matrix",
    "get_adapter",
    "get_connector",
    "get_dialect",
    "parse",
    "split_statements",
]
