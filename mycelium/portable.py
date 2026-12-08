"""Export a compact Mycelium snapshot for readers outside Python.

Format:

    b"MYCS2\\n"
    <uint32 compressed manifest length><zlib manifest JSON>
    <uint32 codes length><concatenated codes>

``MYCS1`` was the uncompressed manifest variant. The codes stay raw so a reader
can slice the blob without inflating the whole index; only the JSON manifest
(base center/scale, keys, payloads) is compressed.
"""

from __future__ import annotations

import argparse
import json
import struct
import zlib
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from .store import MyceliumKV

MAGIC = b"MYCS2\n"
MAGIC_V1 = b"MYCS1\n"


def export_snapshot(snapshot_path, output_path, compress: bool = True) -> dict:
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
    raw_manifest = json.dumps(manifest, separators=(",", ":")).encode("utf-8")
    manifest_bytes = zlib.compress(raw_manifest, 9) if compress else raw_manifest
    codes = b"".join(bytes(code) for code in store._codes)
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    magic = MAGIC if compress else MAGIC_V1
    output.write_bytes(
        magic
        + struct.pack("<I", len(manifest_bytes))
        + manifest_bytes
        + struct.pack("<I", len(codes))
        + codes
    )
    return {
        "path": str(output),
        "format": magic.strip().decode("ascii"),
        "compressed": compress,
        "count": manifest["count"],
        "dim": manifest["dim"],
        "code_nbytes": manifest["code_nbytes"],
        "manifest_mb": round(len(manifest_bytes) / 1e6, 3),
        "manifest_raw_mb": round(len(raw_manifest) / 1e6, 3),
        "codes_mb": round(len(codes) / 1e6, 3),
        "file_mb": round(output.stat().st_size / 1e6, 3),
    }


def read_manifest(path) -> dict:
    raw = Path(path).read_bytes()
    if raw.startswith(MAGIC):
        offset = len(MAGIC)
        length = struct.unpack("<I", raw[offset : offset + 4])[0]
        offset += 4
        payload = zlib.decompress(raw[offset : offset + length])
    elif raw.startswith(MAGIC_V1):
        offset = len(MAGIC_V1)
        length = struct.unpack("<I", raw[offset : offset + 4])[0]
        offset += 4
        payload = raw[offset : offset + length]
    else:
        raise ValueError("not a mycelium portable snapshot")
    return json.loads(payload.decode("utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Export a compact Mycelium snapshot for Node readers"
    )
    parser.add_argument("snapshot", help="input .npz compact snapshot")
    parser.add_argument("output", help="output .mycs portable snapshot")
    parser.add_argument(
        "--no-compress",
        action="store_true",
        help="write the uncompressed MYCS1 manifest variant",
    )
    args = parser.parse_args()
    print(
        json.dumps(
            export_snapshot(
                args.snapshot, args.output, compress=not args.no_compress
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
