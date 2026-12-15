"""Connector contract: protocol, principal, schema binding, and session."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping


@dataclass(frozen=True)
class Principal:
    """The authenticated caller a connector binds to a session."""

    id: str
    roles: tuple[str, ...] = ("admin",)
    auth: str = "trust"

    def allows(self, role: str) -> bool:
        rank = {"read": 1, "write": 2, "admin": 3}
        if role not in rank:
            raise ValueError(f"unknown role: {role!r}")
        return any(rank.get(item, 0) >= rank[role] for item in self.roles)


@dataclass(frozen=True)
class SchemaBinding:
    """How a connector maps one database surface onto the engine catalog."""

    database: str
    table: str
    collection: str = "default"
    key: str = "id"
    vector: str = "embedding"
    payload: Mapping[str, str] = field(default_factory=dict)


@dataclass
class Session:
    """Per-connection state owned by a connector, not by an adapter."""

    connector: str
    adapter: str
    principal: Principal
    binding: SchemaBinding
    transaction: object | None = None
    prepared: dict[str, object] = field(default_factory=dict)

    def describe(self) -> dict:
        return {
            "connector": self.connector,
            "adapter": self.adapter,
            "principal": {
                "id": self.principal.id,
                "roles": list(self.principal.roles),
                "auth": self.principal.auth,
            },
            "binding": {
                "database": self.binding.database,
                "table": self.binding.table,
                "collection": self.binding.collection,
                "key": self.binding.key,
                "vector": self.binding.vector,
                "payload": dict(sorted(self.binding.payload.items())),
            },
            "in_transaction": self.transaction is not None,
            "prepared": sorted(self.prepared),
        }


@dataclass(frozen=True)
class ConnectorSpec:
    id: str
    version: int
    default_adapter: str
    transport: str
    default_port: int
    description: str

    def describe(self) -> dict:
        return {
            "id": self.id,
            "version": self.version,
            "default_adapter": self.default_adapter,
            "transport": self.transport,
            "default_port": self.default_port,
            "description": self.description,
        }
