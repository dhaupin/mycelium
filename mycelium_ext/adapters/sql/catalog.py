"""SQL catalog over a Mycelium collection.

Each table maps to a key namespace inside one collection: the key column maps
to the Mycelium key, the vector column maps to the stored vector, and every
other column is a payload field. A table may carry a separate database handle,
which lets a join read another collection.

When no declared schema exists, the catalog infers it from a sample of rows.
SQL `CREATE TABLE` records the declared schema in ``<database>.schema.json`` so
an empty table survives a reopen. Schema version 3 stores multiple tables, each
with its own key prefix; composite primary keys add structured key columns.
Versions 1 and 2 still load. Views and triggers persist in the same schema
file, and ``information_schema_tables`` reports views.
"""

from __future__ import annotations

import json
import os
from collections.abc import MutableMapping
from dataclasses import dataclass, field
from pathlib import Path

from mycelium.db import MyceliumDB
from .parser import TemporalDefault
from .types import (
    TYPE_BYVAL,
    TYPE_CATEGORY,
    TYPE_NAMES,
    TYPE_SIZES,
    type_oid,
)

PRAGMA_DEFAULTS = {
    "application_id": 0,
    "foreign_keys": 0,
    "journal_mode": "wal",
    "synchronous": 2,
    "user_version": 0,
}
PERSISTED_PRAGMAS = frozenset(("application_id", "journal_mode", "user_version"))
SCHEMA_VERSION = 3
JOURNAL_MODES = frozenset(("delete", "truncate", "persist", "memory", "wal", "off"))


def valid_pragma_value(name: str, value: object) -> bool:
    if name in ("user_version", "application_id"):
        return (
            isinstance(value, int)
            and not isinstance(value, bool)
            and -(2**31) <= value < 2**31
        )
    if name == "journal_mode":
        return isinstance(value, str) and value in JOURNAL_MODES
    if name == "synchronous":
        return (
            isinstance(value, int)
            and not isinstance(value, bool)
            and 0 <= value <= 3
        )
    if name == "foreign_keys":
        return (
            isinstance(value, int)
            and not isinstance(value, bool)
            and value in (0, 1)
        )
    return False


PUBLIC_NAMESPACE_OID = 2200
TABLE_OID_BASE = 16384
INDEX_OID_BASE = 20000
CONSTRAINT_OID_BASE = 21000
OWNER_OID = 10
BTREE_AM_OID = 403
HASH_AM_OID = 405


def _encode_default(default: object) -> object:
    """A temporal default is stored as its canonical name, so a reopen re-arms it."""
    if isinstance(default, TemporalDefault):
        return {"temporal": default.name}
    return default


def _decode_default(value: object) -> object:
    if isinstance(value, dict) and set(value) == {"temporal"}:
        name = value["temporal"]
        if isinstance(name, str):
            return TemporalDefault(name)
    return value


@dataclass(frozen=True)
class Column:
    name: str
    data_type: str
    nullable: bool = True
    declared_type: str | None = None
    default: object = None
    has_default: bool = False


@dataclass(frozen=True)
class Index:
    name: str
    columns: tuple[str, ...]
    unique: bool = False
    method: str = "btree"


@dataclass(frozen=True)
class ForeignKey:
    name: str | None
    columns: tuple[str, ...]
    parent: str
    parent_columns: tuple[str, ...] = ()
    on_delete: str = "NO ACTION"
    on_update: str = "NO ACTION"
    deferrable: bool = False
    initially: str = "IMMEDIATE"


@dataclass
class View:
    name: str
    sql: str
    query: object | None = field(default=None, repr=False, compare=False)
    temporary: bool = False


@dataclass
class Trigger:
    name: str
    table: str
    timing: str
    event: str
    sql: str
    statement: object | None = field(default=None, repr=False, compare=False)
    temporary: bool = False


@dataclass
class Table:
    name: str
    key: str
    vector: str | None
    dim: int
    columns: list[Column]
    metric: str = "l2"
    db: object | None = field(default=None, repr=False, compare=False)
    declared: bool = False
    indexes: list[Index] = field(default_factory=list)
    foreign_keys: list[ForeignKey] = field(default_factory=list)
    without_rowid: bool = False
    autoincrement: bool = False
    prefix: str = ""
    key_columns: tuple[str, ...] = ()
    # A temporary table lives for the life of the session that created it and
    # is never written to the schema file.
    temporary: bool = False

    def primary_key(self) -> tuple[str, ...]:
        return tuple(self.key_columns) if self.key_columns else (self.key,)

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
    reserved = {key.lower()}
    if vector is not None:
        reserved.add(vector.lower())
    for row in rows:
        for name, value in row.items():
            if name.lower() in reserved:
                continue
            if name not in nullable:
                order.append(name)
                nullable[name] = value is None
                if value is not None:
                    types[name] = _sql_type(value)
            elif value is not None:
                types[name] = _merge_type(
                    types.get(name, _sql_type(value)), _sql_type(value)
                )
            if value is None:
                nullable[name] = True
    columns = [Column(key, "text", False)]
    if vector is not None:
        columns.append(Column(vector, "vector", False))
    for name in order:
        columns.append(Column(name, types.get(name, "text"), nullable.get(name, True)))
    return columns


@dataclass
class AttachedDatabase:
    schema: str
    path: Path
    db: MyceliumDB
    catalog: "Catalog"
    owned: bool = True

    def close(self) -> None:
        if self.owned:
            self.db.close()


def _is_temporary(item) -> bool:
    return bool(getattr(item, "temporary", False))


class _LayeredObjects(MutableMapping):
    """Session view of catalog objects: temporary ones stay local.

    Permanent tables, views, and triggers live in one shared dictionary so
    DDL on one connection is visible to the others. Temporary objects belong
    to one session only; a session never sees another session's temporary
    objects, and a temporary entry shadows a shared entry under the same key
    without changing the shared dictionary.
    """

    __slots__ = ("_shared", "_local")

    def __init__(self, shared):
        self._shared = shared
        self._local = {}

    def __getitem__(self, key):
        if key in self._local:
            return self._local[key]
        value = self._shared[key]
        if _is_temporary(value):
            raise KeyError(key)
        return value

    def __setitem__(self, key, value):
        if _is_temporary(value):
            self._local[key] = value
        else:
            self._local.pop(key, None)
            self._shared[key] = value

    def __delitem__(self, key):
        if key in self._local:
            del self._local[key]
            return
        value = self._shared[key]
        if _is_temporary(value):
            raise KeyError(key)
        del self._shared[key]

    def __contains__(self, key):
        if key in self._local:
            return True
        value = self._shared.get(key)
        return value is not None and not _is_temporary(value)

    def __iter__(self):
        seen = set()
        for key in self._local:
            seen.add(key)
            yield key
        for key, value in self._shared.items():
            if key not in seen and not _is_temporary(value):
                yield key

    def __len__(self):
        count = len(self._local)
        for key, value in self._shared.items():
            if key not in self._local and not _is_temporary(value):
                count += 1
        return count


@dataclass
class Catalog:
    tables: dict[str, Table] = field(default_factory=dict)
    views: dict[str, View] = field(default_factory=dict)
    triggers: dict[str, Trigger] = field(default_factory=dict)
    schema_path: Path | None = None
    pragma_path: Path | None = None
    pragmas: dict[str, object] = field(
        default_factory=lambda: {
            name: PRAGMA_DEFAULTS[name] for name in PERSISTED_PRAGMAS
        }
    )
    attached: dict[str, AttachedDatabase] = field(default_factory=dict)
    _session_root: "Catalog | None" = field(
        default=None, repr=False, compare=False
    )
    # Shared counter bumped by every DDL change, so a plan cache in another
    # session notices that the schema moved under it.
    _schema_box: list[int] = field(
        default_factory=lambda: [0], repr=False, compare=False
    )

    def schema_stamp(self) -> int:
        return self._schema_box[0]

    def bump_schema_stamp(self) -> int:
        self._schema_box[0] += 1
        return self._schema_box[0]

    def session(self) -> "Catalog":
        """Return a connection-local catalog sharing permanent objects.

        A temporary table, view, trigger, or attached database belongs to the
        session that created it. ``Engine`` takes a session view at creation,
        so ``fork()`` and a second engine over the same index get isolated
        temporary state while permanent DDL stays shared.
        """
        root = self._session_root if self._session_root is not None else self
        view = Catalog(
            tables=_LayeredObjects(root.tables),
            views=_LayeredObjects(root.views),
            triggers=_LayeredObjects(root.triggers),
            schema_path=root.schema_path,
            pragma_path=root.pragma_path,
            pragmas=root.pragmas,
            attached={},
            _session_root=root,
            _schema_box=root._schema_box,
        )
        return view

    @classmethod
    def from_store(
        cls,
        db: MyceliumDB,
        table: str = "documents",
        key: str = "id",
        vector: str | None = "embedding",
        sample: int = 200,
        schema_path: str | Path | None = None,
    ) -> "Catalog":
        rows: list[dict] = []
        reader = getattr(db, "_scan_ref_page", None)
        if reader is not None:
            page = reader(limit=sample, include_vectors=False)
        else:
            page = db.scan(limit=sample, include_vectors=False)
        for item in page.items:
            payload = item.payload if isinstance(item.payload, dict) else {}
            row = {**payload, key: item.key}
            if vector is not None:
                row[vector] = None
            rows.append(row)
        if not rows:
            rows = [{key: "id"} | ({vector: None} if vector is not None else {})]
        columns = _infer_columns(rows, key, vector)
        path = Path(schema_path) if schema_path is not None else Path(
            f"{db.path}.schema.json"
        )
        catalog = cls(
            schema_path=path,
            pragma_path=Path(f"{db.path}.pragma.json"),
        )
        catalog.add(Table(table, key, vector, db.dim, columns))
        if path.is_file():
            catalog._load_schema(table)
        for item in catalog.tables.values():
            if item.db is None and item.dim != db.dim:
                raise ValueError("SQL schema dimension does not match the database")
        catalog._load_pragmas()
        return catalog

    def add(self, table: Table) -> None:
        self.tables[table.name.lower()] = table

    def add_attached(
        self,
        schema: str,
        path: Path,
        db: MyceliumDB,
        catalog: "Catalog",
        *,
        owned: bool = True,
    ) -> AttachedDatabase:
        key = schema.lower()
        if key in ("main", "temp", "local", "public") or key.startswith(
            "sqlite_"
        ):
            raise ValueError(f"reserved schema name: {schema}")
        if key in self.attached:
            raise ValueError(f"database {schema} is already in use")
        if len(self.attached) >= 10:
            raise ValueError("too many attached databases")
        attached = AttachedDatabase(key, path, db, catalog, owned)
        self.attached[key] = attached
        return attached

    def detach(self, schema: str) -> AttachedDatabase:
        key = schema.lower()
        if key not in self.attached:
            raise KeyError(schema)
        return self.attached.pop(key)

    def close_attached(self) -> None:
        error = None
        for attached in list(self.attached.values()):
            try:
                attached.close()
            except Exception as exc:
                error = error or exc
            finally:
                self.attached.pop(attached.schema, None)
        if error is not None:
            raise error

    def _catalog_for(self, name: str) -> tuple["Catalog", str]:
        if "." in name:
            schema, bare = name.lower().rsplit(".", 1)
            if schema in ("main", "public"):
                return self, bare
            attached = self.attached.get(schema)
            if attached is None:
                raise KeyError(name)
            return attached.catalog, bare
        return self, name.lower()

    def add_view(self, view: View) -> None:
        self.views[view.name.lower()] = view

    def view(self, name: str) -> View:
        catalog, key = self._catalog_for(name)
        if key not in catalog.views:
            raise KeyError(name)
        return catalog.views[key]

    def has_view(self, name: str) -> bool:
        try:
            catalog, key = self._catalog_for(name)
        except KeyError:
            return False
        return key in catalog.views

    def remove_view(self, name: str) -> None:
        self.views.pop(name.lower().split(".")[-1], None)
        self.save_schema()

    def add_trigger(self, trigger: Trigger) -> None:
        self.triggers[trigger.name.lower()] = trigger

    def trigger(self, name: str) -> Trigger:
        key = name.lower().split(".")[-1]
        if key not in self.triggers:
            raise KeyError(name)
        return self.triggers[key]

    def has_trigger(self, name: str) -> bool:
        return name.lower().split(".")[-1] in self.triggers

    def remove_trigger(self, name: str) -> None:
        self.triggers.pop(name.lower().split(".")[-1], None)
        self.save_schema()

    def triggers_for(self, table: str) -> list[Trigger]:
        key = table.lower().split(".")[-1]
        return [
            trigger
            for trigger in self.triggers.values()
            if trigger.table.lower().split(".")[-1] == key
        ]

    def remove_triggers_for(self, table: str) -> None:
        key = table.lower().split(".")[-1]
        for name, trigger in list(self.triggers.items()):
            if trigger.table.lower().split(".")[-1] == key:
                del self.triggers[name]

    def remove(self, name: str) -> None:
        self.tables.pop(name.lower().split(".")[-1], None)
        self.save_schema()

    def pragma(self, name: str, default=None):
        return self.pragmas.get(name, default)

    def set_pragma(self, name: str, value: object) -> None:
        if name not in PERSISTED_PRAGMAS:
            raise ValueError(f"PRAGMA {name} is connection-local")
        self.pragmas[name] = value
        self.save_pragmas()

    def save_pragmas(self) -> None:
        if self.pragma_path is None:
            return
        persisted = {
            name: value
            for name, value in self.pragmas.items()
            if name in PERSISTED_PRAGMAS
        }
        self._write_json(
            self.pragma_path,
            {
                "version": 2,
                "pragmas": dict(sorted(persisted.items())),
            },
        )

    def _load_pragmas(self) -> None:
        if self.pragma_path is None or not self.pragma_path.is_file():
            return
        try:
            data = json.loads(self.pragma_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError(
                f"cannot read SQL pragmas {self.pragma_path}: {error}"
            ) from None
        version = data.get("version") if isinstance(data, dict) else None
        if version not in (1, 2):
            raise ValueError(
                f"cannot read SQL pragmas {self.pragma_path}: bad version"
            )
        stored = data.get("pragmas")
        if not isinstance(stored, dict):
            raise ValueError(
                f"cannot read SQL pragmas {self.pragma_path}: bad pragmas"
            )
        for name, value in stored.items():
            if name not in PERSISTED_PRAGMAS:
                continue
            if version == 1 and name == "journal_mode" and value == "memory":
                # Version 1 used "memory" as a placeholder default. It was
                # never a real journal mode; migrate it to the native WAL mode.
                value = "wal"
            if not valid_pragma_value(name, value):
                raise ValueError(
                    f"cannot read SQL pragmas {self.pragma_path}: bad {name}"
                )
            self.pragmas[name] = value

    def save_schema(self) -> None:
        if self.schema_path is None:
            return
        views = [
            {"name": view.name, "sql": view.sql}
            for view in sorted(self.views.values(), key=lambda item: item.name)
            if not view.temporary
        ]
        triggers = [
            {
                "name": trigger.name,
                "table": trigger.table,
                "timing": trigger.timing,
                "event": trigger.event,
                "sql": trigger.sql,
            }
            for trigger in sorted(self.triggers.values(), key=lambda item: item.name)
            if not trigger.temporary
        ]
        tables = [
            table for table in self.tables.values() if not table.temporary
        ]
        if not tables:
            self._write_schema(
                {
                    "version": SCHEMA_VERSION,
                    "dropped": True,
                    "views": views,
                    "triggers": triggers,
                }
            )
            return
        self._write_schema(
            {
                "version": SCHEMA_VERSION,
                "tables": [
                    self._table_spec(table)
                    for table in sorted(tables, key=lambda item: item.name)
                ],
                "views": views,
                "triggers": triggers,
            }
        )

    @staticmethod
    def _table_spec(table: Table) -> dict:
        return {
            "name": table.name,
            "prefix": table.prefix,
            "key": table.key,
            "key_columns": list(table.primary_key()),
            "vector": table.vector,
            "dim": table.dim,
            "columns": [
                {
                    "name": column.name,
                    "data_type": column.data_type,
                    "nullable": column.nullable,
                    "declared_type": column.declared_type,
                    "default": _encode_default(column.default),
                    "has_default": column.has_default,
                }
                for column in table.columns
            ],
            "indexes": [
                {
                    "name": index.name,
                    "columns": list(index.columns),
                    "unique": index.unique,
                    "method": index.method,
                }
                for index in table.indexes
            ],
            "foreign_keys": [
                {
                    "name": foreign_key.name,
                    "columns": list(foreign_key.columns),
                    "parent": foreign_key.parent,
                    "parent_columns": list(foreign_key.parent_columns),
                    "on_delete": foreign_key.on_delete,
                    "on_update": foreign_key.on_update,
                    "deferrable": foreign_key.deferrable,
                    "initially": foreign_key.initially,
                }
                for foreign_key in table.foreign_keys
            ],
            "without_rowid": table.without_rowid,
            "autoincrement": table.autoincrement,
        }

    def _write_schema(self, payload: dict) -> None:
        self._write_json(self.schema_path, payload)

    @staticmethod
    def _write_json(path: Path, payload: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
        temporary.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary, path)

    def _load_schema(self, table_name: str) -> None:
        try:
            data = json.loads(self.schema_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError(
                f"cannot read SQL schema {self.schema_path}: {error}"
            ) from None
        version = data.get("version") if isinstance(data, dict) else None
        if version not in (1, 2, SCHEMA_VERSION):
            raise ValueError(
                f"cannot read SQL schema {self.schema_path}: bad version"
            )
        if version == 1:
            if data.get("dropped") is True:
                self.tables.pop(table_name.lower(), None)
                self._load_views(data)
                self._load_triggers(data)
                return
            spec = dict(data)
            spec.setdefault("name", data.get("table"))
            spec.setdefault("prefix", "")
            table = self._table_from_spec(spec, fallback_name=table_name)
            if table.name.lower() != table_name.lower():
                if table_name.lower() != "documents":
                    raise ValueError(
                        f"cannot read SQL schema {self.schema_path}: table mismatch"
                    )
                self.tables.pop(table_name.lower(), None)
            self.add(table)
            self._load_views(data)
            self._load_triggers(data)
            return
        primary = [table for table in self.tables.values() if table.db is None]
        for table in primary:
            self.tables.pop(table.name.lower(), None)
        if data.get("dropped") is True:
            self._load_views(data)
            self._load_triggers(data)
            return
        specs = data.get("tables")
        if not isinstance(specs, list) or not specs:
            raise ValueError(
                f"cannot read SQL schema {self.schema_path}: bad tables"
            )
        prefixes = set()
        for spec in specs:
            if not isinstance(spec, dict):
                raise ValueError(
                    f"cannot read SQL schema {self.schema_path}: bad table"
                )
            table = self._table_from_spec(spec)
            key = table.name.lower()
            if key in self.tables:
                raise ValueError(
                    f"cannot read SQL schema {self.schema_path}: duplicate table"
                )
            if table.prefix in prefixes:
                raise ValueError(
                    f"cannot read SQL schema {self.schema_path}: duplicate prefix"
                )
            prefixes.add(table.prefix)
            self.add(table)
        self._load_views(data)
        self._load_triggers(data)

    def _table_from_spec(self, spec: dict, fallback_name: str | None = None) -> Table:
        name = spec.get("name", fallback_name)
        prefix = spec.get("prefix", "")
        key = spec.get("key")
        key_columns = spec.get(
            "key_columns", [key] if isinstance(key, str) else None
        )
        vector = spec.get("vector")
        dim = spec.get("dim")
        if (
            not isinstance(name, str)
            or not name
            or not isinstance(prefix, str)
            or not isinstance(key, str)
            or not key
            or not isinstance(key_columns, list)
            or not key_columns
            or not all(
                isinstance(column_name, str) and column_name
                for column_name in key_columns
            )
            or key_columns[0].lower() != key.lower()
            or (vector is not None and (not isinstance(vector, str) or not vector))
            or not isinstance(dim, int)
            or isinstance(dim, bool)
            or dim <= 0
        ):
            raise ValueError(
                f"cannot read SQL schema {self.schema_path}: bad table"
            )
        columns = []
        for column_spec in spec.get("columns", []):
            if not isinstance(column_spec, dict):
                raise ValueError(
                    f"cannot read SQL schema {self.schema_path}: bad column"
                )
            column_name = column_spec.get("name")
            data_type = column_spec.get("data_type")
            nullable = column_spec.get("nullable", True)
            declared_type = column_spec.get("declared_type")
            has_default = column_spec.get("has_default", False)
            default = _decode_default(column_spec.get("default"))
            if (
                not isinstance(column_name, str)
                or not column_name
                or not isinstance(data_type, str)
                or not data_type
                or not isinstance(nullable, bool)
                or not isinstance(has_default, bool)
                or (
                    declared_type is not None
                    and (not isinstance(declared_type, str) or not declared_type)
                )
            ):
                raise ValueError(
                    f"cannot read SQL schema {self.schema_path}: bad column"
                )
            columns.append(
                Column(
                    column_name,
                    data_type,
                    nullable,
                    declared_type,
                    default,
                    has_default,
                )
            )
        if not columns:
            raise ValueError(
                f"cannot read SQL schema {self.schema_path}: no columns"
            )
        indexes = []
        for index_spec in spec.get("indexes", []):
            if not isinstance(index_spec, dict):
                raise ValueError(
                    f"cannot read SQL schema {self.schema_path}: bad index"
                )
            index_name = index_spec.get("name")
            index_columns = index_spec.get("columns")
            unique = index_spec.get("unique", False)
            method = index_spec.get("method", "btree")
            if (
                not isinstance(index_name, str)
                or not index_name
                or not isinstance(index_columns, list)
                or not all(
                    isinstance(column_name, str) and column_name
                    for column_name in index_columns
                )
                or not isinstance(unique, bool)
                or not isinstance(method, str)
                or not method
            ):
                raise ValueError(
                    f"cannot read SQL schema {self.schema_path}: bad index"
                )
            indexes.append(
                Index(index_name, tuple(index_columns), unique, method)
            )
        foreign_keys = []
        for fk_spec in spec.get("foreign_keys", []):
            if not isinstance(fk_spec, dict):
                raise ValueError(
                    f"cannot read SQL schema {self.schema_path}: bad foreign key"
                )
            fk_name = fk_spec.get("name")
            fk_columns = fk_spec.get("columns")
            parent = fk_spec.get("parent")
            parent_columns = fk_spec.get("parent_columns", [])
            on_delete = fk_spec.get("on_delete", "NO ACTION")
            on_update = fk_spec.get("on_update", "NO ACTION")
            deferrable = fk_spec.get("deferrable", False)
            initially = fk_spec.get("initially", "IMMEDIATE")
            actions = (
                "NO ACTION",
                "RESTRICT",
                "CASCADE",
                "SET NULL",
                "SET DEFAULT",
            )
            if (
                (
                    fk_name is not None
                    and (not isinstance(fk_name, str) or not fk_name)
                )
                or not isinstance(fk_columns, list)
                or not fk_columns
                or not all(
                    isinstance(column_name, str) and column_name
                    for column_name in fk_columns
                )
                or not isinstance(parent, str)
                or not parent
                or not isinstance(parent_columns, list)
                or not all(
                    isinstance(column_name, str) and column_name
                    for column_name in parent_columns
                )
                or on_delete not in actions
                or on_update not in actions
                or not isinstance(deferrable, bool)
                or initially not in ("IMMEDIATE", "DEFERRED")
            ):
                raise ValueError(
                    f"cannot read SQL schema {self.schema_path}: bad foreign key"
                )
            foreign_keys.append(
                ForeignKey(
                    fk_name,
                    tuple(fk_columns),
                    parent,
                    tuple(parent_columns),
                    on_delete,
                    on_update,
                    deferrable,
                    initially,
                )
            )
        without_rowid = spec.get("without_rowid", False)
        autoincrement = spec.get("autoincrement", False)
        if not isinstance(without_rowid, bool) or not isinstance(autoincrement, bool):
            raise ValueError(
                f"cannot read SQL schema {self.schema_path}: bad table flags"
            )
        names = {column.name.lower(): column.name for column in columns}
        try:
            normalized_key_columns = tuple(
                names[column_name.lower()] for column_name in key_columns
            )
        except KeyError:
            raise ValueError(
                f"cannot read SQL schema {self.schema_path}: missing key column"
            ) from None
        if len(set(normalized_key_columns)) != len(normalized_key_columns):
            raise ValueError(
                f"cannot read SQL schema {self.schema_path}: duplicate key column"
            )
        table = Table(
            name,
            key,
            vector,
            dim,
            columns,
            declared=True,
            indexes=indexes,
            foreign_keys=foreign_keys,
            without_rowid=without_rowid,
            autoincrement=autoincrement,
            prefix=prefix,
            key_columns=normalized_key_columns,
        )
        try:
            table.column(table.key)
            if table.vector is not None:
                table.column(table.vector)
        except KeyError:
            raise ValueError(
                f"cannot read SQL schema {self.schema_path}: missing key or vector"
            ) from None
        return table

    def _load_triggers(self, data: dict) -> None:
        specs = data.get("triggers", [])
        if not isinstance(specs, list):
            raise ValueError(
                f"cannot read SQL schema {self.schema_path}: bad triggers"
            )
        for spec in specs:
            if not isinstance(spec, dict):
                raise ValueError(
                    f"cannot read SQL schema {self.schema_path}: bad trigger"
                )
            name = spec.get("name")
            table = spec.get("table")
            timing = spec.get("timing")
            event = spec.get("event")
            sql = spec.get("sql")
            if (
                not isinstance(name, str)
                or not name
                or not isinstance(table, str)
                or not table
                or timing not in ("before", "after")
                or event not in ("insert", "update", "delete")
                or not isinstance(sql, str)
                or not sql.strip()
            ):
                raise ValueError(
                    f"cannot read SQL schema {self.schema_path}: bad trigger"
                )
            if table.lower().split(".")[-1] not in self.tables:
                raise ValueError(
                    f"cannot read SQL schema {self.schema_path}: trigger table missing"
                )
            self.add_trigger(Trigger(name, table, timing, event, sql))

    def _load_views(self, data: dict) -> None:
        specs = data.get("views", [])
        if not isinstance(specs, list):
            raise ValueError(
                f"cannot read SQL schema {self.schema_path}: bad views"
            )
        for spec in specs:
            if not isinstance(spec, dict):
                raise ValueError(
                    f"cannot read SQL schema {self.schema_path}: bad view"
                )
            name = spec.get("name")
            sql = spec.get("sql")
            if (
                not isinstance(name, str)
                or not name
                or not isinstance(sql, str)
                or not sql.strip()
            ):
                raise ValueError(
                    f"cannot read SQL schema {self.schema_path}: bad view"
                )
            if name.lower() in self.tables:
                raise ValueError(
                    f"cannot read SQL schema {self.schema_path}: view collides with a table"
                )
            self.add_view(View(name, sql))

    def table(self, name: str) -> Table:
        catalog, key = self._catalog_for(name)
        if key not in catalog.tables:
            raise KeyError(name)
        return catalog.tables[key]

    def information_schema_tables(self) -> tuple[list[str], list[tuple]]:
        columns = ["table_schema", "table_name", "table_type"]
        rows = [
            ("public", table.name, "BASE TABLE")
            for table in self._ordered_tables()
        ]
        rows.extend(
            ("public", view.name, "VIEW")
            for view in sorted(self.views.values(), key=lambda item: item.name)
        )
        return columns, rows

    def information_schema_schemata(self) -> tuple[list[str], list[tuple]]:
        columns = [
            "catalog_name",
            "schema_name",
            "default_character_set_name",
            "default_collation_name",
            "sql_path",
        ]
        return columns, [("def", "mycelium", "utf8mb4", "utf8mb4_general_ci", None)]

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
        for table_position, table in enumerate(self._ordered_tables()):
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

    def index_oids(self) -> dict[str, int]:
        return {
            table.name: INDEX_OID_BASE + index
            for index, table in enumerate(self._ordered_tables())
        }

    def constraint_oids(self) -> dict[str, int]:
        return {
            table.name: CONSTRAINT_OID_BASE + index
            for index, table in enumerate(self._ordered_tables())
        }

    @staticmethod
    def _index_name(table: Table) -> str:
        return f"{table.name}_pkey"

    @staticmethod
    def _user_index_oid(table_position: int, position: int) -> int:
        return INDEX_OID_BASE + table_position * 1000 + 100 + position

    @staticmethod
    def _am_oid(method: str) -> int:
        if method == "btree":
            return BTREE_AM_OID
        if method == "hash":
            return HASH_AM_OID
        return 0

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
            "relam",
            "relnatts",
            "relhasindex",
            "relpersistence",
            "relrowsecurity",
        ]
        rows = []
        table_oids = self.table_oids()
        index_oids = self.index_oids()
        for table_position, table in enumerate(self._ordered_tables()):
            rows.append(
                (
                    table_oids[table.name],
                    table.name,
                    PUBLIC_NAMESPACE_OID,
                    "r",
                    OWNER_OID,
                    0,
                    len(table.columns),
                    True,
                    "p",
                    False,
                )
            )
            rows.append(
                (
                    index_oids[table.name],
                    self._index_name(table),
                    PUBLIC_NAMESPACE_OID,
                    "i",
                    OWNER_OID,
                    BTREE_AM_OID,
                    1,
                    False,
                    "p",
                    False,
                )
            )
            for position, index in enumerate(table.indexes, start=1):
                rows.append(
                    (
                        self._user_index_oid(table_position, position),
                        index.name,
                        PUBLIC_NAMESPACE_OID,
                        "i",
                        OWNER_OID,
                        self._am_oid(index.method),
                        len(index.columns),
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
        index_oids = self.index_oids()
        for table_position, table in enumerate(self._ordered_tables()):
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
            for position, key_name in enumerate(table.primary_key(), start=1):
                key = table.column(key_name)
                oid = type_oid(key.data_type)
                rows.append(
                    (
                        index_oids[table.name],
                        key.name,
                        oid,
                        position,
                        True,
                        False,
                        TYPE_SIZES.get(oid, -1),
                        -1,
                    )
                )
            for position, index in enumerate(table.indexes, start=1):
                index_oid = self._user_index_oid(table_position, position)
                for attnum, column_name in enumerate(index.columns, start=1):
                    column = table.column(column_name)
                    column_oid = type_oid(column.data_type)
                    rows.append(
                        (
                            index_oid,
                            column.name,
                            column_oid,
                            attnum,
                            False,
                            False,
                            TYPE_SIZES.get(column_oid, -1),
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
            ("public", table.name, "mycelium", None, True, False, False, False)
            for table in self._ordered_tables()
        ]
        return columns, rows

    def pg_index(self) -> tuple[list[str], list[tuple]]:
        columns = [
            "indexrelid",
            "indrelid",
            "indnatts",
            "indnkeyatts",
            "indisunique",
            "indisprimary",
            "indisclustered",
            "indisvalid",
            "indisready",
            "indislive",
            "indisreplident",
            "indkey",
            "indcollation",
            "indclass",
            "indoption",
            "indexprs",
            "indpred",
        ]
        rows = []
        table_oids = self.table_oids()
        index_oids = self.index_oids()
        for table_position, table in enumerate(self._ordered_tables()):
            rows.append(
                (
                    index_oids[table.name],
                    table_oids[table.name],
                    1,
                    1,
                    True,
                    True,
                    False,
                    True,
                    True,
                    True,
                    False,
                    "1",
                    "0",
                    "0",
                    "0",
                    None,
                    None,
                )
            )
            for position, index in enumerate(table.indexes, start=1):
                attnums = [
                    table.columns.index(table.column(column_name)) + 1
                    for column_name in index.columns
                ]
                rows.append(
                    (
                        self._user_index_oid(table_position, position),
                        table_oids[table.name],
                        len(index.columns),
                        len(index.columns),
                        index.unique,
                        False,
                        False,
                        True,
                        True,
                        True,
                        False,
                        ",".join(str(attnum) for attnum in attnums),
                        "0",
                        "0",
                        "0",
                        None,
                        None,
                    )
                )
        return columns, rows

    def pg_constraint(self) -> tuple[list[str], list[tuple]]:
        columns = [
            "oid",
            "conname",
            "connamespace",
            "contype",
            "condeferrable",
            "condeferred",
            "convalidated",
            "conrelid",
            "contypid",
            "conindid",
            "conparentid",
            "confrelid",
            "confupdtype",
            "confdeltype",
            "confmatchtype",
            "conislocal",
            "coninhcount",
            "connoinherit",
            "conkey",
            "confkey",
            "conpfeqop",
            "conppeqop",
            "conffeqop",
            "confdelsetcols",
            "conexclop",
            "conbin",
        ]
        rows = []
        table_oids = self.table_oids()
        index_oids = self.index_oids()
        constraint_oids = self.constraint_oids()
        for table in self._ordered_tables():
            rows.append(
                (
                    constraint_oids[table.name],
                    self._index_name(table),
                    PUBLIC_NAMESPACE_OID,
                    "p",
                    False,
                    False,
                    True,
                    table_oids[table.name],
                    0,
                    index_oids[table.name],
                    0,
                    0,
                    "a",
                    "a",
                    "s",
                    True,
                    0,
                    True,
                    "1",
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                )
            )
        return columns, rows

    def pg_indexes(self) -> tuple[list[str], list[tuple]]:
        columns = [
            "schemaname",
            "tablename",
            "indexname",
            "tablespace",
            "indexdef",
        ]
        rows = []
        for table in self._ordered_tables():
            rows.append(
                (
                    "public",
                    table.name,
                    self._index_name(table),
                    None,
                    f"CREATE UNIQUE INDEX {self._index_name(table)} "
                    f"ON public.{table.name} USING btree "
                    f"({', '.join(table.primary_key())})",
                )
            )
            for index in table.indexes:
                rows.append(
                    (
                        "public",
                        table.name,
                        index.name,
                        None,
                        f"CREATE {'UNIQUE ' if index.unique else ''}INDEX "
                        f"{index.name} ON public.{table.name} "
                        f"USING {index.method} ({', '.join(index.columns)})",
                    )
                )
        return columns, rows
