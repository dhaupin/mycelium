"""JSON-safe value helpers shared by HTTP connectors."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np


def database_bytes(db) -> int:
    total = 0
    for path in (getattr(db, "path", None), getattr(db.store, "log_path", None)):
        if not path:
            continue
        try:
            candidate = Path(path)
            if candidate.is_file():
                total += candidate.stat().st_size
        except OSError:
            continue
    return total


def jsonable(value):
    if isinstance(value, np.ndarray):
        return jsonable(value.tolist())
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, (bytes, bytearray, memoryview)):
        return list(bytes(value))
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {str(key): jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(item) for item in value]
    return value
