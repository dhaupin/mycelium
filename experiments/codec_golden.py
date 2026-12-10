"""Generate the cross-language packed-E8 golden vectors.

The fixture pins exact code bytes for dims where the base section is not
byte-aligned (dim not a multiple of 64). Node previously rejected those dims and
would have packed the residual at the wrong bit offset.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from mycelium.store.packed import PackedResidualE8Codec

CASES = (
    (64, 6, 5),
    (72, 6, 5),
    (24, 7, 3),
    (32, 2, 2),
)
VECTORS = 2
OUTPUT = Path(__file__).resolve().parent.parent / "labs/data/codec_golden/packed_e8.json"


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


def main() -> None:
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(build(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(OUTPUT)


if __name__ == "__main__":
    main()
