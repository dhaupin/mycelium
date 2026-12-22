"""Native/Python parity for the WAL row assembler.

The native lane only owns row assembly; the payload JSON stays Python's. These
legs prove the two encoders produce the SAME BYTES for every record shape the
store writes, and that a shape the native lane cannot take (ragged rows) falls
back instead of failing.
"""

from __future__ import annotations

import numpy as np
import pytest

from mycelium.store import native, wal

pytestmark = pytest.mark.skipif(
    not native.supports_wal_encode(),
    reason="mycelium_core with the WAL encoder is not installed",
)


def _python_frame(record, version=2):
    """The Python encoder's frame, with the native lane forced off."""
    import os
    from unittest import mock

    with mock.patch.dict(os.environ, {"MYCELIUM_NATIVE": "off"}):
        return wal.encode_record(record, version=version)


CORPUS = [
    {"op": "put", "key": "row:1", "vector": [1.0, -2.5, 3.25], "payload": {"n": 1}},
    {"op": "put", "key": "row:none", "vector": [0.0], "payload": None},
    {"op": "put", "key": "row:no-payload-key", "vector": [0.5, 0.5]},
    {"op": "put", "key": "", "vector": [], "payload": {}},
    {"op": "put", "key": "unicode:key", "vector": [1.0], "payload": {"text": "a b"}},
    {
        "op": "put",
        "key": "row:float",
        "vector": np.linspace(-1.0, 1.0, 16),
        "payload": {"score": 0.1, "big": 1e16, "neg": -0.0},
    },
    {
        "op": "put_many",
        "items": [
            {"key": "a", "vector": [1.0, 2.0], "payload": {"i": 0}},
            {"key": "b", "vector": [3.0, 4.0], "payload": None},
            {"key": "c", "vector": [5.0, 6.0]},
        ],
    },
    {
        "op": "put_many",
        "items": [
            {"key": f"bulk:{i}", "vector": np.arange(8, dtype=np.float32) * i}
            for i in range(50)
        ],
    },
]


@pytest.mark.parametrize("version", [1, 2])
@pytest.mark.parametrize("record", CORPUS, ids=lambda r: r["op"] + ":" + r["key"] if "key" in r else "put_many")
def test_native_frame_matches_python(record, version):
    # non-vacuity: the native lane must really take this record, not fall back
    assert wal._native_frame(record, record["op"], version) is not None
    wanted = _python_frame(record, version)
    got = wal.encode_record(record, version=version)
    assert got == wanted
    # and the bytes still decode to the record that went in
    body = got[4:] if version == 1 else got[8:]
    decoded = wal.decode_record(body)
    assert decoded["op"] == record["op"]


def test_random_payloads_slice_back_byte_for_byte():
    """The blob splitter must cut the array exactly where a per-row dumps would.

    Every JSON shape the store can hold -- nested containers, unicode, quotes,
    backslashes, control characters, floats, big ints, booleans, nulls -- goes
    through ONE ``json.dumps`` of the whole list and is cut back out natively.
    The Python encoder is the oracle: the bytes must match exactly.
    """
    import json
    import random

    rng = random.Random(20261221)
    alphabet = ['a', 'Z', '0', ' ', ',', ']', '}', '"', "\\", "\n", "\t", "\u00e9", "\u4e2d", "\U0001f600"]

    def value(depth=0):
        kind = rng.randrange(10 if depth < 3 else 6)
        if kind == 0:
            return None
        if kind == 1:
            return rng.choice([True, False])
        if kind == 2:
            return rng.randint(-(2**63), 2**63)
        if kind == 3:
            return rng.choice([0.1, -0.0, 1e16, 1e-7, 3.141592653589793, 1e300])
        if kind == 4:
            return "".join(rng.choice(alphabet) for _ in range(rng.randrange(0, 12)))
        if kind in (5, 6):
            return [value(depth + 1) for _ in range(rng.randrange(0, 4))]
        return {f"k{i}": value(depth + 1) for i in range(rng.randrange(0, 4))}

    payloads = [value() for _ in range(200)]
    items = [
        {"key": f"fuzz:{index}", "vector": np.arange(4, dtype=np.float32) * index, "payload": payload}
        for index, payload in enumerate(payloads)
    ]
    record = {"op": "put_many", "items": items}
    assert wal._native_frame(record, "put_many", 2) is not None
    assert wal.encode_record(record) == _python_frame(record)
    # and the frame still decodes to the same payloads
    decoded = wal.decode_record(wal.encode_record(record)[8:])
    assert [item.get("payload") for item in decoded["items"]] == [
        item.get("payload") for item in items
    ]


def test_ragged_batch_falls_back_to_python():
    record = {
        "op": "put_many",
        "items": [
            {"key": "a", "vector": [1.0, 2.0], "payload": None},
            {"key": "b", "vector": [3.0], "payload": None},
        ],
    }
    assert wal._uniform_matrix([[1.0, 2.0], [3.0]]) is None
    got = wal.encode_record(record)
    assert got == _python_frame(record)
    assert wal.decode_record(got[8:])["items"][1]["key"] == "b"


def test_a_non_finite_vector_is_refused_by_both_lanes():
    record = {"op": "put", "key": "nan", "vector": [float("nan")], "payload": None}
    with pytest.raises(ValueError):
        wal.encode_record(record)
    with pytest.raises(ValueError):
        _python_frame(record)


def test_shadow_mode_compares_and_returns_the_python_frame(monkeypatch):
    monkeypatch.setenv("MYCELIUM_NATIVE", "shadow")
    record = CORPUS[0]
    got = wal.encode_record(record)
    assert got == _python_frame(record)


def test_shadow_mode_catches_a_drifted_frame(monkeypatch):
    monkeypatch.setenv("MYCELIUM_NATIVE", "shadow")
    original = native._core.encode_wal_put

    def drifted(*args, **kwargs):
        frame = bytearray(original(*args, **kwargs))
        frame[-1] ^= 0xFF
        return bytes(frame)

    monkeypatch.setattr(native._core, "encode_wal_put", drifted, raising=False)
    with pytest.raises(RuntimeError, match="native/Python mismatch"):
        wal.encode_record(CORPUS[0])
