"""Ratchet on dialect checks and coverage of the rules they became.

A semantic decision written as ``self.dialect.name == ...`` inside the executor
is copied verbatim when a second execution lane appears, and then the two copies
drift. The fix is to make the decision a ``Dialect`` field the lane reads, and to
keep the number of remaining branches from growing.

The counts below are exact, not upper bounds. Converting another site must lower
them; adding a site must raise them on purpose, with a reason in the diff.
"""

import re
from pathlib import Path

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.dialect import MYSQL, POSTGRES, SQLITE
from mycelium_ext.adapters.sql.executor import Engine, SQLError

ROOT = Path(__file__).resolve().parent.parent
EXECUTOR = ROOT / "mycelium_ext" / "adapters" / "sql" / "executor.py"
PARSER = ROOT / "mycelium_ext" / "adapters" / "sql" / "parser.py"

# T405 lowered the executor from 40 to 33.
EXECUTOR_DIALECT_SITES = 33
# T417 added one: the PostgreSQL INTERVAL literal is grammar only in that
# dialect, and MySQL must keep rejecting it.
# T462 added one: the multiple-column assignment message names the dialect; the
# decision itself is the `row_assignment` field. T464 added two the same way
# (`LIMIT ALL` and `FETCH`), both gated by `limit_all`/`fetch_clause`.
# T465 adds one the same way: the `WITHIN GROUP` rejection is gated by
# `within_group`, and the message names the dialect.
PARSER_DIALECT_SITES = 52


def _count(path: Path) -> int:
    return len(re.findall(r"dialect\.name", path.read_text(encoding="utf-8")))


def test_the_executor_does_not_grow_new_dialect_branches():
    assert _count(EXECUTOR) == EXECUTOR_DIALECT_SITES


def test_the_parser_branch_budget_is_recorded():
    assert _count(PARSER) == PARSER_DIALECT_SITES


@pytest.mark.parametrize(
    "field, expected",
    [
        ("length_counts_bytes", {"postgres": False, "mysql": True, "sqlite": False}),
        ("greatest_nulls", {"postgres": "ignore", "mysql": "propagate", "sqlite": "ignore"}),
        (
            "ceil_floor_returns_integer",
            {"postgres": False, "mysql": True, "sqlite": False},
        ),
        ("concat_nulls_propagate", {"postgres": False, "mysql": True, "sqlite": False}),
        ("pipe_operator", {"postgres": "concat", "mysql": "or", "sqlite": "concat"}),
        ("pipe_requires_text", {"postgres": True, "mysql": False, "sqlite": False}),
        ("select_srf", {"postgres": True, "mysql": False, "sqlite": False}),
        ("rows_from", {"postgres": True, "mysql": False, "sqlite": False}),
    ],
)
def test_every_dialect_declares_the_semantic_fields(field, expected):
    for name, dialect in (("postgres", POSTGRES), ("mysql", MYSQL), ("sqlite", SQLITE)):
        assert getattr(dialect, field) == expected[name], name


@pytest.fixture()
def engines(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "census.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put("a", [1, 0, 0, 0], {"tenant": "t1"})
    catalog = Catalog.from_store(db)
    made = {name: Engine(db, catalog, dialect=name) for name in ("postgres", "mysql")}
    try:
        yield made
    finally:
        db.close()


def test_length_counts_bytes_only_in_mysql(engines):
    # Five characters, six UTF-8 bytes.
    assert engines["postgres"].execute("SELECT LENGTH('héllo')").rows == ((5,),)
    assert engines["mysql"].execute("SELECT LENGTH('héllo')").rows == ((6,),)


def test_mysql_rounds_ceil_and_floor_to_integers(engines):
    postgres_ceil = engines["postgres"].execute("SELECT CEIL(1.2)").rows[0][0]
    mysql_ceil = engines["mysql"].execute("SELECT CEIL(1.2)").rows[0][0]
    assert isinstance(postgres_ceil, float) and postgres_ceil == 2.0
    assert isinstance(mysql_ceil, int) and mysql_ceil == 2
    assert isinstance(engines["mysql"].execute("SELECT FLOOR(1.8)").rows[0][0], int)


def test_concat_null_rule_follows_the_dialect(engines):
    assert engines["postgres"].execute("SELECT CONCAT('a', NULL)").rows == (("a",),)
    assert engines["mysql"].execute("SELECT CONCAT('a', NULL)").rows == ((None,),)


def test_double_pipe_is_concat_or_logical_or(engines):
    assert engines["postgres"].execute("SELECT 'a' || 'b'").rows == (("ab",),)
    # MySQL reads `||` as logical OR; the text operands do not concatenate.
    assert engines["mysql"].execute("SELECT 'a' || 'b'").rows != (("ab",),)


def test_postgres_rejects_pipe_on_non_text(engines):
    with pytest.raises(SQLError) as error:
        engines["postgres"].execute("SELECT 1 || 2")
    assert error.value.code == "42883"
