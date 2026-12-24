import random

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.adapters.sql.parser import (
    literal_shape,
    parse,
    rebind_literals,
    walk_literals,
)


def _engine(tmp_path, name="shape.npz"):
    db = MyceliumDB.open(
        tmp_path / name,
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
    engine.execute(
        "CREATE TABLE t (id INTEGER PRIMARY KEY, s TEXT NOT NULL, n INTEGER NOT NULL)"
    )
    return db, engine


def test_same_shape_across_literal_values():
    first, values = literal_shape("SELECT * FROM t WHERE id = 1 AND s = 'a'")
    second, other = literal_shape("SELECT * FROM t WHERE id = 42 AND s = 'bb'")
    assert first == second
    assert values == [1, "a"]
    assert other == [42, "bb"]


def test_structure_is_part_of_the_shape():
    one, _ = literal_shape("SELECT * FROM t WHERE id = 1")
    two, _ = literal_shape("SELECT * FROM t WHERE id = 1 AND n = 2")
    three, _ = literal_shape("SELECT * FROM t WHERE n = 1")
    assert one != two
    assert one != three


def test_sign_is_an_operator_not_part_of_the_literal():
    positive, positive_values = literal_shape("SELECT * FROM t WHERE n = 5")
    negative, negative_values = literal_shape("SELECT * FROM t WHERE n = -5")
    assert positive != negative
    assert positive_values == [5]
    assert negative_values == [5]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1 -- a comment",
        "SELECT /* a comment */ 1",
        "SELECT \"quoted\" FROM t",
        "SELECT `quoted` FROM t",
        "SELECT [quoted] FROM t",
        "SELECT $1",
        "SELECT @named",
        "SELECT :named",
        "SELECT 'back\\slash'",
        "SELECT 'unterminated",
        "SELECT 1e400",
    ],
)
def test_unsafe_or_unreadable_text_is_not_shaped(sql):
    assert literal_shape(sql) == (None, None)


def test_number_forms_keep_their_python_type():
    _, values = literal_shape("SELECT 1, 1.5, .5, 1., 2e3, 1E-3")
    assert values == [1, 1.5, 0.5, 1.0, 2000.0, 0.001]


TEMPLATES = [
    "SELECT * FROM t WHERE id = {n}",
    "SELECT * FROM t WHERE id = {n} AND s = {s}",
    "SELECT * FROM t WHERE n BETWEEN {n} AND {n2}",
    "SELECT * FROM t WHERE s LIKE {s}",
    "SELECT sum(n) FROM t WHERE s = {s} GROUP BY s LIMIT {n}",
    "INSERT INTO t (id, s, n) VALUES ({n}, {s}, {n2})",
    "INSERT INTO t (id, s, n) VALUES ({n}, {s}, {n2}), ({n3}, {s2}, {n4})",
    "UPDATE t SET s = {s} WHERE id = {n}",
    "DELETE FROM t WHERE id IN ({n}, {n2}, {n3})",
    "SELECT * FROM t WHERE n > -{n}",
    "SELECT * FROM t WHERE s = 'it''s {n}'",
    "SELECT * FROM a JOIN b ON a.id = b.id WHERE a.n = {n}",
    "SELECT CASE WHEN n > {n} THEN {s} ELSE {s2} END FROM t",
    "SELECT coalesce(s, {s}) FROM t WHERE n <> {n2}",
]


def _fill(rng):
    values = {}
    for name in ("n", "n2", "n3", "n4"):
        values[name] = str(rng.randint(0, 10**6))
    for name in ("s", "s2"):
        values[name] = "'" + rng.choice(["alpha", "beta", "g'a", "z", "A b"]) + "'"
    return values


def test_rebinding_matches_a_fresh_parse():
    rng = random.Random(11)
    checked = 0
    for _ in range(300):
        template = rng.choice(TEMPLATES)
        first = template.format(**_fill(rng))
        second = template.format(**_fill(rng))
        try:
            first_tree = parse(first, dialect="sqlite")
            second_tree = parse(second, dialect="sqlite")
        except Exception:
            continue
        first_key, first_values = literal_shape(first)
        second_key, second_values = literal_shape(second)
        if first_key is None or first_key != second_key:
            continue
        scanned = walk_literals(first_tree)
        if scanned is None or scanned != first_values:
            continue
        rebound = rebind_literals(first_tree, second_values)
        assert rebound is not None
        assert type(rebound) is type(second_tree)
        assert walk_literals(rebound) == walk_literals(second_tree)
        checked += 1
    assert checked > 100


def test_engine_answers_literal_variants_like_an_uncached_engine(tmp_path):
    """A cached shape answers exactly what a cold engine answers.

    ``Engine.fork()`` shares the database but starts with empty caches, so the
    same statement runs once with a shape hit and once with a full parse.
    """
    rng = random.Random(3)
    db, engine = _engine(tmp_path)
    try:
        engine.execute("BEGIN")
        for index in range(200):
            engine.execute(
                f"INSERT INTO t (id, s, n) VALUES ({index}, 'v{index % 5}', {index % 17})"
            )
        engine.execute("COMMIT")
        statements = []
        for _ in range(40):
            key = rng.randint(0, 199)
            word = f"v{rng.randint(0, 4)}"
            statements.extend(
                [
                    f"SELECT id, s, n FROM t WHERE id = {key}",
                    f"SELECT count(*) FROM t WHERE s = '{word}'",
                    f"SELECT sum(n) FROM t WHERE n > {rng.randint(0, 15)}",
                    f"SELECT s, count(*) FROM t GROUP BY s ORDER BY s LIMIT {rng.randint(1, 4)}",
                    f"SELECT id FROM t WHERE n BETWEEN {rng.randint(0, 8)} AND {rng.randint(9, 16)}",
                ]
            )
        for sql in statements:
            cached = engine.execute(sql)
            cold = engine.fork().execute(sql)
            assert [tuple(row) for row in cached.rows] == [
                tuple(row) for row in cold.rows
            ], sql
        assert engine._shape_cache
        updated = engine.execute("UPDATE t SET n = 42 WHERE id = 7")
        cold_update = engine.fork().execute("UPDATE t SET n = 42 WHERE id = 7")
        assert updated.tag == cold_update.tag
        deleted = engine.execute("DELETE FROM t WHERE id = -1")
        cold_delete = engine.fork().execute("DELETE FROM t WHERE id = -1")
        assert deleted.tag == cold_delete.tag
        assert [tuple(row) for row in deleted.rows] == [
            tuple(row) for row in cold_delete.rows
        ]
    finally:
        db.close()


def test_shape_cache_is_bounded(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        for index in range(engine._SHAPE_CACHE_LIMIT + 20):
            engine.execute(f"SELECT * FROM t WHERE n = {index}")
        assert len(engine._shape_cache) <= engine._SHAPE_CACHE_LIMIT
    finally:
        db.close()
