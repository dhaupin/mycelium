"""In-process SQLite-dialect SQL over a Mycelium database."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

from mycelium.db import MyceliumDB

from ...adapters.sql.catalog import Catalog
from ...adapters.sql.errors import SQLError
from ...adapters.sql.executor import Engine
from ..base import Connector, ConnectorSpec


class EmbeddedSqlSession:
    """A local SQL session with no network transport.

    The session owns the ``MyceliumDB`` handle it opened. Writes use the same
    one-writer-per-path lock as every other Mycelium process.
    """

    def __init__(
        self,
        db: MyceliumDB,
        catalog: Catalog,
        engine: Engine,
        *,
        table: str,
        key: str,
        vector: str,
        readonly: bool,
    ):
        self.db = db
        self.catalog = catalog
        self.engine = engine
        self.table = table
        self.key = key
        self.vector = vector
        self.readonly = readonly
        self._closed = False

    @property
    def path(self) -> Path:
        return self.db.path

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def in_transaction(self) -> bool:
        return self.engine.in_transaction

    def _check_open(self) -> None:
        if self._closed:
            raise SQLError("session is closed", "08003")

    def execute(self, sql: str, params=None, max_rows: int | None = None):
        self._check_open()
        return self.engine.execute(sql, params=params, max_rows=max_rows)

    def query(self, sql: str, params=None, max_rows: int | None = None):
        return self.execute(sql, params=params, max_rows=max_rows)

    def begin(self):
        self._check_open()
        return self.engine.execute("BEGIN")

    def commit(self):
        self._check_open()
        return self.engine.execute("COMMIT")

    def rollback(self):
        self._check_open()
        return self.engine.execute("ROLLBACK")

    @contextmanager
    def transaction(self):
        self._check_open()
        if self.engine.in_transaction:
            raise SQLError("transaction already in progress", "25001")
        self.begin()
        try:
            yield self
        except BaseException:
            if self.engine.in_transaction:
                self.rollback()
            raise
        else:
            if self.engine.in_transaction:
                self.commit()

    def describe(self) -> dict:
        return {
            "connector": "sql.embedded",
            "adapter": "sql.sqlite",
            "dialect": "sqlite",
            "path": str(self.path),
            "table": self.table,
            "key": self.key,
            "vector": self.vector,
            "readonly": self.readonly,
            "attached": sorted(self.catalog.attached),
            "in_transaction": self.in_transaction,
            "closed": self.closed,
        }

    def close(self) -> None:
        if self._closed:
            return
        try:
            if self.engine.in_transaction:
                self.engine.close_transaction()
            self.engine.close()
            self.catalog.close_attached()
        finally:
            self.db.close()
            self._closed = True

    def __enter__(self):
        self._check_open()
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close()
        return False


class EmbeddedSqlConnector(Connector):
    """Local SQLite-dialect SQL without a wire protocol or HTTP server."""

    spec = ConnectorSpec(
        "sql.embedded",
        1,
        "sql",
        "in-process",
        None,
        "sql.sqlite",
        "In-process SQLite-dialect SQL over a Mycelium database",
    )

    def health(self) -> dict:
        return {
            "enabled": True,
            "dialect": "sqlite",
            "transport": "in-process",
            "server": False,
        }

    def connect(
        self,
        path,
        *,
        dim: int | None = None,
        table: str = "documents",
        key: str = "id",
        vector: str = "embedding",
        readonly: bool = False,
        budget=None,
        dialect: str = "sqlite",
        schema_path=None,
        calibration=None,
        **options,
    ) -> EmbeddedSqlSession:
        if dialect not in ("sqlite", "sqlite3"):
            raise ValueError("sql.embedded uses the SQLite dialect")
        db = MyceliumDB.open(path, dim=dim, readonly=readonly, **options)
        try:
            catalog = Catalog.from_store(
                db,
                table=table,
                key=key,
                vector=vector,
                schema_path=schema_path,
            )
            engine = Engine(
                db,
                catalog,
                budget=budget,
                dialect="sqlite",
                calibration=calibration,
            )
        except Exception:
            db.close()
            raise
        return EmbeddedSqlSession(
            db,
            engine.catalog,
            engine,
            table=table,
            key=key,
            vector=vector,
            readonly=readonly,
        )

    def create_server(self, engine, host: str = "127.0.0.1", port: int = 0, **options):
        raise NotImplementedError(
            "sql.embedded is in-process; use connect(path) instead of create_server()"
        )


__all__ = ["EmbeddedSqlConnector", "EmbeddedSqlSession"]
