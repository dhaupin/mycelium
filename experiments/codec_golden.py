"""Generate the cross-language packed-E8 golden vectors.

The residual fixture pins exact code bytes for dims where the base section is
not byte-aligned (dim not a multiple of 64). Node previously rejected those
dims and would have packed the residual at the wrong bit offset. The base
fixture covers the standalone ``packed-e8`` snapshot codec.

Refuses to overwrite existing fixtures without ``--force``, so an agent cannot
rewrite committed bytes by accident.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

import numpy as np

from mycelium import MyceliumKV
from mycelium.portable import export_snapshot
from mycelium.store.packed import PackedE8Codec, PackedResidualE8Codec
from mycelium.store.scalar import ScalarInt8Codec

CASES = (
    (64, 6, 5),
    (72, 6, 5),
    (24, 7, 3),
    (32, 2, 2),
)
VECTORS = 2
OUTPUT = Path(__file__).resolve().parent.parent / "labs/data/codec_golden/packed_e8.json"
BASE_OUTPUT = (
    Path(__file__).resolve().parent.parent
    / "labs/data/codec_golden/packed_e8_base.json"
)
BASE_SNAPSHOT = (
    Path(__file__).resolve().parent.parent
    / "labs/data/codec_golden/packed_e8_base.mycs"
)
SCALAR_OUTPUT = (
    Path(__file__).resolve().parent.parent
    / "labs/data/codec_golden/scalar_int8.json"
)


def decode_float32(codec: PackedResidualE8Codec, code: bytes) -> np.ndarray:
    """Decode in the order Node uses: round the base to float32, then add.

    Node writes the base into a ``Float32Array`` before adding the residual, so
    mirroring that order lets the two runtimes compare decoded bytes exactly.
    """
    base = np.asarray(codec.base.decode(code[: codec.base.nbytes]), dtype=float)
    residual_bytes = code[codec.base.nbytes : codec.base.nbytes + codec.residual_nbytes]
    scale = float(
        np.frombuffer(
            code[codec.base.nbytes + codec.residual_nbytes :], dtype=np.float32
        )[0]
    )
    accumulator = int.from_bytes(residual_bytes, "little")
    residual = np.empty(codec.dim, dtype=float)
    shift = 0
    for index in range(codec.dim):
        residual[index] = (accumulator >> shift) & codec.residual_mask
        residual[index] -= codec.residual_offset
        shift += codec.residual_bits
    return np.asarray(np.asarray(base, dtype=np.float32) + residual * scale, dtype=np.float32)


def build_base() -> dict:
    rng = np.random.default_rng(20261211)
    cases = []
    for dim, bits in ((24, 6), (64, 6), (72, 7)):
        data = rng.normal(0, 1, (VECTORS + 8, dim)).astype(np.float32)
        codec = PackedE8Codec(dim, bits)
        codec.fit(data.astype(float))
        manifest = codec.describe()
        manifest.update(
            {
                "dim": dim,
                "count": VECTORS,
                "keys": [f"v{i}" for i in range(VECTORS)],
                "payloads": [{} for _ in range(VECTORS)],
            }
        )
        vectors = data[:VECTORS]
        codes = [codec.encode(vector.astype(float)) for vector in vectors]
        cases.append(
            {
                "name": f"base_d{dim}_q{bits}",
                "manifest": manifest,
                "vectors": [[float(value) for value in vector] for vector in vectors],
                "codes_hex": [code.hex() for code in codes],
                "decoded_hex": [
                    codec.decode(code).astype("<f4").tobytes().hex() for code in codes
                ],
            }
        )
    return {
        "schema": "mycelium-codec-golden@1",
        "generator": "python -m experiments.codec_golden",
        "cases": cases,
    }


def build_base_snapshot() -> None:
    rng = np.random.default_rng(20261212)
    data = rng.normal(0, 1, (6, 24)).astype(np.float32)
    store = MyceliumKV(
        24,
        compact=True,
        compact_codec="packed-e8",
        compact_bits=6,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    store.put_many([f"base-{index}" for index in range(len(data))], data.astype(float))
    with tempfile.TemporaryDirectory() as temporary:
        snapshot = Path(temporary) / "base.npz"
        store.save(snapshot)
        export_snapshot(snapshot, BASE_SNAPSHOT, fsync=False)


def build() -> dict:
    rng = np.random.default_rng(20261210)
    cases = []
    for dim, base_bits, residual_bits in CASES:
        data = rng.normal(0, 1, (VECTORS + 8, dim)).astype(np.float32)
        codec = PackedResidualE8Codec(dim, base_bits, residual_bits)
        codec.fit(data.astype(float))
        manifest = codec.describe()
        manifest.update(
            {
                "codec": "packed-residual-e8",
                "dim": dim,
                "count": VECTORS,
                "keys": [f"v{i}" for i in range(VECTORS)],
                "payloads": [{} for _ in range(VECTORS)],
            }
        )
        vectors = data[:VECTORS]
        codes = [codec.encode(vector.astype(float)) for vector in vectors]
        cases.append(
            {
                "name": f"d{dim}_q{base_bits}_r{residual_bits}",
                "manifest": manifest,
                "vectors": [[float(value) for value in vector] for vector in vectors],
                "codes_hex": [code.hex() for code in codes],
                "decoded_hex": [
                    decode_float32(codec, code).astype("<f4").tobytes().hex()
                    for code in codes
                ],
            }
        )
    return {
        "schema": "mycelium-codec-golden@1",
        "generator": "python -m experiments.codec_golden",
        "cases": cases,
    }



def build_scalar_int8() -> dict:
    rng = np.random.default_rng(20261213)
    cases = []
    for dim in (8, 64):
        data = rng.normal(0, 1, (VECTORS + 8, dim)).astype(np.float32)
        codec = ScalarInt8Codec(dim)
        codec.fit(data.astype(float))
        manifest = codec.describe()
        manifest.update(
            {
                "dim": dim,
                "count": VECTORS,
                "keys": [f"v{i}" for i in range(VECTORS)],
                "payloads": [{} for _ in range(VECTORS)],
            }
        )
        vectors = data[:VECTORS]
        codes = [codec.encode(vector.astype(float)) for vector in vectors]
        cases.append(
            {
                "name": f"int8_d{dim}",
                "manifest": manifest,
                "vectors": [[float(value) for value in vector] for vector in vectors],
                "codes_hex": [code.hex() for code in codes],
                "decoded_hex": [
                    codec.decode(code).astype("<f4").tobytes().hex() for code in codes
                ],
            }
        )
    return {
        "schema": "mycelium-codec-golden@1",
        "generator": "python -m experiments.codec_golden",
        "cases": cases,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Write the committed codec golden fixtures."
    )
    parser.add_argument(
        "--force", action="store_true", help="overwrite committed fixtures"
    )
    args = parser.parse_args(argv)
    outputs = (OUTPUT, BASE_OUTPUT, SCALAR_OUTPUT, BASE_SNAPSHOT)
    existing = [path for path in outputs if path.exists()]
    if existing and not args.force:
        print(
            "refusing to overwrite committed fixtures without --force:",
            file=sys.stderr,
        )
        for path in existing:
            print("  " + str(path), file=sys.stderr)
        return 1
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(build(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    BASE_OUTPUT.write_text(
        json.dumps(build_base(), indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    build_base_snapshot()
    SCALAR_OUTPUT.write_text(
        json.dumps(build_scalar_int8(), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(OUTPUT)
    print(BASE_OUTPUT)
    print(SCALAR_OUTPUT)
    print(BASE_SNAPSHOT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
