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
    feed.path.write_text('{"seq": "not-an-integer", "op": "delete"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="invalid seq"):
        feed.read()
    with pytest.raises(ValueError, match="after"):
        feed.read(after=-1)
    with pytest.raises(ValueError, match="limit"):
        feed.read(limit=0)


def test_append_rejects_non_mapping_operations_and_empty_keys(tmp_path):
    feed = ChangeFeed(tmp_path / "feed.jsonl", fsync=False)
    with pytest.raises(TypeError, match="mapping"):
        feed.append(["not-a-mapping"])
    with pytest.raises(ValueError, match="non-empty string key"):
        feed.append([{"op": "delete", "key": ""}])
    with pytest.raises(ValueError, match="non-empty string key"):
        feed.append([{"op": "delete", "key": 1}])
    assert not feed.path.exists() or feed.path.read_text() == ""


def test_failed_append_does_not_consume_a_sequence(tmp_path):
    feed = ChangeFeed(tmp_path / "feed.jsonl", fsync=False)
    with pytest.raises(ValueError, match="unknown change operation"):
        feed.append(
            [
                {"op": "put", "key": "a", "vector": [1, 0, 0, 0], "payload": None},
                {"op": "bogus", "key": "b"},
            ]
        )
    records = feed.append([{"op": "delete", "key": "a"}])
    assert [record["seq"] for record in records] == [1]
    assert [record["seq"] for record in feed.read()] == [1]


def test_append_serializes_every_record_before_writing(tmp_path):
    feed = ChangeFeed(tmp_path / "feed.jsonl", fsync=False)
    with pytest.raises(ValueError, match="JSON compliant"):
        feed.append(
            [
                {"op": "put", "key": "a", "vector": [1, 0, 0, 0], "payload": None},
                {
                    "op": "put",
                    "key": "b",
                    "vector": [0, 1, 0, 0],
                    "payload": {"score": float("nan")},
                },
            ]
        )
    assert not feed.path.exists()
    records = feed.append([{"op": "delete", "key": "a"}])
    assert [record["seq"] for record in records] == [1]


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


def test_checkpoint_resume_and_at_least_once(tmp_path):
    feed = ChangeFeed(tmp_path / "feed.jsonl", fsync=False)
    feed.append(
        [
            {"op": "put", "key": "a", "vector": [1, 0, 0, 0], "payload": {"v": 1}},
            {"op": "put", "key": "b", "vector": [0, 1, 0, 0], "payload": {"v": 2}},
        ]
    )
    assert feed.get_checkpoint("c1") is None
    assert [record["seq"] for record in feed.read_new("c1")] == [1, 2]
    assert feed.get_checkpoint("c1")["seq"] == 2
    assert feed.read_new("c1") == []

    feed.append(
        [{"op": "put", "key": "c", "vector": [0, 0, 1, 0], "payload": {"v": 3}}]
    )
    assert [record["seq"] for record in feed.read_new("c1")] == [3]

    feed.set_checkpoint("c1", 1)
    assert [record["seq"] for record in feed.read_new("c1")] == [2, 3]

    feed.append(
        [{"op": "put", "key": "d", "vector": [0, 0, 0, 1], "payload": {"v": 4}}]
    )
    assert [record["seq"] for record in feed.read_new("c1", advance=False)] == [4]
    assert feed.get_checkpoint("c1")["seq"] == 3

    with pytest.raises(ValueError, match="consumer"):
        feed.get_checkpoint("../bad")
    with pytest.raises(ValueError, match="seq"):
        feed.set_checkpoint("c1", -1)


def test_rotation_by_records_reads_across_segments(tmp_path):
    feed = ChangeFeed(
        tmp_path / "feed.jsonl", fsync=False, rotate_records=2
    )
    for index in range(5):
        feed.append(
            [
                {
                    "op": "put",
                    "key": f"k{index}",
                    "vector": [1, 0, 0, 0],
                    "payload": {"i": index},
                }
            ]
        )
    stats = feed.stats()
    assert stats["segments"] == 2
    assert stats["last_seq"] == 5
    assert [record["seq"] for record in feed.read()] == [1, 2, 3, 4, 5]
    assert [record["seq"] for record in feed.read(after=2)] == [3, 4, 5]
    assert [record["seq"] for record in feed.tail(2)] == [4, 5]
    assert feed.verify()["ok"] is True

    reopened = ChangeFeed(
        feed.path, fsync=False, rotate_records=2
    )
    assert [record["seq"] for record in reopened.read()] == [1, 2, 3, 4, 5]
    assert reopened.stats()["segments"] == 2


def test_rotation_by_bytes_and_orphan_recovery(tmp_path):
    feed = ChangeFeed(tmp_path / "feed.jsonl", fsync=False, rotate_bytes=1)
    feed.append(
        [{"op": "put", "key": "a", "vector": [1, 0, 0, 0], "payload": {"v": 1}}]
    )
    feed.append(
        [{"op": "put", "key": "b", "vector": [0, 1, 0, 0], "payload": {"v": 2}}]
    )
    assert feed.stats()["segments"] == 1

    feed.path.rename(feed._segment_path(2))
    verdict = feed.verify()
    assert verdict["ok"] is False
    assert any("unmanifested segment" in error for error in verdict["errors"])

    assert [record["seq"] for record in feed.read()] == [1, 2]
    assert feed.verify()["ok"] is True


def test_verify_detects_tamper_and_bad_checkpoint(tmp_path):
    feed = ChangeFeed(
        tmp_path / "feed.jsonl", fsync=False, rotate_records=1
    )
    feed.append(
        [{"op": "put", "key": "a", "vector": [1, 0, 0, 0], "payload": {"v": 1}}]
    )
    feed.append(
        [{"op": "put", "key": "b", "vector": [0, 1, 0, 0], "payload": {"v": 2}}]
    )
    segment = feed._segment_path(1)
    segment.write_bytes(segment.read_bytes().replace(b'"a"', b'"z"'))
    feed.set_checkpoint("c1", 99)
    verdict = feed.verify()
    assert verdict["ok"] is False
    assert any("sha256 mismatch" in error for error in verdict["errors"])
    assert any("beyond last_seq" in error for error in verdict["errors"])


def test_prune_keeps_newest_segments(tmp_path):
    feed = ChangeFeed(
        tmp_path / "feed.jsonl", fsync=False, rotate_records=1
    )
    for index in range(4):
        feed.append(
            [
                {
                    "op": "put",
                    "key": f"k{index}",
                    "vector": [1, 0, 0, 0],
                    "payload": {"i": index},
                }
            ]
        )
    assert feed.stats()["segments"] == 3
    result = feed.prune(keep_segments=1)
    assert len(result["removed"]) == 2
    assert len(result["kept"]) == 1
    assert [record["seq"] for record in feed.read()] == [3, 4]
    assert feed.verify()["ok"] is True

    with pytest.raises(ValueError, match="keep_segments"):
        feed.prune(-1)


def test_rebuild_manifest_recovers_rotation(tmp_path):
    feed = ChangeFeed(
        tmp_path / "feed.jsonl", fsync=False, rotate_records=1
    )
    for index in range(3):
        feed.append(
            [
                {
                    "op": "put",
                    "key": f"k{index}",
                    "vector": [1, 0, 0, 0],
                    "payload": {"i": index},
                }
            ]
        )
    feed.manifest_path.unlink()
    manifest = feed.rebuild_manifest()
    assert len(manifest["segments"]) == 2
    assert [record["seq"] for record in feed.read()] == [1, 2, 3]
    assert feed.verify()["ok"] is True


def test_follow_is_bounded_and_can_skip_advance(tmp_path):
    feed = ChangeFeed(tmp_path / "feed.jsonl", fsync=False)
    feed.append(
        [
            {"op": "put", "key": "a", "vector": [1, 0, 0, 0], "payload": {"v": 1}},
            {"op": "put", "key": "b", "vector": [0, 1, 0, 0], "payload": {"v": 2}},
        ]
    )
    batches = list(feed.follow("c1", interval=0, max_polls=2))
    assert [[record["seq"] for record in batch] for batch in batches] == [[1, 2]]
    assert feed.get_checkpoint("c1")["seq"] == 2
    assert list(feed.follow("c1", interval=0, max_polls=1)) == []

    feed.append(
        [{"op": "put", "key": "c", "vector": [0, 0, 1, 0], "payload": {"v": 3}}]
    )
    batches = list(feed.follow("c1", interval=0, max_polls=1, advance=False))
    assert [[record["seq"] for record in batch] for batch in batches] == [[3]]
    assert feed.get_checkpoint("c1")["seq"] == 2


def test_db_accepts_a_configured_feed(tmp_path):
    feed = ChangeFeed(
        tmp_path / "rot.jsonl", fsync=False, rotate_records=1
    )
    db = open_db(tmp_path / "db.npz", change_log=feed)
    try:
        db.put("a", [1, 0, 0, 0], {"v": 1})
        db.put("b", [0, 1, 0, 0], {"v": 2})
        assert db.change_feed is feed
        assert feed.stats()["segments"] == 1
        assert [record["seq"] for record in feed.read()] == [1, 2]
    finally:
        db.close()


def test_changes_cli_checkpoint_follow_verify(tmp_path, monkeypatch):
    from tests.test_cli import ENV, run_json

    monkeypatch.setitem(ENV, "MYCELIUM_CHANGE_LOG", "1")
    db = tmp_path / "cli-checkpoint.npz"
    run_json("init", db, "--dim", "4", cwd=tmp_path)
    run_json("put", db, "--key", "a", "--vector", "[1,0,0,0]", cwd=tmp_path)
    run_json("put", db, "--key", "b", "--vector", "[0,1,0,0]", cwd=tmp_path)

    first = run_json(
        "changes", db, "--consumer", "cli", "--checkpoint", cwd=tmp_path
    )
    assert [record["key"] for record in first["changes"]] == ["a", "b"]
    assert first["checkpoint"]["seq"] == 2

    second = run_json(
        "changes", db, "--consumer", "cli", "--checkpoint", cwd=tmp_path
    )
    assert second["changes"] == []
    assert second["after"] == 2

    run_json("put", db, "--key", "c", "--vector", "[0,0,1,0]", cwd=tmp_path)
    third = run_json(
        "changes", db, "--consumer", "cli", "--checkpoint", cwd=tmp_path
    )
    assert [record["key"] for record in third["changes"]] == ["c"]

    followed = run_json(
        "changes",
        db,
        "--consumer",
        "follower",
        "--follow",
        "--max-polls",
        "1",
        "--interval",
        "0",
        cwd=tmp_path,
    )
    assert [record["key"] for record in followed["changes"]] == ["a", "b", "c"]

    verify = run_json("changes", db, "--verify", cwd=tmp_path)
    assert verify["verify"]["ok"] is True

    pruned = run_json("changes", db, "--prune-keep", "0", cwd=tmp_path)
    assert pruned["prune"]["removed"] == []


def test_feed_rejects_an_unsafe_manifest_segment_name(tmp_path):
    import json

    feed = ChangeFeed(tmp_path / "feed.jsonl", fsync=False, rotate_records=1)
    feed.append([{"op": "put", "key": "a", "vector": [1, 0, 0, 0]}])
    feed.append([{"op": "put", "key": "b", "vector": [0, 1, 0, 0]}])
    manifest = json.loads(feed.manifest_path.read_text(encoding="utf-8"))
    manifest["segments"][0]["name"] = "../../outside.jsonl"
    feed.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="unsafe change feed segment name"):
        feed.read()


def test_feed_rejects_non_finite_json(tmp_path):
    feed = ChangeFeed(tmp_path / "feed.jsonl", fsync=False)
    feed.path.write_text(
        '{"seq":1,"op":"put","key":"a","vector":[NaN],"payload":null}\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="non-finite"):
        feed.read()
