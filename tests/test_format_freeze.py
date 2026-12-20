"""Golden format identifiers for the 0.3.0 compatibility window."""

import json

import numpy as np

from mycelium.portable import MAGIC as MYCS3
from mycelium.portable import MAGIC_V1 as MYCS1
from mycelium.portable import MAGIC_V2 as MYCS2
from mycelium.portable4 import HEADER_VERSION as MYCS4_HEADER
from mycelium.portable4 import MAGIC as MYCS4
from mycelium.store.codec_registry import codec_descriptor
from mycelium.store.codecs import make_codec
from mycelium.store.delta import MAGIC as MYCD3
from mycelium.store.delta import MAGIC_V1 as MYCD1
from mycelium.store.delta import MAGIC_V2 as MYCD2
from mycelium.store.kv import SNAPSHOT_VERSION
from mycelium.store.lane_spec import LaneSpec


def test_container_magic_and_versions_are_frozen():
    assert MYCS1 == b"MYCS1\n"
    assert MYCS2 == b"MYCS2\n"
    assert MYCS3 == b"MYCS3\n"
    assert MYCS4 == b"MYCS4\n"
    assert MYCS4_HEADER == 1
    assert MYCD1 == b"MYCD1\n"
    assert MYCD2 == b"MYCD2\n"
    assert MYCD3 == b"MYCD3\n"
    assert SNAPSHOT_VERSION == 1


def test_default_codec_descriptor_digests_are_frozen():
    rng = np.random.default_rng(0)
    cases = {
        "packed-residual-e8": (128, "f02bc9889ccd868f1c180759836c023da7e414e01e59a78328302e9f0fdd66ab"),
        "packed-d4": (64, "5de13146673182d88c8a3d16cb151202177dec37383c762a6e36b6f8dcb9594d"),
    }
    for name, (dim, digest) in cases.items():
        codec = make_codec(name, dim, 6, 5)
        codec.fit(rng.normal(size=(20, dim)))
        descriptor = codec_descriptor(codec, dim=dim)
        assert descriptor["id"] == name
        assert descriptor["version"] == 1
        assert descriptor["digest"] == digest


def test_high_recall_lane_ids_and_hashes_are_frozen():
    frozen = {
        "e8-hp.v1.d64.b8.q6.r10": {
            "kernel": "e8-hp",
            "codec": "packed-residual-e8-hp",
            "code_nbytes": 133,
            "spec_hash": (
                "f4aae438088d6d769534014198323a403a013c17d4c119bdef2e1d7b3b7a3b41"
            ),
        },
        "e8-e8.v1.d64.b8.q6.r10": {
            "kernel": "e8-e8",
            "codec": "packed-residual-e8-e8",
            "code_nbytes": 134,
            "spec_hash": (
                "0c3274770584f6bbca506f2c6b072d08d23387fd7ae85787e585f2bf3ba93a5f"
            ),
        },
    }
    for lane_id, expected in frozen.items():
        spec = LaneSpec.from_lane_id(lane_id)
        assert spec.lane_id() == lane_id
        assert spec.kernel == expected["kernel"]
        assert spec.codec_name == expected["codec"]
        assert spec.spec_hash() == expected["spec_hash"]
        assert spec.make_codec().nbytes == expected["code_nbytes"]
        manifest = spec.to_manifest()
        assert manifest["lane_id"] == lane_id
        assert manifest["spec_hash"] == expected["spec_hash"]


def test_snapshot_meta_keeps_optional_layout_fields(tmp_path):
    from mycelium.store import MyceliumKV

    path = tmp_path / "freeze.db"
    store = MyceliumKV(8, index="flat", compact=False, log=False, path=path)
    store.put("a", np.zeros(8), None)
    store.flush()
    with np.load(path) as snapshot:
        meta = json.loads(str(snapshot["meta"]))
    assert meta["version"] == SNAPSHOT_VERSION
    assert meta["vector_dtype"] == "float64"
    assert meta["persist_index"] is True
