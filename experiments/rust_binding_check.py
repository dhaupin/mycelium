"""Smoke-test the PyO3 extension against the golden vectors.

Build and run:
    cargo build --release --features python
    ln -sf target/release/libmycelium_core.so /tmp/mycelium_py/mycelium_core.so
    PYTHONPATH=/tmp/mycelium_py python -m experiments.rust_binding_check
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from experiments.conformance.corpus import codec_from_manifest
from mycelium.portable import read_snapshot

try:
    import mycelium_core
except ImportError as error:  # pragma: no cover - depends on a local build
    raise SystemExit("build the extension first: cargo build --release --features python") from error

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "experiments/conformance/golden"


def main() -> None:
    corpus = json.loads((GOLDEN / "corpus.json").read_text())
    vectors = [np.asarray(vector, dtype=float) for vector in corpus["vectors"]]
    for name, meta in corpus["lanes"].items():
        raw = (GOLDEN / meta["snapshot"]).read_bytes()
        manifest, codes, _ = read_snapshot(GOLDEN / meta["snapshot"])
        codec = codec_from_manifest(manifest)
        assert mycelium_core.snapshot_code_nbytes(raw) == codec.nbytes
        assert json.loads(mycelium_core.read_snapshot_manifest(raw)) == manifest
        assert mycelium_core.read_snapshot_codes(raw) == codes
        manifest_json = json.dumps(manifest)
        for vector in vectors:
            code = codec.encode(vector)
            if manifest["codec"] == "packed-d4":
                assert mycelium_core.encode_d4(manifest_json, vector.tolist()) == code
                assert np.array_equal(
                    mycelium_core.decode_d4(manifest_json, code), codec.decode(code)
                )
            else:
                assert mycelium_core.encode_e8(manifest_json, vector.tolist()) == code
                assert np.array_equal(
                    mycelium_core.decode_e8(manifest_json, code), codec.decode(code)
                )
        print(f"{name}: ok")

    delta = (GOLDEN / corpus["delta"]["file"]).read_bytes()
    records = mycelium_core.read_delta_records(delta)
    assert len(records) == len(corpus["delta"]["records"])
    assert mycelium_core.write_delta_records(records) == delta
    print("delta: ok")


if __name__ == "__main__":
    main()
