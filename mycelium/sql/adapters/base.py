"""Adapter contract shared by SQL dialects.

An adapter owns SQL semantics for one dialect. It does not own a socket,
credentials, a database path, or session state; those belong to a connector.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping

from ..dialect import Dialect


@dataclass(frozen=True)
class Adapter:
    """One SQL dialect's grammar and value semantics."""

    id: str
    version: int
    dialect: Dialect
    capabilities: Mapping[str, bool] = field(default_factory=dict)

    def supports(self, capability: str) -> bool:
        return bool(self.capabilities.get(capability, False))

    def describe(self) -> dict:
        return {
            "id": self.id,
            "version": self.version,
            "dialect": self.dialect.name,
            "capabilities": dict(sorted(self.capabilities.items())),
        }


def adapter_for(value: str | Dialect | Adapter | None) -> Adapter:
    """Resolve an adapter by id, alias, dialect, or adapter object."""
    from . import get_adapter

    return get_adapter(value)
