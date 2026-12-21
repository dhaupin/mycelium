#!/usr/bin/env python3
"""Regenerate the shared MYCS3 fixture and its expected search results.

The fixture is the /srv contract every runtime reads: same file, same
queries, same top-k. Regenerate only when the codec changes.

    python3 srv/rust/tests/fixtures/make_fixture.py
"""

import json
import os

import numpy as np

from mycelium import MyceliumDB, open_collection

HERE = os.path.dirname(os.path.abspath(__file__))
SNAPSHOT = os.path.join(HERE, "corpus.mycs3")
EXPECTED = os.path.join(HERE, "expected.json")
STORE = os.path.join(HERE, "store.myc")


def main():
    rng = np.random.default_rng(20261221)
    matrix = rng.standard_normal((8, 8)).astype("float32")
    if os.path.exists(STORE):
        os.remove(STORE)
    db = MyceliumDB(STORE, dim=8)
    for index, vector in enumerate(matrix):
        db.put("v%d" % index, vector, {"i": index})
    db.flush()
    db.export_portable(SNAPSHOT, release_lane=True)
    db.close()
    for path in (STORE, STORE + ".lock", STORE + ".wal"):
        if os.path.exists(path):
            os.remove(path)
    reader = open_collection(SNAPSHOT)
    queries = []
    for index in (0, 3, 7):
        decoded, _ = reader.get("v%d" % index)
        hits = reader.search(np.asarray(decoded, dtype="float32"), k=3)
        queries.append(
            {
                "key": "v%d" % index,
                "vector": [float(value) for value in decoded],
                "indices": [int(hit.key[1:]) for hit in hits],
                "keys": [hit.key for hit in hits],
                "distances": [round(float(hit.distance), 6) for hit in hits],
            }
        )
    expected = {"count": len(reader), "dim": reader.dim, "queries": queries}
    with open(EXPECTED, "w", encoding="utf-8") as handle:
        json.dump(expected, handle, indent=1)
        handle.write("\n")
    print("wrote", SNAPSHOT, "and", EXPECTED)


if __name__ == "__main__":
    main()
