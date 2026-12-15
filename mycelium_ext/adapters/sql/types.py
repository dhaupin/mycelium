"""Shared PostgreSQL type OIDs for the SQL wire and catalog surfaces."""

from __future__ import annotations

OID_BOOL = 16
OID_INT8 = 20
OID_INT4 = 23
OID_TEXT = 25
OID_JSON = 114
OID_FLOAT8 = 701

TYPE_SIZES = {
    OID_BOOL: 1,
    OID_INT8: 8,
    OID_INT4: 4,
    OID_TEXT: -1,
    OID_JSON: -1,
    OID_FLOAT8: 8,
}

TYPE_NAMES = {
    OID_BOOL: "bool",
    OID_INT8: "int8",
    OID_INT4: "int4",
    OID_TEXT: "text",
    OID_JSON: "json",
    OID_FLOAT8: "float8",
}

TYPE_BYVAL = {
    OID_BOOL: True,
    OID_INT8: True,
    OID_INT4: True,
    OID_TEXT: False,
    OID_JSON: False,
    OID_FLOAT8: True,
}

TYPE_CATEGORY = {
    OID_BOOL: "B",
    OID_INT8: "N",
    OID_INT4: "N",
    OID_TEXT: "S",
    OID_JSON: "U",
    OID_FLOAT8: "N",
}


def type_oid(data_type: str) -> int:
    lowered = data_type.lower()
    if lowered in ("boolean", "bool"):
        return OID_BOOL
    if lowered in ("bigint", "integer", "smallint"):
        return OID_INT8
    if lowered in ("double precision", "real", "numeric", "float"):
        return OID_FLOAT8
    if lowered == "json":
        return OID_JSON
    return OID_TEXT


def type_name(oid: int) -> str:
    return TYPE_NAMES.get(oid, "text")
