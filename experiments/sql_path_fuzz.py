"""Differential SQL path fuzz.

Every SQL shortcut in the executor (the primary-key probe, the key-range read,
the key-range count, the payload count, the payload-index pushdown) is supposed
to return what the plain row path returns. This runs generated statements on
both and reports any disagreement, so a shortcut that changes an answer fails
here instead of in a user's query.

The generated table carries NULL values, absent payload fields, duplicates, and
empty strings, because those are where SQL and a JSON payload filter disagree
about what a comparison means.

Run:
    python -m experiments.sql_path_fuzz
    python -m experiments.sql_path_fuzz --seeds 1,2,3 --out labs/data/sql_path_fuzz.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import signal
import tempfile

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.dialect import get_dialect
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.adapters.sql.parser import SQLSyntaxError

DIALECTS = ("postgres", "mysql", "sqlite")
STATEMENT_ERRORS = (SQLError, SQLSyntaxError)
TEXT_VALUES = ("a", "b", "ab", "B", "", "a b", "zz", "c")


class Timeout(Exception):
    pass


# The wall-clock watchdog is POSIX-only; elsewhere a hang surfaces as the
# caller's own timeout instead of a result.
HAS_ALARM = hasattr(signal, "SIGALRM") and hasattr(signal, "alarm")


def _alarm(signum, frame):
    raise Timeout()


def build(seed: int, rows: int, dialect: str):
    """Return one engine over a table with nulls, absent fields, and duplicates."""
    rng = random.Random(seed)
    directory = tempfile.mkdtemp(prefix="sql-path-fuzz-")
    db = MyceliumDB.open(
        os.path.join(directory, "fuzz.npz"),
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    keys, vectors, payloads = [], [], []
    for index in range(rows):
        keys.append(f"k{index:04d}")
        vectors.append([rng.random() for _ in range(4)])
        payload = {}
        if rng.random() > 0.10:
            payload["n"] = None if rng.random() < 0.12 else rng.randrange(-20, 60)
        if rng.random() > 0.10:
            payload["s"] = (
                None if rng.random() < 0.12 else rng.choice(TEXT_VALUES)
            )
        payload["b"] = rng.choice([0, 1, None])
        payloads.append(payload)
    db.put_many(keys, vectors, payloads)
    db.build_payload_index()
    engine = Engine(
        db,
        Catalog.from_store(db, table="t", key="id", vector="v"),
        dialect=dialect,
    )
    return db, engine


def variants(engine, db):
    """Return (fast, row_path) switchers for one engine."""
    store = db.store
    saved = {
        "primary": engine._primary_key_rows,
        "range_count": engine._key_range_count,
        "exact_count": engine._exact_payload_count,
        "fast_count": engine._fast_count,
        "extreme": engine._fast_extreme,
        "group_counts": engine._fast_group_counts,
        "group_aggregate": engine._fast_group_aggregate,
        "aggregates": engine._fast_aggregates,
        "order": engine._order_index_rows,
        "distinct_values": engine._fast_distinct_values,
        "plan": store.payload_plan,
    }

    def decline(*args, **kwargs):
        return None

    def no_plan(*args, **kwargs):
        return None, None

    def fast():
        engine._primary_key_rows = saved["primary"]
        engine._key_range_count = saved["range_count"]
        engine._exact_payload_count = saved["exact_count"]
        engine._fast_count = saved["fast_count"]
        engine._fast_extreme = saved["extreme"]
        engine._fast_group_counts = saved["group_counts"]
        engine._fast_group_aggregate = saved["group_aggregate"]
        engine._fast_aggregates = saved["aggregates"]
        engine._order_index_rows = saved["order"]
        engine._fast_distinct_values = saved["distinct_values"]
        store.payload_plan = saved["plan"]

    def row_path():
        fast()
        engine._primary_key_rows = decline
        engine._key_range_count = decline
        engine._exact_payload_count = decline
        engine._fast_count = decline
        engine._fast_extreme = decline
        engine._fast_group_counts = decline
        engine._fast_group_aggregate = decline
        engine._fast_aggregates = decline
        engine._order_index_rows = decline
        engine._fast_distinct_values = decline
        store.payload_plan = no_plan

    return fast, row_path


def _normalize(value):
    if hasattr(value, "tolist"):
        return repr(value.tolist())
    if isinstance(value, (bytes, bytearray)):
        return repr(bytes(value))
    return value


def run_statement(engine, sql: str, seconds: float = 10.0):
    if HAS_ALARM:
        signal.signal(signal.SIGALRM, _alarm)
        signal.alarm(int(seconds) or 1)
    try:
        result = engine.execute(sql)
        return (
            "ok",
            result.tag,
            tuple(tuple(_normalize(cell) for cell in row) for row in result.rows),
        )
    except STATEMENT_ERRORS as error:
        return ("error", type(error).__name__, str(error))
    except Timeout:
        return ("timeout",)
    except BaseException as error:  # noqa: BLE001 - the point is to catch escapes
        return ("escaped", type(error).__name__, str(error))
    finally:
        if HAS_ALARM:
            signal.alarm(0)


def int_predicates(rng):
    return [
        f"n > {rng.randrange(-20, 60)}",
        f"n >= {rng.randrange(-20, 60)}",
        f"n < {rng.randrange(-20, 60)}",
        f"n = {rng.randrange(-20, 60)}",
        f"n <> {rng.randrange(-20, 60)}",
        f"n BETWEEN {rng.randrange(-20, 40)} AND {rng.randrange(0, 60)}",
        "n IN ({0})".format(
            ", ".join(str(rng.randrange(-20, 60)) for _ in range(rng.randrange(0, 4)))
        ),
        "n IS NULL",
        "n IS NOT NULL",
        "n = NULL",
        "n <> NULL",
        "n IN (1, NULL)",
    ]


def text_predicates(rng):
    return [
        f"s = '{rng.choice(TEXT_VALUES)}'",
        f"s <> '{rng.choice(TEXT_VALUES)}'",
        "s IN ('a', 'b')",
        "s IN ('a', NULL)",
        "s NOT IN ('a')",
        "s NOT IN ('a', NULL)",
        "s LIKE 'a%'",
        "s LIKE '%b'",
        "s LIKE 'a_'",
        "s IS NULL",
        "s IS NOT NULL",
        "s = NULL",
        "s <> NULL",
        "s > 'a'",
        "s BETWEEN 'a' AND 'b'",
    ]


def and_predicates(rng):
    """One pushable conjunct beside one that cannot translate (T437)."""
    return [
        f"(n = {rng.randrange(0, 20)} AND n + 0 >= 0)",
        f"(n > {rng.randrange(0, 20)} AND lower(s) = 'a')",
        f"(s = '{rng.choice(TEXT_VALUES)}' AND n * 1 < 40)",
        f"(n <> {rng.randrange(0, 20)} AND (s = 'a' OR n = 1))",
    ]


def key_predicates(rng):
    return [
        f"id > 'k{rng.randrange(0, 60):04d}'",
        f"id >= 'k{rng.randrange(0, 60):04d}'",
        f"id < 'k{rng.randrange(0, 60):04d}'",
        f"id = 'k{rng.randrange(0, 60):04d}'",
        "id BETWEEN 'k{0:04d}' AND 'k{1:04d}'".format(
            rng.randrange(0, 40), rng.randrange(20, 60)
        ),
    ]


PROJECTIONS = (
    "*",
    "id",
    "id, n",
    "n, s",
    "count(*)",
    "count(n)",
    "count(DISTINCT n)",
    "sum(n)",
    "avg(n)",
    "min(n)",
    "max(n)",
    "min(id)",
    "max(id)",
    "min(s)",
    "max(s)",
    "max(b)",
    "min(n) + 1",
    "max(n) AS top",
    "count(*) AS c, min(n), max(n)",
    "DISTINCT n",
    "DISTINCT s",
)
ORDERS = (
    "",
    " ORDER BY id",
    " ORDER BY id DESC",
    " ORDER BY n",
    " ORDER BY n DESC",
    " ORDER BY s",
    " ORDER BY n NULLS FIRST",
    " ORDER BY n NULLS LAST",
    " ORDER BY n, id",
    " ORDER BY n DESC, id DESC",
    " ORDER BY n, id DESC",
    " ORDER BY n DESC, id",
    " ORDER BY s, id DESC",
)
LIMITS = ("", " LIMIT 1", " LIMIT 5", " LIMIT 3 OFFSET 2", " LIMIT 0", " LIMIT 100")


ASSIGNMENTS = (
    "n = 0",
    "n = n + 1",
    "n = NULL",
    "s = 'z'",
    "s = NULL",
    "s = s",
    "b = NULL",
)


def make_write(rng, dialect: str = "postgres"):
    """Return an UPDATE or DELETE that shares the fast paths under test."""
    pool = rng.choice(
        [
            int_predicates(rng),
            text_predicates(rng),
            key_predicates(rng),
            and_predicates(rng),
        ]
    )
    where = rng.choice(pool)
    if rng.random() < 0.45:
        returning = (
            " RETURNING id"
            if rng.random() < 0.25 and get_dialect(dialect).returning
            else ""
        )
        return f"DELETE FROM t WHERE {where}{returning}"
    assignment = rng.choice(ASSIGNMENTS)
    returning = (
        " RETURNING id"
        if rng.random() < 0.25 and get_dialect(dialect).returning
        else ""
    )
    return f"UPDATE t SET {assignment} WHERE {where}{returning}"


def make_statement(rng, dialect: str = "postgres"):
    """Return a read three times out of four and a write otherwise."""
    if rng.random() < 0.25:
        return make_write(rng, dialect)
    return make_query(rng)


def store_state(db):
    """Read every row straight from the store, bypassing the SQL paths."""
    store = db.store
    return [
        (key, json.dumps(store.payload_for_key(key), sort_keys=True))
        for key in store.ordered_keys()
    ]


def make_query(rng):
    roll = rng.random()
    if roll < 0.10:
        predicate = rng.choice(
            int_predicates(rng)
            + text_predicates(rng)
            + key_predicates(rng)
            + and_predicates(rng)
        )
        on = rng.choice(
            ["d.id = t.id", "d.n = t.n", "d.id = t.id AND d.n = t.n"]
        )
        projection = rng.choice(
            ["count(*)", "t.id", "count(*) AS c", "t.s, count(*)"]
        )
        grouped = projection.startswith("t.s")
        group = " GROUP BY t.s" if grouped else ""
        having = " HAVING count(*) > 0" if grouped else ""
        order = "" if projection.startswith("count") else rng.choice(
            [" ORDER BY t.id", " ORDER BY t.id DESC"]
        )
        limit = rng.choice(["", " LIMIT 3"])
        kind = rng.choice(["JOIN", "LEFT JOIN"])
        return (
            f"SELECT {projection} FROM t {kind} t AS d ON {on} "
            f"WHERE t.{predicate}{group}{having}{order}{limit}"
        )
    if roll < 0.36:
        predicates = int_predicates(rng) + text_predicates(rng)
        predicate = "" if rng.random() < 0.25 else f" WHERE {rng.choice(predicates)}"
        column = rng.choice(["n", "s", "b"])
        other = rng.choice(["n", "s", "b"])
        aggregate_pool = [
            "count(*)",
            "count(n)",
            "count(DISTINCT n)",
            "count(DISTINCT s)",
            "count(DISTINCT b)",
            "sum(n)",
            "avg(n)",
            "min(n)",
            "max(n)",
            "min(s)",
            "max(s)",
            "max(b)",
        ]
        aggregate = rng.choice(aggregate_pool)
        second = rng.choice(
            ["count(*)", "count(DISTINCT n)", "sum(n)", "avg(n)", "min(n)", "max(n)"]
        )
        style = rng.randrange(4)
        if style == 0:
            projection = f"{column}, {aggregate}"
            alias = ""
        elif style == 1:
            projection = f"{column}, {aggregate}, {second}"
            alias = ""
        elif style == 2:
            projection = f"{column} AS g, {aggregate} AS v"
            alias = "v"
        else:
            projection = f"{aggregate}, {column}"
            alias = ""
        having_choices = [
            "",
            " HAVING count(*) > 1",
            " HAVING sum(n) IS NULL",
            " HAVING count(DISTINCT n) >= 2",
            " HAVING avg(n) > 0",
            " HAVING min(n) < 20",
            " HAVING count(*) > 1 AND sum(n) > 0",
        ]
        if alias:
            having_choices.append(f" HAVING {alias} > 1")
        having = rng.choice(having_choices)
        if style in (0, 1):
            order_field = "2" if style == 1 and second != "count(*)" else column
            order_choices = [
                "",
                f" ORDER BY {column}",
                f" ORDER BY {column} DESC",
                f" ORDER BY {order_field} DESC, 1",
                " ORDER BY count(*) DESC, 1",
                " ORDER BY sum(n) DESC, 1",
            ]
        elif style == 2:
            order_choices = [
                "",
                " ORDER BY g",
                " ORDER BY v DESC, g",
                f" ORDER BY sum(n) DESC, {column}",
            ]
        else:
            order_choices = [
                "",
                f" ORDER BY {column}",
                f" ORDER BY {column} DESC",
                " ORDER BY 1 DESC, 2",
                " ORDER BY count(*) DESC, 2",
            ]
        order = rng.choice(order_choices)
        limit = rng.choice(["", " LIMIT 5", " LIMIT 3 OFFSET 2", " LIMIT 0", " LIMIT 100"])
        return (
            f"SELECT {projection} FROM t{predicate} GROUP BY {column}"
            f"{having}{order}{limit}"
        )
    parts = []
    for _ in range(rng.randrange(1, 3)):
        pool = rng.choice(
            [
                int_predicates(rng),
                text_predicates(rng),
                key_predicates(rng),
                and_predicates(rng),
            ]
        )
        parts.append(rng.choice(pool))
    joiner = " AND " if rng.random() < 0.75 else " OR "
    projection = rng.choice(PROJECTIONS)
    aggregate = projection.startswith(
        ("count", "sum", "avg", "min", "max", "DISTINCT")
    ) or "count(" in projection
    order = (
        ""
        if aggregate and not projection.startswith("DISTINCT")
        else rng.choice(ORDERS)
    )
    limit = rng.choice(LIMITS) if not aggregate else rng.choice(["", " LIMIT 1"])
    sql = f"SELECT {projection} FROM t WHERE {joiner.join(parts)}{order}{limit}"
    if rng.random() < 0.05:
        sql = f"SELECT {projection} FROM t{order}{limit}"
    return sql


def run_seed(seed: int, statements: int, rows: int, dialects=DIALECTS):
    """Compare the fast paths with the row path for one seed."""
    report = {"seed": seed, "rows": rows, "dialects": {}, "failures": []}
    for dialect in dialects:
        # Two builds from the same seed hold identical rows, so one can take
        # the fast paths and the other the plain row path, writes included.
        fast_db, fast_engine = build(seed, rows, dialect)
        row_db, row_engine = build(seed, rows, dialect)
        try:
            fast, _ = variants(fast_engine, fast_db)
            _, row_path = variants(row_engine, row_db)
            rng = random.Random(seed)
            compared = 0
            differences = 0
            errors = 0
            for _ in range(statements):
                sql = make_statement(rng, dialect)
                fast()
                expected = run_statement(fast_engine, sql)
                fast_state = store_state(fast_db)
                row_path()
                actual = run_statement(row_engine, sql)
                row_state = store_state(row_db)
                compared += 1
                write = sql.split()[0].upper() in ("UPDATE", "DELETE")
                errors += expected[0] != "ok"
                # A write that fails on both paths is not agreement: the
                # generated writes are all valid statements.
                if (
                    expected == actual
                    and fast_state == row_state
                    and not (write and expected[0] != "ok")
                ):
                    continue
                differences += 1
                report["failures"].append(
                    {
                        "dialect": dialect,
                        "sql": sql,
                        "write": write,
                        "fast": list(expected),
                        "row_path": list(actual),
                        "state": None if fast_state == row_state else {
                            "fast": fast_state[:5],
                            "row_path": row_state[:5],
                            "fast_rows": len(fast_state),
                            "row_path_rows": len(row_state),
                        },
                    }
                )
            report["dialects"][dialect] = {
                "compared": compared,
                "differences": differences,
                "errors": errors,
            }
        finally:
            fast_db.close()
            row_db.close()
    return report


def run_seeds(seeds, statements, rows, dialects=DIALECTS):
    receipts = []
    for seed in seeds:
        receipts.append(run_seed(seed, statements, rows, dialects))
    failures = [item for receipt in receipts for item in receipt["failures"]]
    compared = sum(
        counts["compared"]
        for receipt in receipts
        for counts in receipt["dialects"].values()
    )
    return {
        "format": "mycelium-sql-path-fuzz@1",
        "seeds": list(seeds),
        "statements_per_seed": statements,
        "rows": rows,
        "dialects": list(dialects),
        "compared": compared,
        "differences": len(failures),
        "failures": failures[:20],
        "seed_reports": receipts,
        "plan_digest": hashlib.sha256(
            json.dumps(
                [receipt["dialects"] for receipt in receipts], sort_keys=True
            ).encode("utf-8")
        ).hexdigest()[:16],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", default="1,2,3")
    parser.add_argument("--statements", type=int, default=300)
    parser.add_argument("--rows", type=int, default=60)
    parser.add_argument("--dialects", default=",".join(DIALECTS))
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out")
    args = parser.parse_args()
    seeds = [int(value) for value in args.seeds.split(",") if value.strip()]
    dialects = tuple(
        value.strip() for value in args.dialects.split(",") if value.strip()
    )
    receipt = run_seeds(seeds, args.statements, args.rows, dialects)
    text = json.dumps(receipt, indent=2, sort_keys=True)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(text + "\n")
    if args.json:
        print(text)
    else:
        print(
            f"mycelium SQL path fuzz: {receipt['compared']} statements, "
            f"{receipt['differences']} differences"
        )
        for failure in receipt["failures"]:
            print(f"  {failure['dialect']}: {failure['sql']}")
            print(f"    fast: {failure['fast']}")
            print(f"    row : {failure['row_path']}")
    return 1 if receipt["differences"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
