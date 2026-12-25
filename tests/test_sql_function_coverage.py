"""SL1: an allowlisted function must exist, and a missing one must be named.

`greatest` and `least` sat in the PostgreSQL and MySQL allowlists while the
evaluator had no branch for them, so the engine accepted the syntax and answered
`function does not exist`. A client reads that as a fatal capability error and a
query builder treats the name as unsupported. This module closes both directions
of that gap:

- no allowlisted name may be entirely undefined (the T404 bug class);
- names real clients emit are either supported or listed as deliberately absent,
  so the gap is visible in a test instead of discovered by a user.
"""

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.dialect import MYSQL, POSTGRES
from mycelium_ext.adapters.sql.executor import Engine, SQLError
from mycelium_ext.adapters.sql.parser import SQLSyntaxError

DIALECTS = {"postgres": POSTGRES, "mysql": MYSQL}

# Names an application or query builder actually emits. Every one is either
# supported or recorded below; the test fails on an unrecorded absence, so the
# list can only grow deliberately.
CLIENT_NAMES = {
    "mysql": (
        "date_format", "str_to_date", "datediff", "date_add", "date_sub",
        "timestampdiff", "unix_timestamp", "from_unixtime", "year", "month",
        "day", "dayofmonth", "hour", "minute", "second", "dayofweek",
        "dayofyear", "last_day", "substring_index", "find_in_set", "bin",
        "conv", "truncate", "bit_length", "isnull", "json_set", "json_remove",
        "json_keys", "group_concat", "ifnull", "concat_ws", "locate", "instr",
        "lpad", "rpad", "repeat", "reverse", "md5", "sha2", "hex", "unhex",
    ),
    "postgres": (
        "to_char", "to_date", "to_timestamp", "date_part", "date_trunc", "age",
        "split_part", "string_to_array", "array_length", "position", "strpos",
        "clock_timestamp", "pg_typeof", "generate_series", "jsonb_extract_path",
        "jsonb_extract_path_text", "row_to_json", "array_agg", "array_to_json",
        "gen_random_uuid", "current_setting", "set_config", "quote_ident",
        "quote_literal", "initcap", "translate", "to_hex", "md5", "btrim",
    ),
}

# Absent on purpose, and honest about it. Removing a name from this set without
# implementing it must fail, so the two stay in step.
DOCUMENTED_MISSING = {
    "mysql": {
        "str_to_date", "date_add", "date_sub", "timestampdiff", "unix_timestamp",
        "from_unixtime", "dayofweek", "dayofyear", "last_day",
        "substring_index", "find_in_set", "bin", "conv", "truncate",
        "bit_length", "isnull", "json_set", "json_remove", "json_keys",
    },
    "postgres": {
        "to_char", "to_date", "to_timestamp", "age", "string_to_array",
        "array_length", "position", "clock_timestamp", "pg_typeof",
        "generate_series", "jsonb_extract_path", "jsonb_extract_path_text",
        "row_to_json", "array_agg", "array_to_json", "gen_random_uuid",
    },
}

SHAPES = (
    "{n}()",
    "{n}(1)",
    "{n}('a')",
    "{n}(1, 2)",
    "{n}('a', 'b')",
    "{n}(1, 2, 3)",
    "{n}('a', 'b', 'c')",
)


@pytest.fixture()
def db(tmp_path):
    store = MyceliumDB.open(
        tmp_path / "coverage.npz",
        dim=3,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    store.put("a", [1, 0, 0], {"tenant": "t1"})
    try:
        yield store
    finally:
        store.close()


def _codes(engine: Engine, name: str) -> set[str]:
    """Every error code the name answers across the documented call shapes."""
    codes = set()
    for shape in SHAPES:
        try:
            engine.execute("SELECT " + shape.format(n=name))
            return {"ok"}
        except SQLError as error:
            codes.add(error.code or "")
        except SQLSyntaxError:
            codes.add("SYNTAX")
    return codes


@pytest.mark.parametrize("dialect", sorted(DIALECTS), ids=sorted(DIALECTS))
def test_no_allowlisted_function_is_entirely_undefined(dialect, db):
    engine = Engine(db, Catalog.from_store(db), dialect=dialect)
    undefined = []
    for name in sorted(DIALECTS[dialect].functions):
        codes = _codes(engine, name)
        if codes == {"42883"}:
            undefined.append(name)
    assert undefined == [], "allowlisted but unimplemented: " + ", ".join(undefined)


@pytest.mark.parametrize("dialect", sorted(DIALECTS), ids=sorted(DIALECTS))
def test_a_client_name_is_supported_or_recorded_as_missing(dialect, db):
    engine = Engine(db, Catalog.from_store(db), dialect=dialect)
    allowed = DIALECTS[dialect].functions
    missing = DOCUMENTED_MISSING[dialect]
    unrecorded = [
        name
        for name in CLIENT_NAMES[dialect]
        if name not in allowed and name not in missing
    ]
    assert unrecorded == [], (
        "these names are neither supported nor recorded as missing: "
        + ", ".join(unrecorded)
    )
    stale = sorted(missing - set(CLIENT_NAMES[dialect]))
    assert stale == [], "recorded as missing but not on the client list: " + ", ".join(stale)
    for name in sorted(allowed & set(CLIENT_NAMES[dialect])):
        assert _codes(engine, name) != {"42883"}, name


@pytest.mark.parametrize("dialect", sorted(DIALECTS), ids=sorted(DIALECTS))
def test_a_documented_missing_name_answers_42883(dialect, db):
    engine = Engine(db, Catalog.from_store(db), dialect=dialect)
    for name in sorted(DOCUMENTED_MISSING[dialect])[:5]:
        with pytest.raises(SQLError) as error:
            engine.execute(f"SELECT {name}('a')")
        assert error.value.code == "42883", name


def _one(db, sql: str):
    return Engine(db, Catalog.from_store(db), dialect="mysql").execute(sql).rows[0][0]


def test_mysql_date_parts_ignore_time_of_day(db):
    assert _one(db, "SELECT YEAR('2026-12-05 07:08:09')") == 2026
    assert _one(db, "SELECT MONTH('2026-12-05 07:08:09')") == 12
    assert _one(db, "SELECT DAY('2026-12-05 07:08:09')") == 5
    assert _one(db, "SELECT DAYOFMONTH('2026-12-05')") == 5
    assert _one(db, "SELECT HOUR('2026-12-05 07:08:09')") == 7
    assert _one(db, "SELECT MINUTE('2026-12-05 07:08:09')") == 8
    assert _one(db, "SELECT SECOND('2026-12-05 07:08:09')") == 9


def test_mysql_date_parts_return_null_for_null_and_unparseable_text(db):
    assert _one(db, "SELECT YEAR(NULL)") is None
    assert _one(db, "SELECT YEAR('not a date')") is None


def test_mysql_datediff_counts_calendar_days(db):
    assert _one(db, "SELECT DATEDIFF('2026-12-25', '2026-12-20')") == 5
    assert _one(db, "SELECT DATEDIFF('2026-12-20', '2026-12-25')") == -5
    assert _one(db, "SELECT DATEDIFF(NULL, '2026-12-25')") is None


def test_date_format_translates_mysql_tokens(db):
    assert (
        _one(db, "SELECT DATE_FORMAT('2026-12-05 07:08:09', '%Y-%m-%d %H:%i:%s')")
        == "2026-12-05 07:08:09"
    )
    assert _one(db, "SELECT DATE_FORMAT('2026-01-02 13:08:09', '%b %e %Y')") == "Jan 2 2026"
    assert _one(db, "SELECT DATE_FORMAT('2026-01-02 13:08:09', '%T %r %p')") == (
        "13:08:09 01:08:09 PM PM"
    )
    assert _one(db, "SELECT DATE_FORMAT('2026-01-02', '%c/%e %D %%')") == "1/2 2nd %"
    assert _one(db, "SELECT DATE_FORMAT(NULL, '%Y')") is None


def test_date_format_refuses_an_unknown_specifier(db):
    with pytest.raises(SQLError) as error:
        _one(db, "SELECT DATE_FORMAT('2026-12-05', '%q')")
    assert error.value.code == "22007"
