"""Optional native codec acceleration.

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
    else:
        return None
    if cls is None:
        if current == "on":
            raise RuntimeError(f"mycelium_core has no native class for {name}")
        return None
    manifest = {"dim": int(codec.dim), **codec.describe()}
    return cls(json.dumps(manifest, separators=(",", ":")))


def check(kind: str, expected, actual, label: str = "codec") -> None:
    if kind == "encode":
        matches = bytes(expected) == bytes(actual)
    else:
        left = np.asarray(expected, dtype=np.float64)
        right = np.asarray(actual, dtype=np.float64)
        matches = left.shape == right.shape and left.tobytes() == right.tobytes()
    if not matches:
        raise RuntimeError(f"{label} native/Python {kind} mismatch")
