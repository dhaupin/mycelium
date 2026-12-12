"""Run the PostgreSQL-wire SQL slice.

    python -m mycelium.sql --db ./vectors.npz --table documents --port 5432

The server uses trust authentication. Writes are enabled by default; pass
`--read-only` to serve a read-only database. Bind it to localhost or a trusted
network only.
"""

from __future__ import annotations

import argparse
import asyncio

from ..db import MyceliumDB
from .catalog import Catalog
from .executor import Engine
from .pgwire import PgServer


def build_engine(
    path, table: str, key: str, vector: str, *, readonly: bool = False
) -> Engine:
    db = MyceliumDB.open(path, readonly=readonly)
    return Engine(db, Catalog.from_store(db, table=table, key=key, vector=vector))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, help="path to a Mycelium database")
    parser.add_argument("--table", default="documents", help="SQL table name")
    parser.add_argument("--key", default="id", help="payload key column")
    parser.add_argument("--vector", default="embedding", help="vector column")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5432)
    parser.add_argument(
        "--read-only",
        action="store_true",
        help="reject INSERT, UPDATE, and DELETE",
    )
    args = parser.parse_args(argv)

    engine = build_engine(
        args.db, args.table, args.key, args.vector, readonly=args.read_only
    )
    server = PgServer(engine, args.host, args.port)
    print(f"mycelium sql: table {args.table} on {args.host}:{args.port}")
    try:
        asyncio.run(server.serve_forever())
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
