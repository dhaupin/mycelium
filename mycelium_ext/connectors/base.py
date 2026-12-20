"""Generic connector contract: principal, binding, session, and protocol."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Mapping

from ..validation import json_safe

_ID = re.compile(r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)+$")
_FAMILY = re.compile(r"^[a-z][a-z0-9_-]*$")


def validate_connector_spec(spec: "ConnectorSpec") -> None:
    """Reject a connector manifest that cannot be safely registered or served."""
    if not isinstance(spec, ConnectorSpec):
        raise TypeError("spec must be a ConnectorSpec")
    if not isinstance(spec.id, str) or not _ID.fullmatch(spec.id):
        raise ValueError(f"invalid connector id: {spec.id!r}")
    if not isinstance(spec.family, str) or not _FAMILY.fullmatch(spec.family):
        raise ValueError(f"invalid connector family: {spec.family!r}")
    if spec.id.split(".", 1)[0] != spec.family:
        raise ValueError(
            f"connector id {spec.id!r} must start with family {spec.family!r}"
        )
    if (
        isinstance(spec.version, bool)
        or not isinstance(spec.version, int)
        or spec.version < 1
    ):
        raise ValueError("connector version must be an integer >= 1")
    if not isinstance(spec.transport, str) or not _FAMILY.fullmatch(spec.transport):
        raise ValueError(f"invalid connector transport: {spec.transport!r}")
    if spec.default_port is not None and (
        isinstance(spec.default_port, bool)
        or not isinstance(spec.default_port, int)
        or not 1 <= spec.default_port <= 65535
    ):
        raise ValueError("connector default_port must be null or 1..65535")
    if spec.default_adapter is not None and (
        not isinstance(spec.default_adapter, str)
        or not _ID.fullmatch(spec.default_adapter)
    ):
        raise ValueError("connector default_adapter must be null or a namespaced id")
    if not isinstance(spec.description, str) or not spec.description.strip():
        raise ValueError("connector description must be a non-empty string")
    supported = spec.supported_adapters
    if supported is not None:
        if not isinstance(supported, tuple) or any(
            not isinstance(item, str) or not _ID.fullmatch(item)
            for item in supported
        ):
            raise ValueError(
                "connector supported_adapters must be null or a tuple of namespaced ids"
            )
        if len(set(supported)) != len(supported):
            raise ValueError("connector supported_adapters must not contain duplicates")
        if spec.default_adapter is not None and spec.default_adapter not in supported:
            raise ValueError(
                "connector default_adapter must be listed in supported_adapters"
            )
    capabilities = spec.capabilities
    if not isinstance(capabilities, Mapping):
        raise ValueError("connector capabilities must be a mapping")
    for key, value in capabilities.items():
        if not isinstance(key, str) or not isinstance(value, bool):
            raise ValueError("connector capabilities must map strings to booleans")
    json_safe(capabilities, "connector.capabilities")


def validate_connector(connector: "Connector") -> None:
    if not isinstance(connector, Connector):
        raise TypeError("connector must be a Connector")
    spec = getattr(connector, "spec", None)
    if not isinstance(spec, ConnectorSpec):
        raise TypeError(f"{type(connector).__name__} must define a ConnectorSpec")
    validate_connector_spec(spec)
    if not callable(getattr(connector, "create_server", None)):
        raise TypeError(f"{type(connector).__name__} must define create_server")


@dataclass(frozen=True)
class Principal:
    """The authenticated caller a connector binds to a session."""

    id: str
    roles: tuple[str, ...] = ("admin",)
    auth: str = "trust"

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not self.id.strip():
            raise ValueError("principal id must be a non-empty string")
        if not isinstance(self.roles, tuple) or any(
            not isinstance(role, str) or not role for role in self.roles
        ):
            raise ValueError("principal roles must be a tuple of strings")
        if not isinstance(self.auth, str) or not self.auth.strip():
            raise ValueError("principal auth must be a non-empty string")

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

    def __post_init__(self) -> None:
        if not isinstance(self.kind, str) or not self.kind.strip():
            raise ValueError("binding kind must be a non-empty string")
        if not isinstance(self.target, str) or not self.target.strip():
            raise ValueError("binding target must be a non-empty string")
        if not isinstance(self.options, Mapping):
            raise ValueError("binding options must be a mapping")
        json_safe(self.options, "binding.options")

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
    supported_adapters: tuple[str, ...] | None = None
    capabilities: Mapping[str, bool] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if isinstance(self.supported_adapters, list):
            object.__setattr__(self, "supported_adapters", tuple(self.supported_adapters))
        if isinstance(self.capabilities, Mapping) and not isinstance(
            self.capabilities, dict
        ):
            object.__setattr__(self, "capabilities", dict(self.capabilities))
        validate_connector_spec(self)

    def describe(self) -> dict:
        payload = {
            "id": self.id,
            "version": self.version,
            "family": self.family,
            "transport": self.transport,
            "default_port": self.default_port,
            "default_adapter": self.default_adapter,
            "description": self.description,
        }
        # Keep legacy manifests byte-compatible when the optional fields are
        # not declared; emit them only for connectors that use them.
        if self.supported_adapters is not None:
            payload["supported_adapters"] = list(self.supported_adapters)
        if self.capabilities:
            payload["capabilities"] = dict(sorted(self.capabilities.items()))
        return payload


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

    @property
    def supported_adapters(self) -> tuple[str, ...] | None:
        return self.spec.supported_adapters

    @property
    def capabilities(self) -> Mapping[str, bool]:
        return self.spec.capabilities

    def supports(self, capability: str) -> bool:
        return bool(self.spec.capabilities.get(capability, False))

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


__all__ = [
    "Binding",
    "Connector",
    "ConnectorSpec",
    "Principal",
    "Session",
    "validate_connector",
    "validate_connector_spec",
]
