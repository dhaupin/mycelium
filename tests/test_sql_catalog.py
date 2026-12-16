import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError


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
        "SELECT schemaname, tablename, tableowner, hasindexes "
        "FROM pg_catalog.pg_tables"
    ).rows == (("public", "documents", "mycelium", True),)


def test_pg_class_reports_the_collection_and_primary_index(engine):
    assert engine.execute(
        "SELECT oid, relname, relnamespace, relkind, relowner, relam, "
        "relnatts, relhasindex FROM pg_catalog.pg_class ORDER BY relname"
    ).rows == (
        (16384, "documents", 2200, "r", 10, 0, 5, True),
        (20000, "documents_pkey", 2200, "i", 10, 403, 1, False),
    )


def test_pg_attribute_reports_columns_and_types(engine):
    assert engine.execute(
        "SELECT attname, atttypid, attnum, attnotnull "
        "FROM pg_catalog.pg_attribute "
        "WHERE attrelid = (SELECT oid FROM pg_catalog.pg_class "
        "WHERE relname = 'documents') ORDER BY attnum"
    ).rows == (
        ("id", 25, 1, True),
        ("embedding", 25, 2, True),
        ("tenant", 25, 3, True),
        ("title", 25, 4, True),
        ("price", 20, 5, True),
    )
    assert engine.execute(
        "SELECT count(*) AS n FROM pg_catalog.pg_attribute"
    ).rows == ((6,),)
    assert engine.execute(
        "SELECT attrelid, attname, attnum FROM pg_catalog.pg_attribute "
        "WHERE attrelid = (SELECT oid FROM pg_catalog.pg_class "
        "WHERE relname = 'documents_pkey')"
    ).rows == ((20000, "id", 1),)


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


def test_pg_index_and_pg_constraint(engine):
    assert engine.execute(
        "SELECT indexrelid, indrelid, indnatts, indnkeyatts, indisunique, "
        "indisprimary, indkey FROM pg_catalog.pg_index"
    ).rows == ((20000, 16384, 1, 1, True, True, "1"),)
    assert engine.execute(
        "SELECT oid, conname, connamespace, contype, conrelid, conindid, "
        "conkey FROM pg_catalog.pg_constraint"
    ).rows == ((21000, "documents_pkey", 2200, "p", 16384, 20000, "1"),)
    assert engine.execute(
        "SELECT schemaname, tablename, indexname, indexdef "
        "FROM pg_catalog.pg_indexes"
    ).rows == (
        (
            "public",
            "documents",
            "documents_pkey",
            "CREATE UNIQUE INDEX documents_pkey ON public.documents "
            "USING btree (id)",
        ),
    )


def test_pg_catalog_joins_and_functions(engine):
    assert engine.execute(
        "SELECT c.relname, a.attname FROM pg_catalog.pg_class c "
        "JOIN pg_catalog.pg_attribute a ON a.attrelid = c.oid "
        "WHERE c.relkind = 'r' ORDER BY a.attnum"
    ).rows == (
        ("documents", "id"),
        ("documents", "embedding"),
        ("documents", "tenant"),
        ("documents", "title"),
        ("documents", "price"),
    )
    assert engine.execute(
        "SELECT c.relname, i.indexrelid, i.indisprimary "
        "FROM pg_catalog.pg_class c "
        "JOIN pg_catalog.pg_index i ON i.indrelid = c.oid "
        "WHERE c.relkind = 'r'"
    ).rows == (("documents", 20000, True),)
    assert engine.execute(
        "SELECT pg_catalog.pg_table_is_visible(oid) AS visible "
        "FROM pg_catalog.pg_class WHERE relkind = 'r'"
    ).rows == ((True,),)
    assert engine.execute(
        "SELECT pg_catalog.pg_get_userbyid(relowner) AS owner "
        "FROM pg_catalog.pg_class WHERE relkind = 'r'"
    ).rows == (("mycelium",),)
    assert engine.execute(
        "SELECT format_type(atttypid, atttypmod) AS name "
        "FROM pg_catalog.pg_attribute WHERE attname = 'price'"
    ).rows == (("int8",),)


def test_unqualified_catalog_names_and_describe(engine):
    assert engine.execute("SELECT count(*) FROM pg_class").rows == ((2,),)
    assert engine.execute("SELECT count(*) FROM pg_index").rows == ((1,),)
    assert engine.execute("SELECT count(*) FROM pg_constraint").rows == ((1,),)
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
    with pytest.raises(SQLError, match="relation does not exist"):
        engine.execute(
            "INSERT INTO pg_catalog.pg_index (indexrelid, indrelid) "
            "VALUES (1, 2)"
        )


def test_null_payload_values_do_not_change_inferred_numeric_type(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "nulls.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put("a", [1, 0], {"price": 10, "empty": None})
    db.put("b", [0, 1], {"price": None, "empty": None})
    db.put("c", [0, 0], {"price": 30, "empty": None})
    try:
        catalog = Catalog.from_store(db)
        columns = {column.name: column for column in catalog.table("documents").columns}
        assert columns["price"].data_type == "bigint"
        assert columns["empty"].data_type == "text"
        for dialect in ("postgres", "sqlite"):
            result = Engine(db, catalog, dialect=dialect).execute(
                "SELECT id FROM documents WHERE price >= 20 ORDER BY id"
            )
            assert result.rows == (("c",),)
    finally:
        db.close()
