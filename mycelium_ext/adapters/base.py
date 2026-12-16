"""Generic adapter contract for engine surfaces.

An adapter owns semantics for one family and name, such as SQL grammar for
PostgreSQL or an HTTP payload codec. It does not own a socket, credentials, a
database path, or session state; those belong to a connector.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping

from ..validation import json_safe

_ID = re.compile(r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)+$")
_FAMILY = re.compile(r"^[a-z][a-z0-9_-]*$")


def validate_adapter(adapter: "Adapter") -> None:
    """Reject an adapter manifest that cannot be safely registered or served."""
    if not isinstance(adapter, Adapter):
        raise TypeError("adapter must be an Adapter")
    if not isinstance(adapter.id, str) or not _ID.fullmatch(adapter.id):
        raise ValueError(f"invalid adapter id: {adapter.id!r}")
    if not isinstance(adapter.family, str) or not _FAMILY.fullmatch(adapter.family):
        raise ValueError(f"invalid adapter family: {adapter.family!r}")
    if adapter.id.split(".", 1)[0] != adapter.family:
        raise ValueError(
            f"adapter id {adapter.id!r} must start with family {adapter.family!r}"
        )
    if (
        isinstance(adapter.version, bool)
        or not isinstance(adapter.version, int)
        or adapter.version < 1
    ):
        raise ValueError("adapter version must be an integer >= 1")
    if not isinstance(adapter.capabilities, Mapping):
        raise ValueError("adapter capabilities must be a mapping")
    for key, value in adapter.capabilities.items():
        if not isinstance(key, str) or not isinstance(value, bool):
            raise ValueError("adapter capabilities must map strings to booleans")
    if not isinstance(adapter.metadata, Mapping):
        raise ValueError("adapter metadata must be a mapping")
    json_safe(adapter.metadata)


@dataclass(frozen=True)
class Adapter:
    """One named adapter in one engine family.

    ``metadata`` is descriptive data only and must stay JSON-safe. Runtime
    objects belong in a family-specific subclass, such as ``SqlAdapter``.
    """

    id: str
    version: int
    family: str
    capabilities: Mapping[str, bool]
    metadata: Mapping[str, Any]

    def __post_init__(self) -> None:
        validate_adapter(self)

    def supports(self, capability: str) -> bool:
        return bool(self.capabilities.get(capability, False))

    def describe(self) -> dict:
        return {
            "id": self.id,
            "version": self.version,
            "family": self.family,
            "capabilities": dict(sorted(self.capabilities.items())),
            "metadata": dict(sorted(self.metadata.items())),
        }


__all__ = ["Adapter", "validate_adapter"]
