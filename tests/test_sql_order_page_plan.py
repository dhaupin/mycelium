"""T395: the compiled ordered page must answer exactly what the general path does."""

from __future__ import annotations

import pytest

from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.connectors import get_connector


def connect(path, **options):
    return get_connector("embedded").connect(path, dim=4, **options)


def schema(session):
    session.execute(
        "CREATE TABLE items (id INTEGER PRIMARY KEY, category TEXT, "
        "price REAL, qty INTEGER, name TEXT)"
    )
    rows = [
        (1, "a", 10.0, 3, "one"),
        (2, "b", 20.0, 1, "two"),
        (3, "a", 20.0, 2, "three"),
        (4, "c", 30.0, 1, "four"),
        (5, "b", None, 3, "five"),
        (6, "a", 40.0, 2, "six"),
        (7, "c", 20.0, 3, "seven"),
        (8, "b", 50.0, 1, "eight"),
        (9, "a", 30.0, 2, "nine"),
        (10, "c", 10.0, 3, "ten"),
    ]
    for column in ("price", "qty", "name"):
        session.execute(f"CREATE INDEX items_{column}_idx ON items ({column})")
    session.execute(
        "INSERT INTO items (id, category, price, qty, name) VALUES "
        + ", ".join(
            "({}, {}, {}, {}, '{}')".format(
                key,
                "NULL" if category is None else f"'{category}'",
                "NULL" if price is None else price,
                "NULL" if qty is None else qty,
                name,
            )
            for key, category, price, qty, name in rows
        )
    )


STATEMENTS = [
    ("SELECT id, price FROM items WHERE price >= ? ORDER BY price DESC, id ASC LIMIT 3", [10.0]),
    ("SELECT id, price FROM items WHERE price >= ? ORDER BY price DESC, id ASC LIMIT 3 OFFSET 2", [10.0]),
    ("SELECT id, price FROM items WHERE price > ? ORDER BY price ASC, id ASC LIMIT 3", [10.0]),
    ("SELECT id, price FROM items WHERE price <= ? ORDER BY price DESC, id ASC LIMIT 4", [20.0]),
    ("SELECT id, price FROM items WHERE price = ? ORDER BY price DESC, id ASC LIMIT 5", [20.0]),
    (
        "SELECT id, price FROM items WHERE price >= ? AND price < ? "
        "ORDER BY price ASC, id ASC LIMIT 4",
        [10.0, 40.0],
    ),
    (
        "SELECT id, price FROM items WHERE price >= ? AND qty = 3 "
        "ORDER BY price DESC, id ASC LIMIT 4",
        [10.0],
    ),
    (
        "SELECT id, price FROM items WHERE price >= ? OR qty = 1 "
        "ORDER BY price DESC, id ASC LIMIT 4",
        [30.0],
    ),
    ("SELECT id, name FROM items ORDER BY name ASC, id ASC LIMIT 3", None),
    ("SELECT id, name FROM items WHERE name >= ? ORDER BY name DESC, id ASC LIMIT 3", ["c"]),
    ("SELECT id, qty FROM items WHERE qty >= ? ORDER BY qty DESC, id ASC LIMIT 5", [1]),
    ("SELECT id, qty FROM items WHERE qty >= ? ORDER BY qty ASC, id ASC LIMIT 5", [1]),
    ("SELECT id, price FROM items WHERE price >= ? ORDER BY price DESC LIMIT 3", [10.0]),
    ("SELECT id, price FROM items WHERE price >= ? ORDER BY price DESC, id DESC LIMIT 3", [10.0]),
    ("SELECT id, price FROM items WHERE price >= ? ORDER BY price DESC, id ASC LIMIT 50", [10.0]),
    ("SELECT id, price FROM items WHERE price >= ? ORDER BY price DESC, id ASC LIMIT 0", [10.0]),
    ("SELECT id, price FROM items WHERE price >= ? ORDER BY price DESC, id ASC LIMIT 3", [99.0]),
    ("SELECT * FROM items WHERE price >= ? ORDER BY price DESC, id ASC LIMIT 3", [20.0]),
    ("SELECT id, price FROM items WHERE price >= '20' ORDER BY price DESC, id ASC LIMIT 3", None),
]


def _run(path, sql, params, compiled):
    session = connect(path)
    try:
        schema(session)
        if not compiled:
            session.engine._order_limit_select = lambda *args, **options: None
        try:
            result = session.execute(sql, params=params)
            outcome = (result.tag, result.rows)
        except SQLError as error:
            outcome = ("error", error.code)
    finally:
        session.close()
    return outcome


@pytest.mark.parametrize("sql,params", STATEMENTS)
def test_compiled_page_matches_the_general_path(tmp_path, sql, params):
    compiled = _run(tmp_path / "compiled.npz", sql, params, True)
    general = _run(tmp_path / "general.npz", sql, params, False)
    assert compiled == general


def test_pure_range_page_uses_the_compiled_page(tmp_path):
    session = connect(tmp_path / "page.npz")
    try:
        schema(session)
        engine = session.engine
        # Every shape the agreement list covers through the compiled page must
        # really compile; a silent hand-back would make those cases vacuous.
        for sql, params in (
            ("SELECT id, price FROM items WHERE price >= ? "
             "ORDER BY price DESC, id ASC LIMIT 3", [10.0]),
            ("SELECT id, price FROM items WHERE price >= ? AND price < ? "
             "ORDER BY price ASC, id ASC LIMIT 4", [10.0, 40.0]),
            ("SELECT id, qty FROM items WHERE qty >= ? "
             "ORDER BY qty DESC, id ASC LIMIT 5", [1]),
            ("SELECT id, name FROM items WHERE name >= ? "
             "ORDER BY name DESC, id ASC LIMIT 3", ["c"]),
        ):
            assert engine._order_limit_select(
                engine._parse_cached(sql), params
            ) is not None
        compiled = engine._order_limit_select(
            engine._parse_cached(
                "SELECT id, price FROM items WHERE price >= ? "
                "ORDER BY price DESC, id ASC LIMIT 3"
            ),
            [10.0],
        )
        assert compiled is not None
        # The lazy path must answer the range from the SQL tree, so the filter
        # translation it exists to avoid never runs for this shape.
        assert engine._ordered_bounds_from_sql(
            engine._parse_cached(
                "SELECT id, price FROM items WHERE price >= ? "
                "ORDER BY price DESC, id ASC LIMIT 3"
            ).where,
            compiled.table,
            [10.0],
            "price",
            "number",
        ) == (10.0, True, None, True)
    finally:
        session.close()


def test_bounds_from_sql_declines_what_it_cannot_prove(tmp_path):
    session = connect(tmp_path / "bounds.npz")
    try:
        schema(session)
        engine = session.engine
        table = engine._table("items")

        def bounds(sql, params, kind="number"):
            return engine._ordered_bounds_from_sql(
                engine._parse_cached(sql).where, table, params, "price", kind
            )

        assert bounds("SELECT 1 FROM items WHERE price >= ?", [10.0]) == (
            10.0,
            True,
            None,
            True,
        )
        assert bounds("SELECT 1 FROM items WHERE price > ?", [10.0]) == (
            10.0,
            False,
            None,
            True,
        )
        assert bounds(
            "SELECT 1 FROM items WHERE price >= ? AND price < ?", [10.0, 40.0]
        ) == (10.0, True, 40.0, False)
        # A residual conjunct, an OR, the wrong column, a string bound against a
        # numeric column, and a non-literal right side all keep the translated
        # path.
        assert bounds("SELECT 1 FROM items WHERE price >= ? AND qty = 1", [10.0]) is None
        assert bounds("SELECT 1 FROM items WHERE price >= ? OR price < ?", [10.0, 40.0]) is None
        assert bounds("SELECT 1 FROM items WHERE qty >= ?", [1]) is None
        assert bounds("SELECT 1 FROM items WHERE price >= ?", ["10"]) is None
        assert bounds("SELECT 1 FROM items WHERE ? >= price", [10.0]) is None
        assert bounds("SELECT 1 FROM items WHERE price >= ?", [None]) is None
        # A text ordering column only accepts text bounds.
        assert engine._ordered_bounds_from_sql(
            engine._parse_cached("SELECT 1 FROM items WHERE name >= ?").where,
            table,
            ["a"],
            "name",
            "string",
        ) == ("a", True, None, True)
        assert engine._ordered_bounds_from_sql(
            engine._parse_cached("SELECT 1 FROM items WHERE name >= ?").where,
            table,
            [1],
            "name",
            "string",
        ) is None
    finally:
        session.close()


def test_ordered_tie_page_sees_writes_after_the_sort_keys_are_cached(tmp_path):
    from mycelium_ext.connectors import get_connector

    session = get_connector("embedded").connect(tmp_path / "tie.npz", dim=4)
    try:
        session.execute(
            "CREATE TABLE items (id INTEGER PRIMARY KEY, qty INTEGER NOT NULL, name TEXT NOT NULL)"
        )
        session.execute("CREATE INDEX items_qty_idx ON items (qty)")
        session.execute(
            "INSERT INTO items (id, qty, name) VALUES "
            "(7, 6, 'a'), (70, 6, 'b'), (700, 5, 'c')"
        )
        page = "SELECT id FROM items ORDER BY qty DESC, id ASC LIMIT 2"
        assert list(session.execute(page).rows) == [(7,), (70,)]
        # The sort keys are cached for this index state; a write must drop them
        # so a new tie member smaller than the page head enters the page.
        session.execute("INSERT INTO items (id, qty, name) VALUES (3, 6, 'd')")
        assert list(session.execute(page).rows) == [(3,), (7,)]
        session.execute("UPDATE items SET qty = 9 WHERE id = 700")
        assert list(session.execute(page).rows) == [(700,), (3,)]
        session.execute("DELETE FROM items WHERE id = 3")
        assert list(session.execute(page).rows) == [(700,), (7,)]
    finally:
        session.close()
