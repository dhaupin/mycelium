"""T470/T472: SQL support claims in docs/SQL*.md match the code and engine."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.dialect import MYSQL, POSTGRES, SQLITE
from mycelium_ext.adapters.sql.executor import Engine, SQLError
from mycelium_ext.adapters.sql.parser import SQLSyntaxError

ROOT = Path(__file__).resolve().parents[1]
SQL_DOC = (ROOT / "docs" / "SQL.md").read_text(encoding="utf-8")
GRAMMAR_DOC = (ROOT / "docs" / "SQL_GRAMMAR.md").read_text(encoding="utf-8")
FUNCTIONS_DOC = (ROOT / "docs" / "SQL_FUNCTIONS.md").read_text(encoding="utf-8")
DIALECTS_DOC = (ROOT / "docs" / "SQL_DIALECTS.md").read_text(encoding="utf-8")
SQLITE_DOC = (ROOT / "docs" / "SQL_SQLITE.md").read_text(encoding="utf-8")
PLANNER_DOC = (ROOT / "docs" / "SQL_PLANNER.md").read_text(encoding="utf-8")
SERVING_DOC = (ROOT / "docs" / "SQL_SERVING.md").read_text(encoding="utf-8")
CORPUS_DOC = (ROOT / "docs" / "SQL_CORPUS.md").read_text(encoding="utf-8")
ERRORS_DOC = (ROOT / "docs" / "SQL_ERRORS.md").read_text(encoding="utf-8")
DIALECTS = {"postgres": POSTGRES, "mysql": MYSQL, "sqlite": SQLITE}
SHAPES = (
    "{n}()",
    "{n}(1)",
    "{n}(1, 2)",
    "{n}('a', 'b')",
    "{n}(1, 2, 3)",
    "{n}('a', 'b', 'c')",
)
UNTYPED_FUNCTION = {"42883"}


@pytest.fixture()
def engines(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "docs.npz",
        dim=3,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put("a", [1, 0, 0], {"tenant": "t1", "x": 1, "title": "alpha"})
    db.put("b", [0, 1, 0], {"tenant": "t2", "x": None, "title": "beta"})
    catalog = Catalog.from_store(db)
    try:
        yield {
            name: Engine(db, catalog, dialect=name) for name in DIALECTS
        }
    finally:
        db.close()


def _answer(engine: Engine, sql: str) -> tuple[str, object]:
    try:
        result = engine.execute(sql)
        return "ok", result
    except SQLError as error:
        return error.code or "error", str(error)
    except SQLSyntaxError as error:
        return error.code or "syntax", str(error)


def _function_name(engine: Engine, name: str) -> str:
    codes = set()
    for shape in SHAPES:
        code, _ = _answer(engine, "SELECT " + shape.format(n=name))
        if code == "ok":
            return "ok"
        codes.add(code)
    if codes == UNTYPED_FUNCTION:
        return "42883"
    return ",".join(sorted(codes))


def _names(text: str) -> set[str]:
    return set(re.findall(r"`([a-z][a-z0-9_]*)`", text))


def test_documented_function_allowlists_match_code():
    documented = {
        "PostgreSQL": POSTGRES.functions,
        "MySQL": MYSQL.functions,
        "SQLite": SQLITE.functions,
    }
    for name, expected in documented.items():
        match = re.search(
            rf"^- {name}: (.*)$", FUNCTIONS_DOC, re.M
        )
        assert match, name
        assert _names(match.group(1)) == set(expected), name


def test_documented_scalar_functions_exist_and_run(engines):
    block = FUNCTIONS_DOC.split("- Scalar functions:", 1)[1].split(
        "`GREATEST`", 1
    )[0]
    common = _names(block.split("PostgreSQL/MySQL add", 1)[0])
    shared_part = block.split("PostgreSQL/MySQL add", 1)[1].split(
        "PostgreSQL adds", 1
    )[0]
    shared = {"char_length", "greatest", "least"}
    assert shared <= _names(shared_part)
    pg_extra = _names(
        block.split("PostgreSQL adds", 1)[1].split("; MySQL adds", 1)[0]
    )
    mysql_extra = _names(
        block.split("; MySQL adds", 1)[1].split("; SQLite adds", 1)[0]
    )
    sqlite_extra = _names(
        block.split("; SQLite adds", 1)[1].split("`length` counts", 1)[0]
    )
    assert common and pg_extra and mysql_extra and sqlite_extra
    assert {"strpos", "instr", "if"} <= _names(shared_part)

    documented = {
        "postgres": common | shared | {"strpos"} | pg_extra,
        "mysql": common | shared | {"instr", "if"} | mysql_extra,
        "sqlite": common | sqlite_extra,
    }
    for dialect, names in documented.items():
        engine = engines[dialect]
        allowed = DIALECTS[dialect].functions
        missing = sorted(name for name in names if name not in allowed)
        assert missing == [], f"{dialect} docs name allowlisted-missing functions: {missing}"
        undefined = sorted(
            name for name in names if _function_name(engine, name) == "42883"
        )
        assert undefined == [], f"{dialect} docs name undefined functions: {undefined}"


def test_documented_sqlite_json_functions_exist_and_run(engines):
    match = re.search(
        r"SQLite JSON1 `->` and `->>` operators plus (.*?)\.\n", FUNCTIONS_DOC, re.S
    )
    assert match
    names = _names(match.group(1))
    assert names == {
        "json_extract",
        "json_type",
        "json_valid",
        "json_array_length",
        "json_quote",
        "json_object",
        "json_array",
        "json_group_array",
        "json_group_object",
    }
    assert names <= SQLITE.functions
    for name in sorted(names):
        assert _function_name(engines["sqlite"], name) != "42883", name


def test_documented_sql_claims_match_the_engine(engines):
    claims = [
        (
            "aggregate FILTER",
            {
                "postgres": "SELECT count(*) FILTER (WHERE x = 1) FROM documents",
                "mysql": "SELECT count(*) FILTER (WHERE x = 1) FROM documents",
                "sqlite": "SELECT count(*) FILTER (WHERE x = 1) FROM documents",
            },
            {"postgres": "ok", "mysql": "42601", "sqlite": "ok"},
        ),
        (
            "GROUPING SETS",
            {
                d: "SELECT tenant, count(*) FROM documents GROUP BY GROUPING SETS ((tenant), ())"
                for d in DIALECTS
            },
            {"postgres": "ok", "mysql": "42601", "sqlite": "42601"},
        ),
        (
            "ROLLUP construct",
            {
                d: "SELECT tenant, count(*) FROM documents GROUP BY ROLLUP (tenant)"
                for d in DIALECTS
            },
            {"postgres": "ok", "mysql": "42601", "sqlite": "42601"},
        ),
        (
            "CUBE construct",
            {
                d: "SELECT tenant, count(*) FROM documents GROUP BY CUBE (tenant)"
                for d in DIALECTS
            },
            {"postgres": "ok", "mysql": "42601", "sqlite": "42601"},
        ),
        (
            "GROUPING()",
            {
                d: "SELECT GROUPING(tenant) FROM documents GROUP BY tenant"
                for d in DIALECTS
            },
            {"postgres": "ok", "mysql": "42601", "sqlite": "42601"},
        ),
        (
            "WITH ROLLUP",
            {
                d: "SELECT tenant, count(*) FROM documents GROUP BY tenant WITH ROLLUP"
                for d in DIALECTS
            },
            {"postgres": "42601", "mysql": "ok", "sqlite": "42601"},
        ),
        (
            "locking variants",
            {
                "postgres": "SELECT id FROM documents FOR NO KEY UPDATE",
                "mysql": "SELECT id FROM documents FOR NO KEY UPDATE",
                "sqlite": "SELECT id FROM documents FOR UPDATE",
            },
            {"postgres": "ok", "mysql": "42601", "sqlite": "42601"},
        ),
        (
            "locking OF",
            {
                "postgres": "SELECT id FROM documents FOR UPDATE OF documents",
                "mysql": "SELECT id FROM documents FOR UPDATE OF documents",
                "sqlite": "SELECT id FROM documents FOR UPDATE",
            },
            {"postgres": "ok", "mysql": "42601", "sqlite": "42601"},
        ),
        (
            "locking on set operation",
            {
                d: "SELECT id FROM documents UNION SELECT id FROM documents FOR UPDATE"
                for d in DIALECTS
            },
            {"postgres": "0A000", "mysql": "0A000", "sqlite": "42601"},
        ),
        (
            "NULLS FIRST",
            {
                d: "SELECT id FROM documents ORDER BY x NULLS FIRST"
                for d in DIALECTS
            },
            {"postgres": "ok", "mysql": "42601", "sqlite": "ok"},
        ),
        (
            "FETCH FIRST",
            {
                d: "SELECT id FROM documents ORDER BY id FETCH FIRST 1 ROW ONLY"
                for d in DIALECTS
            },
            {"postgres": "ok", "mysql": "42601", "sqlite": "42601"},
        ),
        (
            "FETCH WITH TIES",
            {
                d: "SELECT id FROM documents ORDER BY id FETCH FIRST 1 ROW WITH TIES"
                for d in DIALECTS
            },
            {"postgres": "0A000", "mysql": "42601", "sqlite": "42601"},
        ),
        (
            "LIMIT ALL",
            {
                d: "SELECT id FROM documents ORDER BY id LIMIT ALL"
                for d in DIALECTS
            },
            {"postgres": "ok", "mysql": "42601", "sqlite": "42601"},
        ),
        (
            "WITHIN GROUP",
            {
                d: "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY x) FROM documents"
                for d in DIALECTS
            },
            {"postgres": "ok", "mysql": "42601", "sqlite": "42601"},
        ),
        (
            "IS DISTINCT FROM",
            {
                d: "SELECT 1 IS DISTINCT FROM 2" for d in DIALECTS
            },
            {"postgres": "ok", "mysql": "42601", "sqlite": "ok"},
        ),
        (
            "MySQL null-safe equality",
            {
                d: "SELECT 1 <=> 2" for d in DIALECTS
            },
            {"postgres": "42601", "mysql": "ok", "sqlite": "42601"},
        ),
        (
            "GLOB",
            {
                d: "SELECT id FROM documents WHERE id GLOB 'a*'"
                for d in DIALECTS
            },
            {"postgres": "42601", "mysql": "42601", "sqlite": "ok"},
        ),
        (
            "LATERAL",
            {
                d: "SELECT * FROM documents d CROSS JOIN LATERAL (SELECT d.id) s(x)"
                for d in DIALECTS
            },
            {"postgres": "ok", "mysql": "ok", "sqlite": "42601"},
        ),
        (
            "row subquery",
            {
                d: "SELECT id FROM documents WHERE (tenant, x) = (SELECT 't1', 1)"
                for d in DIALECTS
            },
            {"postgres": "ok", "mysql": "42601", "sqlite": "42601"},
        ),
        (
            "JSON_TABLE",
            {
                d: "SELECT * FROM JSON_TABLE('[1,2]', '$[*]' COLUMNS (v INT PATH '$')) jt"
                for d in DIALECTS
            },
            {"postgres": "42601", "mysql": "ok", "sqlite": "42601"},
        ),
        (
            "table function generate_series",
            {
                d: "SELECT * FROM generate_series(1, 2)" for d in DIALECTS
            },
            {"postgres": "ok", "mysql": "42601", "sqlite": "42601"},
        ),
        (
            "VALUES ROW spelling",
            {
                d: "VALUES ROW(1, 'a')" for d in DIALECTS
            },
            {"postgres": "42601", "mysql": "ok", "sqlite": "42601"},
        ),
        (
            "VALUES bare spelling",
            {
                d: "VALUES (1, 'a')" for d in DIALECTS
            },
            {"postgres": "ok", "mysql": "42601", "sqlite": "ok"},
        ),
        (
            "NATURAL JOIN",
            {
                d: "SELECT * FROM documents NATURAL JOIN documents d2"
                for d in DIALECTS
            },
            {"postgres": "42601", "mysql": "42601", "sqlite": "42601"},
        ),
        (
            "MATCH AGAINST full text",
            {
                d: "SELECT id FROM documents WHERE MATCH(x) AGAINST ('a')"
                for d in DIALECTS
            },
            {"postgres": "42601", "mysql": "42601", "sqlite": "42601"},
        ),
    ]
    for name, sql_by_dialect, expected in claims:
        for dialect, sql in sql_by_dialect.items():
            code, detail = _answer(engines[dialect], sql)
            assert code == expected[dialect], (name, dialect, code, detail)

    greatest = {
        dialect: _answer(engines[dialect], "SELECT GREATEST(1, NULL, 3)")
        for dialect in DIALECTS
    }
    assert greatest["postgres"][0] == "ok"
    assert greatest["postgres"][1].rows == ((3,),)
    assert greatest["mysql"][0] == "ok"
    assert greatest["mysql"][1].rows == ((None,),)
    assert greatest["sqlite"][0] == "42883"


def test_documented_returning_upsert_truncate_and_triggers(engines):
    pg, mysql, sqlite = (engines[d] for d in ("postgres", "mysql", "sqlite"))
    for dialect, engine, key in (
        ("postgres", pg, "ret-pg"),
        ("sqlite", sqlite, "ret-sqlite"),
    ):
        code, detail = _answer(
            engine,
            "INSERT INTO documents (id, embedding, tenant) "
            f"VALUES ('{key}', '[0,0,1]', 't3') RETURNING id",
        )
        assert code == "ok", (dialect, code, detail)
    code, _ = _answer(
        mysql,
        "INSERT INTO documents (id, embedding, tenant) "
        "VALUES ('ret-mysql', '[0,0,1]', 't3') RETURNING id",
    )
    assert code == "42601"

    for dialect, engine, key in (
        ("postgres", pg, "upsert-pg"),
        ("sqlite", sqlite, "upsert-sqlite"),
    ):
        code, detail = _answer(
            engine,
            "INSERT INTO documents (id, embedding, tenant) "
            f"VALUES ('{key}', '[0,0,1]', 't3') ON CONFLICT (id) DO NOTHING",
        )
        assert code == "ok", (dialect, code, detail)
    code, _ = _answer(
        mysql,
        "INSERT INTO documents (id, embedding, tenant) "
        "VALUES ('upsert-mysql', '[0,0,1]', 't3') ON CONFLICT (id) DO NOTHING",
    )
    assert code == "42601"

    for dialect, engine, table in (
        ("postgres", pg, "trunc_pg"),
        ("mysql", mysql, "trunc_mysql"),
    ):
        code, detail = _answer(
            engine, f"CREATE TABLE {table} (id TEXT PRIMARY KEY)"
        )
        assert code == "ok", (dialect, code, detail)
        code, detail = _answer(engine, f"TRUNCATE TABLE {table}")
        assert code == "ok", (dialect, code, detail)
    code, _ = _answer(sqlite, "TRUNCATE TABLE documents")
    assert code == "42601"

    trigger = (
        "CREATE TRIGGER tr_after AFTER INSERT ON documents "
        "BEGIN SELECT 1; END"
    )
    assert _answer(sqlite, trigger)[0] == "ok"
    for dialect, engine in (("postgres", pg), ("mysql", mysql)):
        assert _answer(engine, trigger)[0] == "42601", dialect
    for dialect, engine in (("postgres", pg), ("mysql", mysql), ("sqlite", sqlite)):
        code, _ = _answer(
            engine,
            "CREATE TRIGGER tr_instead INSTEAD OF INSERT ON documents "
            "BEGIN SELECT 1; END",
        )
        assert code == "42601", dialect
        code, _ = _answer(
            engine,
            "CREATE TRIGGER tr_of AFTER UPDATE OF x ON documents "
            "BEGIN SELECT 1; END",
        )
        assert code == "42601", dialect


def test_unsupported_manifests_keep_sql_markers_real(engines):
    probes = {
        ("postgres", "fetch-with-ties"): (
            "SELECT id FROM documents ORDER BY id FETCH FIRST 1 ROW WITH TIES",
            "0A000",
        ),
        ("postgres", "temp-table-in-transaction"): (
            "CREATE TEMPORARY TABLE temp_docs (id TEXT PRIMARY KEY)",
            "0A000",
        ),
        ("mysql", "grouping-sets"): (
            "SELECT tenant, count(*) FROM documents GROUP BY GROUPING SETS ((tenant), ())",
            "42601",
        ),
        ("mysql", "locking-clause-variants"): (
            "SELECT id FROM documents FOR KEY SHARE",
            "42601",
        ),
        ("mysql", "standard-paging"): (
            "SELECT id FROM documents LIMIT ALL",
            "42601",
        ),
        ("mysql", "within-group"): (
            "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY x) FROM documents",
            "42601",
        ),
        ("mysql", "row-values"): (
            "SELECT id FROM documents WHERE (tenant, x) = (SELECT 't1', 1)",
            "42601",
        ),
        ("mysql", "full-text-index"): (
            "SELECT id FROM documents WHERE MATCH(x) AGAINST ('a')",
            "42601",
        ),
        ("sqlite", "grouping-sets"): (
            "SELECT tenant, count(*) FROM documents GROUP BY GROUPING SETS ((tenant), ())",
            "42601",
        ),
        ("sqlite", "locking-clause"): (
            "SELECT id FROM documents FOR UPDATE",
            "42601",
        ),
        ("sqlite", "standard-paging"): (
            "SELECT id FROM documents FETCH FIRST 1 ROW ONLY",
            "42601",
        ),
        ("sqlite", "within-group"): (
            "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY x) FROM documents",
            "42601",
        ),
        ("sqlite", "row-values"): (
            "SELECT id FROM documents WHERE (tenant, x) = (SELECT 't1', 1)",
            "42601",
        ),
    }
    manifests = {}
    for dialect in DIALECTS:
        path = ROOT / "sql" / "corpus" / dialect / "unsupported.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        manifests[dialect] = {feature["id"] for feature in data["features"]}
    for (dialect, marker), (sql, expected) in probes.items():
        assert marker in manifests[dialect], f"missing {marker} marker for {dialect}"
        engine = engines[dialect]
        if marker == "temp-table-in-transaction":
            assert _answer(engine, "BEGIN")[0] == "ok"
            try:
                code, detail = _answer(engine, sql)
            finally:
                _answer(engine, "ROLLBACK")
        else:
            code, detail = _answer(engine, sql)
        assert code == expected, (dialect, marker, code, detail)


def test_sql_doc_marks_filter_and_locking_codes_correctly():
    assert "aggregate `FILTER (WHERE ...)` in PostgreSQL and SQLite" in FUNCTIONS_DOC
    assert "MySQL\n  rejects `FILTER` with `42601`" in FUNCTIONS_DOC
    assert "A locking clause on a set operation is refused in every dialect (`0A000` in PostgreSQL and MySQL" in GRAMMAR_DOC
