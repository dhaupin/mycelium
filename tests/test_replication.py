import pytest

from mycelium import MyceliumDB, compare, replicate


def open_db(path, dim=4, readonly=False):
    return MyceliumDB.open(
        path,
        dim=dim,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
        readonly=readonly,
    )


def test_compare_and_replicate(tmp_path):
    source = open_db(tmp_path / "source.npz")
    target = open_db(tmp_path / "target.npz")
    try:
        source.put("a", [1, 0, 0, 0], {"v": 1})
        source.put("b", [0, 1, 0, 0], {"v": 2})
        target.put("b", [0, 1, 0, 0], {"v": 2})
        target.put("c", [0, 0, 1, 0], {"v": 3})

        diff = compare(source, target)
        assert diff.to_dict() == {
            "to_write": 1,
            "to_delete": 1,
            "same": 1,
            "source_count": 2,
            "target_count": 2,
        }
        assert [record[0] for record in diff.to_write] == ["a"]
        assert diff.to_delete == ("c",)

        result = replicate(source, target, batch_size=1)
        assert result["applied_writes"] == 1
        assert result["applied_deletes"] == 1
        assert result["batches"] == 2
        assert sorted(target.keys()) == ["a", "b"]
        assert target.get("a")[1] == {"v": 1}
        assert target.get("b")[1] == {"v": 2}

        again = replicate(source, target)
        assert again["to_write"] == 0
        assert again["to_delete"] == 0
        assert again["applied_writes"] == 0
    finally:
        source.close()
        target.close()


def test_keep_extra_dry_run_and_dim_mismatch(tmp_path):
    source = open_db(tmp_path / "source.npz")
    target = open_db(tmp_path / "target.npz")
    try:
        source.put("a", [1, 0, 0, 0], {"v": 1})
        target.put("old", [0, 0, 0, 1], {"v": 9})
        result = replicate(source, target, delete_missing=False)
        assert result["to_delete"] == 1
        assert result["applied_deletes"] == 0
        assert sorted(target.keys()) == ["a", "old"]

        before = target.keys()
        dry = replicate(source, target, dry_run=True)
        assert dry["dry_run"] is True
        assert dry["applied_writes"] == 0
        assert target.keys() == before
    finally:
        source.close()
        target.close()

    other = open_db(tmp_path / "other.npz", dim=8)
    source = open_db(tmp_path / "source.npz")
    try:
        with pytest.raises(ValueError, match="dimension"):
            compare(source, other)
    finally:
        source.close()
        other.close()


def test_compare_streams_scan_pages(tmp_path, monkeypatch):
    import mycelium.replication as replication

    monkeypatch.setattr(replication, "_REPLICATION_PAGE", 2)
    source = open_db(tmp_path / "source.npz")
    target = open_db(tmp_path / "target.npz")
    try:
        source.put("a", [1, 0, 0, 0], {"v": 1})
        for key in ("b", "c", "d", "e"):
            target.put(key, [0, 0, 0, 1], {"v": 0})
        after_values = []
        real_scan = target.scan

        def recording_scan(*args, **kwargs):
            after_values.append(kwargs.get("after"))
            return real_scan(*args, **kwargs)

        target.scan = recording_scan
        diff = compare(source, target)
        assert diff.to_dict() == {
            "to_write": 1,
            "to_delete": 4,
            "same": 0,
            "source_count": 1,
            "target_count": 4,
        }
        assert diff.to_delete == ("b", "c", "d", "e")
        assert after_values == [None, "c"]
    finally:
        source.close()
        target.close()


def test_replication_cli(tmp_path):
    from tests.test_cli import run_json

    source = open_db(tmp_path / "source.npz")
    source.put("a", [1, 0, 0, 0], {"v": 1})
    source.put("b", [0, 1, 0, 0], {"v": 2})
    source.close()
    target = open_db(tmp_path / "target.npz")
    target.put("b", [0, 1, 0, 0], {"v": 2})
    target.put("old", [0, 0, 1, 0], {"v": 9})
    target.close()

    dry = run_json(
        "replicate", source.path, target.path, "--dry-run", cwd=tmp_path
    )
    assert dry["to_write"] == 1
    assert dry["to_delete"] == 1
    assert dry["dry_run"] is True

    applied = run_json("replicate", source.path, target.path, cwd=tmp_path)
    assert applied["applied_writes"] == 1
    assert applied["applied_deletes"] == 1
    check = open_db(tmp_path / "target.npz", readonly=True)
    try:
        assert sorted(check.keys()) == ["a", "b"]
    finally:
        check.close()
