"""Sidecar and EFI contracts for optional process bridges."""

from .contract import (
    SRV_CONTRACT_VERSION,
    EfiFunction,
    EfiRegistry,
    SrvError,
    SrvFunction,
    SrvRegistry,
)
from .efi import builtin_registry

__all__ = [
    "SRV_CONTRACT_VERSION",
    "EfiFunction",
    "EfiRegistry",
    "SrvError",
    "SrvFunction",
    "SrvRegistry",
    "builtin_registry",
]
