"""Experiment-only fit-precision simulation for high-recall codecs (T279).

The high-recall codecs store their E8 base fit as per-8D-block centers and
scales.  The product fit is declared at float32 (T326), so this module
simulates storing and loading the same fitted codec with narrower fit numbers
(bfloat16 or float16) and records what float32 costs relative to float64.  It
does not change any product codec, manifest, snapshot format, or default lane.
"""

from __future__ import annotations

import numpy as np

FIT_PRECISIONS = ("float64", "float32", "bfloat16", "float16")
_PRECISION_BYTES = {
    "float64": 8,
    "float32": 4,
    "bfloat16": 2,
    "float16": 2,
}


def _validate_precision(precision: str) -> str:
    if not isinstance(precision, str) or precision not in FIT_PRECISIONS:
        raise ValueError(
            f"precision must be one of {FIT_PRECISIONS}, got {precision!r}"
        )
    return precision


def _as_finite_float64(array) -> np.ndarray:
    raw = np.asarray(array)
    if raw.dtype.kind not in "iuf":
        raise ValueError("fit arrays must contain real numeric values")
    values = np.asarray(raw, dtype=np.float64)
    if values.size and not np.all(np.isfinite(values)):
        raise ValueError("fit arrays must be finite")
    return values


def round_fit_array(array, precision: str) -> np.ndarray:
    """Round fit numbers to the nearest value representable in ``precision``.

    Returns a float64 array with the same shape as ``array``.  Rounding is
    round-to-nearest-even for float32, float16, and bfloat16.  Values whose
    rounded form is non-finite (overflow) are rejected.
    """
    _validate_precision(precision)
    values = _as_finite_float64(array)
    if precision == "float64":
        return values.copy()
    if precision == "float32":
        with np.errstate(over="ignore", invalid="ignore"):
            rounded = np.asarray(values, dtype=np.float32).astype(np.float64)
        if rounded.size and not np.all(np.isfinite(rounded)):
            raise ValueError("fit value exceeds float32 range")
        return rounded
    if precision == "float16":
        with np.errstate(over="ignore", invalid="ignore"):
            rounded = np.asarray(values, dtype=np.float16).astype(np.float64)
        if rounded.size and not np.all(np.isfinite(rounded)):
            raise ValueError("fit value exceeds float16 range")
        return rounded
    # bfloat16: 8-bit exponent, 7 stored mantissa bits.  Convert through
    # float32 and round the low 16 bits to nearest even, then mask them off.
    with np.errstate(over="ignore", invalid="ignore"):
        narrow = np.ascontiguousarray(values, dtype=np.float32)
    if narrow.size and not np.all(np.isfinite(narrow)):
        raise ValueError("fit value exceeds bfloat16 range")
    bits = narrow.view(np.uint32)
    lsb = (bits >> np.uint32(16)) & np.uint32(1)
    rounded_bits = (bits + np.uint32(0x7FFF) + lsb) & np.uint32(0xFFFF0000)
    rounded = rounded_bits.view(np.float32).astype(np.float64)
    if rounded.size and not np.all(np.isfinite(rounded)):
        raise ValueError("fit value exceeds bfloat16 range")
    return rounded


def fit_storage_bytes(precision: str, center_count: int, scale_count: int) -> int:
    """Return bytes needed to store fit numbers at ``precision``."""
    _validate_precision(precision)
    for name, value in (("center_count", center_count), ("scale_count", scale_count)):
        if isinstance(value, bool) or not isinstance(value, (int, np.integer)):
            raise ValueError(f"{name} must be a non-negative integer")
        if int(value) < 0:
            raise ValueError(f"{name} must be a non-negative integer")
    per_number = _PRECISION_BYTES[precision]
    return (int(center_count) + int(scale_count)) * per_number


def apply_fit_precision(codec, precision: str) -> dict:
    """Round a fitted codec's base center/scale arrays in place.

    Works with the product high-recall codecs and any codec exposing
    ``base.center`` and ``base.scale`` with the E8 block-fit shapes.  Returns
    a stats dict; the original float64 arrays are not kept.
    """
    _validate_precision(precision)
    base = getattr(codec, "base", None)
    if base is None:
        raise ValueError("codec must expose base center and scale arrays")
    center = getattr(base, "center", None)
    scale = getattr(base, "scale", None)
    if center is None or scale is None:
        raise RuntimeError("fit the codec before applying fit precision")
    original_center = np.asarray(center, dtype=np.float64)
    original_scale = np.asarray(scale, dtype=np.float64)
    if original_center.ndim != 2 or original_center.shape[1] != 8:
        raise ValueError("base center must have shape (n_blocks, 8)")
    if original_scale.ndim != 1:
        raise ValueError("base scale must have shape (n_blocks,)")
    if original_center.shape[0] != original_scale.shape[0]:
        raise ValueError("base center and scale block counts must match")
    if original_center.shape[0] == 0:
        raise ValueError("base fit arrays must not be empty")
    if not np.all(np.isfinite(original_center)) or not np.all(
        np.isfinite(original_scale)
    ):
        raise ValueError("base fit arrays must be finite")
    if np.any(original_scale <= 0):
        raise ValueError("base fit scales must be positive")

    rounded_center = round_fit_array(original_center, precision)
    rounded_scale = round_fit_array(original_scale, precision)
    if not np.all(rounded_scale > 0):
        raise ValueError(
            f"base fit scales round to non-positive values at {precision}"
        )

    base.center = rounded_center
    base.scale = rounded_scale
    if hasattr(codec, "_reset_native"):
        codec._reset_native()
    for owner in (codec, base):
        for attribute, value in (
            ("_native_checked", False),
            ("_native_codec", None),
        ):
            if hasattr(owner, attribute):
                setattr(owner, attribute, value)

    center_delta = np.abs(rounded_center - original_center)
    scale_delta = np.abs(rounded_scale - original_scale)
    scale_denominator = np.maximum(np.abs(original_scale), 1e-300)
    stats = {
        "precision": precision,
        "center_elements": int(original_center.size),
        "scale_elements": int(original_scale.size),
        "center_changed": int(
            np.count_nonzero(rounded_center != original_center)
        ),
        "scale_changed": int(np.count_nonzero(rounded_scale != original_scale)),
        "max_center_abs_delta": float(center_delta.max()) if center_delta.size else 0.0,
        "max_scale_abs_delta": float(scale_delta.max()) if scale_delta.size else 0.0,
        "max_scale_rel_delta": float((scale_delta / scale_denominator).max())
        if scale_delta.size
        else 0.0,
        "storage_bytes": fit_storage_bytes(
            precision, original_center.size, original_scale.size
        ),
        "storage_bytes_float64": fit_storage_bytes(
            "float64", original_center.size, original_scale.size
        ),
    }
    return stats


def fit_codec_with_precision(codec, vectors, precision: str) -> dict:
    """Fit ``codec`` on ``vectors``, then apply ``precision`` to its fit."""
    _validate_precision(precision)
    codec.fit(vectors)
    return apply_fit_precision(codec, precision)
