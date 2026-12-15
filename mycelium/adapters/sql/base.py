"""SQL adapter contract layered over the generic engine adapter."""

from __future__ import annotations

from dataclasses import dataclass

from ...sql.dialect import Dialect
from ..base import Adapter


@dataclass(frozen=True)
class SqlAdapter(Adapter):
    """An adapter that owns one SQL grammar and value-semantics dialect."""

    dialect: Dialect

    def describe(self) -> dict:
        described = super().describe()
        described["dialect"] = self.dialect.name
        return described
