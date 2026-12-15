"""SQL errors shared by the adapter, parser, planner, and executor."""

from __future__ import annotations


class SQLError(ValueError):
    def __init__(self, message: str, code: str = "42000"):
        super().__init__(message)
        self.code = code


__all__ = ["SQLError"]
