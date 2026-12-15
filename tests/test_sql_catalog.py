import pytest

from mycelium import MyceliumDB
from mycelium.sql.catalog import Catalog
from mycelium.sql.executor import Engine, SQLError


@pytest.fixture()
def engine(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "catalog.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put("a", [1, 0, 0, 0], {"tenant": "t1", "title": "alpha", "price": 10})
    db.put("b", [0, 1, 0, 0], {"tenant": "t2", "title": "beta", "price": 20})
    try:
        yield Engine(db, Catalog.from_store(db))
    finally:
        db.close()


def test_pg_namespace_and_pg_tables(engine):
    assert engine.execute("SELECT * FROM pg_catalog.pg_namespace").rows == (
        (2200, "public", 10, None),
    )
    assert engine.execute(
        "SELECT schemaname, tablename, tableowner FROM pg_catalog.pg_tables"
    ).rows == (("public", "documents", "mycelium"),)


def test_pg_class_reports_the_collection(engine):
    assert engine.execute(
        "SELECT oid, relname, relnamespace, relkind, relowner, relnatts "
        "FROM pg_catalog.pg_class ORDER BY relname"
    ).rows == ((16384, "documents", 2200, "r", 10, 5),)


def test_pg_attribute_reports_columns_and_types(engine):
    assert engine.execute(
        "SELECT attname, atttypid, attnum, attnotnull "
        "FROM pg_catalog.pg_attribute ORDER BY attnum"
    ).rows == (
        ("id", 25, 1, True),
        ("embedding", 25, 2, True),
        ("tenant", 25, 3, True),
        ("title", 25, 4, True),
        ("price", 20, 5, True),
    )
    assert engine.execute(
        "SELECT count(*) AS n FROM pg_catalog.pg_attribute"
    ).rows == ((5,),)


def test_pg_type_reports_the_supported_oids(engine):
    assert engine.execute(
        "SELECT oid, typname, typnamespace, typlen FROM pg_catalog.pg_type ORDER BY oid"
    ).rows == (
        (16, "bool", 2200, 1),
        (20, "int8", 2200, 8),
        (23, "int4", 2200, 4),
        (25, "text", 2200, -1),
        (114, "json", 2200, -1),
        (701, "float8", 2200, 8),
    )


def test_pg_catalog_joins_and_functions(engine):
    assert engine.execute(
        "SELECT c.relname, a.attname FROM pg_catalog.pg_class c "
        "JOIN pg_catalog.pg_attribute a ON a.attrelid = c.oid "
        "ORDER BY a.attnum"
    ).rows == (
        ("documents", "id"),
        ("documents", "embedding"),
        ("documents", "tenant"),
        ("documents", "title"),
        ("documents", "price"),
    )
    assert engine.execute(
        "SELECT pg_catalog.pg_table_is_visible(oid) AS visible "
        "FROM pg_catalog.pg_class"
    ).rows == ((True,),)
    assert engine.execute(
        "SELECT pg_catalog.pg_get_userbyid(relowner) AS owner "
        "FROM pg_catalog.pg_class"
    ).rows == (("mycelium",),)
    assert engine.execute(
        "SELECT format_type(atttypid, atttypmod) AS name "
        "FROM pg_catalog.pg_attribute WHERE attname = 'price'"
    ).rows == (("int8",),)


def test_unqualified_catalog_names_and_describe(engine):
    assert engine.execute("SELECT count(*) FROM pg_class").rows == ((1,),)
    columns = engine.describe("SELECT * FROM pg_catalog.pg_class")
    assert [column.name for column in columns][:4] == [
        "oid",
        "relname",
        "relnamespace",
        "relkind",
    ]
    assert columns[0].oid == 20
    information = engine.describe(
        "SELECT ordinal_position FROM information_schema.columns"
    )
    assert information[0].oid == 20


def test_pg_catalog_is_read_only(engine):
    with pytest.raises(SQLError, match="relation does not exist"):
        engine.execute(
            "INSERT INTO pg_catalog.pg_class (oid, relname) VALUES (1, 'x')"
        )
