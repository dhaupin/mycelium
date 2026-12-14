import hashlib
import struct

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium import portable4
from mycelium.portable_reader import load_portable


def _build_db(path, count=32, dim=8):
    db = MyceliumDB.open(path, dim=dim, compact=True, auto_flush=False)
    rng = np.random.default_rng(46)
    for index in range(count):
        db.put(
            f"key-{index:03d}",
            rng.normal(size=dim),
            {"index": index, "label": f"row {index}", "nested": {"ok": True}},
        )
    db.build_payload_index()
    db.close()
    return path


def _export(tmp_path, count=32):
    db_path = _build_db(tmp_path / "db.myc", count=count)
    mycs3 = tmp_path / "snap.mycs3"
    mycs4 = tmp_path / "snap.mycs4"
    with MyceliumDB.open(db_path, readonly=True) as db:
        db.export_portable(mycs3)
        info = db.export_portable(mycs4, format="mycs4")
    return db_path, mycs3, mycs4, info


def _mutate_section(raw, section_id):
    header = portable4.read_header(raw)
    section = header.section(section_id)
    changed = bytearray(raw)
    changed[section.offset] ^= 0x01
    return bytes(changed)


def test_mycs4_round_trip_matches_mycs3(tmp_path):
    _, mycs3, mycs4, info = _export(tmp_path)
    assert info["format"] == "MYCS4"
    assert info["checksum"] == "crc32+sha256"
    assert mycs4.read_bytes().startswith(b"MYCS4\n")
    from mycelium import portable4

    header = portable4.read_header(portable4.FileRangeSource(mycs4))
    assert portable4.SECTION_PAYLOAD_INDEX in header.sections

    old = load_portable(mycs3)
    new = load_portable(mycs4)
    assert new.format == "MYCS4"
    assert new.count == old.count == 32
    assert new.dim == old.dim == 8
    assert new.keys() == old.keys()
    assert new.payloads == old.payloads
    assert np.allclose(new.vectors, old.vectors)
    assert new.codes == old.codes
    assert new.nearest(new.vectors[3], 1)[0].key == "key-003"


def test_mycs4_one_record_read_matches_full_read(tmp_path):
    _, _, mycs4, _ = _export(tmp_path)
    raw = mycs4.read_bytes()
    header = portable4.read_header(raw)
    assert header.section_count == 6
    assert sorted(header.sections) == [1, 2, 3, 4, 5, 256]
    assert header.file_length == len(raw)

    snapshot = load_portable(mycs4)
    for index in (0, 7, 31):
        key, payload, code = portable4.read_record(raw, index)
        assert key == snapshot.keys()[index]
        assert payload == snapshot.payloads[index]
        assert code == snapshot.codes[index]
        assert portable4.read_record(
            portable4.BytesRangeSource(raw), index
        ) == (key, payload, code)


def test_mycs4_rejects_header_and_section_mutations(tmp_path):
    _, _, mycs4, _ = _export(tmp_path)
    raw = mycs4.read_bytes()

    bad_magic = bytearray(raw)
    bad_magic[0] ^= 0x01
    with pytest.raises(ValueError, match="not a MYCS4"):
        portable4.parse_snapshot(bytes(bad_magic))

    bad_header_crc = bytearray(raw)
    bad_header_crc[36] ^= 0x01
    with pytest.raises(ValueError, match="header checksum"):
        portable4.parse_snapshot(bytes(bad_header_crc))

    bad_reserved = bytearray(raw)
    bad_reserved[62] ^= 0x01
    with pytest.raises(ValueError, match="reserved"):
        portable4.parse_snapshot(bytes(bad_reserved))

    for section_id in (1, 2, 3, 4, 5):
        with pytest.raises(ValueError, match=f"section {section_id}"):
            portable4.parse_snapshot(_mutate_section(raw, section_id))

    with pytest.raises(ValueError, match="file length"):
        portable4.parse_snapshot(raw + b"\x00")


def test_mycs4_rejects_bad_directory(tmp_path):
    _, _, mycs4, _ = _export(tmp_path)
    raw = bytearray(mycs4.read_bytes())

    missing = bytearray(raw)
    last_entry = portable4.HEADER_SIZE + 4 * portable4.ENTRY_SIZE
    struct.pack_into("<I", missing, last_entry, 99)
    with pytest.raises(ValueError, match="missing required section"):
        portable4.parse_snapshot(bytes(missing))

    unaligned = bytearray(raw)
    entry = portable4.HEADER_SIZE
    offset = struct.unpack_from("<Q", unaligned, entry + 8)[0]
    struct.pack_into("<Q", unaligned, entry + 8, offset + 1)
    with pytest.raises(ValueError, match="8-byte aligned"):
        portable4.parse_snapshot(bytes(unaligned))

    past_end = bytearray(raw)
    struct.pack_into(
        "<Q", past_end, entry + 8, ((len(raw) + 15) // 8) * 8
    )
    with pytest.raises(ValueError, match="past the end"):
        portable4.parse_snapshot(bytes(past_end))

    short_index = bytearray(raw)
    index_entry = portable4.HEADER_SIZE + portable4.ENTRY_SIZE
    index_length = struct.unpack_from("<Q", short_index, index_entry + 16)[0]
    struct.pack_into("<Q", short_index, index_entry + 16, index_length - 16)
    with pytest.raises(ValueError, match="record index has the wrong length"):
        portable4.read_record(bytes(short_index), 0)


def test_mycs4_empty_snapshot(tmp_path):
    db_path = tmp_path / "empty.myc"
    db = MyceliumDB.open(db_path, dim=8, compact=True, auto_flush=False)
    db.flush()
    db.close()
    output = tmp_path / "empty.mycs4"
    with MyceliumDB.open(db_path, readonly=True) as db:
        db.export_portable(output, format="mycs4")
    raw = output.read_bytes()
    header = portable4.read_header(raw)
    assert header.section_count == 5
    snapshot = load_portable(output)
    assert snapshot.count == 0
    assert snapshot.keys() == []
    assert snapshot.codes == []
    with pytest.raises(IndexError):
        portable4.read_record(raw, 0)


def test_canonical_json_rejects_numbers_outside_float_range():
    with pytest.raises(ValueError, match="too large"):
        portable4.canonical_json({"count": 10**400})
    with pytest.raises(ValueError, match="too large"):
        portable4.canonical_json([-10**400])
    with pytest.raises(ValueError, match="keys must be strings"):
        portable4.canonical_json({1: "one", "two": 2})


def test_mycs4_manifest_carries_codec_descriptor(tmp_path):
    from mycelium.portable import read_snapshot

    _, mycs3, mycs4, _ = _export(tmp_path)
    manifest, _ = portable4.parse_snapshot(mycs4.read_bytes())
    descriptor = manifest["codec_descriptor"]
    assert descriptor["id"] == "packed-residual-e8"
    assert descriptor["version"] == 1
    assert descriptor["params"]["dim"] == manifest["dim"] == 8
    assert descriptor["params"]["code_nbytes"] == manifest["code_nbytes"]
    assert descriptor["params"]["base_bits"] == 6
    assert descriptor["params"]["residual_bits"] == 5
    assert descriptor["digest"] == hashlib.sha256(
        portable4.canonical_json(descriptor["params"]).encode("utf-8")
    ).hexdigest()

    old_manifest, _, _ = read_snapshot(mycs3)
    assert "codec_descriptor" not in old_manifest


def _rebuild_with_descriptor(tmp_path, mycs4, mutate):
    manifest, codes = portable4.parse_snapshot(mycs4.read_bytes())
    keys = manifest["keys"]
    payloads = manifest["payloads"]
    code_nbytes = int(manifest["code_nbytes"])
    manifest = dict(manifest)
    manifest.pop("keys")
    manifest.pop("payloads")
    manifest.pop("content_hash")
    descriptor = dict(manifest["codec_descriptor"])
    descriptor["params"] = dict(descriptor["params"])
    mutate(descriptor)
    manifest["codec_descriptor"] = descriptor
    raw = portable4.build_snapshot(
        manifest,
        keys,
        payloads,
        [
            codes[index * code_nbytes : (index + 1) * code_nbytes]
            for index in range(len(keys))
        ],
    )
    output = tmp_path / "bad.mycs4"
    output.write_bytes(raw)
    return output


def test_mycs4_rejects_bad_codec_descriptors(tmp_path):
    _, _, mycs4, _ = _export(tmp_path)

    def unknown(descriptor):
        descriptor["id"] = "not-a-codec"

    with pytest.raises(ValueError, match="unknown mycelium codec"):
        load_portable(_rebuild_with_descriptor(tmp_path, mycs4, unknown))

    def bad_digest(descriptor):
        descriptor["digest"] = "0" * 64

    with pytest.raises(ValueError, match="digest mismatch"):
        load_portable(_rebuild_with_descriptor(tmp_path, mycs4, bad_digest))

    def bad_dim(descriptor):
        descriptor["params"]["dim"] = 9
        descriptor["digest"] = hashlib.sha256(
            portable4.canonical_json(descriptor["params"]).encode("utf-8")
        ).hexdigest()

    with pytest.raises(ValueError, match="dim disagrees"):
        load_portable(_rebuild_with_descriptor(tmp_path, mycs4, bad_dim))


def test_scalar_int8_mycs4_descriptor(tmp_path):
    db_path = tmp_path / "scalar.myc"
    rng = np.random.default_rng(17)
    db = MyceliumDB.open(
        db_path,
        dim=5,
        compact=True,
        compact_codec="scalar-int8",
        auto_flush=False,
    )
    for index in range(12):
        db.put(f"k{index}", rng.normal(size=5), {"index": index})
    db.close()

    output = tmp_path / "scalar.mycs4"
    with MyceliumDB.open(db_path, readonly=True) as reader:
        reader.export_portable(output, format="mycs4")
    manifest, _ = portable4.parse_snapshot(output.read_bytes())
    descriptor = manifest["codec_descriptor"]
    assert descriptor["id"] == "scalar-int8"
    assert descriptor["params"]["packing"] == "byte-per-dimension"
    assert descriptor["params"]["dim"] == 5
    snapshot = load_portable(output)
    assert snapshot.codec.codec_id == "scalar-int8"
    assert snapshot.count == 12
    assert snapshot.nearest(snapshot.vectors[0], 1)[0].key == "k0"
