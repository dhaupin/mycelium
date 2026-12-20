"""Generate cross-language golden vectors for the high-precision E8 codecs.

The fixtures pin exact code bytes and decoded float32 bytes for
``packed-residual-e8-hp`` and ``packed-residual-e8-e8`` at dims 8, 24, and 64.
Decoded bytes follow the Node snapshot path: the base E8 decode is stored in a
Float32Array before the residual is added and the result is stored back as
float32.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from mycelium.store.codec_hp import (
    PackedResidualE8HPCodec,
    PackedResidualE8LatticeCodec,
)

ROOT = Path(__file__).resolve().parent.parent
FIXTURE_DIR = ROOT / "labs/data/codec_golden"
HP_OUTPUT = FIXTURE_DIR / "packed_residual_e8_hp.json"
E8_OUTPUT = FIXTURE_DIR / "packed_residual_e8_e8.json"
VECTORS = 2
CASES = (
    (8, 4, 5),
    (8, 6, 10),
    (8, 8, 16),
    (24, 6, 8),
    (24, 6, 12),
    (24, 8, 10),
    (64, 4, 16),
    (64, 6, 10),
    (64, 8, 8),
)


def decode_float32_node(codec, code: bytes) -> np.ndarray:
    """Decode the way Node's snapshot decoder writes into a Float32Array."""
    base = np.asarray(codec.base.decode(code[: codec.base.nbytes]), dtype=np.float32)
    scale = float(
        np.frombuffer(
            code[codec.base.nbytes + codec.residual_nbytes :], dtype="<f4"
        )[0]
    )
    packed = code[codec.base.nbytes : codec.base.nbytes + codec.residual_nbytes]
    accumulator = int.from_bytes(packed, "little")
    if codec.residual_mode == "scalar":
        residual = np.empty(codec.dim, dtype=float)
        shift = 0
        for index in range(codec.dim):
            residual[index] = (
                (accumulator >> shift) & codec.residual_mask
            ) - codec.residual_offset
            shift += codec.residual_bits
        result = base.astype(float) + residual * scale
    else:
        points = np.empty(codec.dim, dtype=float)
        bit = 0
        for block in range(codec.n_blocks):
            start = block * 8
            for index in range(8):
                points[start + index] = (
                    (accumulator >> bit) & codec.residual_mask
                ) - codec.residual_offset
                bit += codec.residual_bits
            half = (accumulator >> bit) & 1
            bit += 1
            points[start : start + 8] += 0.5 * half
        result = base.astype(float) + points * scale
    return np.asarray(result, dtype="<f4")


def build(codec_cls, seed: int, generator: str) -> dict:
    rng = np.random.default_rng(seed)
    cases = []
    for dim, base_bits, residual_bits in CASES:
        data = rng.normal(0, 1, (VECTORS + 8, dim)).astype(np.float32)
        codec = codec_cls(dim, base_bits, residual_bits)
        codec.fit(data.astype(float))
        manifest = codec.describe()
        manifest.update(
            {
                "dim": dim,
                "count": VECTORS,
                "keys": [f"v{index}" for index in range(VECTORS)],
                "payloads": [{} for _ in range(VECTORS)],
            }
        )
        vectors = data[:VECTORS]
        codes = [codec.encode(vector.astype(float)) for vector in vectors]
        cases.append(
            {
                "name": (
                    f"{codec.codec_id}_d{dim}_b{base_bits}_r{residual_bits}"
                ),
                "manifest": manifest,
                "vectors": [[float(value) for value in vector] for vector in vectors],
                "codes_hex": [code.hex() for code in codes],
                "decoded_hex": [
                    decode_float32_node(codec, code).tobytes().hex()
                    for code in codes
                ],
            }
        )
    return {
        "schema": "mycelium-codec-golden@1",
        "generator": generator,
        "cases": cases,
    }


def main() -> None:
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    hp = build(
        PackedResidualE8HPCodec,
        20261219,
        "python -m experiments.codec_golden_hp",
    )
    e8 = build(
        PackedResidualE8LatticeCodec,
        20261220,
        "python -m experiments.codec_golden_hp",
    )
    HP_OUTPUT.write_text(
        json.dumps(hp, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    E8_OUTPUT.write_text(
        json.dumps(e8, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(HP_OUTPUT)
    print(E8_OUTPUT)


if __name__ == "__main__":
    main()
