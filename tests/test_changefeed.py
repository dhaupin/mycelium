import pytest

from mycelium import ChangeFeed, MyceliumDB


def open_db(path, **kwargs):
    return MyceliumDB.open(
        path,
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
        **kwargs,
    )


def test_feed_records_all_write_paths(tmp_path):
    db = open_db(tmp_path / "feed.npz", change_log=True)
    try:
        db.put("a", [1, 0, 0, 0], {"v": 1})
        db.put_many(["b", "c"], [[0, 1, 0, 0], [0, 0, 1, 0]], [{"v": 2}, {"v": 3}])
        db.write_batch(
            [
                {"op": "put", "key": "d", "vector": [0, 0, 0, 1], "payload": {"v": 4}},
                {"op": "delete", "key": "b"},
            ]
        )
        db.delete("a")
        db.delete_many(["c", "d"])
        records = db.change_feed.read()
        assert [record["seq"] for record in records] == list(range(1, 9))
        assert [record["op"] for record in records] == [
            "put",
            "put",
            "put",
            "put",
            "delete",
            "delete",
            "delete",
            "delete",
        ]
        assert records[0]["vector"] == [1.0, 0.0, 0.0, 0.0]
        assert records[0]["payload"] == {"v": 1}
        assert records[-1] == {
            "seq": 8,
            "created": records[-1]["created"],
            "op": "delete",
            "key": "d",
        }
        assert db.change_feed.read(after=3, limit=2)[0]["seq"] == 4
        assert db.change_feed.tail(2)[0]["seq"] == 7
    finally:
        db.close()


def test_feed_sequence_survives_reopen_and_custom_path(tmp_path):
    path = tmp_path / "feed.npz"
    db = open_db(path, change_log=True)
    db.put("a", [1, 0, 0, 0], {"v": 1})
    db.close()
    db = open_db(path, change_log=True)
    try:
        db.put("b", [0, 1, 0, 0], {"v": 2})
        assert [record["seq"] for record in db.change_feed.read()] == [1, 2]
    finally:
        db.close()

    custom = tmp_path / "custom.jsonl"
    db = open_db(tmp_path / "custom.npz", change_log=custom)
    try:
        db.put("c", [0, 0, 1, 0], {"v": 3})
        assert ChangeFeed(custom).read()[0]["key"] == "c"
    finally:
        db.close()


def test_feed_is_opt_in_and_rejects_bad_input(tmp_path):
    db = open_db(tmp_path / "plain.npz")
    try:
        db.put("a", [1, 0, 0, 0], {"v": 1})
        assert db.change_feed is None
        assert not (tmp_path / "plain.npz.changes").exists()
    finally:
        db.close()

    feed = ChangeFeed(tmp_path / "bad.jsonl")
    feed.path.write_text("{not json}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="line 1"):
        feed.read()
    with pytest.raises(ValueError, match="after"):
        feed.read(after=-1)
    with pytest.raises(ValueError, match="limit"):
        feed.read(limit=0)


def test_changes_cli(tmp_path, monkeypatch):
    from tests.test_cli import ENV, run_json

    monkeypatch.setitem(ENV, "MYCELIUM_CHANGE_LOG", "1")
    db = tmp_path / "cli.npz"
    run_json("init", db, "--dim", "4", cwd=tmp_path)
    run_json("put", db, "--key", "a", "--vector", "[1,0,0,0]", cwd=tmp_path)
    run_json("put", db, "--key", "b", "--vector", "[0,1,0,0]", cwd=tmp_path)

    result = run_json("changes", db, cwd=tmp_path)
    assert [record["key"] for record in result["changes"]] == ["a", "b"]
    assert result["last_seq"] == 2
    after = run_json("changes", db, "--after", "1", "--limit", "1", cwd=tmp_path)
    assert after["changes"][0]["key"] == "b"
    assert after["last_seq"] == 2
