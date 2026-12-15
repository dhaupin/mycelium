"""Run the SQL wire slice.

    python -m mycelium.sql --db ./vectors.npz --table documents --port 5432
    python -m mycelium.sql --db ./vectors.npz --wire mysql --port 3306

The server uses trust authentication. Writes are enabled by default; pass
`--read-only` to serve a read-only database. Bind it to localhost or a trusted
network only.

`--wire` selects the protocol door. `--dialect` selects the SQL grammar and
defaults to the wire dialect. PostgreSQL, MySQL, and SQLite grammar share one
engine.
"""

from __future__ import annotations

import argparse
import asyncio
import json

from ..db import MyceliumDB
from .catalog import Catalog
from .dialect import DIALECTS
from .executor import Engine
from .mysql_wire import MySqlServer
from .pgwire import PgServer


def build_engine(
    path,
    table: str,
    key: str,
    vector: str,
    *,
    readonly: bool = False,
    budget=None,
    dialect: str = "postgres",
) -> Engine:
    db = MyceliumDB.open(path, readonly=readonly)
    return Engine(
        db,
        Catalog.from_store(db, table=table, key=key, vector=vector),
        budget=budget,
        dialect=dialect,
    )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, help="path to a Mycelium database")
    parser.add_argument("--table", default="documents", help="SQL table name")
    parser.add_argument("--key", default="id", help="payload key column")
    parser.add_argument("--vector", default="embedding", help="vector column")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument(
        "--wire",
        choices=("postgres", "mysql"),
        default="postgres",
        help="protocol door (default: postgres)",
    )
    parser.add_argument("--port", type=int, help="port; defaults to 5432 or 3306")
    parser.add_argument(
        "--read-only",
        action="store_true",
        help="reject INSERT, UPDATE, and DELETE",
    )
    parser.add_argument("--budget", help="SearchBudget JSON for vector queries")
    parser.add_argument(
        "--dialect",
        choices=sorted(DIALECTS),
        help="SQL grammar dialect; defaults to --wire",
    )
    args = parser.parse_args(argv)

    dialect = args.dialect or args.wire
    port = args.port or (3306 if args.wire == "mysql" else 5432)
    budget = None
    if args.budget:
        try:
            budget = json.loads(args.budget)
        except json.JSONDecodeError as error:
            parser.error(f"--budget must be JSON: {error.msg}")
    engine = build_engine(
        args.db,
        args.table,
        args.key,
        args.vector,
        readonly=args.read_only,
        budget=budget,
        dialect=dialect,
    )
    server = (
        MySqlServer(engine, args.host, port)
        if args.wire == "mysql"
        else PgServer(engine, args.host, port)
    )
    print(
        f"mycelium sql: {args.wire} wire table {args.table} dialect {dialect} "
        f"on {args.host}:{port}"
    )
    try:
        asyncio.run(server.serve_forever())
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
