"""Run a committed SQL dialect corpus against the SQL engine.

    python -m experiments.sql_corpus
    python -m experiments.sql_corpus --dialect mysql
    python -m experiments.sql_corpus --json

The corpora are data in ``sql/corpus/<dialect>/corpus.json``. Every case starts
from the same deterministic fixture, so a DML case can assert its own read-back
without leaking state into the next case. An optional ``extra_tables`` block
adds read-only collections for cross-table joins. A step may use
``{extra:<name>}`` to substitute that collection's temporary file path.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import tempfile
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.dialect import DIALECTS
from mycelium_ext.adapters.sql.executor import Engine, SQLError
from mycelium_ext.adapters.sql.parser import SQLSyntaxError

ROOT = Path(__file__).resolve().parents[1]
CORPUS_PATHS = {
    "postgres": ROOT / "sql/corpus/postgres/corpus.json",
    "mysql": ROOT / "sql/corpus/mysql/corpus.json",
    "sqlite": ROOT / "sql/corpus/sqlite/corpus.json",
}
RECEIPT_PATHS = {
    "postgres": ROOT / "labs/data/sql_corpus_receipt.json",
    "mysql": ROOT / "labs/data/sql_corpus_mysql_receipt.json",
    "sqlite": ROOT / "labs/data/sql_corpus_sqlite_receipt.json",
}
PLANNED_DIALECTS: set[str] = set()
CORPUS_PATH = CORPUS_PATHS["postgres"]

# A corpus case is `semantics` unless it says otherwise: every engine lane must
# answer it identically. An `execution` case pins a plan or scan shape that
# another engine is allowed to choose differently.
CORPUS_LANES = frozenset({"semantics", "execution"})
RECEIPT_PATH = RECEIPT_PATHS["postgres"]
FORMAT = "mycelium-sql-corpus@1"


class CorpusError(AssertionError):
    """Raised when a corpus case does not match its golden result."""


def _finite(value) -> None:
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("corpus numbers must be finite")
    if isinstance(value, dict):
        for item in value.values():
            _finite(item)
    elif isinstance(value, list):
        for item in value:
            _finite(item)


def _lane_counts(cases: list) -> dict:
    counts = {"semantics": 0, "execution": 0}
    for case in cases:
        counts[case.get("lane", "semantics")] += 1
    return counts


def load_corpus(
    path: Path = CORPUS_PATH,
    dialect: str | None = None,
    *,
    allow_planned: bool = False,
) -> dict:
    corpus = json.loads(path.read_text(encoding="utf-8"))
    _finite(corpus)
    if corpus.get("version") != 1:
        raise ValueError("unsupported SQL corpus version")
    name = corpus.get("dialect")
    if name not in DIALECTS and not (allow_planned and name in PLANNED_DIALECTS):
        raise ValueError(f"SQL corpus dialect must be one of {sorted(DIALECTS)}")
    if dialect is not None and name != dialect:
        raise ValueError(f"SQL corpus dialect is {name!r}, not {dialect!r}")
    dim = corpus.get("dim")
    if not isinstance(dim, int) or dim <= 0:
        raise ValueError("SQL corpus dim must be a positive integer")
    rows = corpus.get("rows")
    if not isinstance(rows, list) or not rows:
        raise ValueError("SQL corpus rows must be a non-empty list")
    keys = set()
    for row in rows:
        key = row.get("key")
        vector = row.get("vector")
        payload = row.get("payload")
        if not isinstance(key, str) or not key:
            raise ValueError("corpus row keys must be non-empty strings")
        if key in keys:
            raise ValueError(f"duplicate corpus row key: {key}")
        keys.add(key)
        if not isinstance(vector, list) or len(vector) != dim:
            raise ValueError(f"corpus row {key} must have {dim} dimensions")
        if not isinstance(payload, dict):
            raise ValueError(f"corpus row {key} payload must be an object")
    extra_tables = corpus.get("extra_tables", [])
    if not isinstance(extra_tables, list):
        raise ValueError("SQL corpus extra_tables must be a list")
    table_names = {corpus["table"].lower()}
    for spec in extra_tables:
        if not isinstance(spec, dict):
            raise ValueError("SQL corpus extra_tables entries must be objects")
        name = spec.get("table")
        if not isinstance(name, str) or not name:
            raise ValueError("SQL corpus extra table needs a name")
        if name.lower() in table_names:
            raise ValueError(f"duplicate SQL corpus table: {name}")
        table_names.add(name.lower())
        extra_dim = spec.get("dim")
        if not isinstance(extra_dim, int) or extra_dim <= 0:
            raise ValueError(f"SQL corpus table {name} dim must be positive")
        key = spec.get("key")
        vector = spec.get("vector")
        if not isinstance(key, str) or not key:
            raise ValueError(f"SQL corpus table {name} needs a key")
        if not isinstance(vector, str) or not vector:
            raise ValueError(f"SQL corpus table {name} needs a vector")
        rows = spec.get("rows")
        if not isinstance(rows, list) or not rows:
            raise ValueError(f"SQL corpus table {name} needs rows")
        keys = set()
        for row in rows:
            row_key = row.get("key")
            row_vector = row.get("vector")
            payload = row.get("payload")
            if not isinstance(row_key, str) or not row_key:
                raise ValueError(f"SQL corpus table {name} row keys must be strings")
            if row_key in keys:
                raise ValueError(f"duplicate SQL corpus row key: {name}.{row_key}")
            keys.add(row_key)
            if not isinstance(row_vector, list) or len(row_vector) != extra_dim:
                raise ValueError(
                    f"SQL corpus row {name}.{row_key} must have {extra_dim} dimensions"
                )
            if not isinstance(payload, dict):
                raise ValueError(
                    f"SQL corpus row {name}.{row_key} payload must be an object"
                )

    cases = corpus.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("SQL corpus cases must be a non-empty list")
    ids = set()
    for case in cases:
        case_id = case.get("id")
        if not isinstance(case_id, str) or not case_id:
            raise ValueError("corpus case ids must be non-empty strings")
        if case_id in ids:
            raise ValueError(f"duplicate corpus case id: {case_id}")
        ids.add(case_id)
        steps = case.get("steps")
        if not isinstance(steps, list) or not steps:
            raise ValueError(f"corpus case {case_id} needs at least one step")
        if "empty" in case and not isinstance(case["empty"], bool):
            raise ValueError(f"corpus case {case_id} empty must be a boolean")
        lane = case.get("lane", "semantics")
        if lane not in CORPUS_LANES:
            raise ValueError(
                f"corpus case {case_id} lane must be one of {sorted(CORPUS_LANES)}"
            )
        for step in steps:
            if not isinstance(step, dict):
                raise ValueError(f"corpus case {case_id} steps must be objects")
            if not isinstance(step.get("sql"), str) or not step["sql"].strip():
                raise ValueError(f"corpus case {case_id} has an empty SQL step")
            has_expect = "expect" in step
            has_error = "error" in step
            if has_expect == has_error:
                raise ValueError(
                    f"corpus case {case_id} step needs exactly one of expect/error"
                )
            if has_error:
                error = step["error"]
                if not isinstance(error, dict) or "kind" not in error:
                    raise ValueError(f"corpus case {case_id} error needs a kind")
            if has_expect:
                expect = step["expect"]
                if not isinstance(expect, dict):
                    raise ValueError(f"corpus case {case_id} expect must be an object")
                columns = expect.get("columns")
                expected_rows = expect.get("rows")
                if columns is not None:
                    if not isinstance(columns, list) or not all(
                        isinstance(name, str) for name in columns
                    ):
                        raise ValueError(f"corpus case {case_id} columns are invalid")
                    if expected_rows is not None and any(
                        len(row) != len(columns) for row in expected_rows
                    ):
                        raise ValueError(
                            f"corpus case {case_id} row width disagrees with columns"
                        )
                if expected_rows is not None and not isinstance(expected_rows, list):
                    raise ValueError(f"corpus case {case_id} rows must be a list")
    return corpus


def _plain(value):
    if isinstance(value, tuple):
        return [_plain(item) for item in value]
    if isinstance(value, list):
        return [_plain(item) for item in value]
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if hasattr(value, "item") and not isinstance(value, (str, bytes)):
        try:
            return value.item()
        except (TypeError, ValueError):
            pass
    return value


def _same(actual, expected, path: str) -> None:
    if isinstance(expected, float):
        if not isinstance(actual, (int, float)) or isinstance(actual, bool):
            raise CorpusError(f"{path}: expected {expected!r}, got {actual!r}")
        if abs(float(actual) - expected) > 1e-9:
            raise CorpusError(f"{path}: expected {expected!r}, got {actual!r}")
        return
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            raise CorpusError(f"{path}: expected an object, got {actual!r}")
        for key, value in expected.items():
            if key not in actual:
                raise CorpusError(f"{path}: missing key {key!r}")
            _same(actual[key], value, f"{path}.{key}")
        return
    if isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) != len(expected):
            raise CorpusError(f"{path}: expected {expected!r}, got {actual!r}")
        for index, value in enumerate(expected):
            _same(actual[index], value, f"{path}[{index}]")
        return
    if actual != expected:
        raise CorpusError(f"{path}: expected {expected!r}, got {actual!r}")


def _run_step(engine: Engine, case_id: str, step: dict, paths=None) -> dict:
    sql = step["sql"]
    for name, path in (paths or {}).items():
        sql = sql.replace(f"{{extra:{name}}}", str(path))
    try:
        result = engine.execute(
            sql,
            step.get("params"),
            step.get("max_rows"),
        )
    except (SQLError, SQLSyntaxError) as error:
        expected = step.get("error")
        if expected is None:
            raise CorpusError(
                f"{case_id}: unexpected {type(error).__name__}: {error}"
            ) from error
        actual_kind = type(error).__name__
        if expected.get("kind") != actual_kind:
            raise CorpusError(
                f"{case_id}: expected {expected['kind']}, got {actual_kind}: {error}"
            ) from error
        code = getattr(error, "code", None)
        if expected.get("code") is not None and expected["code"] != code:
            raise CorpusError(
                f"{case_id}: expected SQLSTATE {expected['code']}, got {code}: {error}"
            ) from error
        message = expected.get("message")
        if message is not None and message.lower() not in str(error).lower():
            raise CorpusError(
                f"{case_id}: expected message containing {message!r}, got {error!r}"
            ) from error
        return {"sql": sql, "ok": True, "error": {"kind": actual_kind, "code": code}}

    expected = step.get("expect")
    if expected is None:
        raise CorpusError(f"{case_id}: step returned without an expected error")
    if "tag" in expected and result.tag != expected["tag"]:
        raise CorpusError(
            f"{case_id}: expected tag {expected['tag']!r}, got {result.tag!r}"
        )
    actual_columns = [column.name for column in result.columns]
    if "columns" in expected and actual_columns != expected["columns"]:
        raise CorpusError(
            f"{case_id}: expected columns {expected['columns']!r}, "
            f"got {actual_columns!r}"
        )
    actual_rows = _plain(result.rows)
    if "rows" in expected:
        _same(actual_rows, expected["rows"], f"{case_id}.rows")
    if "plan" in expected:
        if len(actual_rows) != 1 or not isinstance(actual_rows[0][0], str):
            raise CorpusError(f"{case_id}: EXPLAIN did not return one JSON row")
        try:
            plan = json.loads(actual_rows[0][0])
        except json.JSONDecodeError as error:
            raise CorpusError(f"{case_id}: invalid EXPLAIN JSON: {error}") from error
        _same(plan, expected["plan"], f"{case_id}.plan")
    return {"sql": sql, "ok": True, "tag": result.tag, "rows": len(actual_rows)}


def run_case(corpus: dict, case: dict, workdir: Path) -> dict:
    path = workdir / f"{case['id']}.npz"
    db = MyceliumDB.open(
        path,
        dim=corpus["dim"],
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    extra_dbs = []
    extra_paths = {}
    try:
        if not case.get("empty"):
            for row in corpus["rows"]:
                db.put(row["key"], row["vector"], row["payload"])
        catalog = Catalog.from_store(
            db, table=corpus["table"], key=corpus["key"], vector=corpus["vector"]
        )
        for spec in corpus.get("extra_tables", []):
            extra_path = workdir / f"{case['id']}.{spec['table']}.npz"
            extra_paths[spec["table"]] = extra_path
            extra_db = MyceliumDB.open(
                extra_path,
                dim=spec["dim"],
                compact=False,
                auto_flush=False,
                log=False,
                fsync=False,
            )
            try:
                for row in spec["rows"]:
                    extra_db.put(row["key"], row["vector"], row["payload"])
                extra_db.flush()
            finally:
                extra_db.close()
            extra_db = MyceliumDB.open(extra_path, readonly=True)
            extra_dbs.append(extra_db)
            extra_catalog = Catalog.from_store(
                extra_db,
                table=spec["table"],
                key=spec["key"],
                vector=spec["vector"],
            )
            catalog.add(replace(extra_catalog.table(spec["table"]), db=extra_db))
        engine = Engine(db, catalog, dialect=corpus["dialect"])
        try:
            steps = [
                _run_step(engine, case["id"], step, extra_paths)
                for step in case["steps"]
            ]
        finally:
            engine.close_transaction()
        return {"id": case["id"], "ok": True, "steps": steps}
    except Exception as error:
        return {"id": case["id"], "ok": False, "error": str(error)}
    finally:
        for extra_db in extra_dbs:
            extra_db.close()
        db.close()


def run_corpus(
    corpus_path: Path = CORPUS_PATH,
    *,
    write: bool = False,
    receipt_path: Path | None = None,
    dialect: str | None = None,
) -> dict:
    corpus = load_corpus(corpus_path, dialect, allow_planned=True)
    if corpus["dialect"] in PLANNED_DIALECTS:
        raise ValueError(
            f"SQL dialect {corpus['dialect']!r} is planned but not implemented"
        )
    if receipt_path is None:
        receipt_path = RECEIPT_PATHS[corpus["dialect"]]
    results = []
    with tempfile.TemporaryDirectory(prefix="mycelium-sql-corpus-") as temp:
        workdir = Path(temp)
        for case in corpus["cases"]:
            results.append(run_case(corpus, case, workdir))
    failures = [result for result in results if not result["ok"]]
    receipt = {
        "format": FORMAT,
        "dialect": corpus["dialect"],
        "corpus": (
            str(corpus_path.relative_to(ROOT))
            if corpus_path.is_relative_to(ROOT)
            else str(corpus_path)
        ),
        "corpus_sha256": hashlib.sha256(corpus_path.read_bytes()).hexdigest(),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "lanes": _lane_counts(corpus["cases"]),
        "cases": {
            "total": len(results),
            "passed": len(results) - len(failures),
            "failed": len(failures),
        },
        "failures": failures,
        "results": results,
    }
    if write:
        receipt_path.parent.mkdir(parents=True, exist_ok=True)
        receipt_path.write_text(
            json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    return receipt


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dialect",
        choices=sorted(CORPUS_PATHS),
        help="committed corpus to run (default: postgres)",
    )
    parser.add_argument("--corpus", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--no-write", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    dialect = args.dialect or ("postgres" if args.corpus is None else None)
    corpus_path = args.corpus or CORPUS_PATHS[dialect]
    try:
        receipt = run_corpus(
            corpus_path,
            write=not args.no_write,
            receipt_path=args.out,
            dialect=dialect,
        )
    except ValueError as error:
        print(f"error: {error}")
        return 2
    if args.json:
        print(json.dumps(receipt, indent=2, sort_keys=True))
    else:
        counts = receipt["cases"]
        print(
            f"{receipt['dialect']} corpus: {counts['passed']}/{counts['total']} "
            f"passed, {counts['failed']} failed"
        )
        for failure in receipt["failures"]:
            print(f"FAIL {failure['id']}: {failure['error']}")
    return 0 if not receipt["failures"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
