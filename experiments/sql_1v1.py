"""One-on-one SQL comparison: mycelium's SQL surface against real engines.

The same schema, the same generated rows, and the same statements run on
mycelium's embedded SQLite-dialect connector, the standard library's SQLite, a
real PostgreSQL server, and a real MySQL server. Each engine is timed on the
workload an application actually issues, and every result is hashed so a fast
engine that answers wrongly fails instead of winning.

    sudo docker run -d --name pg-real -e POSTGRES_PASSWORD=mycelium \\
      -e POSTGRES_DB=bench -p 5434:5432 postgres:17
    sudo docker run -d --name mysql-real -e MYSQL_ROOT_PASSWORD=mycelium \\
      -e MYSQL_DATABASE=bench -p 3307:3306 mysql:8.4
    python -m experiments.sql_1v1 --rows 100000 --queries 200
    python -m experiments.sql_1v1 --engines mycelium sqlite
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = ROOT / "labs/data/sql_1v1.json"

PG_DSN = "postgresql://postgres:mycelium@127.0.0.1:5434/bench"
PG_CONTAINER = "pg-real"
MYSQL = {"host": "127.0.0.1", "port": 3307, "user": "root", "password": "mycelium", "database": "bench"}
MYSQL_CONTAINER = "mysql-real"

CATEGORIES = 20


# --------------------------------------------------------------------------
# data
# --------------------------------------------------------------------------


def make_rows(rows: int, seed: int = 7):
    rng = np.random.default_rng(seed)
    ids = np.arange(rows, dtype=np.int64)
    categories = rng.integers(0, CATEGORIES, size=rows)
    prices = np.round(rng.uniform(0.0, 1000.0, size=rows), 2)
    qty = rng.integers(0, 100, size=rows)
    return ids, categories, prices, qty


def category_name(index: int) -> str:
    return f"cat-{index:02d}"


def make_queries(rows: int, queries: int, seed: int = 11):
    rng = np.random.default_rng(seed)
    return {
        "point": rng.integers(0, rows, size=queries).tolist(),
        "low": np.round(rng.uniform(0.0, 900.0, size=queries), 2).tolist(),
        "category": rng.integers(0, CATEGORIES, size=queries).tolist(),
        "qty": rng.integers(0, 90, size=queries).tolist(),
    }


# --------------------------------------------------------------------------
# engines
# --------------------------------------------------------------------------


class Engine:
    name = "engine"
    params = "?"
    batch = 1000
    transactional_bulk = False
    text = "TEXT"
    real = "REAL"

    def connect(self):  # pragma: no cover - overridden
        raise NotImplementedError

    def close(self):  # pragma: no cover - overridden
        raise NotImplementedError

    def exec(self, sql, params=None):
        raise NotImplementedError

    def insert_many(self, sql, values):  # pragma: no cover - server engines override
        for params in values:
            self.exec(sql, params)

    def rows(self, sql, params=None):
        raise NotImplementedError

    def begin(self):
        self.exec("BEGIN")

    def commit(self):
        self.exec("COMMIT")

    def reset(self):
        for table in ("items", "dim"):
            try:
                self.exec(f"DROP TABLE IF EXISTS {table}")
            except Exception:
                pass

    def disk_bytes(self) -> int | None:
        return None

    def rss_mb(self) -> float | None:
        return None

    def reopen(self) -> float | None:
        return None

    def describe(self) -> dict:
        return {"engine": self.name, "params": self.params}


class SqliteEngine(Engine):
    name = "sqlite"
    transactional_bulk = True

    def __init__(self, path: Path, wal: bool = True):
        self.path = path
        self.wal = wal
        self.conn = None

    def insert_many(self, sql, values):
        self.conn.executemany(sql, values)

    def connect(self):
        self.conn = sqlite3.connect(str(self.path), isolation_level=None)
        if self.wal:
            self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=FULL")
        return self

    def close(self):
        if self.conn is not None:
            self.conn.close()
            self.conn = None

    def exec(self, sql, params=None):
        cursor = self.conn.execute(sql, params or ())
        return cursor

    def rows(self, sql, params=None):
        return self.conn.execute(sql, params or ()).fetchall()

    def disk_bytes(self):
        total = 0
        for suffix in ("", "-wal", "-shm"):
            candidate = Path(str(self.path) + suffix)
            if candidate.exists():
                total += candidate.stat().st_size
        return total

    def reopen(self):
        self.close()
        started = time.perf_counter()
        self.connect()
        self.rows("SELECT count(*) FROM items")
        return round(time.perf_counter() - started, 4)

    def describe(self):
        return {"engine": self.name, "version": sqlite3.sqlite_version, "journal": "wal" if self.wal else "delete"}


class MyceliumEngine(Engine):
    name = "mycelium"
    transactional_bulk = True

    def __init__(self, path: Path):
        self.path = path
        self.session = None

    def connect(self):
        from mycelium_ext.connectors import get_connector

        self.session = get_connector("embedded").connect(self.path, dim=4)
        return self

    def close(self):
        if self.session is not None:
            self.session.close()
            self.session = None

    def exec(self, sql, params=None):
        return self.session.execute(sql, params=list(params) if params else None)

    def insert_many(self, sql, values):
        """One multi-row statement per batch, the way a client would write it."""
        head, _, tail = sql.partition("VALUES")
        tail = tail.strip()
        for start in range(0, len(values), self.batch):
            part = values[start : start + self.batch]
            text = head + "VALUES " + ", ".join([tail] * len(part))
            flat = [value for row in part for value in row]
            self.session.execute(text, params=flat)

    def rows(self, sql, params=None):
        return list(self.session.query(sql, params=list(params) if params else None).rows)

    def disk_bytes(self):
        total = 0
        for candidate in self.path.parent.glob(self.path.name + "*"):
            if candidate.is_file():
                total += candidate.stat().st_size
        return total

    def reopen(self):
        self.close()
        started = time.perf_counter()
        self.connect()
        self.rows("SELECT count(*) FROM items")
        return round(time.perf_counter() - started, 4)

    def describe(self):
        import mycelium

        return {
            "engine": self.name,
            "version": mycelium.__version__,
            "adapter": self.session.describe()["adapter"],
        }


class PostgresEngine(Engine):
    name = "postgres"
    params = "%s"
    batch = 5000
    real = "DOUBLE PRECISION"

    def __init__(self):
        self.conn = None

    def connect(self):
        import psycopg

        self.conn = psycopg.connect(PG_DSN, autocommit=True)
        return self

    def close(self):
        if self.conn is not None:
            self.conn.close()
            self.conn = None

    def exec(self, sql, params=None):
        return self.conn.execute(sql, params)

    def rows(self, sql, params=None):
        return self.conn.execute(sql, params).fetchall()

    def insert_many(self, sql, values):
        with self.conn.cursor() as cursor:
            cursor.executemany(sql, values)

    def disk_bytes(self):
        try:
            value = self.rows("SELECT pg_database_size(current_database())")[0][0]
            return int(value)
        except Exception:
            return None

    def rss_mb(self):
        return _container_mem_mb(PG_CONTAINER)

    def reopen(self):
        _docker("restart", PG_CONTAINER)
        _wait_pg()
        started = time.perf_counter()
        self.close()
        self.connect()
        self.rows("SELECT count(*) FROM items")
        return round(time.perf_counter() - started, 4)

    def describe(self):
        version = self.rows("SHOW server_version")[0][0]
        return {"engine": self.name, "version": version}


class MySQLEngine(Engine):
    name = "mysql"
    params = "%s"
    batch = 5000
    text = "VARCHAR(64)"

    def __init__(self):
        self.conn = None

    def connect(self):
        import pymysql

        self.conn = pymysql.connect(autocommit=True, **MYSQL)
        return self

    def close(self):
        if self.conn is not None:
            self.conn.close()
            self.conn = None

    def exec(self, sql, params=None):
        cursor = self.conn.cursor()
        cursor.execute(sql, params)
        return cursor

    def rows(self, sql, params=None):
        cursor = self.conn.cursor()
        cursor.execute(sql, params)
        return list(cursor.fetchall())

    def insert_many(self, sql, values):
        cursor = self.conn.cursor()
        cursor.executemany(sql, values)

    def disk_bytes(self):
        try:
            output = _docker("exec", MYSQL_CONTAINER, "du", "-sb", "/var/lib/mysql/bench")
            return int(output.split()[0])
        except (OSError, subprocess.CalledProcessError, IndexError, ValueError):
            return None

    def rss_mb(self):
        return _container_mem_mb(MYSQL_CONTAINER)

    def reopen(self):
        _docker("restart", MYSQL_CONTAINER)
        _wait_mysql()
        started = time.perf_counter()
        self.close()
        self.connect()
        self.rows("SELECT count(*) FROM items")
        return round(time.perf_counter() - started, 4)

    def describe(self):
        version = self.rows("SELECT VERSION()")[0][0]
        return {"engine": self.name, "version": version}


def _docker(*args: str) -> str:
    return subprocess.check_output(["sudo", "-n", "docker", *args], text=True, stderr=subprocess.STDOUT).strip()


def _container_mem_mb(name: str) -> float | None:
    try:
        usage = _docker("stats", "--no-stream", "--format", "{{.MemUsage}}", name)
    except (OSError, subprocess.CalledProcessError):
        return None
    raw = usage.split("/", 1)[0].strip()
    for suffix, scale in (("GiB", 1024.0), ("MiB", 1.0), ("KiB", 1 / 1024.0)):
        if raw.endswith(suffix):
            return round(float(raw[: -len(suffix)]) * scale, 1)
    return None


def _wait_pg(timeout: float = 90.0) -> None:
    import psycopg

    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            psycopg.connect(PG_DSN, connect_timeout=3).close()
            return
        except Exception:
            time.sleep(1.0)
    raise RuntimeError("postgres did not come back")


def _wait_mysql(timeout: float = 120.0) -> None:
    import pymysql

    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            pymysql.connect(connect_timeout=3, **MYSQL).close()
            return
        except Exception:
            time.sleep(1.0)
    raise RuntimeError("mysql did not come back")


# --------------------------------------------------------------------------
# schema and workload
# --------------------------------------------------------------------------


def create_schema(engine: Engine) -> None:
    engine.reset()
    text = engine.text
    engine.exec(
        "CREATE TABLE items ("
        "id INTEGER PRIMARY KEY, "
        f"category {text} NOT NULL, "
        f"price {engine.real} NOT NULL, "
        "qty INTEGER NOT NULL, "
        f"name {text} NOT NULL)"
    )
    engine.exec(
        f"CREATE TABLE dim (category {text} PRIMARY KEY, label {text} NOT NULL, weight REAL NOT NULL)"
    )


def create_indexes(engine: Engine) -> None:
    engine.exec("CREATE INDEX items_price_idx ON items (price)")
    engine.exec("CREATE INDEX items_category_idx ON items (category)")


def _normalize(value):
    """One value shape across engines: decimals and floats compare as numbers."""
    if isinstance(value, bool) or value is None:
        return value
    if hasattr(value, "as_tuple"):  # Decimal: MySQL SUM() returns one
        number = float(value)
        return int(number) if number.is_integer() else round(number, 6)
    if isinstance(value, float):
        return round(value, 6)
    if isinstance(value, (int, str)):
        return value
    return str(value)


def digest(rows) -> str:
    payload = json.dumps(
        [[_normalize(value) for value in row] for row in rows], separators=(",", ":")
    )
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def stats(values_ms: list[float]) -> dict:
    if not values_ms:
        return {}
    array = np.asarray(values_ms, dtype=float)
    return {
        "count": int(array.size),
        "p50_ms": round(float(np.percentile(array, 50)), 3),
        "p95_ms": round(float(np.percentile(array, 95)), 3),
        "p99_ms": round(float(np.percentile(array, 99)), 3),
        "mean_ms": round(float(array.mean()), 3),
        "max_ms": round(float(array.max()), 3),
        "ops_per_s": round(1000.0 * array.size / float(array.sum()), 1),
    }


def _sample(engine: Engine, sql: str, params) -> list:
    return [[_normalize(value) for value in row] for row in engine.rows(sql, params)]


def timed(fn, sql, params=None):
    started = time.perf_counter()
    result = fn(sql, params)
    return (time.perf_counter() - started) * 1000.0, result


def run_workload(engine: Engine, rows: int, queries: int, seed: int = 7) -> dict:
    ids, categories, prices, qty = make_rows(rows, seed)
    plan = make_queries(rows, queries)
    names = [f"item-{value:07d}" for value in range(rows)]
    p = engine.params

    result: dict = {"engine": engine.name}
    create_schema(engine)

    # bulk insert -----------------------------------------------------------
    insert_sql = f"INSERT INTO items (id, category, price, qty, name) VALUES ({p}, {p}, {p}, {p}, {p})"
    started = time.perf_counter()
    payload = [
        (int(ids[i]), category_name(int(categories[i])), float(prices[i]), int(qty[i]), names[i])
        for i in range(rows)
    ]
    if engine.transactional_bulk:
        engine.begin()
        for values in payload:
            engine.exec(insert_sql, values)
        engine.commit()
    else:
        for start in range(0, rows, engine.batch):
            engine.insert_many(insert_sql, payload[start : start + engine.batch])
    result["bulk_insert"] = {
        "rows": rows,
        "wall_s": round(time.perf_counter() - started, 3),
        "rows_per_s": round(rows / max(time.perf_counter() - started, 1e-9), 1),
    }

    # The same rows through each engine's own batch API. `bulk_insert` above is
    # the row-at-a-time floor every engine shares; this is what a client that
    # knows its engine would do, so the two numbers answer different questions.
    for table in ("items",):
        engine.exec(f"DELETE FROM {table}")
    started = time.perf_counter()
    engine.begin()
    for start in range(0, rows, engine.batch):
        engine.insert_many(insert_sql, payload[start : start + engine.batch])
    engine.commit()
    result["bulk_insert_batch"] = {
        "rows": rows,
        "wall_s": round(time.perf_counter() - started, 3),
        "rows_per_s": round(rows / max(time.perf_counter() - started, 1e-9), 1),
    }

    dim_sql = f"INSERT INTO dim (category, label, weight) VALUES ({p}, {p}, {p})"
    for index in range(CATEGORIES):
        engine.exec(dim_sql, (category_name(index), f"label-{index:02d}", round(1.0 + index * 0.25, 2)))

    create_indexes(engine)

    # point lookups ---------------------------------------------------------
    latencies, digests = [], []
    for key in plan["point"]:
        elapsed, rows_out = timed(engine.rows, f"SELECT id, name, price FROM items WHERE id = {p}", (int(key),))
        latencies.append(elapsed)
        digests.append(digest(rows_out))
    result["point_get"] = {**stats(latencies), "digest": digest(digests)}

    # range count -----------------------------------------------------------
    latencies, digests = [], []
    for low in plan["low"]:
        elapsed, rows_out = timed(
            engine.rows, f"SELECT count(*) FROM items WHERE price BETWEEN {p} AND {p}", (float(low), float(low) + 100.0)
        )
        latencies.append(elapsed)
        digests.append(digest(rows_out))
    result["range_count"] = {**stats(latencies), "digest": digest(digests)}

    # filtered aggregate ----------------------------------------------------
    latencies, digests = [], []
    for index in range(len(plan["category"])):
        category, floor = category_name(int(plan["category"][index])), int(plan["qty"][index])
        elapsed, rows_out = timed(
            engine.rows,
            f"SELECT count(*), sum(qty), avg(price) FROM items WHERE category = {p} AND qty > {p}",
            (category, floor),
        )
        latencies.append(elapsed)
        digests.append(digest(rows_out))
    result["filter_agg"] = {**stats(latencies), "digest": digest(digests)}
    result["filter_agg"]["sample"] = _sample(engine, f"SELECT count(*), sum(qty), avg(price) FROM items WHERE category = {p} AND qty > {p}", (category_name(int(plan["category"][0])), int(plan["qty"][0])))

    # group by --------------------------------------------------------------
    latencies, digests = [], []
    for index in range(min(len(plan["qty"]), 20)):
        floor = int(plan["qty"][index])
        elapsed, rows_out = timed(
            engine.rows,
            f"SELECT category, count(*), sum(qty), avg(price) FROM items WHERE qty > {p} GROUP BY category ORDER BY category",
            (floor,),
        )
        latencies.append(elapsed)
        digests.append(digest(rows_out))
    result["group_by"] = {**stats(latencies), "digest": digest(digests)}
    result["group_by"]["sample"] = _sample(engine, f"SELECT category, count(*), sum(qty), avg(price) FROM items WHERE qty > {p} GROUP BY category ORDER BY category", (int(plan["qty"][0]),))[:3]

    # join ------------------------------------------------------------------
    latencies, digests = [], []
    for index in range(min(len(plan["category"]), 20)):
        category = category_name(int(plan["category"][index]))
        elapsed, rows_out = timed(
            engine.rows,
            "SELECT i.category, d.label, count(*), sum(i.qty), sum(i.price * d.weight) "
            f"FROM items i JOIN dim d ON i.category = d.category WHERE i.category = {p} GROUP BY i.category, d.label",
            (category,),
        )
        latencies.append(elapsed)
        digests.append(digest(rows_out))
    result["join"] = {**stats(latencies), "digest": digest(digests)}
    result["join"]["sample"] = _sample(engine, f"SELECT i.category, d.label, count(*), sum(i.qty), sum(i.price * d.weight) FROM items i JOIN dim d ON i.category = d.category WHERE i.category = {p} GROUP BY i.category, d.label", (category_name(int(plan["category"][0])),))

    # order by + limit ------------------------------------------------------
    latencies, digests = [], []
    for index in range(min(len(plan["low"]), 50)):
        low = float(plan["low"][index])
        elapsed, rows_out = timed(
            engine.rows,
            f"SELECT id, price, name FROM items WHERE price >= {p} ORDER BY price DESC, id ASC LIMIT 10",
            (low,),
        )
        latencies.append(elapsed)
        digests.append(digest(rows_out))
    result["order_limit"] = {**stats(latencies), "digest": digest(digests)}

    # update ----------------------------------------------------------------
    update_sql = f"UPDATE items SET price = price + 1.0 WHERE id = {p}"
    started = time.perf_counter()
    if engine.transactional_bulk:
        engine.begin()
        for key in plan["point"]:
            engine.exec(update_sql, (int(key),))
        engine.commit()
    else:
        for key in plan["point"]:
            engine.exec(update_sql, (int(key),))
    result["update"] = {
        "count": len(plan["point"]),
        "wall_s": round(time.perf_counter() - started, 3),
        "ops_per_s": round(len(plan["point"]) / max(time.perf_counter() - started, 1e-9), 1),
    }

    # delete ----------------------------------------------------------------
    delete_sql = f"DELETE FROM items WHERE id = {p}"
    started = time.perf_counter()
    if engine.transactional_bulk:
        engine.begin()
        for key in plan["point"][: len(plan["point"]) // 2]:
            engine.exec(delete_sql, (int(key),))
        engine.commit()
    else:
        for key in plan["point"][: len(plan["point"]) // 2]:
            engine.exec(delete_sql, (int(key),))
    deleted = len(plan["point"]) // 2
    result["delete"] = {
        "count": deleted,
        "wall_s": round(time.perf_counter() - started, 3),
        "ops_per_s": round(deleted / max(time.perf_counter() - started, 1e-9), 1),
    }

    # small transactions ----------------------------------------------------
    latencies = []
    for index in range(20):
        started = time.perf_counter()
        engine.begin()
        for offset in range(100):
            key = (index * 100 + offset) % rows
            engine.exec(update_sql, (int(key),))
        engine.commit()
        latencies.append((time.perf_counter() - started) * 1000.0)
    result["txn_100"] = stats(latencies)

    # closing state ---------------------------------------------------------
    result["final_count"] = int(engine.rows("SELECT count(*) FROM items")[0][0])
    result["disk_bytes"] = engine.disk_bytes()
    result["rss_mb"] = engine.rss_mb()
    return result


# --------------------------------------------------------------------------
# driver
# --------------------------------------------------------------------------


def build_engine(name: str, workdir: Path) -> Engine:
    if name == "mycelium":
        return MyceliumEngine(workdir / "mycelium.npz")
    if name == "sqlite":
        return SqliteEngine(workdir / "sqlite.db")
    if name == "postgres":
        return PostgresEngine()
    if name == "mysql":
        return MySQLEngine()
    raise ValueError(f"unknown engine {name!r}")


def hardware() -> dict:
    return {
        "cpu_count": os.cpu_count(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "kernel": platform.release(),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engines", nargs="+", default=["mycelium", "sqlite", "postgres", "mysql"])
    parser.add_argument("--rows", type=int, default=100_000)
    parser.add_argument("--queries", type=int, default=200)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--reopen", action="store_true", help="also measure a cold start per engine")
    parser.add_argument("--out", type=Path, default=RECEIPT)
    args = parser.parse_args(argv)

    receipt = {"schema": "mycelium-sql-1v1@1", "rows": args.rows, "queries": args.queries, "hardware": hardware(), "runs": []}
    for name in args.engines:
        workdir = Path(tempfile.mkdtemp(prefix=f"sql1v1-{name}-"))
        engine = build_engine(name, workdir)
        print(f"[{name}] connect", flush=True)
        engine.connect()
        try:
            result = run_workload(engine, args.rows, args.queries, args.seed)
            result.update(engine.describe())
            if args.reopen:
                result["reopen_s"] = engine.reopen()
                result["rss_mb_after_reopen"] = engine.rss_mb()
            print(f"[{name}] done: {result['bulk_insert']['rows_per_s']} rows/s", flush=True)
        finally:
            engine.close()
            shutil.rmtree(workdir, ignore_errors=True)
        receipt["runs"].append(result)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
