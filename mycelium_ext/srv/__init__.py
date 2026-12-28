"""Sidecar and EFI contracts for optional process bridges."""

from .contract import (
    EFI_BAD_ARGUMENT,
    EFI_BAD_OUTPUT,
    EFI_BAD_SCHEMA,
    EFI_FORBIDDEN,
    EFI_NOT_FOUND,
    SRV_CONTRACT_VERSION,
    SRV_ERROR_STATUS,
    EfiFunction,
    EfiRegistry,
    SrvError,
    SrvFunction,
    SrvRegistry,
    validate_srv_function,
)
from .efi import builtin_registry

__all__ = [
    "EFI_BAD_ARGUMENT",
    "EFI_BAD_OUTPUT",
    "EFI_BAD_SCHEMA",
    "EFI_FORBIDDEN",
    "EFI_NOT_FOUND",
    "SRV_CONTRACT_VERSION",
    "SRV_ERROR_STATUS",
    "EfiFunction",
    "EfiRegistry",
    "SrvError",
    "SrvFunction",
    "SrvRegistry",
    "builtin_registry",
    "validate_srv_function",
]
