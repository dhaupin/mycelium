"""Export a compact Mycelium snapshot for readers outside Python.

Format:

    b"MYCS3\\n"
    <uint32 compressed manifest length><zlib manifest JSON>
    <uint32 codes length><concatenated codes>
    <32-byte SHA-256 of everything after the magic>

``MYCS2`` was the compressed variant without a checksum; ``MYCS1`` was the
uncompressed variant. Both remain readable. The codes stay raw so a reader can
slice the blob without inflating the whole index; only the JSON manifest
(base center/scale, keys, payloads) is compressed.

``MYCS4`` is the section-directory container in :mod:`mycelium.portable4`.
``export_snapshot`` and ``read_snapshot`` accept it alongside the older
formats.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import struct
import zlib
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from . import portable4
from .jsonutil import validate_payload
from .payload_index import PayloadIndex
from .store import MyceliumKV
from .store.kv import _payload_digest
from .store.lane_scope import PRIVATE, PUBLIC, normalize_visibility
from .store.receipt import fit_digest, lane_block, saturation

PORTABLE_MAGICS = (b"MYCS1\n", b"MYCS2\n", b"MYCS3\n", b"MYCS4\n")


def looks_portable(path) -> bool:
    """True when ``path`` starts with a portable snapshot magic."""
    try:
        with open(path, "rb") as handle:
            return handle.read(6) in PORTABLE_MAGICS
    except OSError:
        return False
from .store.codecs import codec_descriptor, make_codec

MAGIC = b"MYCS3\n"
MAGIC_V2 = b"MYCS2\n"
MAGIC_V1 = b"MYCS1\n"
MAGIC4 = portable4.MAGIC
MAX_MANIFEST_BYTES = 256 * 1024 * 1024


def _atomic_write(path: Path, data: bytes, fsync: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        with open(temporary, "wb") as handle:
            handle.write(data)
            handle.flush()
            if fsync:
                os.fsync(handle.fileno())
        os.replace(temporary, path)
        if fsync:
            try:
                directory = os.open(path.parent, os.O_RDONLY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
            except OSError:
                pass
    finally:
        temporary.unlink(missing_ok=True)


def export_snapshot(
    snapshot_path,
    output_path,
    compress: bool = True,
    checksum: bool = True,
    fsync: bool = True,
    release_lane: bool = False,
    created: str | None = None,
    sort_keys: bool = False,
    timestamps: bool = True,
    format: str = "mycs3",
) -> dict:
    store = MyceliumKV.load(snapshot_path, fsync=False)
    return export_store(
        store,
        output_path,
        compress=compress,
        checksum=checksum,
        fsync=fsync,
        release_lane=release_lane,
        created=created,
        sort_keys=sort_keys,
        timestamps=timestamps,
        format=format,
    )


def export_store(
    store,
    output_path,
    compress: bool = True,
    checksum: bool = True,
    fsync: bool = True,
    release_lane: bool = False,
    created: str | None = None,
    sort_keys: bool = False,
    timestamps: bool = True,
    format: str = "mycs3",
) -> dict:
    """Write ``store`` as a portable snapshot without reloading a path."""
    output_format = str(format).lower()
    if output_format not in {"mycs3", "mycs4"}:
        raise ValueError("portable format must be mycs3 or mycs4")
    if not store.compact:
        raise ValueError("portable export needs a compact snapshot")
    compact = getattr(store, "_compact_deleted", None)
    if compact is not None:
        compact()
    visibility = normalize_visibility(store.lane_visibility)
    if visibility == PRIVATE and not release_lane:
        raise ValueError(
            f"lane {store.compact_codec} is private; pass release_lane=True "
            "to publish its recipe in a portable snapshot"
        )
    if release_lane:
        visibility = PUBLIC
    if len(store._codes or ()) != len(store) or any(
        code is None for code in (store._codes or ())
    ):
        raise ValueError("every vector must have a code before export")

    codec = store._codec
    if codec is None:
        if len(store):
            raise ValueError("portable export needs a fitted codec for a non-empty snapshot")
        # An empty generation has no codes to fit a codec against. Emit a
        # neutral base so readers can still parse the zero-record manifest.
        codec = make_codec(
            store.compact_codec, store.dim, store.compact_bits, store.residual_bits
        )
        if hasattr(codec, "base"):
            codec.base.center = np.zeros((codec.base.n_blocks, 8), dtype=float)
            codec.base.scale = np.ones(codec.base.n_blocks, dtype=float)
        elif codec.codec_id == "packed-e8":
            codec.center = np.zeros((codec.n_blocks, 8), dtype=float)
            codec.scale = np.ones(codec.n_blocks, dtype=float)
        else:
            codec.center = np.zeros((codec.n_blocks, 4), dtype=float)
            codec.scale = np.ones(codec.n_blocks, dtype=float)
    order = list(range(len(store)))
    if sort_keys:
        order.sort(key=lambda index: store._keys[index])
    keys = [store._keys[index] for index in order]
    payloads = [store._payloads[index] for index in order]
    ordered_codes = [store._codes[index] for index in order]
    for key, payload in zip(keys, payloads):
        validate_payload(payload, f"payload for {key!r}")
    manifest = {
        "format": "mycelium-snapshot",
        "version": 2,
        "dim": store.dim,
        "count": len(store),
        "metric": store.metric,
        "codec": getattr(codec, "codec_id", "packed-residual-e8"),
        "lane_visibility": visibility,
        "keys": keys,
        "payloads": payloads,
    }
    if created is not None:
        manifest["created"] = created
    elif timestamps:
        manifest["created"] = datetime.now(timezone.utc).isoformat()
    manifest.update(codec.describe())
    # The lane and the space are the two things a codec name cannot answer:
    # which exact lane made these codes, and which vector space they live in.
    # ``saturation`` says whether this fit still covers the data it encoded.
    codec_name = getattr(codec, "codec_id", "packed-residual-e8")
    bits = codec.base_bits if hasattr(codec, "base") else getattr(codec, "bits", 6)
    residual = getattr(codec, "residual_bits", 0) if hasattr(codec, "base") else 0
    try:
        manifest["lane"] = lane_block(codec_name, store.dim, bits, residual)
    except ValueError:
        # Pilot codecs such as scalar-int8 have no LaneSpec identity yet.
        manifest["lane"] = None
    manifest["space"] = getattr(store, "space", None)
    manifest["fit_generation"] = int(getattr(store, "fit_generation", 0))
    manifest["fit_sha256"] = getattr(store, "fit_sha256", None) or fit_digest(codec)
    manifest["fit_basis"] = getattr(store, "fit_basis", None) or "decoded"
    stored_saturation = getattr(store, "fit_saturation", None)
    manifest["saturation"] = (
        stored_saturation
        if stored_saturation is not None
        else saturation(codec, store._vectors)
    )
    manifest["reconstruction"] = getattr(store, "fit_reconstruction", None)
    if output_format == "mycs4":
        manifest["version"] = 4
        manifest["codec_descriptor"] = codec_descriptor(codec, dim=store.dim)
        payload_index_bytes = None
        if store._payload_index is not None:
            index = store._payload_index
            if sort_keys:
                index = PayloadIndex(keys, payloads)
            payload_index_bytes = index.to_binary(
                keys, _payload_digest(keys, payloads)
            )
        info = portable4.write_snapshot(
            output_path,
            manifest,
            keys,
            payloads,
            ordered_codes,
            fsync=fsync,
            payload_index=payload_index_bytes,
        )
        manifest_mb = round(
            len(json.dumps(manifest, separators=(",", ":"))) / 1e6, 6
        )
        info.update(
            {
                "lane_visibility": visibility,
                "lane": manifest["lane"],
                "space": manifest["space"],
                "fit_generation": manifest["fit_generation"],
                "fit_sha256": manifest["fit_sha256"],
                "fit_basis": manifest["fit_basis"],
                "saturation": manifest["saturation"],
                "reconstruction": manifest["reconstruction"],
                "code_nbytes": manifest["code_nbytes"],
                "manifest_mb": manifest_mb,
                "manifest_raw_mb": manifest_mb,
                "codes_mb": round(sum(len(code) for code in ordered_codes) / 1e6, 6),
                "file_mb": round(info["file_bytes"] / 1e6, 6),
            }
        )
        return info
    raw_manifest = json.dumps(manifest, separators=(",", ":"), allow_nan=False).encode("utf-8")
    manifest_bytes = zlib.compress(raw_manifest, 9) if compress else raw_manifest
    codes = b"".join(bytes(code) for code in ordered_codes)
    output = Path(output_path)
    if compress and checksum:
        magic = MAGIC
    elif compress:
        magic = MAGIC_V2
    else:
        magic = MAGIC_V1
    body = (
        magic
        + struct.pack("<I", len(manifest_bytes))
        + manifest_bytes
        + struct.pack("<I", len(codes))
        + codes
    )
    digest = hashlib.sha256(body[len(magic) :]).digest() if magic == MAGIC else b""
    _atomic_write(output, body + digest, fsync)
    return {
        "path": str(output),
        "format": magic.strip().decode("ascii"),
        "compressed": compress,
        "checksum": magic == MAGIC,
        "durable": fsync,
        "count": manifest["count"],
        "dim": manifest["dim"],
        "lane_visibility": visibility,
        "lane": manifest["lane"],
        "space": manifest["space"],
        "fit_generation": manifest["fit_generation"],
        "fit_sha256": manifest["fit_sha256"],
        "fit_basis": manifest["fit_basis"],
        "saturation": manifest["saturation"],
        "reconstruction": manifest["reconstruction"],
        "code_nbytes": manifest["code_nbytes"],
        # Six decimals: a small manifest is a few hundred bytes, and a rounded
        # 0.001 on both the raw and the compressed size hides whether the
        # compression did anything at all.
        "manifest_mb": round(len(manifest_bytes) / 1e6, 6),
        "manifest_raw_mb": round(len(raw_manifest) / 1e6, 6),
        "codes_mb": round(len(codes) / 1e6, 6),
        "file_mb": round(output.stat().st_size / 1e6, 6),
    }


def _reject_constant(value: str):
    raise ValueError(f"portable manifest has a non-finite number: {value}")


def _parse_manifest(payload: bytes) -> dict:
    try:
        return json.loads(
            payload.decode("utf-8"), parse_constant=_reject_constant
        )
    except RecursionError:
        raise ValueError(
            "mycelium portable manifest JSON is nested too deeply"
        ) from None


def _read_uint32(raw: bytes, offset: int) -> int:
    if offset + 4 > len(raw):
        raise ValueError("truncated mycelium portable snapshot")
    return struct.unpack("<I", raw[offset : offset + 4])[0]


def _slice(raw: bytes, offset: int, length: int) -> bytes:
    if length < 0 or offset + length > len(raw):
        raise ValueError("truncated mycelium portable snapshot")
    return raw[offset : offset + length]


def _inflate(data: bytes) -> bytes:
    engine = zlib.decompressobj()
    try:
        payload = engine.decompress(data, MAX_MANIFEST_BYTES + 1)
    except zlib.error as error:
        raise ValueError(
            "mycelium portable snapshot manifest is not valid zlib"
        ) from error
    if len(payload) > MAX_MANIFEST_BYTES or engine.unconsumed_tail:
        raise ValueError("mycelium portable manifest is too large")
    if not engine.eof:
        raise ValueError("truncated mycelium portable snapshot")
    if engine.unused_data:
        raise ValueError("trailing bytes in mycelium portable manifest")
    return payload


def _validate_manifest(manifest, codes: bytes | None = None) -> dict:
    if not isinstance(manifest, dict):
        raise ValueError("mycelium portable manifest must be an object")
    dim = manifest.get("dim")
    if isinstance(dim, bool) or not isinstance(dim, int) or dim <= 0:
        raise ValueError("mycelium portable manifest dim must be a positive integer")
    count = manifest.get("count")
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        raise ValueError(
            "mycelium portable manifest count must be a non-negative integer"
        )
    keys = manifest.get("keys")
    if not isinstance(keys, list) or len(keys) != count:
        raise ValueError("mycelium portable manifest keys do not match count")
    if any(not isinstance(key, str) for key in keys):
        raise ValueError("mycelium portable manifest keys must be strings")
    if len(set(keys)) != len(keys):
        raise ValueError("mycelium portable manifest keys must be unique")
    payloads = manifest.get("payloads", [])
    if not isinstance(payloads, list):
        raise ValueError("mycelium portable manifest payloads must be a list")
    if payloads and len(payloads) != count:
        raise ValueError("mycelium portable manifest payloads do not match count")
    code_nbytes = manifest.get("code_nbytes")
    if code_nbytes is not None:
        if (
            isinstance(code_nbytes, bool)
            or not isinstance(code_nbytes, int)
            or code_nbytes <= 0
        ):
            raise ValueError(
                "mycelium portable manifest code_nbytes must be a positive integer"
            )
        if codes is not None and len(codes) != count * code_nbytes:
            raise ValueError(
                "mycelium portable manifest codes length does not match count"
            )
    return manifest


def _check_end(raw: bytes, end: int, trailing: int) -> None:
    if len(raw) < end + trailing:
        raise ValueError("truncated mycelium portable snapshot")
    if len(raw) > end + trailing:
        raise ValueError("trailing bytes after mycelium portable snapshot")


def read_snapshot(path) -> tuple[dict, bytes, bytes]:
    """Read a portable snapshot and return its manifest, codes, and magic."""
    raw = Path(path).read_bytes()
    if raw.startswith(MAGIC4):
        manifest, codes = portable4.parse_snapshot(raw)
        return manifest, codes, MAGIC4
    if raw.startswith(MAGIC):
        magic = MAGIC
        offset = len(magic)
        manifest_length = _read_uint32(raw, offset)
        offset += 4
        manifest_bytes = _slice(raw, offset, manifest_length)
        offset += manifest_length
        codes_length = _read_uint32(raw, offset)
        offset += 4
        codes = _slice(raw, offset, codes_length)
        end = offset + codes_length
        _check_end(raw, end, 32)
        digest = raw[end : end + 32]
        expected = hashlib.sha256(memoryview(raw)[len(magic) : end]).digest()
        if not hmac.compare_digest(digest, expected):
            raise ValueError("mycelium portable snapshot checksum mismatch")
        payload = _inflate(manifest_bytes)
    elif raw.startswith(MAGIC_V2):
        magic = MAGIC_V2
        offset = len(magic)
        manifest_length = _read_uint32(raw, offset)
        offset += 4
        manifest_bytes = _slice(raw, offset, manifest_length)
        offset += manifest_length
        codes_length = _read_uint32(raw, offset)
        offset += 4
        codes = _slice(raw, offset, codes_length)
        _check_end(raw, offset + codes_length, 0)
        payload = _inflate(manifest_bytes)
    elif raw.startswith(MAGIC_V1):
        magic = MAGIC_V1
        offset = len(magic)
        manifest_length = _read_uint32(raw, offset)
        offset += 4
        manifest_bytes = _slice(raw, offset, manifest_length)
        offset += manifest_length
        codes_length = _read_uint32(raw, offset)
        offset += 4
        codes = _slice(raw, offset, codes_length)
        _check_end(raw, offset + codes_length, 0)
        payload = manifest_bytes
    else:
        raise ValueError("not a mycelium portable snapshot")
    manifest = _parse_manifest(payload)
    return _validate_manifest(manifest, codes), codes, magic


def _read_exact(handle, size: int) -> bytes:
    data = handle.read(size)
    if len(data) != size:
        raise ValueError("truncated mycelium portable snapshot")
    return data


def read_manifest(path) -> dict:
    """Read only the manifest; MYCS3 codes are hashed from disk, not loaded."""
    path = Path(path)
    with path.open("rb") as handle:
        magic = handle.read(6)
        if magic == MAGIC4:
            return portable4.read_manifest(magic + handle.read())
        if magic not in (MAGIC, MAGIC_V2, MAGIC_V1):
            raise ValueError("not a mycelium portable snapshot")
        manifest_length = _read_uint32(_read_exact(handle, 4), 0)
        manifest_bytes = _read_exact(handle, manifest_length)
        codes_length = _read_uint32(_read_exact(handle, 4), 0)
        offset = len(magic) + 4 + manifest_length + 4
        end = offset + codes_length
        size = os.fstat(handle.fileno()).st_size
        trailing = 32 if magic == MAGIC else 0
        if size < end + trailing:
            raise ValueError("truncated mycelium portable snapshot")
        if size > end + trailing:
            raise ValueError("trailing bytes after mycelium portable snapshot")
        if magic == MAGIC:
            digest = hashlib.sha256()
            remaining = end - len(magic)
            handle.seek(len(magic))
            while remaining:
                chunk = handle.read(min(1024 * 1024, remaining))
                if not chunk:
                    raise ValueError("truncated mycelium portable snapshot")
                digest.update(chunk)
                remaining -= len(chunk)
            stored = _read_exact(handle, 32)
            if not hmac.compare_digest(stored, digest.digest()):
                raise ValueError("mycelium portable snapshot checksum mismatch")
            payload = _inflate(manifest_bytes)
        elif magic == MAGIC_V2:
            payload = _inflate(manifest_bytes)
        else:
            payload = manifest_bytes
    return _validate_manifest(_parse_manifest(payload))


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Export a compact Mycelium snapshot for Node and Python readers"
    )
    parser.add_argument("snapshot", help="input .npz compact snapshot")
    parser.add_argument("output", help="output .mycs portable snapshot")
    parser.add_argument(
        "--no-compress",
        action="store_true",
        help="write the uncompressed MYCS1 manifest variant",
    )
    parser.add_argument(
        "--no-checksum",
        action="store_true",
        help="write the legacy MYCS2 compressed variant without SHA-256",
    )
    parser.add_argument(
        "--no-fsync",
        action="store_true",
        help="skip fsync (benchmark only)",
    )
    args = parser.parse_args()
    print(
        json.dumps(
            export_snapshot(
                args.snapshot,
                args.output,
                compress=not args.no_compress,
                checksum=not args.no_checksum,
                fsync=not args.no_fsync,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
