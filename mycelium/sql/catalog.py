"""SQL catalog over a Mycelium collection.

The catalog is intentionally small: each table maps to one collection, the key
column maps to the Mycelium key, the vector column maps to the stored vector,
and every other column is a payload field. A table may carry a separate
database handle, which lets a join read another collection. The first slice
infers the schema from a sample of rows; `CREATE TABLE` is not supported yet.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..db import MyceliumDB
from .types import (
    TYPE_BYVAL,
    TYPE_CATEGORY,
    TYPE_NAMES,
    TYPE_SIZES,
    type_oid,
)

PUBLIC_NAMESPACE_OID = 2200
TABLE_OID_BASE = 16384
OWNER_OID = 10


@dataclass(frozen=True)
class Column:
    name: str
    data_type: str
    nullable: bool = True


@dataclass
class Table:
    name: str
    key: str
    vector: str
    dim: int
    columns: list[Column]
    metric: str = "l2"
    db: object | None = field(default=None, repr=False, compare=False)

    def column(self, name: str) -> Column:
        lowered = name.lower()
        for column in self.columns:
            if column.name.lower() == lowered:
                return column
        raise KeyError(name)

    def has_column(self, name: str) -> bool:
        try:
            self.column(name)
        except KeyError:
            return False
        return True


def _sql_type(value) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "bigint"
    if isinstance(value, float):
        return "double precision"
    if isinstance(value, (dict, list)):
        return "json"
    if value is None:
        return "text"
    return "text"


def _merge_type(left: str, right: str) -> str:
    if left == right:
        return left
    if {left, right} <= {"bigint", "double precision"}:
        return "double precision"
    return "text"


def _infer_columns(rows: list[dict], key: str, vector: str) -> list[Column]:
    order: list[str] = []
    types: dict[str, str] = {}
    nullable: dict[str, bool] = {}
    reserved = {key.lower(), vector.lower()}
    for row in rows:
        for name, value in row.items():
            if name.lower() in reserved:
                continue
            if name not in types:
                order.append(name)
                types[name] = _sql_type(value)
                nullable[name] = value is None
            else:
                types[name] = _merge_type(types[name], _sql_type(value))
            if value is None:
                nullable[name] = True
    columns = [Column(key, "text", False), Column(vector, "vector", False)]
    for name in order:
        columns.append(Column(name, types[name], nullable.get(name, True)))
    return columns


@dataclass
class Catalog:
    tables: dict[str, Table] = field(default_factory=dict)

    @classmethod
    def from_store(
        cls,
        db: MyceliumDB,
        table: str = "documents",
        key: str = "id",
        vector: str = "embedding",
        sample: int = 200,
    ) -> "Catalog":
        rows: list[dict] = []
        page = db.scan(limit=sample, include_vectors=False)
        for item in page.items:
            payload = item.payload if isinstance(item.payload, dict) else {}
            rows.append({**payload, key: item.key, vector: None})
        if not rows:
            rows = [{key: "id", vector: None}]
        columns = _infer_columns(rows, key, vector)
        catalog = cls()
        catalog.add(Table(table, key, vector, db.dim, columns))
        return catalog

    def add(self, table: Table) -> None:
        self.tables[table.name.lower()] = table

    def table(self, name: str) -> Table:
        key = name.lower().split(".")[-1]
        if key not in self.tables:
            raise KeyError(name)
        return self.tables[key]

    def information_schema_tables(self) -> tuple[list[str], list[tuple]]:
        columns = ["table_schema", "table_name", "table_type"]
        rows = [
            ("public", table.name, "BASE TABLE")
            for table in self._ordered_tables()
        ]
        return columns, rows

    def information_schema_columns(self) -> tuple[list[str], list[tuple]]:
        columns = [
            "table_schema",
            "table_name",
            "column_name",
            "ordinal_position",
            "data_type",
            "is_nullable",
        ]
        rows = []
        for table in self._ordered_tables():
            for position, column in enumerate(table.columns, start=1):
                rows.append(
                    (
                        "public",
                        table.name,
                        column.name,
                        position,
                        column.data_type,
                        "YES" if column.nullable else "NO",
                    )
                )
        return columns, rows

    def _ordered_tables(self) -> list[Table]:
        return sorted(self.tables.values(), key=lambda item: item.name)

    def table_oids(self) -> dict[str, int]:
        return {
            table.name: TABLE_OID_BASE + index
            for index, table in enumerate(self._ordered_tables())
        }

    def is_table_visible(self, oid) -> bool:
        return oid in self.table_oids().values()

    def pg_namespace(self) -> tuple[list[str], list[tuple]]:
        columns = ["oid", "nspname", "nspowner", "nspacl"]
        return columns, [(PUBLIC_NAMESPACE_OID, "public", OWNER_OID, None)]

    def pg_class(self) -> tuple[list[str], list[tuple]]:
        columns = [
            "oid",
            "relname",
            "relnamespace",
            "relkind",
            "relowner",
            "relnatts",
            "relhasindex",
            "relpersistence",
            "relrowsecurity",
        ]
        rows = []
        table_oids = self.table_oids()
        for table in self._ordered_tables():
            rows.append(
                (
                    table_oids[table.name],
                    table.name,
                    PUBLIC_NAMESPACE_OID,
                    "r",
                    OWNER_OID,
                    len(table.columns),
                    False,
                    "p",
                    False,
                )
            )
        return columns, rows

    def pg_attribute(self) -> tuple[list[str], list[tuple]]:
        columns = [
            "attrelid",
            "attname",
            "atttypid",
            "attnum",
            "attnotnull",
            "attisdropped",
            "attlen",
            "atttypmod",
        ]
        rows = []
        table_oids = self.table_oids()
        for table in self._ordered_tables():
            for position, column in enumerate(table.columns, start=1):
                oid = type_oid(column.data_type)
                rows.append(
                    (
                        table_oids[table.name],
                        column.name,
                        oid,
                        position,
                        not column.nullable,
                        False,
                        TYPE_SIZES.get(oid, -1),
                        -1,
                    )
                )
        return columns, rows

    def pg_type(self) -> tuple[list[str], list[tuple]]:
        columns = [
            "oid",
            "typname",
            "typnamespace",
            "typlen",
            "typbyval",
            "typtype",
            "typcategory",
            "typisdefined",
        ]
        rows = [
            (
                oid,
                TYPE_NAMES[oid],
                PUBLIC_NAMESPACE_OID,
                TYPE_SIZES[oid],
                TYPE_BYVAL[oid],
                "b",
                TYPE_CATEGORY[oid],
                True,
            )
            for oid in sorted(TYPE_NAMES)
        ]
        return columns, rows

    def pg_tables(self) -> tuple[list[str], list[tuple]]:
        columns = [
            "schemaname",
            "tablename",
            "tableowner",
            "tablespace",
            "hasindexes",
            "hasrules",
            "hastriggers",
            "rowsecurity",
        ]
        rows = [
            ("public", table.name, "mycelium", None, False, False, False, False)
            for table in self._ordered_tables()
        ]
        return columns, rows
