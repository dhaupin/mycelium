"""T61: unreadable snapshots raise ValueError with the path attached."""

from __future__ import annotations

import numpy as np
import pytest

from mycelium import MyceliumDB


@pytest.mark.parametrize(
    "contents",
    [
        b"",
        b"not a zip file",
        b"PK\x03\x04" + b"\x00" * 20,
    ],
    ids=["empty", "junk", "truncated-zip"],
)
def test_unreadable_snapshot_is_a_value_error(tmp_path, contents):
    path = tmp_path / "db.npz"
    path.write_bytes(contents)

    with pytest.raises(ValueError, match="cannot read snapshot"):
        MyceliumDB.open(path, dim=8)


def test_snapshot_without_manifest_is_a_value_error(tmp_path):
    path = tmp_path / "db.npz"
    np.savez(path, vectors=np.zeros((0, 8)))

    with pytest.raises(ValueError, match="cannot read snapshot"):
        MyceliumDB.open(path, dim=8)
