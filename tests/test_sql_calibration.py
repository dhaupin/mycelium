"""Measured search calibration on the SQL vector path.

A ``mycelium-search-perf@1`` receipt is applied to a vector ``ORDER BY`` query
by the engine, the wire server, ``serve-http`` ``/v1/query``, and the embedded
connector. The committed receipt is the one produced by
``experiments/search_perf.py`` for the SQL-shaped corpus in
``labs/data/sql_calibration_t275_60jf7.json``.
"""

import asyncio
import json
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.connectors import get_connector
from mycelium_ext.connectors.sql.__main__ import build_engine, build_parser

RECEIPT = Path("labs/data/sql_calibration_t275_60jf7.json")


def _open(path, dim, **options):
    return MyceliumDB.open(
        path,
        dim=dim,
        index="e8ivf",
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
        **options,
    )


def _fill(db, count, dim, seed=17):
    rng = np.random.default_rng(seed)
    db.put_many(
        [f"k{index:04d}" for index in range(count)],
        rng.standard_normal((count, dim)).astype(np.float32),
        [{"n": index, "bucket": f"b{index % 5}"} for index in range(count)],
    )


@pytest.fixture()
def e8_engine(tmp_path):
    db = _open(tmp_path / "cal.npz", 8, nlist=4, nprobe=1, candidates=8)
    _fill(db, 200, 8)
    catalog = Catalog.from_store(db, table="documents", key="id", vector="embedding")
    try:
        yield db, catalog
    finally:
        db.close()


def receipt(dim=8, nprobe=2, candidates=16, recall=0.97, index="e8ivf"):
    return {
        "schema": "mycelium-search-perf@1",
        "index": index,
        "corpus": {"name": "sql", "dim": dim, "count": 200},
        "rows": [
            {
                "plan": {"kind": "fixed", "nprobe": nprobe, "candidates": candidates},
                "recall_at_10": recall,
                "p50_ms": 0.3,
                "p99_ms": 0.4,
                "qps": 2000.0,
                "bytes_per_query": 1024,
            }
        ],
    }


def search_plan(engine, query, params):
    payload = engine.execute(f"EXPLAIN ANALYZE {query}", params).rows[0][0]
    return json.loads(payload)["execution"]["search"]


def test_committed_receipt_plans_a_sql_store(tmp_path):
    """The committed receipt is loadable and drives a real SQL query."""
    chosen = json.loads(RECEIPT.read_text(encoding="utf-8"))["chosen"]
    db = _open(tmp_path / "measured.npz", 64, nlist=8, nprobe=1, candidates=8)
    _fill(db, 2000, 64)
    catalog = Catalog.from_store(db, table="documents", key="id", vector="embedding")
    engine = Engine(
        db,
        catalog,
        budget={"recall_target": 0.99},
        calibration=str(RECEIPT),
    )
    try:
        vector = np.zeros(64, dtype=np.float32)
        plan = search_plan(
            engine,
            "SELECT id FROM documents ORDER BY embedding <-> $1 LIMIT 5",
            [vector],
        )
        assert plan["index"] == "e8ivf"
        assert plan["nprobe"] == chosen["plan"]["nprobe"]
        assert plan["candidates"] == chosen["plan"]["candidates"]
        assert plan["estimated_recall"] == chosen["recall_at_10"]
        assert plan["fallback"] is None
        assert len(
            engine.execute(
                "SELECT id FROM documents ORDER BY embedding <-> $1 LIMIT 5",
                [vector],
            ).rows
        ) == 5
    finally:
        db.close()


def test_engine_ignores_a_receipt_for_another_dimension(tmp_path, e8_engine):
    db, catalog = e8_engine
    engine = Engine(db, catalog, calibration=receipt(dim=64))
    assert engine.calibration is not None
    assert engine.calibration_for(db) is None
    plan = search_plan(
        engine,
        "SELECT id FROM documents ORDER BY embedding <-> $1 LIMIT 3",
        [np.zeros(8, dtype=np.float32)],
    )
    assert plan["nprobe"] is None
    assert plan["estimated_recall"] is None
    assert plan["fallback"] is None


def test_engine_applies_the_plan_and_keeps_it_across_a_fork(e8_engine):
    db, catalog = e8_engine
    engine = Engine(db, catalog, calibration=receipt())
    vector = np.zeros(8, dtype=np.float32)
    for target in (engine, engine.fork()):
        plan = search_plan(
            target,
            "SELECT id FROM documents ORDER BY embedding <-> $1 LIMIT 3",
            [vector],
        )
        assert plan["nprobe"] == 2
        assert plan["candidates"] == 16
        assert plan["estimated_recall"] == 0.97


def test_filtered_search_keeps_the_index_defaults(e8_engine):
    """A payload-key path cannot honor a probe plan, so it falls back."""
    db, catalog = e8_engine
    engine = Engine(db, catalog, calibration=receipt())
    plan = search_plan(
        engine,
        "SELECT id FROM documents WHERE bucket = 'b1' "
        "ORDER BY embedding <-> $1 LIMIT 3",
        [np.zeros(8, dtype=np.float32)],
    )
    assert plan["nprobe"] is None


def test_wire_server_build_engine_applies_the_calibration(tmp_path):
    path = tmp_path / "wire.npz"
    db = _open(path, 8, nlist=4, nprobe=1, candidates=8)
    _fill(db, 200, 8)
    db.flush()
    db.close()
    receipt_path = tmp_path / "receipt.json"
    receipt_path.write_text(json.dumps(receipt()), encoding="utf-8")
    engine = build_engine(
        path,
        "documents",
        "id",
        "embedding",
        readonly=True,
        calibration=str(receipt_path),
    )
    try:
        plan = search_plan(
            engine,
            "SELECT id FROM documents ORDER BY embedding <-> $1 LIMIT 3",
            [np.zeros(8, dtype=np.float32)],
        )
        assert plan["nprobe"] == 2
        assert plan["candidates"] == 16
    finally:
        engine.db.close()


def test_sql_cli_accepts_the_calibration_flag(tmp_path):
    receipt_path = tmp_path / "receipt.json"
    receipt_path.write_text(json.dumps(receipt()), encoding="utf-8")
    args = build_parser().parse_args(
        [
            "--db",
            str(tmp_path / "cli.npz"),
            "--calibration",
            str(receipt_path),
        ]
    )
    assert args.calibration == str(receipt_path)
    assert build_parser().parse_args(["--db", "x.npz"]).calibration is None


def test_pgwire_serves_the_calibrated_plan(tmp_path):
    pg8000 = pytest.importorskip("pg8000")
    from pg8000.dbapi import connect

    from mycelium_ext.connectors.sql.pgwire_server import PgServer

    db = _open(tmp_path / "pg.npz", 8, nlist=4, nprobe=1, candidates=8)
    _fill(db, 200, 8)
    catalog = Catalog.from_store(db, table="documents", key="id", vector="embedding")
    engine = Engine(db, catalog, calibration=receipt())

    vector = "[" + ",".join(["0.0"] * 8) + "]"

    def client(port):
        # pg8000 opens a transaction per statement by default, and reads inside
        # a transaction are exact overlay scans, so autocommit is what exercises
        # the calibrated plan.
        connection = connect(
            user="mycelium",
            host="127.0.0.1",
            port=port,
            database="mycelium",
        )
        connection.autocommit = True
        try:
            cursor = connection.cursor()
            cursor.execute(
                "EXPLAIN ANALYZE SELECT id FROM documents "
                f"ORDER BY embedding <-> '{vector}' LIMIT 3"
            )
            payload = cursor.fetchone()[0]
            if not isinstance(payload, dict):
                payload = json.loads(payload)
            assert payload["execution"]["search"]["nprobe"] == 2
            assert payload["execution"]["search"]["candidates"] == 16
            assert payload["execution"]["search"]["estimated_recall"] == 0.97
            cursor.execute(
                "SELECT id FROM documents "
                f"ORDER BY embedding <-> '{vector}' LIMIT 3"
            )
            assert len(cursor.fetchall()) == 3
            cursor.execute("BEGIN")
            cursor.execute(
                "EXPLAIN ANALYZE SELECT id FROM documents "
                f"ORDER BY embedding <-> '{vector}' LIMIT 3"
            )
            staged = cursor.fetchone()[0]
            if not isinstance(staged, dict):
                staged = json.loads(staged)
            search = staged["execution"]["search"]
            assert search["fallback"] == "transaction_scan"
            assert search["estimated_recall"] == 1.0
            cursor.execute("ROLLBACK")
        finally:
            connection.close()

    async def scenario():
        server = await PgServer(engine, "127.0.0.1", 0).start()
        try:
            await asyncio.to_thread(client, server.port)
        finally:
            await server.close()

    try:
        asyncio.run(scenario())
    finally:
        db.close()


def call(api, method, path, body=None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        f"http://127.0.0.1:{api.port}{path}",
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        response = urllib.request.urlopen(request)
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())
    return response.status, json.loads(response.read())


def test_http_query_uses_the_engine_calibration(e8_engine):
    from mycelium_ext.connectors.http_api_server import HttpApiServer

    db, catalog = e8_engine
    api = HttpApiServer(db, engine=Engine(db, catalog, calibration=receipt()))
    api.start()
    try:
        status, body = call(
            api,
            "POST",
            "/v1/query",
            {
                "sql": "EXPLAIN ANALYZE SELECT id FROM documents "
                "ORDER BY embedding <-> $1 LIMIT 3",
                "params": [[0.0] * 8],
            },
        )
        assert status == 200
        search = json.loads(body["rows"][0][0])["execution"]["search"]
        assert search["nprobe"] == 2
        assert search["candidates"] == 16
        assert search["estimated_recall"] == 0.97
    finally:
        api.stop()


def test_embedded_connector_applies_the_calibration(tmp_path, e8_engine):
    db, catalog = e8_engine
    path = db.path
    db.flush()
    db.close()
    session = get_connector("embedded").connect(
        path,
        dim=8,
        table="documents",
        calibration=receipt(),
    )
    try:
        vector = "[" + ",".join(["0.0"] * 8) + "]"
        plan = session.execute(
            "EXPLAIN ANALYZE SELECT id FROM documents "
            f"ORDER BY embedding <-> '{vector}' LIMIT 3"
        ).rows[0][0]
        assert json.loads(plan)["execution"]["search"]["nprobe"] == 2
    finally:
        session.close()
