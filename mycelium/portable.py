"""Export a compact Mycelium snapshot for readers outside Python.

Format:

    b"MYCS1\\n"
    <uint32 manifest length><manifest JSON>
    <uint32 codes length><concatenated codes>

The manifest carries the fitted base center/scale, codec parameters, keys, and
payloads. Each code is exactly ``code_nbytes`` bytes, so a reader can slice the
blob without another index.
"""

from __future__ import annotations

import argparse
import json
import struct
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from .store import MyceliumKV

MAGIC = b"MYCS1\n"


def export_snapshot(snapshot_path, output_path) -> dict:
    store = MyceliumKV.load(snapshot_path, fsync=False)
    if not store.compact or store._codec is None:
        raise ValueError("portable export needs a compact snapshot with codes")
    if len(store._codes) != len(store) or any(
        code is None for code in store._codes
    ):
        raise ValueError("every vector must have a code before export")

    codec = store._codec
    manifest = {
        "format": "mycelium-snapshot",
        "version": 1,
        "created": datetime.now(timezone.utc).isoformat(),
        "dim": store.dim,
        "count": len(store),
        "metric": store.metric,
        "codec": "packed-residual-e8",
        "base_bits": codec.base_bits,
        "residual_bits": codec.residual_bits,
        "base_nbytes": codec.base.nbytes,
        "residual_nbytes": codec.residual_nbytes,
        "code_nbytes": codec.nbytes,
        "base_offset": 1 << (codec.base_bits - 1),
        "residual_offset": 1 << (codec.residual_bits - 1),
        "base_mask": (1 << codec.base_bits) - 1,
        "residual_mask": (1 << codec.residual_bits) - 1,
        "base_center": np.asarray(codec.base.center).reshape(-1).tolist(),
        "base_scale": np.asarray(codec.base.scale).reshape(-1).tolist(),
        "keys": store._keys,
        "payloads": store._payloads,
    }
    manifest_bytes = json.dumps(
        manifest, separators=(",", ":")
    ).encode("utf-8")
    codes = b"".join(bytes(code) for code in store._codes)
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(
        MAGIC
        + struct.pack("<I", len(manifest_bytes))
        + manifest_bytes
        + struct.pack("<I", len(codes))
        + codes
    )
    return {
        "path": str(output),
        "count": manifest["count"],
        "dim": manifest["dim"],
        "code_nbytes": manifest["code_nbytes"],
        "manifest_mb": round(len(manifest_bytes) / 1e6, 3),
        "codes_mb": round(len(codes) / 1e6, 3),
        "file_mb": round(output.stat().st_size / 1e6, 3),
    }


def read_manifest(path) -> dict:
    raw = Path(path).read_bytes()
    if not raw.startswith(MAGIC):
        raise ValueError("not a mycelium portable snapshot")
    offset = len(MAGIC)
    length = struct.unpack("<I", raw[offset : offset + 4])[0]
    offset += 4
    return json.loads(raw[offset : offset + length].decode("utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Export a compact Mycelium snapshot for Node readers"
    )
    parser.add_argument("snapshot", help="input .npz compact snapshot")
    parser.add_argument("output", help="output .mycs portable snapshot")
    args = parser.parse_args()
    print(
        json.dumps(
            export_snapshot(args.snapshot, args.output), indent=2
        )
    )


if __name__ == "__main__":
    main()
