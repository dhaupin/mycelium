"""Drive the C ABI through ctypes against a real MYCS snapshot."""

import ctypes
import json
import tempfile
from pathlib import Path

import numpy as np

from mycelium import MyceliumDB

LIB = Path(__file__).resolve().parents[1] / "target" / "release" / "libmycelium_capi.so"


def main():
    root = Path(tempfile.mkdtemp())
    db = MyceliumDB.open(
        root / "src.npz",
        dim=8,
        compact=True,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    matrix = np.random.default_rng(7).standard_normal((200, 8))
    for index, vector in enumerate(matrix):
        db.put("k%03d" % index, vector, {"i": index})
    db.flush()
    db.export_portable(root / "world.mycs")
    query = matrix[3]
    expected = [hit.key for hit in db.search(query, 5)]
    db.close()

    lib = ctypes.CDLL(str(LIB))
    lib.myc_open.restype = ctypes.c_void_p
    lib.myc_open.argtypes = [ctypes.c_char_p]
    lib.myc_close.argtypes = [ctypes.c_void_p]
    lib.myc_free.argtypes = [ctypes.c_void_p]
    lib.myc_stats.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_void_p)]
    lib.myc_search.argtypes = [
        ctypes.c_void_p,
        ctypes.c_char_p,
        ctypes.POINTER(ctypes.c_double),
        ctypes.c_size_t,
        ctypes.c_size_t,
        ctypes.c_char_p,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    lib.myc_verify.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_void_p)]
    lib.myc_last_error.restype = ctypes.c_char_p
    lib.myc_tick.argtypes = [ctypes.c_void_p, ctypes.c_ulonglong, ctypes.c_char_p, ctypes.c_char_p]
    lib.myc_tick.restype = ctypes.c_int

    dbh = lib.myc_open(str(root).encode())
    assert dbh, lib.myc_last_error()

    out = ctypes.c_void_p()
    assert lib.myc_stats(dbh, b"world.mycs", ctypes.byref(out)) == 0, lib.myc_last_error()
    stats = json.loads(ctypes.cast(out, ctypes.c_char_p).value)
    lib.myc_free(out)
    assert stats["count"] == 200, stats

    buf = (ctypes.c_double * 8)(*query)
    assert lib.myc_search(dbh, b"world.mycs", buf, 8, 5, None, ctypes.byref(out)) == 0, lib.myc_last_error()
    result = json.loads(ctypes.cast(out, ctypes.c_char_p).value)
    lib.myc_free(out)
    assert ["k%03d" % index for index in result["indices"]] == expected, (result, expected)

    assert lib.myc_verify(dbh, b"world.mycs", ctypes.byref(out)) == 0, lib.myc_last_error()
    verified = json.loads(ctypes.cast(out, ctypes.c_char_p).value)
    lib.myc_free(out)
    assert verified["verified"] is True and verified["rows"] == 200, verified

    assert lib.myc_tick(dbh, 0, b"hash", b"[]") == 4
    assert b"Python store" in lib.myc_last_error()

    lib.myc_close(dbh)
    assert not lib.myc_open(b"/nonexistent-root")
    print("capi smoke ok: open, stats, search, verify, write-door refusal")


if __name__ == "__main__":
    main()
