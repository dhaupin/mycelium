"""The cached append state never hides a replaced, truncated, or legacy log."""

import numpy as np

from mycelium.store import wal
from mycelium.store.kv import MyceliumKV


def _store(tmp_path, name="s.npz"):
    return MyceliumKV(4, path=tmp_path / name, auto_flush=False, fsync=False)


def _records(path):
    return wal.read_records(path)


def test_append_state_writes_one_header_for_many_appends(tmp_path):
    path = tmp_path / "state.wal"
    state = wal.WalAppendState()
    for index in range(5):
        wal.append_records(path, [{"op": "delete", "key": f"k{index}"}], state=state)
    data = path.read_bytes()
    assert data.count(wal.MAGIC) == 1
    assert [record["key"] for record in _records(path)] == [f"k{i}" for i in range(5)]


def test_append_state_redetects_a_replaced_log(tmp_path):
    path = tmp_path / "replaced.wal"
    state = wal.WalAppendState()
    wal.append_records(path, [{"op": "delete", "key": "first"}], state=state)
    path.write_text(
        '{"op":"put","key":"legacy","vector":[1,1,1,1],"payload":null}\n',
        encoding="utf-8",
    )
    wal.append_records(path, [{"op": "delete", "key": "second"}], state=state)
    text = path.read_text(encoding="utf-8")
    assert text.count("\n") == 2
    assert "second" in text


def test_append_state_redetects_a_truncated_log(tmp_path):
    path = tmp_path / "truncated.wal"
    state = wal.WalAppendState()
    for index in range(3):
        wal.append_records(path, [{"op": "delete", "key": f"k{index}"}], state=state)
    path.write_bytes(b"")
    wal.append_records(path, [{"op": "delete", "key": "after"}], state=state)
    assert path.read_bytes().startswith(wal.MAGIC)
    assert [record["key"] for record in _records(path)] == ["after"]


def test_store_replay_sees_appends_after_the_state_is_reused(tmp_path):
    store = _store(tmp_path)
    store.put("a", np.zeros(4), {"n": 1})
    store.flush()
    store.put("b", np.ones(4), {"n": 2})
    store.delete("a")
    loaded = MyceliumKV.load(tmp_path / "s.npz", auto_flush=False, fsync=False)
    assert loaded.ordered_keys() == ["b"]
    assert loaded.payload_for_key("b") == {"n": 2}
