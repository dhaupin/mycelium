"""Generic adapter contract for engine surfaces.

An adapter owns semantics for one family and name, such as SQL grammar for
PostgreSQL or an HTTP payload codec. It does not own a socket, credentials, a
database path, or session state; those belong to a connector.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping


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
