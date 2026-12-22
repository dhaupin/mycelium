import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters import get_adapter
from mycelium_ext.adapters.sql.dialect import get_dialect
from mycelium_ext.adapters.sql.executor import Engine, SQLError
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.parser import SQLSyntaxError, parse, split_statements


@pytest.fixture()
def engine(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "dialect.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put("a", [1, 0, 0, 0], {"tenant": "t1", "title": "alpha", "tag": None})
    db.put("b", [0, 1, 0, 0], {"tenant": "t1", "title": "beta", "tag": "x"})
    db.put("c", [0, 0, 1, 0], {"tenant": "t2", "title": "gamma", "tag": "y"})
    catalog = Catalog.from_store(db)
    yield Engine(db, catalog, dialect="mysql")
    db.close()


def test_dialect_lookup():
    assert get_dialect(None).name == "postgres"
    assert get_dialect("postgresql").name == "postgres"
    assert get_dialect("mariadb").name == "mysql"
    with pytest.raises(ValueError, match="unknown SQL dialect"):
        get_dialect("oracle")


def test_mysql_backticks_and_limit_comma():
    statement = parse(
        "SELECT `id`, `title` FROM `documents` ORDER BY `id` LIMIT 1, 2",
        "mysql",
    )
    assert statement.table == "documents"
    assert [item.expression.name for item in statement.items] == ["id", "title"]
    assert statement.limit.value == 2
    assert statement.offset.value == 1


def test_mysql_question_params_and_hash_comment():
    statement = parse(
        "SELECT id FROM documents # ignored\nWHERE tenant = ? AND title = ?",
        "mysql",
    )
    assert statement.where.left.right.name == 1
    assert statement.where.right.right.name == 2


def test_mysql_backslash_strings():
    statement = parse("SELECT 'it\\'s' AS label", "mysql")
    assert statement.items[0].expression.value == "it's"


def test_postgres_rejects_mysql_grammar():
    with pytest.raises(SQLSyntaxError):
        parse("SELECT `id` FROM documents", "postgres")
    with pytest.raises(SQLSyntaxError):
        parse("SELECT id FROM documents LIMIT 1, 2", "postgres")
    statement = parse("SELECT 'a\\nb' AS label", "postgres")
    assert statement.items[0].expression.value == "a\\nb"


def test_split_statements_uses_dialect_quotes_and_comments():
    pieces = split_statements(
        "SELECT `a;b` FROM documents # comment; still comment\n; SELECT 2",
        "mysql",
    )
    assert pieces == [
        "SELECT `a;b` FROM documents # comment; still comment",
        "SELECT 2",
    ]


def test_mysql_engine_queries(engine):
    result = engine.execute(
        "SELECT `id`, CONCAT(`title`, '-', `id`) AS label, "
        "IFNULL(`tag`, 'none') AS tag FROM `documents` ORDER BY `id`"
    )
    assert [column.name for column in result.columns] == ["id", "label", "tag"]
    assert result.rows == (
        ("a", "alpha-a", "none"),
        ("b", "beta-b", "x"),
        ("c", "gamma-c", "y"),
    )

    result = engine.execute(
        "SELECT id FROM documents ORDER BY id LIMIT ?, ?", [1, 2]
    )
    assert result.rows == (("b",), ("c",))

    result = engine.execute("SHOW TABLES")
    assert [column.name for column in result.columns] == ["Tables_in_mycelium"]
    assert result.rows == (("documents",),)


def test_postgres_rejects_mysql_ifnull(engine):
    postgres = Engine(engine.db, engine.catalog)
    with pytest.raises(SQLError, match="function does not exist"):
        postgres.execute("SELECT IFNULL(tag, 'none') FROM documents")


def test_mysql_rejects_postgres_functions(engine):
    with pytest.raises(SQLError, match="function does not exist"):
        engine.execute("SELECT pg_backend_pid()")


def test_mysql_rejects_returning(engine):
    with pytest.raises(SQLSyntaxError, match="RETURNING is not supported"):
        engine.execute(
            "INSERT INTO documents (id, embedding, title) "
            "VALUES ('d', '[0,0,0,1]', 'delta') RETURNING id"
        )


def test_mysql_nulls_sort_first_ascending_and_last_descending(engine):
    assert engine.execute(
        "SELECT id FROM documents ORDER BY tag"
    ).rows == (("a",), ("b",), ("c",))
    assert engine.execute(
        "SELECT id FROM documents ORDER BY tag DESC"
    ).rows == (("c",), ("b",), ("a",))
    postgres = Engine(engine.db, engine.catalog)
    assert postgres.execute(
        "SELECT id FROM documents ORDER BY tag"
    ).rows == (("b",), ("c",), ("a",))


def test_mysql_rejects_nulls_first_and_last(engine):
    with pytest.raises(SQLSyntaxError, match="NULLS FIRST/LAST"):
        engine.execute("SELECT id FROM documents ORDER BY tag NULLS FIRST")


def test_mysql_string_comparison_and_order_are_case_insensitive(engine):
    engine.db.put("d", [0, 0, 0, 1], {"tenant": "t2", "title": "Delta", "tag": "z"})
    assert engine.execute(
        "SELECT id FROM documents WHERE title = 'DELTA'"
    ).rows == (("d",),)
    assert engine.execute(
        "SELECT id FROM documents WHERE title >= 'DELTA' ORDER BY id"
    ).rows == (("c",), ("d",))
    assert engine.execute(
        "SELECT id FROM documents WHERE title IN ('ALPHA')"
    ).rows == (("a",),)
    assert engine.execute(
        "SELECT id FROM documents WHERE title BETWEEN 'ALPHA' AND 'BETA' ORDER BY id"
    ).rows == (("a",), ("b",))
    assert engine.execute(
        "SELECT id FROM documents ORDER BY title"
    ).rows == (("a",), ("b",), ("d",), ("c",))


def test_mysql_case_insensitive_join_keeps_text_fallback(engine):
    engine.db.put(
        "d", [0, 0, 0, 1], {"tenant": "T2", "title": "delta", "tag": "z"}
    )
    assert engine.execute(
        "SELECT a.id, b.id FROM documents a JOIN documents b "
        "ON a.tenant = b.tenant WHERE a.title = 'gamma' ORDER BY b.id"
    ).rows == (("c", "c"), ("c", "d"))


def test_mysql_avg_rounds_exact_integer_inputs(engine):
    for key, vector, number in (
        ("a", [1, 0, 0, 0], 1),
        ("b", [0, 1, 0, 0], 2),
        ("c", [0, 0, 1, 0], 2),
    ):
        engine.db.put(key, vector, {"tenant": "t1", "n": number})
    assert engine.execute("SELECT avg(n) FROM documents").rows == ((1.6667,),)
    assert engine.execute(
        "SELECT avg(CAST(n AS DOUBLE)) FROM documents"
    ).rows == ((1.6666666666666667,),)


def test_mysql_group_and_distinct_are_case_insensitive(engine):
    engine.db.put("d", [0, 0, 0, 1], {"tenant": "t2", "title": "ALPHA", "tag": "z"})
    assert engine.execute(
        "SELECT title, count(*) AS n FROM documents GROUP BY title ORDER BY title"
    ).rows == (("alpha", 2), ("beta", 1), ("gamma", 1))
    assert engine.execute(
        "SELECT count(DISTINCT title) AS n FROM documents"
    ).rows == ((3,),)
    assert engine.execute(
        "SELECT DISTINCT title FROM documents ORDER BY title"
    ).rows == (("alpha",), ("beta",), ("gamma",))


def test_mysql_error_codes_and_capabilities():
    assert get_dialect("mysql").returning is False
    assert get_dialect("mysql").supports_function("ifnull")
    assert not get_dialect("mysql").supports_function("pg_backend_pid")
    assert get_dialect("mysql").error_code("42703") == 1054
    assert get_dialect("mysql").error_code("XX000") == 1105
    assert get_dialect("postgres").returning is True


def test_mysql_engine_writes(engine):
    engine.execute(
        "INSERT INTO `documents` (`id`, `embedding`, `title`) "
        "VALUES (?, ?, ?)",
        ["d", "[0,0,0,1]", "delta"],
    )
    engine.execute("UPDATE documents SET title = ? WHERE id = ?", ["delta2", "d"])
    result = engine.execute(
        "SELECT id, title FROM documents WHERE id = ?", ["d"]
    )
    assert result.rows == (("d", "delta2"),)

    engine.execute("DELETE FROM `documents` WHERE `id` = ?", ["d"])
    assert engine.execute("SELECT count(*) AS n FROM documents").rows == ((3,),)


def test_describe_uses_dialect(engine):
    columns = engine.describe("SELECT `id`, `title` FROM `documents`")
    assert [column.name for column in columns] == ["id", "title"]


def test_mysql_system_variables_and_metadata(engine):
    result = engine.execute(
        "SELECT @@version_comment, @@session.autocommit, DATABASE(), USER()"
    )
    assert result.rows == (
        ("MyceliumDB MySQL-compatible wire", "ON", "mycelium", "mycelium@localhost"),
    )

    result = engine.execute("SHOW VARIABLES LIKE 'version%'")
    assert [column.name for column in result.columns] == ["Variable_name", "Value"]
    assert result.rows == (
        ("version", "8.0.36-mycelium"),
        ("version_comment", "MyceliumDB MySQL-compatible wire"),
    )

    result = engine.execute("SHOW COLUMNS FROM documents")
    assert [column.name for column in result.columns] == [
        "Field",
        "Type",
        "Null",
        "Key",
        "Default",
        "Extra",
    ]
    assert result.rows[0] == ("id", "text", "NO", "PRI", None, "")

    result = engine.execute("SELECT * FROM information_schema.schemata")
    assert result.rows == (("def", "mycelium", "utf8mb4", "utf8mb4_general_ci", None),)

    assert engine.execute("SET NAMES 'utf8mb4' COLLATE 'utf8mb4_general_ci'").tag == "SET"
    assert engine.execute("SET @@session.autocommit = 1").tag == "SET"
    assert engine.execute(
        "SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED"
    ).tag == "SET"
    assert engine.execute("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE").tag == "SET"
    assert engine.execute("SHOW SESSION VARIABLES LIKE 'version%'").rows == (
        ("version", "8.0.36-mycelium"),
        ("version_comment", "MyceliumDB MySQL-compatible wire"),
    )

    with pytest.raises(SQLError, match="unknown system variable"):
        engine.execute("SELECT @@missing_variable")
    with pytest.raises(SQLError, match="unknown system variable"):
        Engine(engine.db, engine.catalog).execute("SELECT @@version_comment")


@pytest.fixture()
def collation_engine(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "collation.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put("a", [1, 0, 0, 0], {"title": "Alpha"})
    db.put("b", [0, 1, 0, 0], {"title": "alpha"})
    db.put("c", [0, 0, 1, 0], {"title": "Beta "})
    yield Engine(db, Catalog.from_store(db), dialect="mysql")
    db.close()


def test_mysql_collation_ignores_case_accents_and_trailing_spaces(collation_engine):
    assert [row[0] for row in collation_engine.execute(
        "SELECT id FROM documents WHERE title = 'alpha ' ORDER BY id"
    ).rows] == ["a", "b"]
    assert [row[0] for row in collation_engine.execute(
        "SELECT id FROM documents WHERE title IN ('alpha') ORDER BY id"
    ).rows] == ["a", "b"]
    assert [tuple(row) for row in collation_engine.execute(
        "SELECT title, count(*) FROM documents GROUP BY title ORDER BY title"
    ).rows] == [("Alpha", 2), ("Beta ", 1)]
    assert collation_engine.execute("SELECT 'a' = 'á'").rows[0][0] is True
    assert collation_engine.execute("SELECT 'ß' = 'SS'").rows[0][0] is True


def test_mysql_like_folds_accents_but_not_trailing_spaces(collation_engine):
    assert [row[0] for row in collation_engine.execute(
        "SELECT id FROM documents WHERE title LIKE 'älpha' ORDER BY id"
    ).rows] == ["a", "b"]
    assert collation_engine.execute("SELECT 'a ' LIKE 'a'").rows[0][0] is False
    assert collation_engine.execute("SELECT 'ß' LIKE 'ss'").rows[0][0] is False


def test_mysql_collation_applies_to_distinct_min_max_and_order(collation_engine):
    assert [row[0] for row in collation_engine.execute(
        "SELECT DISTINCT title FROM documents ORDER BY title"
    ).rows] == ["Alpha", "Beta "]
    assert collation_engine.execute(
        "SELECT min(title), max(title) FROM documents"
    ).rows[0] == ("Alpha", "Beta ")
    assert [row[0] for row in collation_engine.execute(
        "SELECT title FROM documents ORDER BY title, id"
    ).rows] == ["Alpha", "alpha", "Beta "]


def test_sql_adapters_expose_dialect_behavior_hooks():
    postgres = get_adapter("sql.postgres")
    mysql = get_adapter("sql.mysql")
    sqlite = get_adapter("sql.sqlite")

    assert postgres.named_parameter_prefixes() == frozenset({":"})
    assert sqlite.named_parameter_prefixes() == frozenset({":", "$", "@"})
    assert postgres.supports_create_table()
    assert mysql.supports_create_table()
    assert sqlite.supports_create_table()
    assert sqlite.supports_drop_table()
    assert sqlite.supports_pragma()
    assert sqlite.supports_explain_query_plan()
    assert sqlite.supports_insert_or()
    assert sqlite.supports_on_conflict()
    assert sqlite.has_rowid()
    assert sqlite.is_sqlite_master("sqlite_schema")
    assert not postgres.is_sqlite_master("sqlite_schema")
    assert sqlite.negative_limit_is_unbounded()
    assert not sqlite.supports_payload_range_pushdown()
    assert postgres.supports_payload_range_pushdown()

    assert mysql.supports_system_variables()
    assert mysql.system_variable("session.autocommit") == "ON"
    assert mysql.system_variable("missing") is None
    assert mysql.supports_show_variables()
    assert mysql.version_string() == "8.0.36-mycelium"
    assert postgres.version_string().startswith("MyceliumDB ")

    assert sqlite.coerce_value("5", "INTEGER") == 5
    assert sqlite.coerce_value("not-a-number", "INTEGER") == "not-a-number"
    assert postgres.coerce_value("5", "integer") == 5
    with pytest.raises(SQLError, match="invalid integer"):
        postgres.coerce_value("not-a-number", "integer")


def test_parser_accepts_an_adapter_object():
    sqlite = get_adapter("sql.sqlite")
    statement = parse("SELECT $name, @other", sqlite)
    assert [item.expression.name for item in statement.items] == ["name", "other"]

    with pytest.raises(SQLSyntaxError):
        parse("SELECT $name", "postgres")


def test_engine_uses_adapter_grammar_hooks(tmp_path):
    from mycelium_ext.adapters.sql.dialect import SQLITE
    from mycelium_ext.adapters.sql.sqlite import SQLiteAdapter

    class NoCreateSQLite(SQLiteAdapter):
        def supports_create_table(self):
            return False

    db = MyceliumDB.open(
        tmp_path / "custom-adapter.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    adapter = NoCreateSQLite("sql.no-create", 1, "sql", {}, {}, SQLITE)
    engine = Engine(db, Catalog.from_store(db), dialect=adapter)
    try:
        with pytest.raises(SQLSyntaxError, match="CREATE TABLE"):
            engine.execute("CREATE TABLE custom_table (id TEXT PRIMARY KEY)")
        with pytest.raises(SQLSyntaxError, match="CREATE TABLE"):
            engine.describe("CREATE TABLE custom_table (id TEXT PRIMARY KEY)")
    finally:
        db.close()


def test_postgres_rejects_sum_and_avg_of_text(tmp_path):
    """PostgreSQL has no sum(text): name the type instead of concatenating."""
    db = MyceliumDB.open(
        tmp_path / "numeric-aggregates.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put("a", [1, 0, 0, 0], {"n": 2, "title": "alpha"})
    db.put("b", [0, 1, 0, 0], {"n": 3, "title": "beta"})
    catalog = Catalog.from_store(db)
    postgres = Engine(db, catalog, dialect="postgres")
    mysql = Engine(db, catalog, dialect="mysql")
    sqlite = Engine(db, catalog, dialect="sqlite")
    try:
        assert postgres.execute("SELECT sum(n) FROM documents").rows == ((5,),)
        for name in ("sum", "avg"):
            with pytest.raises(SQLError) as error:
                postgres.execute(f"SELECT {name}(title) FROM documents")
            assert error.value.code == "42883"
            assert str(error.value) == f"function {name}(text) does not exist"
            with pytest.raises(SQLError) as window:
                postgres.execute(
                    f"SELECT {name}(title) OVER () FROM documents"
                )
            assert window.value.code == "42883"
        with pytest.raises(SQLError) as grouped:
            postgres.execute("SELECT sum(title) FROM documents GROUP BY title")
        assert grouped.value.code == "42883"
        assert mysql.execute(
            "SELECT sum(title) FROM documents GROUP BY title"
        ).rows == ((0,), (0,))
        # MySQL and SQLite coerce text to a number, so both stay answers.
        assert mysql.execute("SELECT sum(title) FROM documents").rows == ((0,),)
        assert sqlite.execute("SELECT sum(title) FROM documents").rows == ((0.0,),)
    finally:
        db.close()
