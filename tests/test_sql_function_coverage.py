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
# Grammar forms: supported through syntax, so a plain call is a syntax error
# rather than the 42883 an absent function raises.
SYNTAX_ONLY = {"mysql": set(), "postgres": {"position"}, "sqlite": set()}

DOCUMENTED_MISSING = {
    "mysql": set(),
    "postgres": {
        # Set-returning and row-valued: they need the row-shape decision.
        "generate_series",
    },
}

# Implemented, but only for a row or array argument: a scalar call is a missing
# function. `json_object` reads its pairs from one alternating array or two
# parallel arrays on PostgreSQL, so `json_object(1)` is genuinely absent.
ROW_ARGUMENT = {
    "mysql": set(),
    "sqlite": set(),
    "postgres": {"row_to_json", "json_object", "jsonb_object"},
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
        if name in ROW_ARGUMENT[dialect]:
            continue
        codes = _codes(engine, name)
        if codes == {"42883"}:
            undefined.append(name)
    assert undefined == [], "allowlisted but unimplemented: " + ", ".join(undefined)


@pytest.mark.parametrize("dialect", sorted(DIALECTS), ids=sorted(DIALECTS))
def test_a_client_name_is_supported_or_recorded_as_missing(dialect, db):
    engine = Engine(db, Catalog.from_store(db), dialect=dialect)
    allowed = DIALECTS[dialect].functions
    missing = DOCUMENTED_MISSING[dialect]
    syntax_only = SYNTAX_ONLY[dialect]
    unrecorded = [
        name
        for name in CLIENT_NAMES[dialect]
        if name not in allowed and name not in missing and name not in syntax_only
    ]
    assert unrecorded == [], (
        "these names are neither supported nor recorded as missing: "
        + ", ".join(unrecorded)
    )
    stale = sorted(missing - set(CLIENT_NAMES[dialect]))
    assert stale == [], "recorded as missing but not on the client list: " + ", ".join(stale)
    for name in sorted(allowed & set(CLIENT_NAMES[dialect])):
        if name in ROW_ARGUMENT[dialect]:
            continue
        assert _codes(engine, name) != {"42883"}, name


def test_a_row_only_function_needs_a_row(db):
    engine = Engine(db, Catalog.from_store(db))
    with pytest.raises(SQLError) as error:
        engine.execute("SELECT row_to_json(1)")
    assert error.value.code == "42883"
    assert engine.execute("SELECT row_to_json(ROW(1, 2))").rows == (
        ('{"f1":1,"f2":2}',),
    )


@pytest.mark.parametrize("dialect", sorted(DIALECTS), ids=sorted(DIALECTS))
def test_a_documented_missing_name_answers_42883(dialect, db):
    engine = Engine(db, Catalog.from_store(db), dialect=dialect)
    missing = sorted(DOCUMENTED_MISSING[dialect])
    # MySQL has no recorded gap; add a name to DOCUMENTED_MISSING["mysql"] to run this.
    if not missing:
        pytest.skip(f"{dialect} has no recorded gap left")
    for name in missing[:5]:
        with pytest.raises(SQLError) as error:
            engine.execute(f"SELECT {name}('a')")
        assert error.value.code == "42883", name


@pytest.mark.parametrize("dialect", sorted(SYNTAX_ONLY), ids=sorted(SYNTAX_ONLY))
def test_a_grammar_only_name_is_a_syntax_error_not_a_missing_function(dialect, db):
    names = sorted(SYNTAX_ONLY[dialect])
    # MySQL/SQLite have no grammar-only name; add one to SYNTAX_ONLY to run this.
    if not names:
        pytest.skip(f"{dialect} has no grammar-only name")
    engine = Engine(db, Catalog.from_store(db), dialect=dialect)
    for name in names:
        with pytest.raises(SQLSyntaxError):
            engine.execute(f"SELECT {name}('a')")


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


def _mysql(db, sql: str):
    return Engine(db, Catalog.from_store(db), dialect="mysql").execute(sql).rows[0]


def test_mysql_string_helpers(db):
    assert _mysql(db, "SELECT SUBSTRING_INDEX('a,b,c,d', ',', 2)")[0] == "a,b"
    assert _mysql(db, "SELECT SUBSTRING_INDEX('a,b,c,d', ',', -2)")[0] == "c,d"
    assert _mysql(db, "SELECT SUBSTRING_INDEX('a,b,c', ',', 9)")[0] == "a,b,c"
    assert _mysql(db, "SELECT FIND_IN_SET('b', 'a,b,c')")[0] == 2
    assert _mysql(db, "SELECT FIND_IN_SET('z', 'a,b,c')")[0] == 0
    assert _mysql(db, "SELECT ISNULL(NULL), ISNULL(1)") == (1, 0)
    assert _mysql(db, "SELECT TRUNCATE(1.987, 2)")[0] == 1.98
    assert _mysql(db, "SELECT TRUNCATE(-1.987, 1)")[0] == -1.9
    assert _mysql(db, "SELECT BIT_LENGTH('abc')")[0] == 24
    assert _mysql(db, "SELECT BIN(5)")[0] == "101"
    assert _mysql(db, "SELECT CONV('ff', 16, 10)")[0] == "255"
    assert _mysql(db, "SELECT CONV(255, 10, 16)")[0] == "ff"


def test_mysql_date_math(db):
    assert _mysql(db, "SELECT STR_TO_DATE('05/12/2026 07:08:09 PM', "
                      "'%d/%m/%Y %h:%i:%s %p')")[0] == "2026-12-05 19:08:09"
    assert _mysql(db, "SELECT STR_TO_DATE('nonsense', '%Y-%m-%d')")[0] is None
    # MySQL counts complete months, so a partial month does not count.
    assert _mysql(db, "SELECT TIMESTAMPDIFF(MONTH, '2026-01-15', '2026-03-14')")[0] == 1
    assert _mysql(db, "SELECT TIMESTAMPDIFF(MONTH, '2026-01-15', '2026-03-15')")[0] == 2
    assert _mysql(db, "SELECT TIMESTAMPDIFF(DAY, '2026-12-20', '2026-12-25')")[0] == 5
    assert _mysql(db, "SELECT TIMESTAMPDIFF(YEAR, '2000-06-01', '2026-05-31')")[0] == 25
    assert _mysql(db, "SELECT UNIX_TIMESTAMP('1970-01-02 00:00:00')")[0] == 86400
    assert _mysql(db, "SELECT FROM_UNIXTIME(86400)")[0] == "1970-01-02 00:00:00"
    assert _mysql(db, "SELECT FROM_UNIXTIME(0, '%Y-%m')")[0] == "1970-01"
    assert _mysql(db, "SELECT DAYOFWEEK('2026-12-20')")[0] == 1
    assert _mysql(db, "SELECT DAYOFYEAR('2026-12-20')")[0] == 354
    assert _mysql(db, "SELECT LAST_DAY('2026-02-03')")[0] == "2026-02-28"


def test_an_unknown_timestampdiff_unit_is_rejected(db):
    with pytest.raises(SQLError) as error:
        _mysql(db, "SELECT TIMESTAMPDIFF(FORTNIGHT, '2026-12-20', '2026-12-25')")
    assert error.value.code == "42000"


def _postgres(db, sql: str):
    return Engine(db, Catalog.from_store(db)).execute(sql).rows[0]


def test_postgres_scalar_functions(db):
    assert _postgres(db, "SELECT TO_CHAR('2026-12-05 07:08:09', "
                         "'YYYY-MM-DD HH24:MI:SS')")[0] == "2026-12-05 07:08:09"
    assert _postgres(db, "SELECT TO_CHAR('2026-12-05', 'FMDD FMMM YYYY')")[0] == "5 12 2026"
    quoted = "SELECT TO_CHAR('2026-12-05', 'DD \"of\" Month')"
    assert _postgres(db, quoted)[0] == "05 of December"
    assert _postgres(db, "SELECT TO_TIMESTAMP(0)")[0] == "1970-01-01 00:00:00"
    assert _postgres(db, "SELECT TO_TIMESTAMP('2026-12-05 07:08:09')")[0] == (
        "2026-12-05 07:08:09"
    )
    assert _postgres(db, "SELECT PG_TYPEOF(1)")[0] == "integer"
    assert _postgres(db, "SELECT PG_TYPEOF('x')")[0] == "text"
    payload = '{"a": {"b": [10, 20]}}'
    assert _postgres(db, f"SELECT JSONB_EXTRACT_PATH_TEXT('{payload}', 'a', 'b', '0')")[0] == (
        "10"
    )


def test_gen_random_uuid_and_clock_timestamp(db):
    value = _postgres(db, "SELECT GEN_RANDOM_UUID()")[0]
    assert len(value) == 36 and value.count("-") == 4
    assert value != _postgres(db, "SELECT GEN_RANDOM_UUID()")[0]
    stamp = _postgres(db, "SELECT CLOCK_TIMESTAMP()")[0]
    assert len(stamp) == 19 and stamp[4] == "-"
