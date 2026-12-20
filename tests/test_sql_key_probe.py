"""Primary-key probe: composite keys, IN lists, and the scan fallbacks."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql import executor as executor_module
from mycelium_ext.adapters.sql.executor import MAX_IN_KEY_VALUES, Engine


def open_engine(path, dialect="sqlite", dim=2):
    db = MyceliumDB.open(
        path, dim=dim, compact=False, auto_flush=False, log=False, fsync=False
    )
    return db, Engine(db, Catalog.from_store(db), dialect=dialect)


def create_parts(engine, dialect="sqlite"):
    vector = ", embedding BLOB" if dialect == "sqlite" else ""
    engine.execute(
        "CREATE TABLE parts ("
        f"sku TEXT, region TEXT, name TEXT, qty INTEGER{vector}, "
        "PRIMARY KEY (sku, region))"
    )


def open_parts(path, dialect="sqlite"):
    db = MyceliumDB.open(
        path, dim=2, compact=False, auto_flush=False, log=False, fsync=False
    )
    engine = Engine(db, Catalog.from_store(db), dialect=dialect)
    create_parts(engine, dialect)
    return db, engine


def open_like_parts(path, dialect="postgres"):
    db = MyceliumDB.open(
        path, dim=2, compact=False, auto_flush=False, log=False, fsync=False
    )
    engine = Engine(db, Catalog.from_store(db), dialect=dialect)
    engine.execute(
        "CREATE TABLE parts ("
        "sku TEXT, region TEXT, name TEXT, qty INTEGER, "
        "PRIMARY KEY (sku, region))"
    )
    return db, engine


def fill_parts(engine, rows, dialect="sqlite"):
    for sku, region, name, qty in rows:
        if dialect == "sqlite":
            engine.execute(
                "INSERT INTO parts (sku, region, name, qty, embedding) "
                "VALUES (?, ?, ?, ?, '[1,0]')",
                [sku, region, name, qty],
            )
        else:
            engine.execute(
                "INSERT INTO parts (sku, region, name, qty) VALUES "
                f"('{sku}', '{region}', '{name}', {qty})"
            )


def no_scan(db, monkeypatch):
    """Fail if the executor falls back to a full table scan."""

    def boom(*args, **kwargs):
        raise AssertionError("the key probe should not scan")

    monkeypatch.setattr(db, "scan", boom)
    monkeypatch.setattr(db.store, "ordered_keys", boom)


@pytest.fixture()
def parts(tmp_path):
    db, engine = open_engine(tmp_path / "parts.npz")
    create_parts(engine)
    fill_parts(
        engine,
        [
            ("a", "eu", "A-EU", 1),
            ("a", "us", "A-US", 2),
            ("b", "eu", "B-EU", 3),
            ("b", "us", "B-US", 4),
            ("c", "ap", "C-AP", 5),
        ],
    )
    try:
        yield db, engine
    finally:
        db.close()


def test_composite_equality_reads_the_named_key(parts, monkeypatch):
    db, engine = parts
    no_scan(db, monkeypatch)
    assert engine.execute(
        "SELECT name, qty FROM parts WHERE sku = 'b' AND region = 'us'"
    ).rows == (("B-US", 4),)
    assert engine.execute(
        "SELECT name FROM parts WHERE sku = 'b' AND region = 'zz'"
    ).rows == ()


def test_composite_equality_is_order_and_qualifier_independent(parts, monkeypatch):
    db, engine = parts
    no_scan(db, monkeypatch)
    assert engine.execute(
        "SELECT name FROM parts WHERE region = 'ap' AND 'c' = sku"
    ).rows == (("C-AP",),)
    assert engine.execute(
        "SELECT p.name FROM parts p WHERE p.region = 'ap' AND p.sku = 'c'"
    ).rows == (("C-AP",),)


def test_composite_in_on_the_trailing_column(parts, monkeypatch):
    db, engine = parts
    no_scan(db, monkeypatch)
    assert engine.execute(
        "SELECT name FROM parts WHERE sku = 'b' AND region IN ('us', 'zz')"
    ).rows == (("B-US",),)
    assert engine.execute(
        "SELECT name FROM parts WHERE sku = 'b' AND region IN ('us', 'eu') "
        "ORDER BY name"
    ).rows == (("B-EU",), ("B-US",))


def test_composite_in_on_the_leading_column(parts, monkeypatch):
    db, engine = parts
    no_scan(db, monkeypatch)
    assert engine.execute(
        "SELECT name FROM parts WHERE sku IN ('a', 'c') AND region = 'eu' "
        "ORDER BY name"
    ).rows == (("A-EU",),)


def test_composite_in_on_both_columns_is_a_bounded_product(parts, monkeypatch):
    db, engine = parts
    no_scan(db, monkeypatch)
    assert engine.execute(
        "SELECT name FROM parts WHERE sku IN ('a', 'b', 'zz') "
        "AND region IN ('eu', 'us') ORDER BY name"
    ).rows == (("A-EU",), ("A-US",), ("B-EU",), ("B-US",))


def test_composite_product_over_the_cap_falls_back(tmp_path):
    db, engine = open_engine(tmp_path / "wide.npz")
    try:
        engine.execute(
            "CREATE TABLE t (a INTEGER, b INTEGER, name TEXT, "
            "PRIMARY KEY (a, b))"
        )
        engine.execute("INSERT INTO t (a, b, name) VALUES (1, 1, 'one')")
        half = MAX_IN_KEY_VALUES // 2 + 1
        left = ", ".join(str(value) for value in range(1, half + 1))
        right = ", ".join(str(value) for value in range(1, half + 1))
        assert engine.execute(
            f"SELECT name FROM t WHERE a IN ({left}) AND b IN ({right})"
        ).rows == (("one",),)
    finally:
        db.close()


def test_composite_partial_key_reads_a_key_range(parts, monkeypatch):
    db, engine = parts
    calls = []
    original = Engine._key_prefix_rows

    def spy(self, table, names, *args, **kwargs):
        calls.append(tuple(names))
        return original(self, table, names, *args, **kwargs)

    monkeypatch.setattr(Engine, "_key_prefix_rows", spy)
    assert engine.execute(
        "SELECT name FROM parts WHERE sku = 'a' ORDER BY name"
    ).rows == (("A-EU",), ("A-US",))
    assert calls == [("sku",)]


def test_composite_trailing_key_only_scans(parts, monkeypatch):
    db, engine = parts
    calls = []
    original = Engine._key_prefix_rows

    def spy(self, *args, **kwargs):
        calls.append(True)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Engine, "_key_prefix_rows", spy)
    assert engine.execute(
        "SELECT name FROM parts WHERE region = 'eu' ORDER BY name"
    ).rows == (("A-EU",), ("B-EU",))
    assert calls == []


def test_like_prefix_reads_a_key_range(tmp_path):
    db, engine = open_like_parts(tmp_path / "like.npz")
    try:
        for sku, region in (
            ("s001", "r0"),
            ("s001", "r1"),
            ("s002", "r0"),
            ("t001", "r0"),
        ):
            engine.execute(
                "INSERT INTO parts (sku, region, name, qty) VALUES "
                f"('{sku}', '{region}', '{sku}-{region}', 1)"
            )
        calls = []
        original = Engine._key_like_rows

        def spy(self, table, names, literal, *args, **kwargs):
            calls.append((tuple(names), literal))
            return original(self, table, names, literal, *args, **kwargs)

        engine._key_like_rows = spy.__get__(engine)
        assert engine.execute(
            "SELECT name FROM parts WHERE sku LIKE 's001%' ORDER BY region"
        ).rows == (("s001-r0",), ("s001-r1",))
        assert calls == [((), "s001")]
    finally:
        db.close()


def test_like_without_a_wildcard_reads_the_exact_key(tmp_path):
    db, engine = open_like_parts(tmp_path / "like_exact.npz")
    try:
        engine.execute(
            "INSERT INTO parts (sku, region, name, qty) VALUES "
            "('s001', 'r0', 'hit', 1)"
        )
        engine.execute(
            "INSERT INTO parts (sku, region, name, qty) VALUES "
            "('s0010', 'r0', 'other', 2)"
        )
        calls = []
        original = Engine._key_like_rows

        def spy(self, *args, **kwargs):
            calls.append(True)
            return original(self, *args, **kwargs)

        engine._key_like_rows = spy.__get__(engine)
        assert engine.execute(
            "SELECT name FROM parts WHERE sku LIKE 's001'"
        ).rows == (("hit",),)
        assert calls == []
    finally:
        db.close()


@pytest.mark.parametrize("pattern", ["%001%", "s0_1%", "s%01", "s%1"])
def test_like_with_a_wildcard_inside_scans(tmp_path, pattern):
    db, engine = open_like_parts(tmp_path / "like_wild.npz")
    try:
        engine.execute(
            "INSERT INTO parts (sku, region, name, qty) VALUES "
            "('s001', 'r0', 'hit', 1)"
        )
        calls = []
        original = Engine._key_like_rows

        def spy(self, *args, **kwargs):
            calls.append(True)
            return original(self, *args, **kwargs)

        engine._key_like_rows = spy.__get__(engine)
        assert engine.execute(
            f"SELECT count(*) FROM parts WHERE sku LIKE '{pattern}'"
        ).rows == ((1,),)
        assert calls == []
    finally:
        db.close()


def test_like_escape_character_scans(tmp_path):
    db, engine = open_like_parts(tmp_path / "like_escape.npz")
    try:
        engine.execute(
            "INSERT INTO parts (sku, region, name, qty) VALUES "
            "('a%b', 'r0', 'hit', 1)"
        )
        calls = []
        original = Engine._key_like_rows

        def spy(self, *args, **kwargs):
            calls.append(True)
            return original(self, *args, **kwargs)

        engine._key_like_rows = spy.__get__(engine)
        assert engine.execute(
            r"SELECT name FROM parts WHERE sku LIKE 'a\%b'"
        ).rows == (("hit",),)
        assert calls == []
    finally:
        db.close()


def test_like_folds_on_sqlite_so_it_scans(tmp_path):
    db, engine = open_like_parts(tmp_path / "like_sqlite.npz", dialect="sqlite")
    try:
        engine.execute(
            "INSERT INTO parts (sku, region, name, qty) VALUES "
            "('s001', 'r0', 'hit', 1)"
        )
        calls = []
        original = Engine._key_like_rows

        def spy(self, *args, **kwargs):
            calls.append(True)
            return original(self, *args, **kwargs)

        engine._key_like_rows = spy.__get__(engine)
        assert engine.execute(
            "SELECT name FROM parts WHERE sku LIKE 'S001%'"
        ).rows == (("hit",),)
        assert calls == []
    finally:
        db.close()


def test_like_prefix_declines_when_it_covers_the_table(tmp_path):
    db, engine = open_like_parts(tmp_path / "like_dense.npz")
    try:
        for index in range(200):
            engine.execute(
                "INSERT INTO parts (sku, region, name, qty) VALUES "
                f"('s{index:04d}', 'r0', 'n{index}', {index})"
            )
        results = []
        original = Engine._key_like_rows

        def spy(self, *args, **kwargs):
            result = original(self, *args, **kwargs)
            results.append(result)
            return result

        engine._key_like_rows = spy.__get__(engine)
        assert engine.execute(
            "SELECT count(*) FROM parts WHERE sku LIKE 's%'"
        ).rows == ((200,),)
        assert results == [None]
    finally:
        db.close()


def test_like_prefix_respects_the_leading_key_column(tmp_path):
    db, engine = open_like_parts(tmp_path / "like_composite.npz")
    try:
        for sku, region in (
            ("s001", "r0"),
            ("s001", "r1"),
            ("s002", "r0"),
        ):
            engine.execute(
                "INSERT INTO parts (sku, region, name, qty) VALUES "
                f"('{sku}', '{region}', '{sku}-{region}', 1)"
            )
        assert engine.execute(
            "SELECT name FROM parts WHERE sku = 's001' AND region LIKE 'r%' "
            "ORDER BY region"
        ).rows == (("s001-r0",), ("s001-r1",))
        assert engine.execute(
            "SELECT name FROM parts WHERE region LIKE 'r%' ORDER BY name"
        ).rows == (("s001-r0",), ("s001-r1",), ("s002-r0",))
    finally:
        db.close()


def test_partial_key_prefix_pages_through_a_range(tmp_path, monkeypatch):
    monkeypatch.setattr(executor_module, "MAX_IN_KEY_VALUES", 2)
    db, engine = open_parts(tmp_path / "prefix.npz")
    try:
        rows = [(f"s{index // 4:03d}", f"r{index % 4}") for index in range(40)]
        fill_parts(
            engine,
            [
                (sku, region, f"{sku}-{region}", index)
                for index, (sku, region) in enumerate(rows)
            ],
        )
        assert engine.execute(
            "SELECT name FROM parts WHERE sku = 's002' ORDER BY region"
        ).rows == (("s002-r0",), ("s002-r1",), ("s002-r2",), ("s002-r3",))
        assert engine.execute(
            "SELECT count(*) FROM parts WHERE sku IN ('s001', 's002', 's007')"
        ).rows == ((12,),)
    finally:
        db.close()


def test_partial_key_prefix_declines_when_it_covers_the_table(tmp_path):
    rows = 2_000
    db, engine = open_parts(tmp_path / "dense_prefix.npz")
    try:
        fill_parts(
            engine,
            [(f"k{index:04d}", "r0", f"n{index}", index) for index in range(rows)],
        )
        calls = []
        original = Engine._key_prefix_rows

        def spy(self, *args, **kwargs):
            calls.append(True)
            return original(self, *args, **kwargs)

        engine._key_prefix_rows = spy.__get__(engine)
        wanted = [f"k{index:04d}" for index in range(1_500)]
        listing = ", ".join(f"'{key}'" for key in wanted)
        assert engine.execute(
            f"SELECT count(*) FROM parts WHERE sku IN ({listing})"
        ).rows == ((1_500,),)
        assert calls == []
    finally:
        db.close()


def test_partial_key_prefix_skips_a_null_list_entry(parts):
    db, engine = parts
    assert engine.execute(
        "SELECT name FROM parts WHERE sku IN (NULL, 'a') ORDER BY region"
    ).rows == (("A-EU",), ("A-US",))
    assert engine.execute(
        "SELECT name FROM parts WHERE sku IN (NULL)"
    ).rows == ()


def test_mysql_text_key_prefix_falls_back(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "mysql.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    try:
        engine = Engine(db, Catalog.from_store(db), dialect="mysql")
        engine.execute(
            "CREATE TABLE parts (sku VARCHAR(8), region VARCHAR(8), name TEXT, "
            "PRIMARY KEY (sku, region))"
        )
        for sku, region, name in (
            ("a", "eu", "A-EU"),
            ("a", "us", "A-US"),
            ("b", "eu", "B-EU"),
        ):
            engine.execute(
                "INSERT INTO parts (sku, region, name) VALUES "
                f"('{sku}', '{region}', '{name}')"
            )
        probes = []
        original = Engine._key_prefix_rows

        def spy(self, *args, **kwargs):
            result = original(self, *args, **kwargs)
            probes.append(result)
            return result

        engine._key_prefix_rows = spy.__get__(engine)
        assert engine.execute(
            "SELECT name FROM parts WHERE sku = 'A' ORDER BY region"
        ).rows == (("A-EU",), ("A-US",))
        assert probes == [None]
    finally:
        db.close()


def test_mysql_integer_key_prefix_still_probes(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "mysql_int.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    try:
        engine = Engine(db, Catalog.from_store(db), dialect="mysql")
        engine.execute(
            "CREATE TABLE parts (tenant INTEGER, id VARCHAR(8), name TEXT, "
            "PRIMARY KEY (tenant, id))"
        )
        for tenant in (1, 2, 3):
            engine.execute(
                "INSERT INTO parts (tenant, id, name) VALUES "
                f"({tenant}, 'x', 'tenant{tenant}')"
            )
        probes = []
        original = Engine._key_prefix_rows

        def spy(self, *args, **kwargs):
            result = original(self, *args, **kwargs)
            probes.append(result)
            return result

        engine._key_prefix_rows = spy.__get__(engine)
        assert engine.execute(
            "SELECT name FROM parts WHERE tenant = 2"
        ).rows == (("tenant2",),)
        assert probes and probes[0] is not None
    finally:
        db.close()


def test_partial_key_prefix_returns_the_vector(parts):
    db, engine = parts
    rows = engine.execute(
        "SELECT sku, embedding FROM parts WHERE sku = 'a' ORDER BY region"
    ).rows
    assert [row[0] for row in rows] == ["a", "a"]
    assert [list(row[1]) for row in rows] == [[1.0, 0.0], [1.0, 0.0]]


def test_composite_null_list_entry_is_skipped(parts, monkeypatch):
    db, engine = parts
    no_scan(db, monkeypatch)
    assert engine.execute(
        "SELECT name FROM parts WHERE sku = 'a' AND region IN ('eu', NULL) "
        "ORDER BY name"
    ).rows == (("A-EU",),)
    assert engine.execute(
        "SELECT name FROM parts WHERE sku = 'a' AND region IN (NULL)"
    ).rows == ()


def test_composite_null_equality_is_empty(parts, monkeypatch):
    db, engine = parts
    no_scan(db, monkeypatch)
    assert engine.execute(
        "SELECT name FROM parts WHERE sku = 'a' AND region = NULL"
    ).rows == ()


def test_composite_probe_keeps_extra_predicates(parts, monkeypatch):
    db, engine = parts
    no_scan(db, monkeypatch)
    assert engine.execute(
        "SELECT name FROM parts WHERE sku = 'a' AND region = 'eu' AND qty = 99"
    ).rows == ()
    assert engine.execute(
        "SELECT name FROM parts WHERE sku IN ('a', 'b') AND region = 'eu' "
        "AND qty > 2"
    ).rows == (("B-EU",),)


def test_composite_probe_takes_parameters(tmp_path):
    db, engine = open_engine(tmp_path / "params.npz")
    try:
        create_parts(engine)
        fill_parts(engine, [("a", "eu", "A-EU", 1), ("a", "us", "A-US", 2)])
        assert engine.execute(
            "SELECT name FROM parts WHERE sku = ? AND region IN (?, ?)",
            ["a", "us", "ap"],
        ).rows == (("A-US",),)
        assert engine.execute(
            "SELECT name FROM parts WHERE sku = :sku AND region = :region",
            {"sku": "a", "region": "eu"},
        ).rows == (("A-EU",),)
    finally:
        db.close()


def test_composite_probe_serves_update_and_delete(parts):
    db, engine = parts
    probes = []
    original = engine._primary_key_rows

    def spy(*args, **kwargs):
        rows = original(*args, **kwargs)
        probes.append(rows)
        return rows

    engine._primary_key_rows = spy
    assert engine.execute(
        "UPDATE parts SET name = 'renamed' WHERE sku = 'b' AND region IN ('eu', 'us')"
    ).tag == "UPDATE 2"
    assert probes and probes[-1] is not None
    assert engine.execute(
        "SELECT name FROM parts WHERE sku = 'b' ORDER BY region"
    ).rows == (("renamed",), ("renamed",))
    assert engine.execute(
        "DELETE FROM parts WHERE sku = 'b' AND region = 'eu'"
    ).tag == "DELETE 1"
    assert probes[-1] is not None
    assert engine.execute("SELECT count(*) FROM parts").rows == ((4,),)


def test_composite_type_mismatch_falls_back(parts, monkeypatch):
    db, engine = parts
    assert engine.execute(
        "SELECT name FROM parts WHERE sku = 7 AND region = 'eu'"
    ).rows == ()


def test_single_key_equality_and_in_still_probe(tmp_path, monkeypatch):
    db, engine = open_engine(tmp_path / "single.npz")
    try:
        db.put_many(
            ["k1", "k2", "k3"],
            [[1.0, 0.0], [0.0, 1.0], [1.0, 1.0]],
            [{"n": 1}, {"n": 2}, {"n": 3}],
        )
        engine = Engine(
            db, Catalog.from_store(db, table="docs", key="id", vector="embedding")
        )
        no_scan(db, monkeypatch)
        assert engine.execute("SELECT n FROM docs WHERE id = 'k2'").rows == ((2,),)
        assert engine.execute(
            "SELECT n FROM docs WHERE id IN ('k1', 'k3') ORDER BY n"
        ).rows == ((1,), (3,))
    finally:
        db.close()


def test_single_key_in_is_probed_in_bounded_chunks(tmp_path, monkeypatch):
    monkeypatch.setattr(executor_module, "MAX_IN_KEY_VALUES", 4)
    rows = 100
    db, engine = open_engine(tmp_path / "bulk.npz")
    try:
        keys = [f"k{index:06d}" for index in range(rows)]
        db.put_many(
            keys,
            [[float(index % 7), 1.0] for index in range(rows)],
            [{"n": index} for index in range(rows)],
        )
        engine = Engine(
            db, Catalog.from_store(db, table="docs", key="id", vector="embedding")
        )
        no_scan(db, monkeypatch)
        wanted = keys[::5]
        listing = ", ".join(f"'{key}'" for key in wanted)
        assert engine.execute(
            f"SELECT count(*) FROM docs WHERE id IN ({listing})"
        ).rows == ((len(wanted),),)
        assert engine.execute(
            f"SELECT n FROM docs WHERE id IN ({listing}) AND n = 5"
        ).rows == ((5,),)
    finally:
        db.close()


def test_key_list_covering_the_table_scans(tmp_path, monkeypatch):
    rows = 4_000
    db, engine = open_engine(tmp_path / "dense.npz")
    try:
        keys = [f"k{index:06d}" for index in range(rows)]
        db.put_many(
            keys,
            [[float(index % 7), 1.0] for index in range(rows)],
            [{"n": index} for index in range(rows)],
        )
        engine = Engine(
            db, Catalog.from_store(db, table="docs", key="id", vector="embedding")
        )
        scans = []
        ordered = db.store.ordered_keys

        def counting():
            scans.append(True)
            return ordered()

        monkeypatch.setattr(db.store, "ordered_keys", counting)
        wanted = keys[::2][:1_500]
        listing = ", ".join(f"'{key}'" for key in wanted)
        assert len(
            engine.execute(f"SELECT n FROM docs WHERE id IN ({listing})").rows
        ) == len(wanted)
        assert scans, "a list covering the table should scan"
    finally:
        db.close()


def test_postgres_dialect_composite_probe(tmp_path, monkeypatch):
    db, engine = open_engine(tmp_path / "pg.npz", dialect="postgres")
    try:
        create_parts(engine, "postgres")
        fill_parts(engine, [("a", "eu", "A-EU", 1), ("a", "us", "A-US", 2)], "postgres")
        no_scan(db, monkeypatch)
        assert engine.execute(
            "SELECT name FROM parts WHERE sku = 'a' AND region IN ('us')"
        ).rows == (("A-US",),)
    finally:
        db.close()
