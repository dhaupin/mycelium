"""T57: payloads must be strict JSON before they reach a WAL or snapshot."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB, PayloadNotJSONError


def _database(tmp_path):
    return MyceliumDB.open(tmp_path / "db.npz", dim=8, compact=True, auto_flush=False)


def test_nan_payload_is_refused_before_it_reaches_the_wal(tmp_path):
    db = _database(tmp_path)
    with pytest.raises(PayloadNotJSONError, match="not a finite JSON number"):
        db.put("a", [1, 2, 3, 4, 5, 6, 7, 8], {"score": float("nan")})
    assert len(db) == 0
    assert not db.store.log_path.exists() or db.store.log_path.read_bytes() == b""


def test_nested_non_finite_and_non_string_keys_are_refused(tmp_path):
    db = _database(tmp_path)
    with pytest.raises(PayloadNotJSONError):
        db.put_many(["a"], [[1, 2, 3, 4, 5, 6, 7, 8]], [{"nested": {"value": float("inf")}}])
    with pytest.raises(PayloadNotJSONError, match="non-string object key"):
        db.put("a", [1, 2, 3, 4, 5, 6, 7, 8], {1: "not a JSON object key"})
    assert len(db) == 0


def test_flush_and_verify_refuse_a_payload_injected_in_memory(tmp_path):
    db = _database(tmp_path)
    db.put("a", [1, 2, 3, 4, 5, 6, 7, 8], {"ok": True})
    db.store._payloads[0] = {"score": float("nan")}

    with pytest.raises(PayloadNotJSONError):
        db.flush()
    with pytest.raises(ValueError, match="not JSON-serializable"):
        db.verify()

    db.store._payloads[0] = {"ok": True}
    db.flush()
    assert db.verify()["payloads_ok"] is True
