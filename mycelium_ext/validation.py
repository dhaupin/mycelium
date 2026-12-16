"""Small shared validators for extension manifests and typed payloads."""

from __future__ import annotations

import math
from typing import Any, Mapping


def json_safe(value: Any, path: str = "value") -> None:
    """Raise ValueError unless value is a finite, string-keyed JSON tree."""
    if isinstance(value, Mapping):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError(f"{path} keys must be strings")
            json_safe(item, f"{path}.{key}")
        return
    if isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            json_safe(item, f"{path}[{index}]")
        return
    if value is None or isinstance(value, (str, bool, int)):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"{path} must be finite")
        return
    raise ValueError(f"{path} must be JSON-safe")


__all__ = ["json_safe"]
