"""T455-PERF-77FYF: ordered page reads consume pending index deltas."""

from __future__ import annotations

from mycelium.payload_index import PayloadIndex
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.connectors import get_connector


def test_ordered_page_view_reads_pending_deltas_without_materializing():
    keys = ["a", "b", "c", "d"]
    payloads = [
        {"price": 1.0},
        {"price": 2.0},
        {"price": 3.0},
        {"price": 4.0},
    ]
    live = PayloadIndex(keys, [dict(payload) for payload in payloads])
    live.replace_many_delta(
        [
            ("a", {"price": 1.0}, {"price": 5.5}, ("price",)),
            ("d", {"price": 4.0}, {"price": 0.5}, ("price",)),
        ]
    )
    assert live._ordered_pending

    view = live.ordered_page_view("price")
    assert view is not None
    _kind, entries, removed, added = view
    assert live._ordered_pending
    merged_keys = list(Engine._ordered_overlay_keys(entries, removed, added, False))
    assert merged_keys == ["d", "b", "c", "a"]
    assert list(Engine._ordered_overlay_keys(entries, removed, added, True)) == [
        "a",
        "c",
        "b",
        "d",
    ]

    materialized = live._ordered["price"]["number"]
    assert [key for _value, key in materialized] == merged_keys
    assert live._ordered_pending == {}


def test_ordered_page_view_declines_a_mixed_kind_delta():
    live = PayloadIndex(["a"], [{"n": 1}])
    live.replace_many_delta(
        [("a", {"n": 1}, {"n": "1"}, ("n",))]
    )
    assert live.ordered_page_view("n") is None
    assert live._ordered["n"]["string"] == [("1", "a")]


def test_sql_ordered_page_skips_materialization_until_needed(tmp_path):
    session = get_connector("embedded").connect(tmp_path / "ordered.npz", dim=4)
    try:
        session.execute(
            "CREATE TABLE items (id INTEGER PRIMARY KEY, category TEXT NOT NULL, "
            "price REAL NOT NULL, qty INTEGER NOT NULL, name TEXT NOT NULL)"
        )
        session.execute("CREATE INDEX items_price_idx ON items (price)")
        values = ", ".join(
            f"({index}, 'cat-{index % 5}', {index * 0.5}, {index % 3}, 'name-{index}')"
            for index in range(70)
        )
        session.execute(
            "INSERT INTO items (id, category, price, qty, name) VALUES " + values
        )
        update = "UPDATE items SET price = price + 2.0 WHERE id = ?"
        for start in (0, 35):
            session.begin()
            for key in range(start, start + 35):
                session.execute(update, (key,))
            session.commit()

        index = session.db.store._payload_index
        assert index._ordered_pending

        page = session.query(
            "SELECT id, price FROM items ORDER BY price LIMIT 10"
        ).rows
        assert page == tuple((key, key * 0.5 + 2.0) for key in range(10))
        assert index._ordered_pending

        tail = session.query(
            "SELECT id, price FROM items ORDER BY price DESC LIMIT 7"
        ).rows
        assert tail == tuple((key, key * 0.5 + 2.0) for key in range(69, 62, -1))
        assert index._ordered_pending

        offset_page = session.query(
            "SELECT id FROM items ORDER BY price LIMIT 5 OFFSET 3"
        ).rows
        assert offset_page == tuple((key,) for key in range(3, 8))
        assert index._ordered_pending

        ranged = session.query(
            "SELECT id, price FROM items WHERE price >= 34.0 "
            "ORDER BY price LIMIT 5"
        ).rows
        expected = tuple((key, key * 0.5 + 2.0) for key in range(64, 69))
        assert ranged == expected
        assert not index._ordered_pending
    finally:
        session.close()
