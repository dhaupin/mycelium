import json

import pytest

from mycelium.lane_catalog import LaneCatalog
from mycelium.store.lane_spec import LaneSpec


def private_spec(**kwargs):
    return LaneSpec(
        kernel="e8",
        dim=8,
        base_bits=6,
        residual_bits=5,
        visibility="private",
        **kwargs,
    )


def test_catalog_lists_private_then_public_and_reads_private_first(tmp_path):
    catalog = LaneCatalog(tmp_path / "lanes")
    private = catalog.add(private_spec(), {"owner": "me"})
    public = catalog.add(LaneSpec(kernel="d4", dim=8, base_bits=6))
    assert [entry.lane_id for entry in catalog.list()] == [
        private.lane_id,
        public.lane_id,
    ]
    assert catalog.get(private.lane_id).metadata == {"owner": "me"}
    assert catalog.stats()["private"] == 1
    assert catalog.stats()["public"] == 1
    assert catalog.list("private") == [private]


def test_catalog_accepts_high_precision_opt_in_lanes(tmp_path):
    catalog = LaneCatalog(tmp_path / "lanes")
    for kernel, codec in (
        ("e8-hp", "packed-residual-e8-hp"),
        ("e8-e8", "packed-residual-e8-e8"),
    ):
        spec = LaneSpec(kernel=kernel, dim=64, base_bits=6, residual_bits=10)
        entry = catalog.add(spec, {"owner": "opt-in"})
        assert entry.lane_id == f"{kernel}.v1.d64.b8.q6.r10"
        assert entry.spec_hash == spec.spec_hash()
        restored = catalog.get(entry.lane_id)
        assert restored.spec == spec
        assert restored.spec.codec_name == codec
    assert len(catalog.list()) == 2


def test_release_moves_private_to_public_without_touching_the_spec_source(tmp_path):
    catalog = LaneCatalog(tmp_path / "lanes")
    original = private_spec()
    entry = catalog.add(original, {"owner": "me"})
    released = catalog.release(entry.lane_id, {"note": "ship"})
    assert released.lane_id == original.release().lane_id()
    assert released.spec == original.release()
    assert released.spec_hash == original.release().spec_hash()
    assert released.spec_hash != original.spec_hash()
    assert released.metadata == {
        "owner": "me",
        "note": "ship",
        "released_from": entry.lane_id,
    }
    assert catalog.get(entry.lane_id) is None
    assert catalog.get(released.lane_id).visibility == "public"
    assert not (tmp_path / "lanes" / "private" / entry.lane_id).exists()


def test_release_and_add_fail_closed(tmp_path):
    catalog = LaneCatalog(tmp_path / "lanes")
    public = catalog.add(LaneSpec(kernel="d4", dim=8, base_bits=6))
    with pytest.raises(ValueError, match="already public"):
        catalog.release(public.lane_id)
    with pytest.raises(KeyError):
        catalog.release("missing")
    with pytest.raises(FileExistsError):
        catalog.add(LaneSpec(kernel="d4", dim=8, base_bits=6))
    catalog.add(LaneSpec(kernel="d4", dim=8, base_bits=6), overwrite=True)
    with pytest.raises(ValueError, match="invalid lane id"):
        catalog.get("../escape")


def test_catalog_rejects_symlinked_lanes(tmp_path):
    catalog = LaneCatalog(tmp_path / "lanes")
    lane_id = private_spec().lane_id()
    root = tmp_path / "lanes" / "private"
    root.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        (root / lane_id).symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not supported on this platform")

    with pytest.raises(ValueError, match="symlink"):
        catalog.get(lane_id)
    with pytest.raises(ValueError, match="symlink"):
        catalog.add(private_spec(), overwrite=True)
    assert catalog.list() == []

    entry = catalog.add(LaneSpec(kernel="d4", dim=8, base_bits=6))
    manifest = entry.path / "lane.json"
    outside_file = tmp_path / "outside.json"
    outside_file.write_text("{}")
    manifest.unlink()
    manifest.symlink_to(outside_file)
    with pytest.raises(ValueError, match="symlink"):
        catalog.get(entry.lane_id)


def test_catalog_rejects_tampered_records(tmp_path):
    catalog = LaneCatalog(tmp_path / "lanes")
    entry = catalog.add(private_spec())
    path = entry.path / "lane.json"
    record = json.loads(path.read_text())
    record["spec_hash"] = "0" * 64
    path.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="spec hash"):
        catalog.list()

    public_spec = entry.spec.release()
    wrong = tmp_path / "lanes" / "private" / public_spec.lane_id()
    wrong.mkdir()
    (wrong / "lane.json").write_text(
        json.dumps(
            {
                "format": "mycelium-lane@1",
                "lane_id": public_spec.lane_id(),
                "spec_hash": public_spec.spec_hash(),
                "spec": public_spec.to_dict(),
                "visibility": "private",
                "metadata": {},
            }
        )
    )
    with pytest.raises(ValueError, match="says public"):
        catalog.list()
