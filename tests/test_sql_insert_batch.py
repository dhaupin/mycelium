"""A multi-row ``INSERT`` through the pre-bound row layout.

``_insert_fast`` used to answer one row per statement. A batch statement is the
same shape repeated, so the descriptor now carries the row count and every row
reads its own slice of the parameters. These cases hold the parts a batch can
get wrong: the row count, the last rowid, statement atomicity, and the shapes
that must keep the general path.
"""

from __future__ import annotations

import pytest

from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.connectors import get_connector

GROUP = "(?, ?, ?)"


@pytest.fixture()
def session(tmp_path):
    connection = get_connector("embedded").connect(tmp_path / "batch.myc", dim=4)
    connection.execute(
        "CREATE TABLE items (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "qty INTEGER NOT NULL, price REAL NOT NULL, name TEXT)"
    )
    try:
        yield connection
    finally:
        connection.close()


def _batch(rows):
    return "INSERT INTO items (id, qty, price, name) VALUES " + ", ".join(
        ["(?, ?, ?, ?)"] * len(rows)
    )


def _rows(session, sql="SELECT id, qty FROM items ORDER BY id"):
    return [tuple(row) for row in session.query(sql).rows]


def test_a_batch_statement_writes_every_row(session):
    rows = [(number, number % 5, float(number)) for number in range(1, 41)]
    result = session.execute(
        _batch(rows),
        params=[value for row in rows for value in (*row, f"n-{row[0]}")],
    )
    assert result.tag == "INSERT 0 40"
    assert len(_rows(session)) == 40
    assert _rows(session)[0] == (1, 1)
    assert _rows(session)[-1] == (40, 0)


def test_a_batch_statement_reports_its_count_and_last_rowid(session):
    rows = [(number, 0, 1.0) for number in (7, 8, 9)]
    session.execute(_batch(rows), params=[value for row in rows for value in (*row, None)])
    assert session.query("SELECT changes() AS c").rows[0][0] == 3
    assert session.query("SELECT last_insert_rowid() AS i").rows[0][0] == 9


def test_a_duplicate_inside_one_statement_writes_nothing(session):
    session.execute(_batch([(1, 0, 1.0)]), params=[1, 0, 1.0, None])
    with pytest.raises(SQLError) as error:
        session.execute(
            _batch([(2, 0, 1.0), (1, 0, 1.0)]),
            params=[2, 0, 1.0, None, 1, 0, 1.0, None],
        )
    assert error.value.code == "23505"
    # The first row of the failed statement must not survive it.
    assert _rows(session) == [(1, 0)]


def test_a_batch_statement_that_collides_with_a_stored_row_writes_nothing(session):
    session.execute(_batch([(5, 0, 1.0)]), params=[5, 0, 1.0, None])
    with pytest.raises(SQLError):
        session.execute(
            _batch([(6, 0, 1.0), (5, 0, 1.0)]),
            params=[6, 0, 1.0, None, 5, 0, 1.0, None],
        )
    assert _rows(session) == [(5, 0)]


def test_a_missing_parameter_is_rejected(session):
    with pytest.raises(SQLError) as error:
        session.execute(_batch([(1, 0, 1.0), (2, 0, 1.0)]), params=[1, 0, 1.0])
    assert error.value.code == "42P02"
    assert _rows(session) == []


def test_a_mixed_literal_and_parameter_statement_still_works(session):
    """One literal drops the statement to the general path; it must still run."""
    session.execute(
        "INSERT INTO items (id, qty, price, name) VALUES (?, ?, 2.5, ?), (?, ?, 3.5, ?)",
        params=[1, 1, "a", 2, 2, "b"],
    )
    assert _rows(session) == [(1, 1), (2, 2)]


def test_a_batch_into_a_transaction_is_visible_to_the_transaction(session):
    session.execute("BEGIN")
    rows = [(number, 0, 1.0) for number in (1, 2, 3)]
    session.execute(_batch(rows), params=[value for row in rows for value in (*row, None)])
    assert session.query("SELECT COUNT(*) AS c FROM items").rows[0][0] == 3
    session.execute("ROLLBACK")
    assert _rows(session) == []


def test_a_batch_with_a_vector_column_writes_each_vector(session):
    session.execute(
        "CREATE TABLE vectors (id INTEGER PRIMARY KEY, embedding VECTOR(4), label TEXT)"
    )
    session.execute(
        "INSERT INTO vectors (id, embedding, label) VALUES (?, ?, ?), (?, ?, ?)",
        params=[1, [1, 2, 3, 4], "a", 2, [5, 6, 7, 8], "b"],
    )
    rows = [
        tuple(row)
        for row in session.query("SELECT id, label FROM vectors ORDER BY id").rows
    ]
    assert rows == [(1, "a"), (2, "b")]


def test_an_owned_batch_still_checks_its_operations(tmp_path):
    """The transaction's fast path skips cloning, not validation."""
    from mycelium import MyceliumDB

    db = MyceliumDB.open(tmp_path / "owned.myc", dim=4)
    try:
        with pytest.raises(TypeError):
            db._write_batch_owned([{"op": "put", "key": 5, "vector": [0, 0, 0, 0]}])
        with pytest.raises(ValueError):
            db._write_batch_owned([{"op": "nope"}])
    finally:
        db.close()


@pytest.fixture()
def key_session(tmp_path):
    connection = get_connector("embedded").connect(tmp_path / "keys.myc", dim=4)
    connection.execute(
        "CREATE TABLE keys (id INTEGER PRIMARY KEY, name TEXT NOT NULL)"
    )
    try:
        yield connection
    finally:
        connection.close()


def test_a_key_staged_by_an_earlier_statement_is_seen(key_session):
    # A batch resolves its key check once, so it must still see what an earlier
    # statement in the same transaction staged.
    key_session.begin()
    key_session.execute("INSERT INTO keys (id, name) VALUES (1, 'a'), (2, 'b')")
    with pytest.raises(SQLError) as error:
        key_session.execute("INSERT INTO keys (id, name) VALUES (2, 'again')")
    assert error.value.code == "23505"
    key_session.rollback()


def test_a_staged_delete_frees_the_key_for_the_batch(key_session):
    key_session.execute("INSERT INTO keys (id, name) VALUES (5, 'old')")
    key_session.begin()
    key_session.execute("DELETE FROM keys WHERE id = 5")
    key_session.execute("INSERT INTO keys (id, name) VALUES (5, 'new'), (6, 'six')")
    key_session.commit()
    rows = sorted(key_session.execute("SELECT id, name FROM keys").rows)
    assert rows == [(5, "new"), (6, "six")]


def test_a_batch_that_collides_partway_writes_nothing(key_session):
    with pytest.raises(SQLError):
        key_session.execute(
            "INSERT INTO keys (id, name) VALUES (7, 'a'), (7, 'b'), (8, 'c')"
        )
    assert list(key_session.execute("SELECT id FROM keys").rows) == []


def test_a_batch_into_a_store_without_a_transaction_still_rejects_a_collision(key_session):
    key_session.execute("INSERT INTO keys (id, name) VALUES (9, 'stored')")
    with pytest.raises(SQLError) as error:
        key_session.execute("INSERT INTO keys (id, name) VALUES (9, 'clash')")
    assert error.value.code == "23505"


@pytest.fixture()
def vector_session(tmp_path):
    connection = get_connector("embedded").connect(tmp_path / "vec.myc", dim=3)
    connection.execute(
        "CREATE TABLE points (id INTEGER PRIMARY KEY, embedding BLOB)"
    )
    try:
        yield connection
    finally:
        connection.close()


def test_a_batch_of_json_string_vectors_falls_back_per_row(vector_session):
    # The one-pass matrix conversion only takes plain lists, so string values
    # must still parse exactly as a single row does.
    vector_session.execute(
        "INSERT INTO points (id, embedding) VALUES (?, ?), (?, ?)",
        (1, "[0,1,2]", 2, [3, 4, 5]),
    )
    rows = sorted(vector_session.execute("SELECT id, embedding FROM points").rows)
    assert [row[0] for row in rows] == [1, 2]
    assert [list(row[1]) for row in rows] == [[0, 1, 2], [3, 4, 5]]


def test_a_batch_with_a_wrong_dimension_writes_nothing(vector_session):
    with pytest.raises(SQLError) as error:
        vector_session.execute(
            "INSERT INTO points (id, embedding) VALUES (?, ?), (?, ?)",
            (1, [0, 1, 2], 2, [3, 4]),
        )
    assert error.value.code == "22000"
    assert list(vector_session.execute("SELECT id FROM points").rows) == []


def test_a_batch_with_a_non_finite_vector_writes_nothing(vector_session):
    with pytest.raises(SQLError) as error:
        vector_session.execute(
            "INSERT INTO points (id, embedding) VALUES (?, ?), (?, ?)",
            (1, [0, 1, 2], 2, [3, float("inf"), 5]),
        )
    assert error.value.code == "22000"
    assert list(vector_session.execute("SELECT id FROM points").rows) == []
