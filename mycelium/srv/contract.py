"""Typed sidecar function contract shared by Python, Julia, and future runtimes."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

SRV_CONTRACT_VERSION = 1
_RESERVED = frozenset({"eval", "exec", "system", "run", "include", "require"})
_NAME = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")


class SrvError(Exception):
    """A typed sidecar error with a stable code and HTTP status."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


@dataclass(frozen=True)
class SrvFunction:
    name: str
    description: str
    handler: Callable[[Mapping[str, Any]], Any]
    input_schema: Mapping[str, Any] = field(default_factory=dict)
    output_schema: Mapping[str, Any] = field(default_factory=dict)

    def manifest(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": dict(self.input_schema),
            "output_schema": dict(self.output_schema),
        }


class SrvRegistry:
    """A closed set of named, typed functions. It never evaluates source text."""

    def __init__(self, functions=()):
        self._functions: dict[str, SrvFunction] = {}
        for function in functions:
            self.register(function)

    def register(self, function: SrvFunction, *, replace: bool = False) -> None:
        if not isinstance(function, SrvFunction):
            raise TypeError("function must be an SrvFunction")
        name = function.name
        if not _NAME.fullmatch(name):
            raise ValueError(f"invalid srv function name: {name!r}")
        if name in _RESERVED:
            raise ValueError(f"reserved srv function name: {name!r}")
        if name in self._functions and not replace:
            raise ValueError(f"srv function already registered: {name!r}")
        self._functions[name] = function

    def get(self, name: str) -> SrvFunction:
        if name in _RESERVED:
            raise SrvError("EFI_FORBIDDEN", f"function is not callable: {name}", 403)
        function = self._functions.get(name)
        if function is None:
            raise SrvError("EFI_NOT_FOUND", f"unknown function: {name}", 404)
        return function

    def call(self, name: str, args: Mapping[str, Any] | None = None) -> Any:
        if args is None:
            args = {}
        if not isinstance(args, Mapping):
            raise SrvError("EFI_BAD_ARGUMENT", "args must be an object", 400)
        function = self.get(name)
        try:
            return function.handler(args)
        except SrvError:
            raise
        except (KeyError, TypeError, ValueError) as error:
            raise SrvError("EFI_BAD_ARGUMENT", str(error), 400) from error

    def manifest(self) -> list[dict]:
        return [
            self._functions[name].manifest()
            for name in sorted(self._functions)
        ]

    def names(self) -> list[str]:
        return sorted(self._functions)


EfiRegistry = SrvRegistry
EfiFunction = SrvFunction
