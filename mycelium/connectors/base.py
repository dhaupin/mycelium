"""Generic connector contract: principal, binding, session, and protocol."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping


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
class Binding:
    """A generic mapping from a connector surface to an engine target."""

    kind: str
    target: str
    options: Mapping[str, Any] = field(default_factory=dict)

    def describe(self) -> dict:
        return {
            "kind": self.kind,
            "target": self.target,
            "options": dict(sorted(self.options.items())),
        }


@dataclass
class Session:
    """Per-connection state owned by a connector, not by an adapter."""

    connector: str
    adapter: str
    principal: Principal
    binding: object
    transaction: object | None = None
    prepared: dict[str, object] = field(default_factory=dict)

    def describe(self) -> dict:
        binding = self.binding
        if hasattr(binding, "describe"):
            binding = binding.describe()
        return {
            "connector": self.connector,
            "adapter": self.adapter,
            "principal": {
                "id": self.principal.id,
                "roles": list(self.principal.roles),
                "auth": self.principal.auth,
            },
            "binding": binding,
            "in_transaction": self.transaction is not None,
            "prepared": sorted(self.prepared),
        }


@dataclass(frozen=True)
class ConnectorSpec:
    id: str
    version: int
    family: str
    transport: str
    default_port: int | None
    default_adapter: str | None
    description: str

    def describe(self) -> dict:
        return {
            "id": self.id,
            "version": self.version,
            "family": self.family,
            "transport": self.transport,
            "default_port": self.default_port,
            "default_adapter": self.default_adapter,
            "description": self.description,
        }


class Connector:
    """Base class for a registered engine connector."""

    spec: ConnectorSpec

    @property
    def id(self) -> str:
        return self.spec.id

    @property
    def family(self) -> str:
        return self.spec.family

    @property
    def default_adapter(self) -> str | None:
        return self.spec.default_adapter

    @property
    def default_port(self) -> int | None:
        return self.spec.default_port

    def describe(self) -> dict:
        return self.spec.describe()

    def create_server(self, engine, host: str = "127.0.0.1", port: int = 0, **options):
        raise NotImplementedError(f"{self.id} does not create a server")

    def session(
        self,
        principal: Principal,
        binding: object,
        adapter: str | None = None,
    ) -> Session:
        return Session(
            self.id,
            adapter or self.default_adapter or "",
            principal,
            binding,
        )
