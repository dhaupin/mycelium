import struct

import numpy as np

from experiments.baselines_services import _copy_header, _copy_row, _parse_mem_usage


def test_copy_header_is_postgresql_binary_copy():
    header = _copy_header()
    assert header[:11] == b"PGCOPY\n\xff\r\n\x00"
    assert struct.unpack(">II", header[11:]) == (0, 0)


def test_copy_row_encodes_pgvector_binary_format():
    row = _copy_row(7, np.array([1.0, -2.5, 3.25], dtype=np.float32))
    assert struct.unpack(">h", row[:2])[0] == 2
    assert struct.unpack(">i", row[2:6])[0] == 4
    assert struct.unpack(">i", row[6:10])[0] == 7
    length = struct.unpack(">i", row[10:14])[0]
    assert length == 4 + 3 * 4
    dim, unused = struct.unpack(">HH", row[14:18])
    assert (dim, unused) == (3, 0)
    values = struct.unpack(">fff", row[18:])
    assert values == (1.0, -2.5, 3.25)


def test_parse_mem_usage_units():
    assert _parse_mem_usage("1.5GiB / 15.6GiB") == 1536.0
    assert _parse_mem_usage("700MiB / 15.6GiB") == 700.0
    assert _parse_mem_usage("n/a") is None
