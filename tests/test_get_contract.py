"""get is strict (KeyError); try_get is the soft door (None)."""

import pytest

from mycelium import MyceliumDB


def test_get_raises_and_try_get_returns_none(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "k.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    try:
        db.put("k", None, {"n": 1})
        db.flush()
        assert db.get("k")[1] == {"n": 1}
        assert db.try_get("k")[1] == {"n": 1}
        assert db.try_get("missing") is None
        with pytest.raises(KeyError):
            db.get("missing")
        with pytest.raises(KeyError):
            db["missing"]
        db.delete("k")
        assert "k" not in db
        assert db.try_get("k") is None
    finally:
        db.close()
