#!/usr/bin/env python3
"""The shared MYCS3 fixture is the /srv contract: Python reads what Rust reads."""

import json
import os
import unittest

import numpy as np

from mycelium import open_collection

FIXTURES = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "srv",
    "rust",
    "tests",
    "fixtures",
)


class SrvFixtureTest(unittest.TestCase):
    def test_python_reader_matches_expected(self):
        with open(os.path.join(FIXTURES, "expected.json"), encoding="utf-8") as handle:
            expected = json.load(handle)
        reader = open_collection(os.path.join(FIXTURES, "corpus.mycs3"))
        self.assertEqual(len(reader), expected["count"])
        self.assertEqual(reader.dim, expected["dim"])
        for query in expected["queries"]:
            hits = reader.search(np.asarray(query["vector"], dtype="float32"), k=3)
            self.assertEqual([hit.key for hit in hits], query["keys"])
            self.assertLessEqual(hits[0].distance, 1e-6)


if __name__ == "__main__":
    unittest.main(verbosity=2)
