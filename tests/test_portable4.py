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
    assert header.section_count == 5
    assert sorted(header.sections) == [1, 2, 3, 4, 5]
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
    struct.pack_into("<Q", past_end, entry + 8, len(raw) + 8)
    with pytest.raises(ValueError, match="past the end"):
        portable4.parse_snapshot(bytes(past_end))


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
