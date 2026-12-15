"""SQL connector data objects layered over the generic connector contract."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping


@dataclass(frozen=True)
class SchemaBinding:
    """Map one SQL table onto a Mycelium database, collection, key, and vector."""

    database: str
    table: str
    collection: str = "default"
    key: str = "id"
    vector: str = "embedding"
    payload: Mapping[str, str] = field(default_factory=dict)

    def describe(self) -> dict:
        return {
            "kind": "sql.table",
            "target": f"{self.database}#{self.table}",
            "database": self.database,
            "table": self.table,
            "collection": self.collection,
            "key": self.key,
            "vector": self.vector,
            "payload": dict(sorted(self.payload.items())),
        }
