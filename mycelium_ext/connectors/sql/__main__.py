"""Run the PostgreSQL or MySQL wire server.

    python -m mycelium_ext.connectors.sql --db ./vectors.npz --table documents --port 5432
    python -m mycelium_ext.connectors.sql --db ./vectors.npz --wire mysql --port 3306

The server uses trust authentication. Writes are enabled by default; pass
`--read-only` to serve a read-only database. Bind it to localhost or a trusted
network only.

`--wire` selects the wire protocol. `--dialect` selects the SQL grammar and
defaults to the wire dialect. PostgreSQL, MySQL, and SQLite grammar share one
engine.
"""

from __future__ import annotations

import argparse
import asyncio
import json

from mycelium.db import MyceliumDB
from ...adapters.sql.catalog import Catalog
from ...adapters.sql.dialect import DIALECTS
from ...adapters.sql.executor import Engine
from .. import get_connector


def build_engine(
    path,
    table: str,
    key: str,
    vector: str,
    *,
    readonly: bool = False,
    budget=None,
    dialect: str = "postgres",
    calibration=None,
    portable: bool = False,
) -> Engine:
    db = (
        MyceliumDB.open_portable(path)
        if portable
        else MyceliumDB.open(path, readonly=readonly)
    )
    return Engine(
        db,
        Catalog.from_store(db, table=table, key=key, vector=vector),
        budget=budget,
        dialect=dialect,
        calibration=calibration,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m mycelium_ext.connectors.sql",
        description="Run the PostgreSQL or MySQL wire server.",
        epilog="Docs: https://docs.creadev.org/mycelium/sql",
    )
    parser.add_argument("--db", required=True, help="path to a Mycelium database")
    parser.add_argument("--table", default="documents", help="SQL table name")
    parser.add_argument("--key", default="id", help="payload key column")
    parser.add_argument("--vector", default="embedding", help="vector column")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument(
        "--wire",
        choices=("postgres", "mysql"),
        default="postgres",
        help="wire protocol (default: postgres)",
    )
    parser.add_argument("--port", type=int, help="port; defaults to 5432 or 3306")
    parser.add_argument(
        "--read-only",
        action="store_true",
        help="reject writes and DDL",
    )
    parser.add_argument(
        "--portable",
        action="store_true",
        help="serve a portable MYCS3/MYCS4 snapshot read-only",
    )
    parser.add_argument("--budget", help="SearchBudget JSON for vector queries")
    parser.add_argument(
        "--calibration",
        help="search_perf calibration receipt for vector ORDER BY queries",
    )
    parser.add_argument(
        "--dialect",
        choices=sorted(DIALECTS),
        help="SQL grammar dialect; defaults to --wire",
    )
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    dialect = args.dialect or args.wire
    connector = get_connector(args.wire)
    port = args.port or connector.default_port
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
        readonly=args.read_only or args.portable,
        budget=budget,
        dialect=dialect,
        calibration=args.calibration,
        portable=args.portable,
    )
    server = connector.create_server(engine, args.host, port)
    print(
        f"mycelium sql: {args.wire} wire table {args.table} dialect {dialect} "
        f"on {args.host}:{port}"
        + (" (portable, read-only)" if args.portable else "")
    )
    try:
        asyncio.run(server.serve_forever())
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
