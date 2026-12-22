"""Optional native codec and scan acceleration.

``MYCELIUM_NATIVE`` accepts ``auto`` (default), ``off``, ``on``, or ``shadow``.
``auto`` uses the extension when it imports. ``on`` raises when it is missing.
``shadow`` keeps the Python result and raises if the native result differs.
"""

from __future__ import annotations

import json
import os

import numpy as np

_MODES = {"auto", "off", "on", "shadow"}


def _load_core():
    try:
        import mycelium_core
    except Exception:
        return None
    return mycelium_core


_core = _load_core()


def configure_threads(threads: int | None) -> int | None:
    """Set the native scan pool size before the first native call.

    Rayon reads ``RAYON_NUM_THREADS`` when its global pool is first used. A
    service that runs one query per HTTP thread should pass ``1`` so concurrent
    requests do not oversubscribe the same cores.
    """
    if threads is None:
        return None
    if isinstance(threads, bool) or not isinstance(threads, int) or threads < 1:
        raise ValueError("native threads must be a positive integer or None")
    os.environ["RAYON_NUM_THREADS"] = str(threads)
    return threads


def mode() -> str:
    value = os.environ.get("MYCELIUM_NATIVE", "auto").strip().lower()
    if value in {"1", "true", "yes"}:
        return "on"
    if value in {"0", "false", "no"}:
        return "off"
    if value not in _MODES:
        raise ValueError(
            f"unknown MYCELIUM_NATIVE mode {value!r}; use auto, off, on, or shadow"
        )
    return value


def available() -> bool:
    return _core is not None


def supports_i8_subset() -> bool:
    return (
        mode() != "off"
        and _core is not None
        and hasattr(_core, "nearest_l2_subset_i8_f32")
    )


def supports_i8_quantize() -> bool:
    return (
        mode() != "off"
        and _core is not None
        and hasattr(_core, "quantize_i8_f32")
    )


def supports_wal_encode() -> bool:
    return (
        mode() != "off"
        and _core is not None
        and hasattr(_core, "encode_wal_put_many")
    )


def _shadow_check(expected, frame) -> None:
    """Raise when the native frame is not byte-identical to the Python one."""
    if expected is None:
        return
    wanted = expected() if callable(expected) else expected
    if bytes(frame) != bytes(wanted):
        raise RuntimeError("wal encode native/Python mismatch")


def wal_put(key, payload, vector, version: int = 2, expected=None):
    """Assemble one ``put`` frame natively, or return ``None``.

    ``payload`` is the JSON body already encoded by the caller; ``None`` means
    the ``null`` sentinel. ``expected`` (a callable or bytes) is only used in
    ``shadow`` mode, where the Python frame must match byte for byte.
    """
    current = mode()
    if current == "off" or _core is None or not hasattr(_core, "encode_wal_put"):
        if current == "on" and _core is None:
            raise RuntimeError("MYCELIUM_NATIVE=on but mycelium_core is not installed")
        return None
    frame = _core.encode_wal_put(bytes(key), payload, vector, int(version))
    if current == "shadow":
        _shadow_check(expected, frame)
        return None
    return frame


def wal_put_many_json(keys, payload_blob, vectors, version: int = 2, expected=None):
    """Assemble a whole ``put_many`` frame from one JSON array of payloads."""
    current = mode()
    if current == "off" or _core is None or not hasattr(_core, "encode_wal_put_many_json"):
        if current == "on" and _core is None:
            raise RuntimeError("MYCELIUM_NATIVE=on but mycelium_core is not installed")
        return None
    frame = _core.encode_wal_put_many_json(
        [bytes(key) for key in keys],
        bytes(payload_blob),
        np.ascontiguousarray(vectors, dtype=np.float32),
        int(version),
    )
    if current == "shadow":
        _shadow_check(expected, frame)
        return None
    return frame


def _python_quantize_i8(matrix):
    matrix = np.asarray(matrix, dtype=np.float32)
    scale = np.abs(matrix).max(axis=0).astype(np.float32) / 127.0
    scale[scale == 0] = 1.0
    quantized = np.clip(np.rint(matrix / scale), -127, 127).astype(np.int8)
    return quantized, scale


def quantize_i8(matrix):
    """Quantize a float32 matrix, returning ``(int8 matrix, scale)`` or ``None``."""
    current = mode()
    if current == "off" or _core is None or not hasattr(_core, "quantize_i8_f32"):
        return None
    quantized, scale = _core.quantize_i8_f32(
        np.ascontiguousarray(matrix, dtype=np.float32)
    )
    if current == "shadow":
        expected_q8, expected_scale = _python_quantize_i8(matrix)
        if not np.array_equal(quantized, expected_q8) or not np.allclose(
            scale, expected_scale, rtol=1e-6, atol=1e-8
        ):
            raise RuntimeError("quantize_i8 native/Python mismatch")
        return None
    return quantized, scale


def is_shadow() -> bool:
    return mode() == "shadow"


def for_codec(codec):
    """Build a native codec for a fitted Python codec, or return ``None``."""
    current = mode()
    if current == "off":
        return None
    core = _core
    if core is None:
        if current == "on":
            raise RuntimeError("MYCELIUM_NATIVE=on but mycelium_core is not installed")
        return None
    name = getattr(codec, "codec_id", "")
    if name == "packed-d4":
        cls = getattr(core, "NativeD4", None)
    elif name == "packed-residual-e8":
        cls = getattr(core, "NativeE8", None)
    elif name == "packed-residual-e8-hp":
        cls = getattr(core, "NativeE8HP", None)
    elif name == "packed-residual-e8-e8":
        cls = getattr(core, "NativeE8E8", None)
    elif name == "packed-e8":
        cls = getattr(core, "NativeE8Base", None)
    else:
        return None
    if cls is None:
        if current == "on":
            raise RuntimeError(f"mycelium_core has no native class for {name}")
        return None
    manifest = {"dim": int(codec.dim), **codec.describe()}
    return cls(json.dumps(manifest, separators=(",", ":")))


def _python_nearest_l2(matrix, query, k: int):
    distances = np.sum(
        (np.asarray(matrix, dtype=float) - np.asarray(query, dtype=float)) ** 2,
        axis=1,
    )
    order = np.argsort(distances, kind="stable")[:k]
    return [int(index) for index in order], [float(distances[int(index)]) for index in order]


def _python_nearest_l2_f32(matrix, query, k: int):
    matrix = np.asarray(matrix, dtype=np.float32)
    query = np.asarray(query, dtype=np.float32)
    distances = np.sum((matrix - query) ** 2, axis=1, dtype=np.float64)
    order = np.argsort(distances, kind="stable")[:k]
    return [int(index) for index in order], [float(distances[int(index)]) for index in order]


def _python_nearest_l2_subset(matrix, ids, query, k: int):
    matrix = np.asarray(matrix)
    subset = matrix[np.asarray(ids, dtype=np.int64)]
    if matrix.dtype == np.float32:
        return _python_nearest_l2_f32(subset, query, k)
    return _python_nearest_l2(subset, query, k)


def nearest_l2(matrix, query, k: int):
    """Return native ``(ids, distances)`` for a squared-L2 scan, or ``None``."""
    current = mode()
    if current == "off":
        return None
    core = _core
    if core is None:
        if current == "on":
            raise RuntimeError("MYCELIUM_NATIVE=on but mycelium_core is not installed")
        return None
    matrix = np.asarray(matrix)
    if matrix.dtype == np.float32 and hasattr(core, "nearest_l2_f32"):
        result = core.nearest_l2_f32(
            np.ascontiguousarray(matrix, dtype=np.float32),
            np.ascontiguousarray(query, dtype=np.float32),
            int(k),
        )
        expected_fn = _python_nearest_l2_f32
    else:
        result = core.nearest_l2(
            np.ascontiguousarray(matrix, dtype=float),
            np.ascontiguousarray(query, dtype=float),
            int(k),
        )
        expected_fn = _python_nearest_l2
    if current == "shadow":
        expected = expected_fn(matrix, query, k)
        if len(result[0]) != len(expected[0]) or not np.allclose(
            result[1],
            expected[1],
            rtol=1e-5 if matrix.dtype == np.float32 else 0,
            atol=1e-6 if matrix.dtype == np.float32 else 1e-9,
        ):
            raise RuntimeError("nearest_l2 native/Python mismatch")
        return None
    return result


def nearest_l2_subset(matrix, ids, query, k: int):
    """Scan only ``ids`` rows, returning positions into ``ids``, or ``None``."""
    current = mode()
    if current == "off":
        return None
    core = _core
    if core is None:
        if current == "on":
            raise RuntimeError("MYCELIUM_NATIVE=on but mycelium_core is not installed")
        return None
    matrix = np.asarray(matrix)
    if matrix.dtype != np.float32 or not hasattr(core, "nearest_l2_subset_f32"):
        return None
    result = core.nearest_l2_subset_f32(
        np.ascontiguousarray(matrix, dtype=np.float32),
        np.ascontiguousarray(ids, dtype=np.int64),
        np.ascontiguousarray(query, dtype=np.float32),
        int(k),
    )
    if current == "shadow":
        expected = _python_nearest_l2_subset(matrix, ids, query, k)
        if len(result[0]) != len(expected[0]) or not np.allclose(
            result[1], expected[1], rtol=1e-5, atol=1e-6
        ):
            diff = (
                max(abs(a - b) for a, b in zip(result[1], expected[1]))
                if result[1] and expected[1]
                else None
            )
            raise RuntimeError(
                f"nearest_l2_subset native/Python mismatch "
                f"(native={len(result[0])}, python={len(expected[0])}, max_diff={diff})"
            )
        return None
    return result


def _python_nearest_l2_subset_batch(matrix, ids, queries, k: int):
    return [
        _python_nearest_l2_subset(matrix, ids, query, k) for query in queries
    ]


def nearest_l2_subset_batch(matrix, ids, queries, k: int):
    """Scan only ``ids`` rows for several queries without gathering rows.

    Returns positions into ``ids`` for each query, or ``None`` when the native
    float32 path is unavailable.
    """
    current = mode()
    if current == "off":
        return None
    core = _core
    if core is None:
        if current == "on":
            raise RuntimeError("MYCELIUM_NATIVE=on but mycelium_core is not installed")
        return None
    matrix = np.asarray(matrix)
    if matrix.dtype != np.float32 or not hasattr(
        core, "nearest_l2_subset_batch_f32"
    ):
        return None
    query_list = list(queries)
    if not query_list:
        return []
    query_array = np.asarray(query_list, dtype=np.float32)
    if query_array.ndim == 1:
        query_array = query_array.reshape(1, -1)
    if query_array.ndim != 2:
        return None
    result = core.nearest_l2_subset_batch_f32(
        np.ascontiguousarray(matrix, dtype=np.float32),
        np.ascontiguousarray(ids, dtype=np.int64),
        np.ascontiguousarray(query_array, dtype=np.float32),
        int(k),
    )
    if current == "shadow":
        expected = _python_nearest_l2_subset_batch(
            matrix, ids, query_list, k
        )
        if len(result) != len(expected):
            raise RuntimeError("nearest_l2_subset_batch native/Python mismatch")
        for (positions, distances), (wanted, wanted_distances) in zip(
            result, expected
        ):
            if len(positions) != len(wanted) or not np.allclose(
                distances, wanted_distances, rtol=1e-5, atol=1e-6
            ):
                raise RuntimeError(
                    "nearest_l2_subset_batch native/Python mismatch"
                )
        return None
    return result


def _python_nearest_l2_subset_i8(matrix, scales, ids, query, k: int):
    subset = np.asarray(matrix)[np.asarray(ids, dtype=np.int64)].astype(np.float32)
    subset *= np.asarray(scales, dtype=np.float32)[None, :]
    return _python_nearest_l2_f32(subset, query, k)


def nearest_l2_subset_i8(matrix, scales, ids, query, k: int):
    """Scan quantized int8 rows, returning positions into ``ids``, or ``None``."""
    current = mode()
    if current == "off":
        return None
    core = _core
    if core is None:
        if current == "on":
            raise RuntimeError("MYCELIUM_NATIVE=on but mycelium_core is not installed")
        return None
    if not hasattr(core, "nearest_l2_subset_i8_f32"):
        return None
    result = core.nearest_l2_subset_i8_f32(
        np.ascontiguousarray(matrix, dtype=np.int8),
        np.ascontiguousarray(scales, dtype=np.float32),
        np.ascontiguousarray(ids, dtype=np.int64),
        np.ascontiguousarray(query, dtype=np.float32),
        int(k),
    )
    if current == "shadow":
        expected = _python_nearest_l2_subset_i8(matrix, scales, ids, query, k)
        if len(result[0]) != len(expected[0]) or not np.allclose(
            result[1], expected[1], rtol=1e-5, atol=1e-6
        ):
            raise RuntimeError("nearest_l2_subset_i8 native/Python mismatch")
        return None
    return result


def supports_l2_subset_batch() -> bool:
    return (
        mode() != "off"
        and _core is not None
        and hasattr(_core, "nearest_l2_subset_batch_f32")
    )


def check(kind: str, expected, actual, label: str = "codec") -> None:
    if kind == "encode":
        matches = bytes(expected) == bytes(actual)
    else:
        left = np.asarray(expected, dtype=np.float64)
        right = np.asarray(actual, dtype=np.float64)
        matches = left.shape == right.shape and left.tobytes() == right.tobytes()
    if not matches:
        raise RuntimeError(f"{label} native/Python {kind} mismatch")
