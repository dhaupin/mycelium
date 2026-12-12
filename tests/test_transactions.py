import pytest

from mycelium import MyceliumDB, Transaction


def open_db(path, readonly=False):
    return MyceliumDB.open(
        path,
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
        readonly=readonly,
    )


def test_staged_reads_and_commit(tmp_path):
    db = open_db(tmp_path / "tx.npz")
    try:
        db.put("old", [0, 0, 0, 1], {"v": 0})
        tx = db.transaction()
        assert isinstance(tx, Transaction)
        tx.put("a", [1, 0, 0, 0], {"v": 1})
        tx.put("b", [0, 1, 0, 0], {"v": 2})
        tx.delete("old")
        assert tx.get("a")[1] == {"v": 1}
        with pytest.raises(KeyError):
            tx.get("old")
        assert db.get("old")[1] == {"v": 0}
        result = tx.commit()
        assert result.written == 2
        assert result.deleted == 1
        assert sorted(db.keys()) == ["a", "b"]
        assert db.get("a")[1] == {"v": 1}
        with pytest.raises(RuntimeError, match="closed"):
            tx.commit()
    finally:
        db.close()


def test_rollback_and_context_manager(tmp_path):
    db = open_db(tmp_path / "tx.npz")
    try:
        tx = db.transaction()
        tx.put("a", [1, 0, 0, 0], {"v": 1})
        tx.rollback()
        assert db.keys() == []
        with pytest.raises(RuntimeError, match="closed"):
            tx.put("b", [0, 1, 0, 0])

        with db.transaction() as tx:
            tx.put("c", [0, 0, 1, 0], {"v": 3})
        assert db.get("c")[1] == {"v": 3}

        with pytest.raises(RuntimeError, match="abort"):
            with db.transaction() as tx:
                tx.put("d", [0, 0, 0, 1], {"v": 4})
                raise RuntimeError("abort")
        assert "d" not in db.keys()
    finally:
        db.close()


def test_last_operation_wins_and_validation(tmp_path):
    db = open_db(tmp_path / "tx.npz")
    try:
        db.put("a", [1, 0, 0, 0], {"v": 1})
        with db.transaction() as tx:
            tx.delete("a")
            tx.put("a", [0, 1, 0, 0], {"v": 2})
            tx.put("a", [0, 0, 1, 0], {"v": 3})
        assert db.get("a")[1] == {"v": 3}
        with pytest.raises(ValueError, match="4-vector"):
            db.transaction().put("bad", [1, 2])
        with pytest.raises(TypeError, match="keys"):
            db.transaction().put(1, [1, 0, 0, 0])
        with pytest.raises(ValueError, match="payload"):
            db.transaction().put("bad", [1, 0, 0, 0], {"x": float("nan")})
        with pytest.raises(ValueError, match="keys"):
            db.transaction().put_many(["a"], [[1, 0, 0, 0], [0, 1, 0, 0]])
    finally:
        db.close()


def test_readonly_commit_is_rejected(tmp_path):
    path = tmp_path / "tx.npz"
    db = open_db(path)
    db.put("a", [1, 0, 0, 0], {"v": 1})
    db.close()
    db = open_db(path, readonly=True)
    try:
        tx = db.transaction()
        tx.put("b", [0, 1, 0, 0], {"v": 2})
        with pytest.raises(PermissionError):
            tx.commit()
    finally:
        db.close()
