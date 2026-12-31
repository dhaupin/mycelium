"""Command-line interface for local Mycelium databases.

The CLI is a thin shell over the public ``MyceliumDB`` surface. It never
imports ``experiments``, ``web``, or ``functions``. Every command emits either
concise human text or one JSON object with the ``mycelium-cli@1`` schema.
Pass ``--json`` before or after the command name. Exit codes are 0 for success,
2 for usage or validation errors, 3 for missing paths or keys, 4 for locks or
conflicts, and 5 for integrity failures.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import socket
import sys
from pathlib import Path

from . import __version__
from .backup import BackupStore
from .branches import BranchStore
from .changefeed import ChangeFeed
from .db import MyceliumDB, _UNSET
from .fsutil import fsync_directory
from .lane_catalog import LaneCatalog
from .snapshot_server import SnapshotServer
from .lane_select import LaneSelector
from .vector_shard import VectorShardSpec, train_vector_shards
from .portable import looks_portable as _looks_portable
from .portable_reader import load_portable
from .remote import HttpRangeSource, RemoteSnapshot
from .search_calibration import SearchCalibration
from .replication import (
    HttpReplicationTarget,
    ReplicationConflict,
    ReplicationError,
    compare,
    replicate,
)
from .store import native
from .store.kv import MyceliumKV
from .store.lane_spec import (
    CODEC_CHOICES,
    CODEC_KERNELS,
    HIGH_RECALL_CODECS,
    KERNEL_NAMES,
    LaneSpec,
)
from .store.locking import DatabaseLockedError, FileLock
from .lane_lab import (
    check_profiles,
    lane_submission,
    profile_info,
    profile_names,
    validate_submission_data,
    verify_submission,
)
from .forage import (
    generate_keypair,
    load_foray,
    run_foray,
    select_claims,
    verify_foray,
    verify_receipt_signature,
)
from .colony_store import ColonyStore, ColonyStoreError
from .colony import (
    add_claims,
    add_device,
    add_receipts,
    counts as colony_counts,
    empty_colony,
    load_receipts,
    merge as merge_colony,
)
from .gistory import (
    GistoryClient,
    default_relay,
    GistoryError,
    device_id_for,
    parse_pairing_token,
)
from .pools import default_pool, pool_summary
from .views import device_view, pool_progress, work_summary
from .symbiont import SymbiontConfig, make_client, run_symbiont, symbiont_device

SCHEMA = "mycelium-cli@1"

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_NOT_FOUND = 3
EXIT_LOCKED = 4
EXIT_INTEGRITY = 5

INDEX_CHOICES = ("auto", "flat", "d4", "d4pq", "e8pq", "ivf", "e8ivf", "graph")
# Static so importing mycelium.cli never loads mycelium_ext.
SQL_DIALECT_CHOICES = ("postgres", "mysql", "sqlite")
LANE_VISIBILITY_CHOICES = ("public", "private")
BATCH_SIZE = 512


class CliError(Exception):
    """Base class for errors the CLI reports without a traceback."""

    exit_code = EXIT_USAGE
    code = "usage"


class ValidationError(CliError):
    """Bad arguments, bad input, or an unsupported operation."""

    code = "validation"


class NotFoundError(CliError):
    """A database, key, or file does not exist."""

    exit_code = EXIT_NOT_FOUND
    code = "not_found"


class ConflictError(CliError):
    """A target already exists or a read-only handle rejected a write."""

    exit_code = EXIT_LOCKED
    code = "conflict"


class LockedError(CliError):
    """Another process owns the writer lock."""

    exit_code = EXIT_LOCKED
    code = "locked"


class IntegrityError(CliError):
    """A snapshot or database failed verification."""

    exit_code = EXIT_INTEGRITY
    code = "integrity"


class InternalError(CliError):
    """An unexpected failure the CLI reports without a traceback."""

    exit_code = EXIT_INTEGRITY
    code = "internal"


class _ArgumentParser(argparse.ArgumentParser):
    def error(self, message):  # pragma: no cover - argparse calls this
        raise ValidationError(message)


def _result(command: str, **fields) -> dict:
    return {"schema": SCHEMA, "ok": True, "command": command, **fields}


def _existing_db(value) -> Path:
    path = Path(value)
    if not path.exists():
        raise NotFoundError(f"database does not exist: {path} (run 'mycelium init')")
    if path.is_dir():
        raise ValidationError(f"database path is a directory: {path}")
    if _looks_portable(path):
        raise ValidationError(
            f"{path} is a portable snapshot; use 'mycelium verify' or 'mycelium import'"
        )
    return path


def _open_db(path: Path, *, readonly: bool) -> MyceliumDB:
    options = {}
    change_log = os.environ.get("MYCELIUM_CHANGE_LOG")
    if change_log and change_log.lower() not in ("0", "false", "off"):
        options["change_log"] = (
            True if change_log.lower() in ("1", "true", "on") else change_log
        )
    try:
        return MyceliumDB.open(path, readonly=readonly, **options)
    except DatabaseLockedError:
        raise
    except FileNotFoundError as exc:
        raise NotFoundError(str(exc)) from None


def _reject_constant(value):
    raise ValidationError(f"JSON input contains non-JSON constant {value}")


def _loads(text: str, label: str):
    try:
        return json.loads(text, parse_constant=_reject_constant)
    except json.JSONDecodeError as exc:
        raise ValidationError(f"{label} must be JSON: {exc.msg}") from None


def _parse_vector(text: str, dim: int, label: str = "--vector"):
    return _vector_value(_loads(text, label), dim, label)


def _vector_value(value, dim: int, label: str):
    if not isinstance(value, list):
        raise ValidationError(f"{label} must be a JSON array of numbers")
    if len(value) != dim:
        raise ValidationError(
            f"{label} has {len(value)} values but the database dim is {dim}"
        )
    vector = []
    for position, item in enumerate(value):
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise ValidationError(f"{label}[{position}] is not a number")
        try:
            number = float(item)
        except (OverflowError, TypeError, ValueError):
            raise ValidationError(f"{label}[{position}] is not a number") from None
        if not math.isfinite(number):
            raise ValidationError(f"{label}[{position}] is not finite")
        vector.append(number)
    return vector


def _parse_payload(text):
    if text is None:
        return None
    return _loads(text, "--payload")


def _optional_payload(text, label):
    return _UNSET if text is _UNSET else _loads(text, label)


def _parse_keys(text):
    try:
        keys = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValidationError(f"--keys must be valid JSON: {exc}") from None
    if not isinstance(keys, list) or any(not isinstance(key, str) for key in keys):
        raise ValidationError("--keys must be a JSON array of strings")
    return keys


def _read_batch(path_value) -> list[dict]:
    path = Path(path_value)
    if not path.exists():
        raise NotFoundError(f"batch file does not exist: {path}")
    if path.is_dir():
        raise ValidationError(f"batch file is a directory: {path}")
    text = path.read_text(encoding="utf-8")
    if not text.strip():
        raise ValidationError(f"batch file is empty: {path}")
    try:
        data = json.loads(text, parse_constant=_reject_constant)
    except json.JSONDecodeError:
        data = None
    if data is not None:
        if isinstance(data, dict):
            if "items" in data:
                data = data["items"]
            elif "key" in data or "id" in data:
                data = [data]
            else:
                raise ValidationError(
                    "batch JSON object needs an 'items' list or one key/vector record"
                )
        if not isinstance(data, list):
            raise ValidationError("batch JSON must be a list of records or an object with 'items'")
        return data
    records = []
    for line_number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        records.append(_loads(line, f"batch line {line_number}"))
    if not records:
        raise ValidationError(f"batch file has no records: {path}")
    return records


def _batch_records(items) -> list[tuple[str, list, object]]:
    records = []
    seen: set[str] = set()
    for position, item in enumerate(items, 1):
        if not isinstance(item, dict):
            raise ValidationError(f"batch record {position} must be a JSON object")
        extra = set(item) - {"key", "id", "vector", "payload"}
        if extra:
            raise ValidationError(
                f"batch record {position} has unknown fields: {', '.join(sorted(extra))}"
            )
        key = item.get("key", item.get("id"))
        if not isinstance(key, str) or not key:
            raise ValidationError(f"batch record {position} needs a non-empty string key")
        if key in seen:
            raise ValidationError(f"batch record {position} repeats key {key!r}")
        if "vector" not in item:
            raise ValidationError(f"batch record {position} needs a vector")
        seen.add(key)
        records.append((key, item["vector"], item.get("payload")))
    return records


def _portable_store_options(manifest: dict) -> dict:
    codec = manifest.get("codec", "packed-residual-e8")
    options = {"compact": True, "compact_codec": codec, "auto_flush": False}
    if codec == "packed-d4":
        options["compact_bits"] = int(manifest.get("bits", 6))
    else:
        options["compact_bits"] = int(manifest.get("base_bits", 6))
        options["residual_bits"] = int(manifest.get("residual_bits", 5))
    return options


def _atomic_copy(source: Path, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.tmp-{os.getpid()}")
    try:
        shutil.copyfile(source, temporary)
        with open(temporary, "rb+") as handle:
            os.fsync(handle.fileno())
        os.replace(temporary, output)
        fsync_directory(output.parent)
    finally:
        temporary.unlink(missing_ok=True)


def _local_checks(db: MyceliumDB) -> dict:
    store = db.store
    keys = db.keys()
    checks = {
        "count_matches": len(keys) == len(db),
        "keys_unique": len(set(keys)) == len(keys),
        "vectors_finite": True,
        "payloads_serializable": True,
    }
    if store.compact:
        codes = store._codes or []
        checks["codes_present"] = len(codes) == len(keys) and all(
            code is not None for code in codes
        )
    for _, vector, _ in db.items():
        values = list(vector)
        if len(values) != db.dim or not all(math.isfinite(float(v)) for v in values):
            checks["vectors_finite"] = False
            break
    for _, _, payload in db.items():
        try:
            json.dumps(payload)
        except (TypeError, ValueError):
            checks["payloads_serializable"] = False
            break
    return checks


def _verify_local(path: Path) -> dict:
    try:
        with _open_db(path, readonly=True) as db:
            checks = _local_checks(db)
            lifecycle = getattr(db, "verify", None)
            if callable(lifecycle):
                outcome = lifecycle()
                if isinstance(outcome, dict):
                    checks["lifecycle"] = outcome
                    if outcome.get("ok") is False:
                        detail = outcome.get(
                            "error", "lifecycle verify returned ok=false"
                        )
                        raise IntegrityError(f"verification failed: {detail}")
                elif outcome is False:
                    raise IntegrityError("verification failed: lifecycle verify returned false")
                else:
                    checks["lifecycle"] = True
            count, dim = len(db), db.dim
    except (CliError, DatabaseLockedError):
        raise
    except Exception as exc:
        raise IntegrityError(f"cannot verify {path}: {exc}") from None
    failed = [name for name, passed in checks.items() if passed is False]
    if failed:
        raise IntegrityError(f"verification failed for {path}: {', '.join(failed)}")
    return {"kind": "local", "count": count, "dim": dim, "checks": checks}


def _verify_portable(path: Path) -> dict:
    try:
        snapshot = load_portable(path)
    except (CliError, DatabaseLockedError):
        raise
    except Exception as exc:
        raise IntegrityError(f"cannot verify {path}: {exc}") from None
    checks = {
        # MYCS1/MYCS2 have no SHA-256 field; the reader still validated their
        # framing and lengths. The format is reported separately.
        "checksum": True,
        "count_matches": snapshot.count == len(snapshot.keys()),
        "keys_unique": len(set(snapshot.keys())) == snapshot.count,
        "vectors_finite": all(
            len(vector) == snapshot.dim
            and all(math.isfinite(float(value)) for value in vector)
            for vector in snapshot.vectors
        ),
        "payloads_serializable": True,
    }
    for payload in snapshot.payloads:
        try:
            json.dumps(payload)
        except (TypeError, ValueError):
            checks["payloads_serializable"] = False
            break
    failed = [name for name, passed in checks.items() if passed is False]
    if failed:
        raise IntegrityError(f"verification failed for {path}: {', '.join(failed)}")
    return {
        "kind": "portable",
        "format": snapshot.format,
        "count": snapshot.count,
        "dim": snapshot.dim,
        "checks": checks,
    }


def _verify_backup(path: Path) -> None:
    if _looks_portable(path):
        raise ValidationError(
            f"restore needs a local backup; {path} is a portable snapshot: "
            "use 'mycelium import'"
        )
    try:
        MyceliumKV.load(path, repair_wal=False)
    except (CliError, DatabaseLockedError):
        raise
    except Exception as exc:
        raise IntegrityError(f"backup failed verification: {exc}") from None


# ---------------------------------------------------------------------------
# Commands


def cmd_init(args) -> dict:
    path = Path(args.path)
    if path.exists():
        raise ConflictError(f"database already exists: {path}")
    if args.dim <= 0:
        raise ValidationError("--dim must be positive")
    compact = args.dim % 8 == 0 if args.compact is None else args.compact
    codec = args.codec
    if compact and codec is None:
        codec = (
            "packed-d4"
            if args.dim % 4 == 0 and args.dim % 8
            else "packed-residual-e8"
        )
    kernel = CODEC_KERNELS.get(codec) if compact and codec else None
    if kernel is not None and args.dim % kernel.block:
        raise ValidationError(
            f"--codec {codec} needs --dim to be a multiple of {kernel.block}"
        )
    options = {"lane_visibility": args.lane_visibility}
    if getattr(args, "nlist", None) is not None:
        if args.nlist < 1:
            raise ValidationError("--nlist must be positive")
        options["nlist"] = args.nlist
    if getattr(args, "nprobe", None) is not None:
        if args.nprobe < 1:
            raise ValidationError("--nprobe must be positive")
        options["nprobe"] = args.nprobe
    if compact:
        options["compact_codec"] = codec
        residual_bits = getattr(args, "residual_bits", None)
        if residual_bits is not None:
            if residual_bits < 2:
                raise ValidationError("--residual-bits must be at least 2")
            options["residual_bits"] = residual_bits
        else:
            kernel = CODEC_KERNELS.get(codec) if codec else None
            if kernel is not None and kernel.high_recall:
                options["residual_bits"] = kernel.default_residual_bits
    select_lane = bool(getattr(args, "select_lane", False))
    candidates = getattr(args, "candidates", None)
    min_recall = getattr(args, "min_recall", None)
    if not select_lane and (candidates is not None or min_recall is not None):
        raise ValidationError(
            "--candidates and --min-recall require --select-lane"
        )
    if select_lane and not compact:
        raise ValidationError("--select-lane requires a compact collection")
    with MyceliumDB.open(
        path,
        dim=args.dim,
        index=args.index,
        compact=compact,
        auto_flush=False,
        **options,
    ) as db:
        lane_selection = None
        if select_lane:
            info = db.compact(
                select_lane=True,
                candidates_path=candidates,
                min_recall=0.8 if min_recall is None else min_recall,
            )
            lane_selection = info.get("lane_selection")
        count = len(db)
        final_codec = db.store.compact_codec if compact else None
    result = _result(
        "init",
        path=str(path),
        dim=args.dim,
        index=args.index,
        nlist=getattr(args, "nlist", None),
        nprobe=getattr(args, "nprobe", None),
        compact=compact,
        codec=final_codec,
        lane_visibility=args.lane_visibility,
        count=count,
    )
    if select_lane:
        result["lane_selection"] = lane_selection
    return result


def cmd_put(args) -> dict:
    path = _existing_db(args.path)
    if not args.key:
        raise ValidationError("--key must be non-empty")
    with _open_db(path, readonly=False) as db:
        vector = _parse_vector(args.vector, db.dim)
        payload = _parse_payload(args.payload)
        db.put(args.key, vector, payload)
        count = len(db)
    return _result("put", path=str(path), key=args.key, count=count)


def cmd_update(args) -> dict:
    path = _existing_db(args.path)
    if not args.key:
        raise ValidationError("--key must be non-empty")
    with _open_db(path, readonly=False) as db:
        vector = _UNSET if args.vector is None else _parse_vector(args.vector, db.dim)
        payload = _optional_payload(args.payload, "--payload")
        merge_payload = _optional_payload(args.merge_payload, "--merge-payload")
        if payload is not _UNSET and merge_payload is not _UNSET:
            raise ValidationError("--payload and --merge-payload are mutually exclusive")
        if vector is _UNSET and payload is _UNSET and merge_payload is _UNSET:
            raise ValidationError("update needs --vector, --payload, or --merge-payload")
        updated = db.update(
            args.key,
            vector=vector,
            payload=payload,
            merge_payload=merge_payload,
            create=args.create,
        )
        count = len(db)
    return _result(
        "update",
        path=str(path),
        key=args.key,
        updated=updated,
        count=count,
    )


def _read_operations(text: str, label: str):
    data = _loads(text, label)
    if isinstance(data, dict) and "items" in data:
        data = data["items"]
    if not isinstance(data, list):
        raise ValidationError(f"{label} must be a JSON array or an object with items")
    return data


def cmd_batch(args) -> dict:
    path = _existing_db(args.path)
    if args.file is not None:
        text = Path(args.file).read_text(encoding="utf-8")
        label = "--file"
    else:
        text = args.ops
        label = "--ops"
    operations = _read_operations(text, label)
    with _open_db(path, readonly=False) as db:
        result = db.write_batch(operations)
    return _result(
        "batch",
        path=str(path),
        written=result.written,
        deleted=result.deleted,
        count=result.count,
    )


def cmd_put_many(args) -> dict:
    path = _existing_db(args.path)
    records = _batch_records(_read_batch(args.file))
    if not records:
        raise ValidationError("batch contains no records")
    with _open_db(path, readonly=False) as db:
        prepared = [
            (key, _vector_value(vector, db.dim, f"batch record {position} vector"), payload)
            for position, (key, vector, payload) in enumerate(records, 1)
        ]
        for start in range(0, len(prepared), BATCH_SIZE):
            chunk = prepared[start : start + BATCH_SIZE]
            db.put_many(
                [key for key, _, _ in chunk],
                [vector for _, vector, _ in chunk],
                [payload for _, _, payload in chunk],
            )
        count = len(db)
    return _result("put-many", path=str(path), written=len(prepared), count=count)


def cmd_get(args) -> dict:
    path = _existing_db(args.path)
    with _open_db(path, readonly=True) as db:
        try:
            vector, payload = db.get(args.key)
        except KeyError:
            raise NotFoundError(f"key not found: {args.key!r}") from None
        return _result(
            "get",
            path=str(path),
            key=args.key,
            dim=db.dim,
            vector=[float(value) for value in vector],
            payload=payload,
        )


def cmd_delete_prefix(args) -> dict:
    path = _existing_db(args.path)
    with _open_db(path, readonly=False) as db:
        deleted = db.delete_prefix(args.prefix, limit=args.limit)
        count = len(db)
    return _result(
        "delete-prefix",
        path=str(path),
        prefix=args.prefix,
        deleted=deleted,
        count=count,
    )


def cmd_clear(args) -> dict:
    path = _existing_db(args.path)
    with _open_db(path, readonly=False) as db:
        deleted = db.clear()
        count = len(db)
    return _result("clear", path=str(path), deleted=deleted, count=count)


def cmd_get_many(args) -> dict:
    path = _existing_db(args.path)
    keys = _parse_keys(args.keys)
    with _open_db(path, readonly=True) as db:
        items = db.get_many(keys)
        dim = db.dim
    results = [
        {
            "key": item.key,
            "found": item.found,
            "vector": [float(value) for value in item.vector] if item.found else None,
            "payload": item.payload if item.found else None,
        }
        for item in items
    ]
    return _result(
        "get-many",
        path=str(path),
        dim=dim,
        requested=len(keys),
        found=sum(1 for item in items if item.found),
        results=results,
    )


def cmd_delete(args) -> dict:
    path = _existing_db(args.path)
    with _open_db(path, readonly=False) as db:
        if args.key not in db:
            raise NotFoundError(f"key not found: {args.key!r}")
        db.delete(args.key)
        count = len(db)
    return _result("delete", path=str(path), key=args.key, count=count)


def _expected_payload(args):
    return _UNSET if args.expected_payload is _UNSET else _loads(
        args.expected_payload, "--expected-payload"
    )


def cmd_delete_many(args) -> dict:
    path = _existing_db(args.path)
    keys = _parse_keys(args.keys)
    with _open_db(path, readonly=False) as db:
        deleted = db.delete_many(keys)
        count = len(db)
    return _result(
        "delete-many",
        path=str(path),
        keys=keys,
        deleted=deleted,
        count=count,
    )


def cmd_compare_and_set(args) -> dict:
    path = _existing_db(args.path)
    if not args.key:
        raise ValidationError("--key must be non-empty")
    with _open_db(path, readonly=False) as db:
        vector = _parse_vector(args.vector, db.dim)
        payload = _parse_payload(args.payload)
        expected_payload = _expected_payload(args)
        expected_vector = (
            _UNSET
            if args.expected_vector is _UNSET
            else _parse_vector(args.expected_vector, db.dim, "--expected-vector")
        )
        updated = db.compare_and_set(
            args.key,
            vector,
            payload,
            expected_payload=expected_payload,
            expected_vector=expected_vector,
            create=args.create,
        )
        count = len(db)
    return _result(
        "compare-and-set",
        path=str(path),
        key=args.key,
        updated=updated,
        count=count,
    )


def cmd_delete_if(args) -> dict:
    path = _existing_db(args.path)
    with _open_db(path, readonly=False) as db:
        expected_payload = _expected_payload(args)
        expected_vector = (
            _UNSET
            if args.expected_vector is _UNSET
            else _parse_vector(args.expected_vector, db.dim, "--expected-vector")
        )
        if expected_payload is _UNSET and expected_vector is _UNSET:
            raise ValidationError("delete-if needs an expected payload or vector")
        deleted = db.delete_if(
            args.key,
            expected_payload=expected_payload,
            expected_vector=expected_vector,
        )
        count = len(db)
    return _result(
        "delete-if",
        path=str(path),
        key=args.key,
        deleted=deleted,
        count=count,
    )


def cmd_update_where(args) -> dict:
    path = _existing_db(args.path)
    where = _loads(args.where, "--where")
    if args.payload is not None and args.merge_payload is not None:
        raise ValidationError("--payload and --merge-payload are mutually exclusive")
    if args.payload is None and args.merge_payload is None:
        raise ValidationError("update-where needs --payload or --merge-payload")
    with _open_db(path, readonly=False) as db:
        if args.merge_payload is not None:
            updated = db.update_where(
                where, merge_payload=_loads(args.merge_payload, "--merge-payload")
            )
        else:
            updated = db.update_where(where, payload=_loads(args.payload, "--payload"))
        count = len(db)
    return _result(
        "update-where", path=str(path), where=where, updated=updated, count=count
    )


def cmd_update_range(args) -> dict:
    path = _existing_db(args.path)
    if args.start is None and args.end is None:
        raise ValidationError("update-range needs --start or --end")
    if args.payload is not None and args.merge_payload is not None:
        raise ValidationError("--payload and --merge-payload are mutually exclusive")
    if args.payload is None and args.merge_payload is None:
        raise ValidationError("update-range needs --payload or --merge-payload")
    with _open_db(path, readonly=False) as db:
        if args.merge_payload is not None:
            updated = db.update_range(
                args.start,
                args.end,
                merge_payload=_loads(args.merge_payload, "--merge-payload"),
            )
        else:
            updated = db.update_range(
                args.start, args.end, payload=_loads(args.payload, "--payload")
            )
        count = len(db)
    return _result(
        "update-range",
        path=str(path),
        start=args.start,
        end=args.end,
        updated=updated,
        count=count,
    )


def cmd_count(args) -> dict:
    path = _existing_db(args.path)
    where = _loads(args.where, "--where") if args.where is not None else None
    with _open_db(path, readonly=True) as db:
        count = db.count(
            where,
            prefix=args.prefix,
            after=args.after,
            before=args.before,
            start=args.start,
            end=args.end,
        )
    return _result(
        "count",
        path=str(path),
        where=where,
        prefix=args.prefix,
        after=args.after,
        before=args.before,
        start=args.start,
        end=args.end,
        count=count,
    )


def cmd_delete_range(args) -> dict:
    path = _existing_db(args.path)
    if args.start is None and args.end is None:
        raise ValidationError("delete-range needs --start or --end")
    with _open_db(path, readonly=False) as db:
        deleted = db.delete_range(args.start, args.end)
        count = len(db)
    return _result(
        "delete-range",
        path=str(path),
        start=args.start,
        end=args.end,
        deleted=deleted,
        count=count,
    )


def cmd_delete_where(args) -> dict:
    path = _existing_db(args.path)
    where = _loads(args.where, "--where")
    with _open_db(path, readonly=False) as db:
        deleted = db.delete_where(where)
        count = len(db)
    return _result(
        "delete-where", path=str(path), where=where, deleted=deleted, count=count
    )


def cmd_search(args) -> dict:
    path = _existing_db(args.path)
    if args.k <= 0:
        raise ValidationError("-k must be positive")
    where = None
    if args.where is not None:
        where = _loads(args.where, "--where")
    with _open_db(path, readonly=True) as db:
        query = _parse_vector(args.vector, db.dim)
        plan = db.plan_filter(where) if args.explain else None
        budget_data = _loads(args.budget, "--budget") if args.budget is not None else None
        calibration = (
            SearchCalibration.from_receipt(args.calibration)
            if args.calibration is not None
            else None
        )
        budget_explain = None
        if budget_data is not None or calibration is not None:
            result = db.search_with_budget(
                query,
                k=args.k,
                where=where,
                budget=budget_data if budget_data is not None else {},
                source=args.source,
                calibration=calibration,
            )
            matches = result.matches
            budget_explain = result.explain.to_dict()
        else:
            matches = db.search(query, k=args.k, where=where, source=args.source)
        return _result(
            "search",
            path=str(path),
            k=args.k,
            dim=db.dim,
            where=where,
            plan=plan,
            budget=budget_explain,
            results=[
                {
                    "key": match.key,
                    "distance": float(match.distance),
                    "payload": match.payload,
                }
                for match in matches
            ],
        )


def _branch_store(args) -> BranchStore:
    root = args.root or Path(f"{args.path}.branches")
    return BranchStore(root)


def cmd_branch(args) -> dict:
    db = MyceliumDB.open(args.path)
    try:
        entry = db.branch(args.name, args.message, root=args.root, parent=args.parent)
    finally:
        db.close()
    return _result("branch", path=str(args.path), branch=entry)


def cmd_branches(args) -> dict:
    entries = _branch_store(args).list()
    return _result(
        "branches",
        path=str(args.path),
        head=_branch_store(args).head(),
        count=len(entries),
        branches=entries,
    )


def _backup_store(args, db=None) -> BackupStore:
    root = args.root or f"{args.path}.backups"
    return BackupStore(root, db)


def cmd_changes(args) -> dict:
    feed = ChangeFeed(args.feed or f"{args.path}.changes")
    if args.verify:
        return _result(
            "changes",
            path=str(args.path),
            feed=str(feed.path),
            verify=feed.verify(),
        )
    if args.prune_keep is not None:
        pruned = feed.prune(args.prune_keep)
        return _result(
            "changes",
            path=str(args.path),
            feed=str(feed.path),
            prune=pruned,
            last_seq=feed.stats()["last_seq"],
        )
    if (args.checkpoint or args.follow) and not args.consumer:
        raise ValidationError("--checkpoint and --follow need --consumer")
    if (args.checkpoint or args.follow) and args.after:
        raise ValidationError("--after cannot be combined with --checkpoint/--follow")
    if args.follow and args.max_polls < 0:
        raise ValidationError("--max-polls must be non-negative")
    if args.interval < 0:
        raise ValidationError("--interval must be non-negative")
    checkpoint = None
    if args.follow:
        before = feed.get_checkpoint(args.consumer)
        after = before["seq"] if before else 0
        records = []
        try:
            for batch in feed.follow(
                args.consumer,
                interval=args.interval,
                limit=args.limit,
                max_polls=args.max_polls or None,
                advance=not args.no_save,
            ):
                records.extend(batch)
        except KeyboardInterrupt:
            pass
        checkpoint = feed.get_checkpoint(args.consumer)
    elif args.checkpoint:
        checkpoint = feed.get_checkpoint(args.consumer)
        after = checkpoint["seq"] if checkpoint else 0
        records = feed.read(after, args.limit)
        if records and not args.no_save:
            checkpoint = feed.set_checkpoint(args.consumer, records[-1]["seq"])
    else:
        after = args.after
        records = feed.read(after, args.limit)
    return _result(
        "changes",
        path=str(args.path),
        feed=str(feed.path),
        after=after,
        changes=records,
        last_seq=feed.stats()["last_seq"],
        checkpoint=checkpoint,
    )


def cmd_backup_store(args) -> dict:
    db = MyceliumDB.open(args.path)
    try:
        manifest = _backup_store(args, db).create(args.name, args.message)
        return _result("backup-snapshot", path=str(args.path), backup=manifest)
    finally:
        db.close()


def cmd_backups(args) -> dict:
    return _result("backups", path=str(args.path), backups=_backup_store(args).list())


def cmd_backup_show(args) -> dict:
    return _result(
        "backup-show", path=str(args.path), backup=_backup_store(args).get(args.name)
    )


def cmd_backup_verify(args) -> dict:
    return _result(
        "backup-verify",
        path=str(args.path),
        **(_backup_store(args).verify(args.name)),
    )


def cmd_backup_restore(args) -> dict:
    database = _backup_store(args).restore(
        args.name, args.target, overwrite=args.overwrite
    )
    database.close()
    return _result(
        "backup-restore",
        path=str(args.path),
        name=args.name,
        target=str(args.target),
    )


def cmd_backup_delete(args) -> dict:
    entry = _backup_store(args).delete(args.name)
    return _result("backup-delete", path=str(args.path), name=entry["name"])


def cmd_backup_prune(args) -> dict:
    result = _backup_store(args).prune(args.keep)
    return _result("backup-prune", path=str(args.path), **result)


def cmd_branch_diff(args) -> dict:
    return _result(
        "branch-diff", path=str(args.path), **(_branch_store(args).diff(args.left, args.right))
    )


def cmd_branch_merge(args) -> dict:
    result = _branch_store(args).merge(
        args.base,
        args.left,
        args.right,
        args.target,
        message=args.message,
        strategy=args.strategy,
    )
    return _result("branch-merge", path=str(args.path), **result)


def cmd_branch_log(args) -> dict:
    entries = _branch_store(args).log(args.name)
    return _result("branch-log", path=str(args.path), count=len(entries), branches=entries)


def cmd_branch_checkout(args) -> dict:
    store = _branch_store(args)
    db = store.checkout(args.name, args.target, overwrite=args.overwrite)
    try:
        result = {
            "branch": args.name,
            "target": str(args.target),
            "count": len(db),
            "dim": db.dim,
        }
    finally:
        db.close()
    return _result("branch-checkout", path=str(args.path), **result)


def cmd_branch_delete(args) -> dict:
    entry = _branch_store(args).delete(args.name, force=args.force)
    return _result("branch-delete", path=str(args.path), branch=entry)


def cmd_branch_gc(args) -> dict:
    result = _branch_store(args).gc(keep=args.keep)
    return _result("branch-gc", path=str(args.path), **result)


def _remote_headers(values) -> dict:
    headers = {}
    for item in values or ():
        if "=" not in item:
            raise ValidationError("--header must be NAME=VALUE")
        name, value = item.split("=", 1)
        if not name:
            raise ValidationError("--header name must not be empty")
        headers[name] = value
    return headers


def _remote_token(args):
    if getattr(args, "token_file", None):
        return Path(args.token_file).read_text(encoding="utf-8").strip() or None
    env = getattr(args, "token_env", None)
    if env:
        return os.environ.get(env) or None
    return None


def _remote_source(args):
    headers = _remote_headers(args.header)
    return HttpRangeSource(args.url, headers=headers, token=_remote_token(args))


def cmd_remote_info(args) -> dict:
    snapshot = RemoteSnapshot(_remote_source(args))
    return _result("remote-info", url=args.url, **snapshot.stats())


def cmd_remote_record(args) -> dict:
    snapshot = RemoteSnapshot(_remote_source(args))
    key, payload, code = snapshot.record(args.index, verify=args.verify)
    return _result(
        "remote-record",
        url=args.url,
        index=args.index,
        key=key,
        payload=payload,
        code=code.hex(),
        stats=snapshot.stats(),
    )


def _read_vectors(path) -> list[list[float]]:
    text = Path(path).read_text(encoding="utf-8")
    try:
        data = json.loads(text, parse_constant=_reject_constant)
    except json.JSONDecodeError:
        data = [
            json.loads(line, parse_constant=_reject_constant)
            for line in text.splitlines()
            if line.strip()
        ]
    if isinstance(data, dict):
        data = data.get("records") or data.get("vectors") or [data]
    vectors = []
    for item in data:
        value = item.get("vector") if isinstance(item, dict) else item
        if not isinstance(value, list):
            raise ValidationError("each vector record needs a vector array")
        vectors.append(value)
    if not vectors:
        raise ValidationError("no vectors found")
    return vectors


def cmd_replicate(args) -> dict:
    if bool(args.target) == bool(args.target_url):
        raise ValidationError("replicate needs exactly one of TARGET or --target-url")
    if args.target_url and args.dim:
        raise ValidationError("--dim only applies to a local target")
    source = MyceliumDB.open(args.source, readonly=True)
    target = None
    try:
        if args.target_url:
            target = HttpReplicationTarget(
                args.target_url,
                collection=args.collection,
                token=_target_token(args),
            )
        else:
            target = MyceliumDB.open(
                args.target, **({"dim": args.dim} if args.dim else {})
            )
        if args.dry_run:
            result = compare(source, target).to_dict()
            result.update(
                applied_writes=0,
                applied_deletes=0,
                batches=0,
                dry_run=True,
                start_after=args.start_after,
                next_after=None,
            )
        else:
            result = replicate(
                source,
                target,
                delete_missing=not args.keep_extra,
                batch_size=args.batch_size,
                start_after=args.start_after,
                expected_count=args.expect_count,
                expected_fit_sha256=args.expect_fit_sha256,
            )
        return _result(
            "replicate",
            source=str(args.source),
            target=args.target or args.target_url,
            **result,
        )
    finally:
        if target is not None:
            target.close()
        source.close()


def _target_token(args):
    if args.target_token_file:
        return Path(args.target_token_file).read_text(encoding="utf-8").strip()
    if args.target_token_env:
        return os.environ.get(args.target_token_env) or None
    return None


def _parse_api_keys(values):
    keys = {}
    for value in values or []:
        token, separator, scope = value.partition(":")
        if not separator or not token or scope not in {"read", "write", "admin"}:
            raise ValidationError("--api-key must be TOKEN:read|write|admin")
        keys[token] = scope
    return keys


def cmd_serve_http(args) -> dict:
    from mycelium_ext.adapters.sql.catalog import Catalog
    from mycelium_ext.adapters.sql.executor import Engine
    from mycelium.service_defaults import (
        apply_index_defaults,
        auto_native_threads,
    )
    from mycelium_ext.connectors.http_api_server import HttpApiServer
    from mycelium_ext.connectors.http_replicas import HttpReplicaCluster

    native_threads = getattr(args, "native_threads", None)
    if native_threads is None and getattr(args, "service_defaults", True):
        native_threads = auto_native_threads(
            args.max_concurrent, workers=args.workers
        )
    native.configure_threads(native_threads)
    for name in ("nprobe", "candidates"):
        value = getattr(args, name, None)
        if value is not None and value < 1:
            raise ValidationError(f"--{name} must be positive")
    api_keys = _parse_api_keys(args.api_key)
    calibration = (
        SearchCalibration.from_receipt(args.calibration)
        if args.calibration is not None
        else None
    )
    if getattr(args, "portable", False) and args.workers > 1:
        raise ValidationError(
            "--portable serves one process; --workers needs a writable snapshot"
        )
    if args.workers < 1:
        raise ValidationError("--workers must be positive")
    if args.workers > 1:
        if not args.read_only:
            raise ValidationError("--workers > 1 requires --read-only")
        cluster = HttpReplicaCluster(
            args.path,
            workers=args.workers,
            host=args.host,
            port=args.port,
            table=args.table,
            key=args.key,
            vector=args.vector,
            token=args.token,
            api_keys=api_keys,
            cors=args.cors,
            max_body=args.max_body,
            max_concurrent=args.max_concurrent,
            request_timeout=args.request_timeout,
            nprobe=args.nprobe,
            candidates=args.candidates,
            rayon_threads=args.native_threads,
            warm_index=args.warm_index,
            preload=args.preload,
            native_in_workers=args.native_in_workers,
            service_defaults=getattr(args, "service_defaults", True),
            calibration=calibration,
            dialect=args.sql_dialect,
        )
        try:
            cluster.start()
            print(
                f"serving mycelium HTTP on http://{cluster.host}:{cluster.port} "
                f"(read-only, {args.workers} workers, "
                f"preloaded={'yes' if cluster.preloaded else 'no'})",
                file=sys.stderr,
            )
            cluster.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            cluster.stop()
        return _result(
            "serve-http",
            host=cluster.host,
            port=cluster.port,
            workers=args.workers,
            preloaded=cluster.preloaded,
        )
    if getattr(args, "portable", False):
        if args.warm_index:
            raise ValidationError(
                "--portable rebuilds its index on open; --warm-index has nothing to save"
            )
        db = MyceliumDB.open_portable(args.path)
    else:
        db = MyceliumDB.open(
            args.path, readonly=args.read_only, warm_index=args.warm_index
        )
    apply_index_defaults(
        db,
        max_concurrent=args.max_concurrent,
        workers=args.workers,
        nprobe=args.nprobe,
        candidates=args.candidates,
        service_defaults=getattr(args, "service_defaults", True),
    )
    engine = Engine(
        db,
        Catalog.from_store(
            db, table=args.table, key=args.key, vector=args.vector
        ),
        dialect=args.sql_dialect,
    )
    server = HttpApiServer(
        db,
        engine=engine,
        host=args.host,
        port=args.port,
        token=args.token,
        api_keys=api_keys,
        cors=args.cors,
        max_body=args.max_body,
        max_concurrent=args.max_concurrent,
        request_timeout=args.request_timeout,
        calibration=calibration,
    )
    try:
        print(
            f"serving mycelium HTTP on http://{server.host}:{server.port} "
            f"({'read-only' if db.readonly else 'read-write'})"
            + (" from a portable snapshot" if getattr(db, "portable", False) else ""),
            file=sys.stderr,
        )
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
        db.close()
    return _result(
        "serve-http",
        host=server.host,
        port=server.port,
        portable=bool(getattr(db, "portable", False)),
    )


def _parse_snapshots(values, directory) -> dict:
    snapshots = {}
    for value in values or []:
        name, separator, path = value.partition("=")
        if not separator or not name or not path:
            raise ValidationError("--snapshot must be NAME=PATH")
        snapshots[name] = path
    if directory:
        root = Path(directory)
        if not root.is_dir():
            raise ValidationError(f"--snapshot-dir is not a directory: {directory}")
        for path in sorted(root.glob("*.mycs4")):
            snapshots.setdefault(path.stem, str(path))
    if not snapshots:
        raise ValidationError(
            "serve-snapshots needs at least one --snapshot or --snapshot-dir"
        )
    return snapshots


def _parse_snapshot_acl(values) -> dict:
    acl = {}
    for value in values or []:
        token, separator, names = value.partition("=")
        if not separator or not token:
            raise ValidationError("--snapshot-allow must be TOKEN=NAME[,NAME]")
        acl[token] = {name for name in names.split(",") if name}
    return acl


def cmd_serve_snapshots(args) -> dict:
    server = SnapshotServer(
        _parse_snapshots(args.snapshot, args.snapshot_dir),
        host=args.host,
        port=args.port,
        token=args.token,
        api_keys=_parse_api_keys(args.api_key),
        snapshot_acl=_parse_snapshot_acl(args.snapshot_allow),
        cors=args.cors,
    )
    try:
        print(
            f"serving {len(server.snapshots)} MYCS4 snapshot(s) on "
            f"http://{server.host}:{server.port}",
            file=sys.stderr,
        )
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
    return _result(
        "serve-snapshots",
        host=server.host,
        port=server.port,
        snapshots=sorted(server.snapshots),
    )


def cmd_vector_shard_train(args) -> dict:
    spec = train_vector_shards(
        _read_vectors(args.input),
        args.shards,
        dim=args.dim,
        metric=args.metric,
        seed=args.seed,
        iterations=args.iterations,
    )
    if args.output:
        Path(args.output).write_text(
            json.dumps(spec.to_dict(), indent=2) + "\n", encoding="utf-8"
        )
    return _result("vector-shard-train", spec=spec.to_dict())


def cmd_vector_shard_route(args) -> dict:
    data = _loads(Path(args.spec).read_text(encoding="utf-8"), "spec")
    spec = VectorShardSpec.from_dict(data)
    vector = _loads(args.vector, "vector")
    return _result(
        "vector-shard-route",
        spec_hash=spec.spec_hash(),
        shard=spec.shard_for(vector),
        route=spec.route(vector, args.nprobe),
    )


def cmd_lane_recommend(args) -> dict:
    if getattr(args, "verified", False):
        threshold = 0.8 if args.min_recall is None else args.min_recall
        try:
            selector = LaneSelector.from_verified_candidates(
                args.candidates,
                min_recall=threshold,
                dim=args.dim,
            )
            choice = selector.select_verified(args.dim, min_recall=threshold)
        except ValueError as exc:
            raise ValidationError(str(exc)) from None
        return _result(
            "lane-recommend",
            dim=args.dim,
            lane=choice.to_dict(),
            source="verified-candidate-ledger",
        )
    selector = (
        LaneSelector.from_file(args.report)
        if args.report
        else LaneSelector.from_default()
    )
    try:
        choice = selector.select(
            args.dim,
            max_bytes=args.max_bytes,
            min_recall=args.min_recall,
            max_mse=args.max_mse,
            kernel=args.kernel,
            prefer=args.prefer,
            index=args.index,
            include_high_recall=args.high_recall,
            near_exact=args.near_exact,
        )
    except ValueError as exc:
        raise ValidationError(str(exc)) from None
    return _result("lane-recommend", dim=args.dim, lane=choice.to_dict())


def cmd_lane_add(args) -> dict:
    spec_data = _loads(args.spec, "--spec")
    if not isinstance(spec_data, dict):
        raise ValidationError("--spec must be a JSON object")
    try:
        spec = LaneSpec.from_dict(spec_data)
    except (KeyError, TypeError, ValueError) as exc:
        raise ValidationError(f"invalid lane spec: {exc}") from None
    metadata = _loads(args.metadata, "--metadata") if args.metadata else None
    try:
        entry = LaneCatalog(args.root).add(spec, metadata, overwrite=args.overwrite)
    except FileExistsError as exc:
        raise ConflictError(str(exc)) from None
    return _result(
        "lane-add", root=str(args.root), lane=entry.to_dict()
    )


def cmd_lane_list(args) -> dict:
    entries = LaneCatalog(args.root).list(args.visibility)
    return _result(
        "lane-list",
        root=str(args.root),
        visibility=args.visibility,
        count=len(entries),
        lanes=[entry.to_dict() for entry in entries],
    )


def cmd_lane_show(args) -> dict:
    entry = LaneCatalog(args.root).get(args.lane_id)
    if entry is None:
        raise NotFoundError(f"lane does not exist: {args.lane_id}")
    return _result("lane-show", root=str(args.root), lane=entry.to_dict())


def cmd_lane_release(args) -> dict:
    catalog = LaneCatalog(args.root)
    metadata = _loads(args.metadata, "--metadata") if args.metadata else None
    try:
        entry = catalog.release(args.lane_id, metadata)
    except KeyError:
        raise NotFoundError(f"lane does not exist: {args.lane_id}") from None
    except FileExistsError as exc:
        raise ConflictError(str(exc)) from None
    except (TypeError, ValueError) as exc:
        raise ValidationError(str(exc)) from None
    return _result(
        "lane-release",
        root=str(args.root),
        released_from=args.lane_id,
        lane=entry.to_dict(),
    )


def _load_lane_result(value) -> dict:
    data = _loads(Path(value).read_text(encoding="utf-8"), "result")
    if not isinstance(data, dict):
        raise ValidationError("result must be a JSON object")
    return data


def _write_json(path_value, payload: dict) -> None:
    path = Path(path_value)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def cmd_lane_bench(args) -> dict:
    try:
        spec = LaneSpec.from_lane_id(args.lane)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"invalid lane id: {exc}") from None
    backend = getattr(args, "backend", "compute")
    command = f"mycelium lane bench {spec.lane_id()} --profile {args.profile}"
    if backend == "store":
        command += " --backend store"
    try:
        submission, receipt = lane_submission(
            spec,
            args.profile,
            args.submitter,
            args.notes,
            command=command,
            backend=backend,
        )
    except (ImportError, RuntimeError, TypeError, ValueError) as exc:
        raise ValidationError(str(exc)) from None
    if not receipt.get("valid"):
        raise ValidationError(
            "bench produced an invalid submission: "
            + "; ".join(receipt.get("errors", []))
        )
    if args.output:
        _write_json(args.output, submission)
    return _result(
        "lane-bench",
        lane_id=spec.lane_id(),
        profile=args.profile,
        backend=backend,
        output=str(args.output) if args.output else None,
        submission=submission,
        receipt=receipt,
    )


def _store_path(args):
    return getattr(args, "store", None) or os.environ.get("MYCELIUM_FORAGE_STORE")


def _with_store(fields: dict, args, chain: str, record) -> dict:
    """Record what this command learned, without losing the command's result."""
    root = _store_path(args)
    if not root:
        return fields
    try:
        store = ColonyStore(root, chain=chain)
        try:
            record(store)
            fields["store"] = store.summary()
        finally:
            store.close()
    except (ColonyStoreError, OSError) as exc:
        fields["store"] = {"ok": False, "error": str(exc)}
    return fields


def _head_after(pushed: dict, status: dict):
    seq = pushed.get("seq")
    return seq if isinstance(seq, int) else status.get("serverSeq")


def cmd_forage_run(args) -> dict:
    signing_key = None
    if args.sign:
        signing_key = os.environ.get(args.signing_key_env, "")
        if not signing_key:
            raise ValidationError(
                f"set {args.signing_key_env} to a base64url Ed25519 key, or drop --sign"
            )
    try:
        summary = run_foray(
            args.foray,
            args.out,
            max_units=args.max_units,
            device=args.device,
            signing_key=signing_key,
            shards=args.shard,
        )
    except (OSError, ValueError) as exc:
        raise ValidationError(str(exc)) from None
    return _result("forage-run", **summary)


def cmd_forage_verify(args) -> dict:
    report = verify_foray(args.out, require_signature=args.require_signature)
    if not report["valid"]:
        raise ValidationError(
            "forage verification failed: " + "; ".join(report["errors"][:3])
        )
    return _result("forage-verify", **report)


def _forage_client(args) -> GistoryClient:
    token = os.environ.get(args.token_env, "")
    if not token:
        raise ValidationError(f"set {args.token_env} to a GS1-... pairing token")
    passphrase = os.environ.get(args.passphrase_env, "")
    if not passphrase:
        raise ValidationError(f"set {args.passphrase_env} to the colony passphrase")
    pairing = parse_pairing_token(token)
    name = args.device_name or socket.gethostname()
    device_id = args.device or device_id_for(name)
    try:
        return GistoryClient(
            relay=args.relay or default_relay(),
            chain_id=pairing.chain_id,
            write_secret=pairing.write_secret,
            device_id=device_id,
            device_name=name,
            passphrase=passphrase,
        )
    except GistoryError as exc:
        raise ValidationError(str(exc)) from None


def _pull_colony(client: GistoryClient) -> tuple[dict, int]:
    pulled = client.pull(include_self=True)
    # A relay stores bytes it cannot read, so a blob that does not decrypt is an
    # error and never a shorter colony.
    failures = pulled.get("failures") or []
    if failures:
        seq = ", ".join(str(item.get("seq")) for item in failures[:3])
        raise GistoryError(f"colony has undecryptable blob(s) at seq {seq}")
    state = empty_colony()
    for record in pulled["records"]:
        state = merge_colony(state, record["data"])
    return state, len(pulled["records"])


def cmd_forage_join(args) -> dict:
    client = _forage_client(args)
    try:
        status = client.handshake()
        state, pulled = _pull_colony(client)
        state = add_device(state, device_id=client.device_id, name=client.device_name)
        pushed = client.push(state)
    except (GistoryError, OSError) as exc:
        raise ValidationError(str(exc)) from None
    result = _result(
        "forage-join",
        chain=client.chain_id,
        device=client.device_id,
        head=status.get("serverSeq"),
        seq=pushed.get("seq"),
        pulled=pulled,
        **colony_counts(state),
    )

    def record(store):
        store.record_handshake(
            relay=client.relay,
            device=client.device_id,
            device_name=client.device_name,
            head=status.get("serverSeq"),
            devices=status.get("devices"),
        )
        store.record_head(_head_after(pushed, status), source="join")

    return _with_store(result, args, client.chain_id, record)


def cmd_forage_status(args) -> dict:
    client = _forage_client(args)
    try:
        status = client.handshake()
        state, pulled = _pull_colony(client)
    except (GistoryError, OSError) as exc:
        raise ValidationError(str(exc)) from None
    devices = status.get("devices") or []
    result = _result(
        "forage-status",
        chain=client.chain_id,
        device=client.device_id,
        head=status.get("serverSeq"),
        roster=len(devices),
        pulled=pulled,
        **colony_counts(state),
    )

    def record(store):
        store.record_handshake(
            relay=client.relay,
            device=client.device_id,
            device_name=client.device_name,
            head=status.get("serverSeq"),
            devices=devices,
        )
        store.record_head(status.get("serverSeq"), source="status")

    return _with_store(result, args, client.chain_id, record)


def cmd_forage_publish(args) -> dict:
    client = _forage_client(args)
    try:
        client.handshake()
        state, pulled = _pull_colony(client)
        receipts = load_receipts(args.dir)
        for receipt in receipts:
            if receipt.get("signature"):
                verify_receipt_signature(receipt)
            elif args.require_signature:
                raise ValidationError(
                    f"receipt {receipt.get('shard')} is unsigned"
                )
        state = add_receipts(state, receipts)
        pushed = client.push(state)
    except (GistoryError, OSError, ValueError) as exc:
        raise ValidationError(str(exc)) from None
    result = _result(
        "forage-publish",
        chain=client.chain_id,
        device=client.device_id,
        seq=pushed.get("seq"),
        pulled=pulled,
        published=len(receipts),
        **colony_counts(state),
    )

    def record(store):
        store.record_receipts(receipts, head=_head_after(pushed, {}))

    return _with_store(result, args, client.chain_id, record)


def cmd_forage_claim(args) -> dict:
    client = _forage_client(args)
    try:
        client.handshake()
        state, pulled = _pull_colony(client)
        foray = load_foray(args.foray)
        claims = select_claims(
            foray,
            state,
            client.device_id,
            count=args.count,
            ttl_minutes=args.expires_minutes,
        )
        if claims:
            state = add_claims(state, claims)
            pushed = client.push(state)
        else:
            pushed = {}
    except (GistoryError, OSError, ValueError) as exc:
        raise ValidationError(str(exc)) from None
    result = _result(
        "forage-claim",
        chain=client.chain_id,
        device=client.device_id,
        seq=pushed.get("seq"),
        pulled=pulled,
        claimed=[claim["shard"] for claim in claims],
        **colony_counts(state),
    )

    def record(store):
        store.record_claims(claims, head=_head_after(pushed, {}))

    return _with_store(result, args, client.chain_id, record)


def cmd_forage_keygen(args) -> dict:
    private, public = generate_keypair()
    return _result(
        "forage-keygen",
        env="MYCELIUM_FORAGE_KEY",
        private_key=private,
        public_key=public,
    )


def cmd_forage_work(args) -> dict:
    try:
        report = work_summary(args.dir)
    except (OSError, ValueError) as exc:
        raise ValidationError(str(exc)) from None
    return _result("forage-work", **report)


def cmd_forage_devices(args) -> dict:
    client = _forage_client(args)
    try:
        status = client.handshake()
        state, pulled = _pull_colony(client)
    except (GistoryError, OSError) as exc:
        raise ValidationError(str(exc)) from None
    result = _result(
        "forage-devices",
        chain=client.chain_id,
        device=client.device_id,
        head=status.get("serverSeq"),
        pulled=pulled,
        **device_view(state, client.device_id),
    )

    def record(store):
        store.record_handshake(
            relay=client.relay,
            device=client.device_id,
            device_name=client.device_name,
            head=status.get("serverSeq"),
            devices=status.get("devices"),
        )
        store.record_head(status.get("serverSeq"), source="devices")

    return _with_store(result, args, client.chain_id, record)


def cmd_forage_store(args) -> dict:
    root = _store_path(args)
    if not root:
        raise ValidationError("set --store or MYCELIUM_FORAGE_STORE to a store directory")
    try:
        store = ColonyStore(root, chain=getattr(args, "chain", None), create=False)
        try:
            summary = store.summary()
            state = store.state()
        finally:
            store.close()
    except (ColonyStoreError, OSError) as exc:
        raise ValidationError(str(exc)) from None
    return _result(
        "forage-store",
        **summary,
        roster=sorted(state["devices"]),
        claimShards=sorted(state["claims"]),
        receiptHashes=sorted(state["receipts"]),
        handshake=state["handshake"],
    )


def cmd_forage_pools(args) -> dict:
    if args.dir:
        try:
            report = pool_progress(args.dir)
        except (OSError, ValueError) as exc:
            raise ValidationError(str(exc)) from None
        return _result(
            "forage-pools",
            default=default_pool(),
            **report,
        )
    rows = pool_summary()
    return _result(
        "forage-pools",
        schema="mycelium-pools@1",
        default=default_pool(),
        pools=rows,
        units=sum(row["units"] for row in rows),
    )


def cmd_forage_symbiont(args) -> dict:
    if args.foray and args.pool:
        raise ValidationError("pass a foray or --pool, not both")
    if args.publish and args.no_publish:
        raise ValidationError("--publish and --no-publish are mutually exclusive")
    name = args.device_name or f"symbiont-{socket.gethostname()}"
    device_id = args.device or symbiont_device(name)
    signing_key = None
    if args.sign:
        signing_key = os.environ.get(args.signing_key_env, "")
        if not signing_key:
            raise ValidationError(f"set {args.signing_key_env} to an Ed25519 seed")
    # Local is the default unless a compute chain is configured or --publish
    # asks for one. A catch-all pool must not require joining a colony.
    publish = bool(args.publish) or (
        not args.no_publish
        and bool(os.environ.get(args.token_env))
        and bool(os.environ.get(args.passphrase_env))
    )
    client = None
    if publish:
        try:
            client = make_client(
                relay=args.relay,
                token_env=args.token_env,
                passphrase_env=args.passphrase_env,
                device_id=device_id,
                device_name=name,
            )
        except (GistoryError, ValueError) as exc:
            raise ValidationError(str(exc)) from None
    config = SymbiontConfig(
        out=Path(args.out),
        foray=Path(args.foray) if args.foray else None,
        pool=args.pool,
        share=args.share,
        max_minutes=args.max_minutes,
        max_units=args.max_units,
        ttl_minutes=args.expires_minutes,
        interval_seconds=args.interval_seconds,
        idle_only=not args.always,
        publish=publish,
        require_signature=args.require_signature,
        device=device_id,
        device_name=name,
    )
    try:
        report = run_symbiont(config, client=client, signing_key=signing_key, once=args.once)
    except (GistoryError, OSError, ValueError) as exc:
        raise ValidationError(str(exc)) from None
    return _result("forage-symbiont", **report)


def cmd_lane_profiles(args) -> dict:
    names = profile_names()
    if args.check:
        rows = check_profiles(names, skip_missing=True)
        mismatched = [row["name"] for row in rows if row.get("ok") is False]
        if mismatched:
            raise ValidationError("profile hash mismatch: " + ", ".join(mismatched))
        return _result("lane-profiles", checked=True, profiles=rows)
    rows = [
        {
            key: profile_info(name).get(key)
            for key in ("name", "kind", "dim", "train_count", "query_count", "source", "hash")
        }
        for name in names
    ]
    return _result("lane-profiles", checked=False, profiles=rows)


def cmd_lane_submit(args) -> dict:
    data = _load_lane_result(args.result)
    receipt = validate_submission_data(data)
    if args.receipt:
        _write_json(args.receipt, receipt)
    if not receipt.get("valid"):
        raise ValidationError(
            "invalid lane submission: " + "; ".join(receipt.get("errors", []))
        )
    return _result(
        "lane-submit",
        result_path=str(args.result),
        valid=True,
        status=receipt["status"],
        receipt=receipt,
    )


def cmd_lane_verify(args) -> dict:
    data = _load_lane_result(args.result)
    receipt = verify_submission(data)
    if args.receipt:
        _write_json(args.receipt, receipt)
    if not receipt.get("valid"):
        raise ValidationError(
            "cannot verify lane submission: " + "; ".join(receipt.get("errors", []))
        )
    return _result(
        "lane-verify",
        result_path=str(args.result),
        valid=True,
        status=receipt["status"],
        receipt=receipt,
    )


def cmd_scan(args) -> dict:
    path = _existing_db(args.path)
    if args.limit <= 0:
        raise ValidationError("--limit must be positive")
    where = None
    if args.where is not None:
        where = _loads(args.where, "--where")
    with _open_db(path, readonly=True) as db:
        page = db.scan(
            prefix=args.prefix,
            where=where,
            limit=args.limit,
            after=args.after,
            before=args.before,
            reverse=args.reverse,
            include_vectors=args.vectors,
            start=args.start,
            end=args.end,
        )
        results = []
        for item in page.items:
            entry = {"key": item.key, "payload": item.payload}
            if item.vector is not None:
                entry["vector"] = [float(value) for value in item.vector]
            results.append(entry)
        return _result(
            "scan",
            path=str(path),
            prefix=args.prefix,
            where=where,
            limit=args.limit,
            after=args.after,
            before=args.before,
            start=args.start,
            end=args.end,
            reverse=args.reverse,
            has_more=page.has_more,
            next_after=page.next_after,
            results=results,
        )


def cmd_warm_index(args) -> dict:
    path = _existing_db(args.path)
    with _open_db(path, readonly=False) as db:
        info = db.warm_index()
    return _result("warm-index", **info)


def cmd_build_payload_index(args) -> dict:
    path = _existing_db(args.path)
    with _open_db(path, readonly=False) as db:
        info = db.build_payload_index()
    return _result("build-payload-index", **info)


def cmd_compact(args) -> dict:
    path = _existing_db(args.path)
    with _open_db(path, readonly=False) as db:
        info = db.compact()
    return _result("compact", **info)


def cmd_stats(args) -> dict:
    path = _existing_db(args.path)
    with _open_db(path, readonly=True) as db:
        stats = db.stats()
    stats["snapshot_bytes"] = path.stat().st_size
    return _result("stats", **stats)


def cmd_export(args) -> dict:
    path = _existing_db(args.path)
    output = Path(args.output)
    if output.resolve() == path.resolve():
        raise ValidationError("export output must differ from the database path")
    with _open_db(path, readonly=False) as db:
        try:
            info = db.export_portable(
                output,
                release_lane=args.release_lane,
                sort_keys=args.sort_keys,
                timestamps=not args.no_timestamps,
                format=args.format,
            )
        except ValueError as exc:
            raise ValidationError(f"portable export failed: {exc}") from None
        except OSError as exc:
            raise ValidationError(f"cannot write {output}: {exc}") from None
    return _result(
        "export",
        path=str(path),
        output=str(output),
        format=info["format"],
        count=info["count"],
        dim=info["dim"],
        lane_visibility=info["lane_visibility"],
        checksum=info["checksum"],
        compressed=info["compressed"],
        file_mb=info["file_mb"],
    )


def cmd_import(args) -> dict:
    source = Path(args.source)
    target = Path(args.path)
    if not source.exists():
        raise NotFoundError(f"portable snapshot does not exist: {source}")
    if source.is_dir():
        raise ValidationError(f"portable snapshot is a directory: {source}")
    if target.exists():
        raise ConflictError(f"target database already exists: {target}")
    lifecycle = getattr(MyceliumDB, "import_portable", None)
    if callable(lifecycle):
        try:
            outcome = lifecycle(source, target)
        except (ValueError, TypeError, KeyError) as exc:
            raise IntegrityError(f"cannot read portable snapshot: {exc}") from None
        if isinstance(outcome, MyceliumDB):
            outcome.close()
    else:
        try:
            snapshot = load_portable(source)
        except (ValueError, TypeError, KeyError) as exc:
            raise IntegrityError(f"cannot read portable snapshot: {exc}") from None
        options = _portable_store_options(snapshot.manifest)
        items = list(snapshot.items())
        with MyceliumDB.open(target, dim=snapshot.dim, **options) as db:
            for start in range(0, len(items), BATCH_SIZE):
                chunk = items[start : start + BATCH_SIZE]
                db.put_many(
                    [key for key, _, _ in chunk],
                    [vector for _, vector, _ in chunk],
                    [payload for _, _, payload in chunk],
                )
    if not target.exists():
        raise IntegrityError(f"import did not create {target}")
    with _open_db(target, readonly=True) as db:
        count, dim = len(db), db.dim
    return _result(
        "import",
        source=str(source),
        path=str(target),
        count=count,
        dim=dim,
    )


def cmd_backup(args) -> dict:
    path = _existing_db(args.path)
    output = Path(args.output)
    if output.resolve() == path.resolve():
        raise ValidationError("backup output must differ from the database path")
    with _open_db(path, readonly=False) as db:
        db.flush()
        lifecycle = getattr(db, "backup", None)
        if callable(lifecycle):
            outcome = lifecycle(output)
            details = outcome if isinstance(outcome, dict) else {}
        else:
            _atomic_copy(Path(db.path), output)
            details = {"bytes": output.stat().st_size}
        count = len(db)
    size = details.get("bytes")
    if size is None:
        try:
            size = output.stat().st_size
        except OSError:
            size = 0
    return _result(
        "backup",
        path=str(path),
        output=str(output),
        count=count,
        bytes=int(size),
    )


def cmd_restore(args) -> dict:
    backup = Path(args.backup)
    target = Path(args.path)
    if not backup.exists():
        raise NotFoundError(f"backup does not exist: {backup}")
    if backup.is_dir():
        raise ValidationError(f"backup is a directory: {backup}")
    if target.exists() and target.resolve() == backup.resolve():
        raise ValidationError("restore target must differ from the backup path")
    if target.exists() and not args.force:
        raise ConflictError(f"target database already exists: {target} (pass --force)")
    _verify_backup(backup)
    lifecycle = getattr(MyceliumDB, "restore", None)
    # A forced overwrite stays on the local copy path so --force is honest even
    # if a lifecycle restore refuses to replace an existing generation.
    if callable(lifecycle) and not (target.exists() and args.force):
        lifecycle(backup, target)
    else:
        lock = FileLock(Path(f"{target}.lock")).acquire()
        try:
            _atomic_copy(backup, target)
            Path(f"{target}.wal").unlink(missing_ok=True)
        finally:
            lock.release()
    if not target.exists():
        raise IntegrityError(f"restore did not create {target}")
    with _open_db(target, readonly=True) as db:
        count, dim = len(db), db.dim
    return _result(
        "restore",
        backup=str(backup),
        path=str(target),
        count=count,
        dim=dim,
    )


def cmd_verify(args) -> dict:
    path = Path(args.path)
    if not path.exists():
        raise NotFoundError(f"database does not exist: {path}")
    if path.is_dir():
        raise ValidationError(f"verify needs a file, not a directory: {path}")
    if _looks_portable(path):
        outcome = _verify_portable(path)
    else:
        outcome = _verify_local(path)
    return _result("verify", path=str(path), **outcome)


# ---------------------------------------------------------------------------
# Parser and output


def _add_json(parser, default):
    parser.add_argument(
        "--json",
        action="store_true",
        default=default,
        help="emit one JSON object",
    )


def _command(subparsers, name: str, help_text: str):
    parser = subparsers.add_parser(name, help=help_text, description=help_text)
    _add_json(parser, argparse.SUPPRESS)
    return parser


def build_parser() -> argparse.ArgumentParser:
    parser = _ArgumentParser(
        prog="mycelium",
        description="Local Mycelium vector database CLI",
        epilog=(
            "Exit codes: 0 ok, 2 usage, 3 not found, 4 locked or conflict, 5 integrity. "
            "Docs: https://docs.creadev.org/mycelium/cli"
        ),
    )
    parser.add_argument(
        "--version", action="version", version=f"mycelium {__version__}"
    )
    _add_json(parser, False)
    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND", required=True)

    init = _command(subparsers, "init", "create a new local database")
    init.add_argument("path")
    init.add_argument("--dim", type=int, required=True)
    init.add_argument(
        "--index",
        choices=INDEX_CHOICES,
        default="auto",
        help="vector index; graph needs mycelium-db[graph]",
    )
    init.add_argument("--nlist", type=int, help="IVF list count")
    init.add_argument("--nprobe", type=int, help="IVF probes per query")
    init.add_argument(
        "--codec",
        choices=CODEC_CHOICES,
        default=None,
        help=(
            "compact codec (packed-d4, packed-e8, packed-residual-e8, scalar-int8, "
            "packed-residual-e8-hp, or packed-residual-e8-e8)"
        ),
    )
    init.add_argument(
        "--residual-bits",
        type=int,
        default=None,
        help=(
            "residual bits per coordinate for residual E8 codecs; high-recall "
            "codecs default to 10"
        ),
    )
    init.add_argument(
        "--lane-visibility",
        choices=LANE_VISIBILITY_CHOICES,
        default="public",
        help="private lanes stay local until an export explicitly releases them",
    )
    init.add_argument(
        "--compact",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="store compact codes (default: on when --dim is a multiple of 8)",
    )
    init.add_argument(
        "--select-lane",
        action="store_true",
        help="opt in to verified-candidate lane selection at creation",
    )
    init.add_argument(
        "--candidates",
        help="verified candidate ledger JSON (default: committed ledger)",
    )
    init.add_argument(
        "--min-recall",
        type=float,
        help="minimum recall@10 for --select-lane (default: 0.8)",
    )
    init.set_defaults(handler=cmd_init)

    put = _command(subparsers, "put", "write one vector")
    put.add_argument("path")
    put.add_argument("--key", required=True)
    put.add_argument("--vector", required=True, help="JSON array")
    put.add_argument("--payload", default=None, help="JSON value")
    put.set_defaults(handler=cmd_put)

    put_many = _command(subparsers, "put-many", "write a JSONL or JSON batch")
    put_many.add_argument("path")
    put_many.add_argument("--file", required=True)
    put_many.set_defaults(handler=cmd_put_many)

    batch = _command(subparsers, "batch", "apply mixed puts and deletes atomically")
    batch.add_argument("path")
    batch_source = batch.add_mutually_exclusive_group(required=True)
    batch_source.add_argument("--file", help="JSON file of operations")
    batch_source.add_argument("--ops", help="JSON array of operations")
    batch.set_defaults(handler=cmd_batch)

    update = _command(subparsers, "update", "replace or merge one record")
    update.add_argument("path")
    update.add_argument("--key", required=True)
    update.add_argument("--vector", help="JSON array")
    update.add_argument("--payload", default=_UNSET, help="replacement JSON payload")
    update.add_argument("--merge-payload", default=_UNSET, help="JSON object to merge")
    update.add_argument("--create", action="store_true", help="create when absent")
    update.set_defaults(handler=cmd_update)

    get = _command(subparsers, "get", "read one record")
    get.add_argument("path")
    get.add_argument("--key", required=True)
    get.set_defaults(handler=cmd_get)

    get_many = _command(subparsers, "get-many", "read several records")
    get_many.add_argument("path")
    get_many.add_argument("--keys", required=True, help="JSON array of keys")
    get_many.set_defaults(handler=cmd_get_many)

    delete = _command(subparsers, "delete", "delete one record")
    delete.add_argument("path")
    delete.add_argument("--key", required=True)
    delete.set_defaults(handler=cmd_delete)

    delete_prefix = _command(
        subparsers, "delete-prefix", "delete keys with a common prefix"
    )
    delete_prefix.add_argument("path")
    delete_prefix.add_argument("--prefix", required=True)
    delete_prefix.add_argument("--limit", type=int, help="delete at most N keys")
    delete_prefix.set_defaults(handler=cmd_delete_prefix)

    clear = _command(subparsers, "clear", "delete every key")
    clear.add_argument("path")
    clear.set_defaults(handler=cmd_clear)

    delete_many = _command(subparsers, "delete-many", "delete several records")
    delete_many.add_argument("path")
    delete_many.add_argument("--keys", required=True, help="JSON array of keys")
    delete_many.set_defaults(handler=cmd_delete_many)

    compare = _command(
        subparsers, "compare-and-set", "write only when the current record matches"
    )
    compare.add_argument("path")
    compare.add_argument("--key", required=True)
    compare.add_argument("--vector", required=True, help="JSON array")
    compare.add_argument("--payload", help="JSON payload")
    compare.add_argument("--expected-payload", default=_UNSET, help="JSON payload")
    compare.add_argument("--expected-vector", default=_UNSET, help="JSON array")
    compare.add_argument("--create", action="store_true", help="create when absent")
    compare.set_defaults(handler=cmd_compare_and_set)

    delete_if = _command(subparsers, "delete-if", "delete only when the current record matches")
    delete_if.add_argument("path")
    delete_if.add_argument("--key", required=True)
    delete_if.add_argument("--expected-payload", default=_UNSET, help="JSON payload")
    delete_if.add_argument("--expected-vector", default=_UNSET, help="JSON array")
    delete_if.set_defaults(handler=cmd_delete_if)

    search = _command(subparsers, "search", "nearest-neighbour search")
    search.add_argument("path")
    search.add_argument("--vector", required=True, help="JSON array")
    search.add_argument("-k", "--k", type=int, default=10, help="number of matches (default: 10)")
    search.add_argument("--where", help="JSON payload predicate")
    search.add_argument(
        "--budget",
        help="JSON query budget: recall_target, latency_budget_ms, bytes_budget, "
        "max_candidates, nprobe, source",
    )
    search.add_argument(
        "--calibration",
        help="mycelium-search-perf@1 receipt for measured plan selection",
    )
    search.add_argument(
        "--source",
        choices=("vectors", "codes"),
        help="score stored vectors or decoded codes",
    )
    search.add_argument(
        "--explain",
        action="store_true",
        help="include the filter plan in the result",
    )
    search.set_defaults(handler=cmd_search)

    branch = _command(subparsers, "branch", "create a named snapshot branch")
    branch.add_argument("path")
    branch.add_argument("name")
    branch.add_argument("--message")
    branch.add_argument("--parent")
    branch.add_argument("--root")
    branch.set_defaults(handler=cmd_branch)

    branches = _command(subparsers, "branches", "list named snapshot branches")
    branches.add_argument("path")
    branches.add_argument("--root")
    branches.set_defaults(handler=cmd_branches)

    branch_log = _command(subparsers, "branch-log", "show branch ancestry")
    branch_log.add_argument("path")
    branch_log.add_argument("name", nargs="?")
    branch_log.add_argument("--root")
    branch_log.set_defaults(handler=cmd_branch_log)

    changes = _command(subparsers, "changes", "read or verify the local change feed")
    changes.add_argument("path")
    changes.add_argument("--feed")
    changes.add_argument("--after", type=int, default=0)
    changes.add_argument("--limit", type=int, default=100)
    changes.add_argument("--consumer")
    changes.add_argument("--checkpoint", action="store_true")
    changes.add_argument("--no-save", action="store_true")
    changes.add_argument("--follow", action="store_true")
    changes.add_argument("--interval", type=float, default=1.0)
    changes.add_argument("--max-polls", type=int, default=0)
    changes.add_argument("--verify", action="store_true")
    changes.add_argument("--prune-keep", type=int)
    changes.set_defaults(handler=cmd_changes)

    backup = _command(
        subparsers, "backup-snapshot", "create a checksummed backup snapshot"
    )
    backup.add_argument("path")
    backup.add_argument("--root")
    backup.add_argument("--name")
    backup.add_argument("--message")
    backup.set_defaults(handler=cmd_backup_store)

    backups = _command(subparsers, "backups", "list backups")
    backups.add_argument("path")
    backups.add_argument("--root")
    backups.set_defaults(handler=cmd_backups)

    backup_show = _command(subparsers, "backup-show", "show one backup manifest")
    backup_show.add_argument("path")
    backup_show.add_argument("name")
    backup_show.add_argument("--root")
    backup_show.set_defaults(handler=cmd_backup_show)

    backup_verify = _command(subparsers, "backup-verify", "verify a backup checksum")
    backup_verify.add_argument("path")
    backup_verify.add_argument("name")
    backup_verify.add_argument("--root")
    backup_verify.set_defaults(handler=cmd_backup_verify)

    backup_restore = _command(
        subparsers, "backup-restore", "restore a backup into a new database"
    )
    backup_restore.add_argument("path")
    backup_restore.add_argument("name")
    backup_restore.add_argument("target")
    backup_restore.add_argument("--root")
    backup_restore.add_argument("--overwrite", action="store_true")
    backup_restore.set_defaults(handler=cmd_backup_restore)

    backup_delete = _command(subparsers, "backup-delete", "delete one backup")
    backup_delete.add_argument("path")
    backup_delete.add_argument("name")
    backup_delete.add_argument("--root")
    backup_delete.set_defaults(handler=cmd_backup_delete)

    backup_prune = _command(subparsers, "backup-prune", "keep only recent backups")
    backup_prune.add_argument("path")
    backup_prune.add_argument("--root")
    backup_prune.add_argument("--keep", type=int, default=10)
    backup_prune.set_defaults(handler=cmd_backup_prune)

    branch_diff = _command(
        subparsers, "branch-diff", "compare two branch snapshots"
    )
    branch_diff.add_argument("path")
    branch_diff.add_argument("left")
    branch_diff.add_argument("right")
    branch_diff.add_argument("--root")
    branch_diff.set_defaults(handler=cmd_branch_diff)

    branch_merge = _command(
        subparsers, "branch-merge", "three-way merge branch snapshots"
    )
    branch_merge.add_argument("path")
    branch_merge.add_argument("base")
    branch_merge.add_argument("left")
    branch_merge.add_argument("right")
    branch_merge.add_argument("target")
    branch_merge.add_argument("--strategy", choices=("fail", "left", "right"), default="fail")
    branch_merge.add_argument("--message")
    branch_merge.add_argument("--root")
    branch_merge.set_defaults(handler=cmd_branch_merge)

    branch_checkout = _command(
        subparsers, "branch-checkout", "restore a branch into a new database"
    )
    branch_checkout.add_argument("path")
    branch_checkout.add_argument("name")
    branch_checkout.add_argument("target")
    branch_checkout.add_argument("--overwrite", action="store_true")
    branch_checkout.add_argument("--root")
    branch_checkout.set_defaults(handler=cmd_branch_checkout)

    branch_delete = _command(subparsers, "branch-delete", "delete a branch")
    branch_delete.add_argument("path")
    branch_delete.add_argument("name")
    branch_delete.add_argument("--force", action="store_true")
    branch_delete.add_argument("--root")
    branch_delete.set_defaults(handler=cmd_branch_delete)

    branch_gc = _command(subparsers, "branch-gc", "prune old branches")
    branch_gc.add_argument("path")
    branch_gc.add_argument("--keep", type=int, default=10)
    branch_gc.add_argument("--root")
    branch_gc.set_defaults(handler=cmd_branch_gc)

    remote_info = _command(
        subparsers, "remote-info", "read a remote MYCS4 manifest with HTTP ranges"
    )
    remote_info.add_argument("url")
    remote_info.add_argument("--header", action="append", help="NAME=VALUE")
    remote_info.add_argument("--token-file")
    remote_info.add_argument("--token-env", default="MYCELIUM_REMOTE_TOKEN")
    remote_info.set_defaults(handler=cmd_remote_info)

    remote_record = _command(
        subparsers, "remote-record", "read one remote MYCS4 record with HTTP ranges"
    )
    remote_record.add_argument("url")
    remote_record.add_argument("index", type=int)
    remote_record.add_argument("--header", action="append", help="NAME=VALUE")
    remote_record.add_argument("--token-file")
    remote_record.add_argument("--token-env", default="MYCELIUM_REMOTE_TOKEN")
    remote_record.add_argument("--verify", action="store_true")
    remote_record.set_defaults(handler=cmd_remote_record)

    replicate = _command(
        subparsers,
        "replicate",
        "incrementally copy one database into a local or HTTP target",
    )
    replicate.add_argument("source")
    replicate.add_argument("target", nargs="?")
    replicate.add_argument("--target-url", help="HTTP API base URL")
    replicate.add_argument("--collection", default="documents")
    replicate.add_argument(
        "--target-token-env",
        default="MYCELIUM_REPLICATION_TOKEN",
        help="environment variable holding the target API token",
    )
    replicate.add_argument("--target-token-file")
    replicate.add_argument("--after", dest="start_after")
    replicate.add_argument("--expect-count", type=int)
    replicate.add_argument("--expect-fit-sha256")
    replicate.add_argument("--keep-extra", action="store_true")
    replicate.add_argument("--batch-size", type=int, default=500)
    replicate.add_argument("--dim", type=int)
    replicate.add_argument("--dry-run", action="store_true")
    replicate.set_defaults(handler=cmd_replicate)

    serve_http = _command(
        subparsers,
        "serve-http",
        "serve the JSON, PostgREST-style, and D1-style SQLite HTTP API",
    )
    serve_http.add_argument("path")
    serve_http.add_argument("--host", default="127.0.0.1")
    serve_http.add_argument("--port", type=int, default=8080)
    serve_http.add_argument("--table", default="documents")
    serve_http.add_argument("--key", default="id")
    serve_http.add_argument("--vector", default="embedding")
    serve_http.add_argument("--token")
    serve_http.add_argument("--api-key", action="append", default=[])
    serve_http.add_argument("--cors", default="*")
    serve_http.add_argument("--max-body", type=int, default=1048576)
    serve_http.add_argument("--native-in-workers", action="store_true")
    serve_http.add_argument(
        "--native-threads",
        type=int,
        help="native scan threads; use 1 for one query per HTTP worker",
    )
    serve_http.add_argument(
        "--no-auto-defaults",
        dest="service_defaults",
        action="store_false",
        help="keep stored index settings and the default native thread pool",
    )
    serve_http.add_argument("--nprobe", type=int)
    serve_http.add_argument("--candidates", type=int)
    serve_http.add_argument(
        "--calibration",
        help="mycelium-search-perf@1 receipt for budgeted searches",
    )
    serve_http.add_argument("--max-concurrent", type=int)
    serve_http.add_argument("--request-timeout", type=float)
    serve_http.add_argument("--workers", type=int, default=1)
    serve_http.add_argument("--warm-index", action="store_true")
    serve_http.add_argument("--no-preload", dest="preload", action="store_false")
    serve_http.add_argument("--read-only", action="store_true")
    serve_http.add_argument(
        "--portable",
        action="store_true",
        help="serve a portable MYCS3/MYCS4 snapshot read-only",
    )
    serve_http.add_argument(
        "--sql-dialect",
        choices=SQL_DIALECT_CHOICES,
        default="postgres",
        help="SQL grammar dialect for /v1/query",
    )
    serve_http.set_defaults(handler=cmd_serve_http)

    serve_snapshots = _command(
        subparsers,
        "serve-snapshots",
        "serve MYCS4 snapshots with scoped bearer tokens and HTTP ranges",
    )
    serve_snapshots.add_argument(
        "--snapshot", action="append", default=[], metavar="NAME=PATH"
    )
    serve_snapshots.add_argument("--snapshot-dir")
    serve_snapshots.add_argument(
        "--snapshot-allow", action="append", default=[], metavar="TOKEN=NAME[,NAME]"
    )
    serve_snapshots.add_argument("--host", default="127.0.0.1")
    serve_snapshots.add_argument("--port", type=int, default=8080)
    serve_snapshots.add_argument("--token")
    serve_snapshots.add_argument("--api-key", action="append", default=[])
    serve_snapshots.add_argument("--cors", default="*")
    serve_snapshots.set_defaults(handler=cmd_serve_snapshots)

    vector_train = _command(
        subparsers, "vector-shard-train", "train vector-aware shard centroids"
    )
    vector_train.add_argument("--input", required=True, help="JSON or JSONL vectors")
    vector_train.add_argument("--shards", type=int, required=True, help="number of shards")
    vector_train.add_argument("--dim", type=int, help="vector dimension (inferred by default)")
    vector_train.add_argument(
        "--metric", choices=("l2", "cosine"), default="l2", help="centroid distance metric"
    )
    vector_train.add_argument("--seed", type=int, default=0, help="k-means seed")
    vector_train.add_argument("--iterations", type=int, default=25, help="k-means iterations")
    vector_train.add_argument("--output", help="write the shard spec JSON here")
    vector_train.set_defaults(handler=cmd_vector_shard_train)

    vector_route = _command(
        subparsers, "vector-shard-route", "route one vector to shard ids"
    )
    vector_route.add_argument("--spec", required=True, help="vector shard spec JSON file")
    vector_route.add_argument("--vector", required=True, help="JSON array")
    vector_route.add_argument(
        "--nprobe", type=int, help="number of shards to probe (default: all)"
    )
    vector_route.set_defaults(handler=cmd_vector_shard_route)

    lane_recommend = _command(
        subparsers, "lane-recommend", "pick a lane from measured Pareto data"
    )
    lane_recommend.add_argument("--dim", type=int, required=True, help="vector dimension")
    lane_recommend.add_argument("--report", help="measured lane report JSON")
    lane_recommend.add_argument("--max-bytes", type=int, help="maximum bytes per code")
    lane_recommend.add_argument("--min-recall", type=float, help="minimum recall@10")
    lane_recommend.add_argument("--max-mse", type=float, help="maximum reconstruction MSE")
    lane_recommend.add_argument(
        "--verified",
        action="store_true",
        help="choose from the verified real-holdout candidate ledger",
    )
    lane_recommend.add_argument(
        "--candidates",
        help="verified candidate ledger JSON (default: committed ledger)",
    )
    lane_recommend.add_argument(
        "--kernel", choices=KERNEL_NAMES, help="codec kernel"
    )
    lane_recommend.add_argument(
        "--high-recall",
        action="store_true",
        help="pick only opt-in high-recall lanes (e8-hp, e8-e8)",
    )
    lane_recommend.add_argument(
        "--near-exact",
        action="store_true",
        help="require near-exact recall and include opt-in high-recall lanes",
    )
    lane_recommend.add_argument(
        "--prefer", choices=("bytes", "recall", "mse", "balanced", "latency"),
        default="balanced",
        help="ranking preference (default: balanced)",
    )
    lane_recommend.add_argument("--index", choices=INDEX_CHOICES[1:])
    lane_recommend.set_defaults(handler=cmd_lane_recommend)

    lane_add = _command(
        subparsers, "lane-add", "add a lane spec to a local catalog"
    )
    lane_add.add_argument("root")
    lane_add.add_argument("--spec", required=True, help="LaneSpec JSON object")
    lane_add.add_argument("--metadata", help="JSON metadata object")
    lane_add.add_argument("--overwrite", action="store_true")
    lane_add.set_defaults(handler=cmd_lane_add)

    lane_list = _command(
        subparsers, "lane-list", "list lanes from a local catalog"
    )
    lane_list.add_argument("root")
    lane_list.add_argument("--visibility", choices=LANE_VISIBILITY_CHOICES)
    lane_list.set_defaults(handler=cmd_lane_list)

    lane_show = _command(
        subparsers, "lane-show", "show one lane from a local catalog"
    )
    lane_show.add_argument("root")
    lane_show.add_argument("lane_id")
    lane_show.set_defaults(handler=cmd_lane_show)

    lane_release = _command(
        subparsers, "lane-release", "release a private lane to the public root"
    )
    lane_release.add_argument("root")
    lane_release.add_argument("lane_id")
    lane_release.add_argument("--metadata", help="JSON metadata object")
    lane_release.set_defaults(handler=cmd_lane_release)

    lane = _command(
        subparsers, "lane", "bench, verify, or submit a data-only lane result"
    )
    lane_actions = lane.add_subparsers(
        dest="lane_command", metavar="ACTION", required=True
    )
    lane_bench = lane_actions.add_parser(
        "bench", help="run one lane on a fixed corpus", description="run one lane on a fixed corpus"
    )
    _add_json(lane_bench, argparse.SUPPRESS)
    lane_bench.add_argument("lane", help="canonical lane id")
    lane_bench.add_argument(
        "--profile",
        choices=profile_names(),
        default="synthetic-64",
        help="fixed corpus profile (default: synthetic-64)",
    )
    lane_bench.add_argument(
        "--backend",
        choices=("compute", "store"),
        default="compute",
        help="evaluation backend (default: compute)",
    )
    lane_bench.add_argument("--submitter", default="community-worker")
    lane_bench.add_argument("--notes", default="")
    lane_bench.add_argument("--output", help="write the submission JSON")
    lane_bench.set_defaults(handler=cmd_lane_bench)

    lane_submit = lane_actions.add_parser(
        "submit", help="validate a data-only lane submission", description="validate a data-only lane submission"
    )
    _add_json(lane_submit, argparse.SUPPRESS)
    lane_submit.add_argument("result", help="submission JSON file")
    lane_submit.add_argument("--receipt", help="write the receipt JSON")
    lane_submit.set_defaults(handler=cmd_lane_submit)

    lane_verify = lane_actions.add_parser(
        "verify", help="re-run and compare a lane submission", description="re-run and compare a lane submission"
    )
    _add_json(lane_verify, argparse.SUPPRESS)
    lane_verify.add_argument("result", help="submission JSON file")
    lane_verify.add_argument("--receipt", help="write the receipt JSON")
    lane_verify.set_defaults(handler=cmd_lane_verify)

    lane_profiles = lane_actions.add_parser(
        "profiles",
        help="list or check named corpus profiles",
        description="list or check named corpus profiles",
    )
    _add_json(lane_profiles, argparse.SUPPRESS)
    lane_profiles.add_argument(
        "--check",
        action="store_true",
        help="rebuild each profile and compare its pinned hash",
    )
    lane_profiles.set_defaults(handler=cmd_lane_profiles)

    forage = _command(subparsers, "forage", "run or verify a pinned foray")
    forage_actions = forage.add_subparsers(
        dest="forage_action", metavar="ACTION", required=True
    )
    forage_run = forage_actions.add_parser(
        "run", help="run a foray into receipts", description="run a foray into receipts"
    )
    _add_json(forage_run, argparse.SUPPRESS)
    forage_run.add_argument("foray", help="foray manifest JSON")
    forage_run.add_argument("--out", required=True, help="receipt directory")
    forage_run.add_argument("--max-units", type=int, help="stop after this many units")
    forage_run.add_argument("--device", default="local", help="device label on receipts")
    forage_run.add_argument("--shard", action="append", help="run only this shard (repeatable)")
    forage_run.add_argument(
        "--sign", action="store_true", help="sign each receipt with an Ed25519 key"
    )
    forage_run.add_argument(
        "--signing-key-env",
        default="MYCELIUM_FORAGE_KEY",
        help="environment variable holding the base64url Ed25519 seed",
    )
    forage_run.set_defaults(handler=cmd_forage_run)

    forage_verify = forage_actions.add_parser(
        "verify",
        help="recompute every receipt in a forage directory",
        description="recompute every receipt in a forage directory",
    )
    _add_json(forage_verify, argparse.SUPPRESS)
    forage_verify.add_argument("out", help="receipt directory")
    forage_verify.add_argument(
        "--require-signature", action="store_true", help="fail on an unsigned receipt"
    )
    forage_verify.set_defaults(handler=cmd_forage_verify)

    def forage_chain_options(parser):
        parser.add_argument(
            "--relay",
            default=None,
            help="Gistory relay origin (default: MYCELIUM_FORAGE_RELAY or the hosted relay)",
        )
        parser.add_argument(
            "--token-env",
            default="MYCELIUM_FORAGE_TOKEN",
            help="environment variable holding the GS1 pairing token",
        )
        parser.add_argument(
            "--passphrase-env",
            default="MYCELIUM_FORAGE_PASSPHRASE",
            help="environment variable holding the colony passphrase",
        )
        parser.add_argument("--device", help="stable device id (default: hash of the name)")
        parser.add_argument("--device-name", help="label shown in the colony roster")
        parser.add_argument(
            "--store",
            default=None,
            help="local colony store directory (default: MYCELIUM_FORAGE_STORE)",
        )

    forage_join = forage_actions.add_parser(
        "join", help="join a colony chain", description="join a colony chain"
    )
    _add_json(forage_join, argparse.SUPPRESS)
    forage_chain_options(forage_join)
    forage_join.set_defaults(handler=cmd_forage_join)

    forage_status = forage_actions.add_parser(
        "status", help="read a colony chain", description="read a colony chain"
    )
    _add_json(forage_status, argparse.SUPPRESS)
    forage_chain_options(forage_status)
    forage_status.set_defaults(handler=cmd_forage_status)

    forage_publish = forage_actions.add_parser(
        "publish",
        help="push receipts into a colony chain",
        description="push receipts into a colony chain",
    )
    _add_json(forage_publish, argparse.SUPPRESS)
    forage_publish.add_argument("dir", help="receipt directory")
    forage_publish.add_argument(
        "--require-signature", action="store_true", help="refuse an unsigned receipt"
    )
    forage_chain_options(forage_publish)
    forage_publish.set_defaults(handler=cmd_forage_publish)

    forage_claim = forage_actions.add_parser(
        "claim",
        help="claim free shards in a colony",
        description="claim free shards in a colony",
    )
    _add_json(forage_claim, argparse.SUPPRESS)
    forage_claim.add_argument("foray", help="foray manifest JSON")
    forage_claim.add_argument(
        "--expires-minutes", type=int, default=15, help="claim lease in minutes"
    )
    forage_claim.add_argument("--count", type=int, default=1, help="shards to claim")
    forage_chain_options(forage_claim)
    forage_claim.set_defaults(handler=cmd_forage_claim)

    forage_keygen = forage_actions.add_parser(
        "keygen",
        help="print a new Ed25519 signing key (store it in a secret manager)",
        description="print a new Ed25519 signing key (store it in a secret manager)",
    )
    _add_json(forage_keygen, argparse.SUPPRESS)
    forage_keygen.set_defaults(handler=cmd_forage_keygen)

    forage_work = forage_actions.add_parser(
        "work",
        help="show receipts already on this device",
        description="show the local work view: receipts grouped by foray and pool",
    )
    _add_json(forage_work, argparse.SUPPRESS)
    forage_work.add_argument(
        "dir", nargs="?", default="haul", help="receipt directory (default: haul)"
    )
    forage_work.set_defaults(handler=cmd_forage_work)

    forage_devices = forage_actions.add_parser(
        "devices",
        help="show the colony device roster",
        description="show the colony roster and each device's claims and receipts",
    )
    _add_json(forage_devices, argparse.SUPPRESS)
    forage_chain_options(forage_devices)
    forage_devices.set_defaults(handler=cmd_forage_devices)

    forage_store = forage_actions.add_parser(
        "store",
        help="read the local colony store without touching the relay",
        description="read the local colony store: handshake, claims, receipts, head",
    )
    _add_json(forage_store, argparse.SUPPRESS)
    forage_store.add_argument(
        "--store",
        default=None,
        help="local colony store directory (default: MYCELIUM_FORAGE_STORE)",
    )
    forage_store.add_argument("--chain", help="expected chain id")
    forage_store.set_defaults(handler=cmd_forage_store)

    forage_pools = forage_actions.add_parser(
        "pools",
        help="list the official public pools",
        description="list the official public pools; '*' combines all of them",
    )
    _add_json(forage_pools, argparse.SUPPRESS)
    forage_pools.add_argument(
        "--dir", help="receipt directory to compare with each pool's unit count"
    )
    forage_pools.set_defaults(handler=cmd_forage_pools)

    forage_symbiont = forage_actions.add_parser(
        "symbiont",
        help="opt in to idle cycles on a foray or official pool",
        description="run a bounded, opt-in symbiont loop",
    )
    _add_json(forage_symbiont, argparse.SUPPRESS)
    forage_symbiont.add_argument("foray", nargs="?", help="foray manifest JSON")
    forage_symbiont.add_argument(
        "--pool",
        help="official pool id or '*' (default when no foray is given)",
    )
    forage_symbiont.add_argument("--out", required=True, help="receipt directory")
    forage_symbiont.add_argument(
        "--share", type=int, default=5, help="duty cycle percent of idle time (1-100)"
    )
    forage_symbiont.add_argument(
        "--max-minutes", type=float, default=30.0, help="active-time cap"
    )
    forage_symbiont.add_argument("--max-units", type=int, help="receipt cap")
    forage_symbiont.add_argument(
        "--expires-minutes", type=int, default=15, help="claim lease in minutes"
    )
    forage_symbiont.add_argument(
        "--interval-seconds", type=float, default=5.0, help="idle poll interval"
    )
    forage_symbiont.add_argument(
        "--always", action="store_true", help="do not wait for idle load"
    )
    forage_symbiont.add_argument(
        "--once", action="store_true", help="run one unit and return (smoke test)"
    )
    forage_symbiont.add_argument(
        "--publish", action="store_true", help="publish to the configured compute chain"
    )
    forage_symbiont.add_argument(
        "--no-publish", action="store_true", help="run locally and do not use a chain"
    )
    forage_symbiont.add_argument(
        "--require-signature", action="store_true", help="refuse an unsigned receipt"
    )
    forage_symbiont.add_argument(
        "--sign", action="store_true", help="sign receipts with the seed in the key env"
    )
    forage_symbiont.add_argument(
        "--signing-key-env",
        default="MYCELIUM_SYMBIONT_KEY",
        help="environment variable holding the Ed25519 seed",
    )
    forage_symbiont.add_argument(
        "--relay",
        default=None,
        help="compute-chain relay (default: MYCELIUM_FORAGE_RELAY)",
    )
    forage_symbiont.add_argument(
        "--token-env",
        default="MYCELIUM_SYMBIONT_TOKEN",
        help="environment variable holding the compute-chain pair token",
    )
    forage_symbiont.add_argument(
        "--passphrase-env",
        default="MYCELIUM_SYMBIONT_PASSPHRASE",
        help="environment variable holding the compute-chain passphrase",
    )
    forage_symbiont.add_argument("--device", help="stable symbiont device id")
    forage_symbiont.add_argument("--device-name", help="symbiont roster label")
    forage_symbiont.set_defaults(handler=cmd_forage_symbiont)

    update_range = _command(
        subparsers, "update-range", "update payloads for keys in [start, end)"
    )
    update_range.add_argument("path")
    update_range.add_argument("--start", help="inclusive lower key bound")
    update_range.add_argument("--end", help="exclusive upper key bound")
    update_range.add_argument("--payload", help="replacement payload JSON")
    update_range.add_argument("--merge-payload", help="payload JSON to shallow-merge")
    update_range.set_defaults(handler=cmd_update_range)

    update_where = _command(
        subparsers, "update-where", "update records matching a filter"
    )
    update_where.add_argument("path")
    update_where.add_argument("--where", required=True, help="JSON payload filter")
    update_where.add_argument("--payload", help="replacement JSON payload")
    update_where.add_argument("--merge-payload", help="shallow-merge JSON object")
    update_where.set_defaults(handler=cmd_update_where)

    count = _command(subparsers, "count", "count records, optionally filtered")
    count.add_argument("path")
    count.add_argument("--where", help="JSON payload filter")
    count.add_argument("--prefix", help="only keys with this prefix")
    count.add_argument("--start", help="inclusive lower key bound")
    count.add_argument("--end", help="exclusive upper key bound")
    count.add_argument("--after", help="exclusive lower key cursor")
    count.add_argument("--before", help="exclusive upper key bound")
    count.set_defaults(handler=cmd_count)

    delete_range = _command(
        subparsers, "delete-range", "delete keys in [start, end)"
    )
    delete_range.add_argument("path")
    delete_range.add_argument("--start", help="inclusive lower key bound")
    delete_range.add_argument("--end", help="exclusive upper key bound")
    delete_range.set_defaults(handler=cmd_delete_range)

    delete_where = _command(subparsers, "delete-where", "delete records matching a filter")
    delete_where.add_argument("path")
    delete_where.add_argument("--where", required=True, help="JSON payload filter")
    delete_where.set_defaults(handler=cmd_delete_where)

    scan = _command(subparsers, "scan", "scan records in key order")
    scan.add_argument("path")
    scan.add_argument("--prefix", help="only keys with this prefix")
    scan.add_argument("--where", help="JSON payload predicate")
    scan.add_argument("--limit", type=int, default=100)
    scan.add_argument("--start", help="inclusive lower key bound")
    scan.add_argument("--end", help="exclusive upper key bound")
    scan.add_argument("--after", help="exclusive key cursor")
    scan.add_argument("--before", help="exclusive upper key bound")
    scan.add_argument("--reverse", action="store_true")
    scan.add_argument("--vectors", action="store_true", help="include vectors")
    scan.set_defaults(handler=cmd_scan)

    warm_index = _command(
        subparsers, "warm-index", "build and persist the configured index"
    )
    warm_index.add_argument("path")
    warm_index.set_defaults(handler=cmd_warm_index)

    payload_index = _command(
        subparsers,
        "build-payload-index",
        "build and persist the payload index",
    )
    payload_index.add_argument("path")
    payload_index.set_defaults(handler=cmd_build_payload_index)

    compact = _command(subparsers, "compact", "flush the WAL into the snapshot")
    compact.add_argument("path")
    compact.set_defaults(handler=cmd_compact)

    stats = _command(subparsers, "stats", "show database metadata")
    stats.add_argument("path")
    stats.set_defaults(handler=cmd_stats)

    export = _command(subparsers, "export", "write a portable MYCS3 or MYCS4 snapshot")
    export.add_argument("path")
    export.add_argument("output")
    export.add_argument(
        "--format",
        choices=("mycs3", "mycs4"),
        default="mycs3",
        help="portable container (MYCS3 default; MYCS4 adds a section directory)",
    )
    export.add_argument(
        "--release-lane",
        action="store_true",
        help="publish a private lane recipe in the exported manifest",
    )
    export.add_argument(
        "--sort-keys",
        action="store_true",
        help="write records in key order for a reproducible export",
    )
    export.add_argument(
        "--no-timestamps",
        action="store_true",
        help="omit the volatile created timestamp",
    )
    export.set_defaults(handler=cmd_export)

    import_ = _command(
        subparsers, "import", "create a local database from a portable snapshot"
    )
    import_.add_argument("source")
    import_.add_argument("path")
    import_.set_defaults(handler=cmd_import)

    backup = _command(subparsers, "backup", "copy a consistent local snapshot")
    backup.add_argument("path")
    backup.add_argument("output")
    backup.set_defaults(handler=cmd_backup)

    restore = _command(subparsers, "restore", "restore a local backup")
    restore.add_argument("backup")
    restore.add_argument("path")
    restore.add_argument("--force", action="store_true")
    restore.set_defaults(handler=cmd_restore)

    verify = _command(subparsers, "verify", "verify a local or portable database")
    verify.add_argument("path")
    verify.set_defaults(handler=cmd_verify)

    return parser


def _human(data: dict) -> str:
    command = data["command"]
    if command == "init":
        codec = data.get("codec")
        return (
            f"created {data['path']} dim={data['dim']} index={data['index']} "
            f"compact={str(data['compact']).lower()}"
            + (f" codec={codec}" if codec else "")
            + (
                f" visibility={data['lane_visibility']}"
                if data.get("lane_visibility")
                else ""
            )
        )
    if command == "put":
        return f"put {data['key']} ({data['count']} records)"
    if command == "put-many":
        return f"put {data['written']} records ({data['count']} total)"
    if command == "batch":
        return (
            f"applied {data['written']} writes, deleted {data['deleted']} "
            f"({data['count']} records)"
        )
    if command == "update":
        return (
            f"updated {data['key']} ({data['count']} records)"
            if data["updated"]
            else f"unchanged {data['key']} ({data['count']} records)"
        )
    if command == "get":
        return "\n".join(
            [
                f"{data['key']} dim={data['dim']}",
                f"vector: {json.dumps(data['vector'])}",
                f"payload: {json.dumps(data['payload'])}",
            ]
        )
    if command == "get-many":
        lines = [
            f"{data['requested']} requested, {data['found']} found",
        ]
        for item in data["results"]:
            if not item["found"]:
                lines.append(f"{item['key']}: missing")
            else:
                lines.append(
                    f"{item['key']}: vector={json.dumps(item['vector'])} "
                    f"payload={json.dumps(item['payload'])}"
                )
        return "\n".join(lines)
    if command == "delete":
        return f"deleted {data['key']} ({data['count']} records)"
    if command == "delete-prefix":
        return f"deleted {data['deleted']} keys with prefix {data['prefix']!r} ({data['count']} records)"
    if command == "clear":
        return f"deleted {data['deleted']} keys ({data['count']} records)"
    if command == "delete-many":
        return f"deleted {data['deleted']} records ({data['count']} remain)"
    if command == "compare-and-set":
        return (
            f"updated {data['key']} ({data['count']} records)"
            if data["updated"]
            else f"unchanged {data['key']} ({data['count']} records)"
        )
    if command == "delete-if":
        return (
            f"deleted {data['key']} ({data['count']} records)"
            if data["deleted"]
            else f"unchanged {data['key']} ({data['count']} records)"
        )
    if command == "search":
        plan = data.get("plan")
        if plan is not None:
            prefix = f"plan: {plan['mode']} candidates={plan['candidate_count']}\n"
        else:
            prefix = ""
        if not data["results"]:
            return prefix + "no matches"
        return prefix + "\n".join(
            f"{position}. {match['key']} distance={match['distance']:.6f} "
            f"payload={json.dumps(match['payload'])}"
            for position, match in enumerate(data["results"], 1)
        )
    if command == "update-range":
        return f"updated {data['updated']} records ({data['count']} remain)"
    if command == "update-where":
        return f"updated {data['updated']} records ({data['count']} remain)"
    if command == "count":
        return f"count: {data['count']}" + (
            f" where={json.dumps(data['where'])}" if data["where"] is not None else ""
        )
    if command == "delete-range":
        return f"deleted {data['deleted']} records ({data['count']} remain)"
    if command == "delete-where":
        return f"deleted {data['deleted']} records ({data['count']} remain)"
    if command == "branch":
        branch = data["branch"]
        return (
            f"created branch {branch['name']} "
            f"({branch['count']} records, parent={branch['parent']})"
        )
    if command == "branches":
        return f"{data['count']} branch(es), head={data['head']}"
    if command == "branch-log":
        return " -> ".join(entry["name"] for entry in data["branches"])
    if command == "changes":
        if data.get("verify") is not None:
            verdict = data["verify"]
            return (
                "ok"
                if verdict["ok"]
                else f"verify failed: {len(verdict['errors'])} error(s)"
            )
        if data.get("prune") is not None:
            return f"pruned {len(data['prune']['removed'])} segment(s)"
        text = f"{len(data['changes'])} changes, last_seq={data['last_seq']}"
        if data.get("checkpoint"):
            text += f", checkpoint={data['checkpoint']['seq']}"
        return text
    if command == "backup-snapshot":
        return f"created backup {data['backup']['name']} ({data['backup']['count']} records)"
    if command == "backups":
        return f"{len(data['backups'])} backups"
    if command == "backup-show":
        return f"backup {data['backup']['name']} ({data['backup']['count']} records)"
    if command == "backup-verify":
        return f"backup {data['name']} {'ok' if data['ok'] else 'BAD'}"
    if command == "backup-restore":
        return f"restored {data['name']} to {data['target']}"
    if command == "backup-delete":
        return f"deleted backup {data['name']}"
    if command == "backup-prune":
        return f"kept={len(data['kept'])} removed={len(data['removed'])}"
    if command == "branch-diff":
        counts = data["counts"]
        return (
            f"added={counts['added']} removed={counts['removed']} "
            f"changed={counts['changed']}"
        )
    if command == "branch-merge":
        return (
            f"merged into {data['branch']['name']} "
            f"({data['applied']} records, {len(data['conflicts'])} conflicts)"
        )
    if command == "branch-checkout":
        return (
            f"checked out {data['branch']} to {data['target']} "
            f"({data['count']} records)"
        )
    if command == "branch-delete":
        return f"deleted branch {data['branch']['name']}"
    if command == "branch-gc":
        return (
            f"kept {len(data['kept'])} branch(es), "
            f"removed {len(data['removed'])}"
        )
    if command == "remote-info":
        return (
            f"remote {data['format']} count={data['count']} dim={data['dim']} "
            f"bytes={data['bytes_read']} requests={data['requests']}"
        )
    if command == "remote-record":
        return (
            f"remote record {data['index']} key={data['key']} "
            f"bytes={data['stats']['bytes_read']}"
        )
    if command == "replicate":
        text = (
            f"writes={data['applied_writes']} deletes={data['applied_deletes']} "
            f"same={data['same']} batches={data['batches']}"
        )
        if data.get("next_after"):
            text += f" next={data['next_after']}"
        if data["dry_run"]:
            text += " (dry run)"
        return text
    if command == "serve-http":
        return f"HTTP API stopped ({data['host']}:{data['port']})"
    if command == "serve-snapshots":
        return (
            f"snapshot server stopped ({data['host']}:{data['port']}, "
            f"{len(data['snapshots'])} snapshot(s))"
        )
    if command == "vector-shard-train":
        spec = data["spec"]
        digest = VectorShardSpec.from_dict(spec).spec_hash()
        return (
            f"trained {spec['shards']} shards dim={spec['dim']} "
            f"hash={digest[:12]}"
        )
    if command == "vector-shard-route":
        return f"shard={data['shard']} route={data['route']}"
    if command == "lane-recommend":
        lane = data["lane"]
        return (
            f"recommended {lane['lane_id']} index={lane['index']} "
            f"({lane['reason']})"
        )
    if command == "lane-add":
        lane = data["lane"]
        return (
            f"added lane {lane['lane_id']} ({lane['visibility']}) "
            f"at {lane['path']}"
        )
    if command == "lane-list":
        return f"{data['count']} lane(s) under {data['root']}"
    if command == "lane-show":
        lane = data["lane"]
        return (
            f"{lane['lane_id']} {lane['visibility']} "
            f"hash={lane['spec_hash'][:12]}"
        )
    if command == "lane-release":
        lane = data["lane"]
        return (
            f"released {data['released_from']} as {lane['lane_id']} "
            f"({lane['visibility']})"
        )
    if command == "lane-bench":
        receipt = data["receipt"]
        metrics = data["submission"]["metrics"]
        suffix = f", wrote {data['output']}" if data.get("output") else ""
        extra = (
            f", recall@10 {metrics['recall_at_10']:.4f}"
            if "recall_at_10" in metrics
            else ""
        )
        return (
            f"benched {data['lane_id']} on {data['profile']}: {receipt['status']} "
            f"({metrics['bytes_per_code']} B, MSE {metrics['mse']:.8f}{extra}){suffix}"
        )
    if command in ("lane-submit", "lane-verify"):
        receipt = data["receipt"]
        label = "submitted" if command == "lane-submit" else "verified"
        lane = receipt.get("lane_id") or "lane"
        return f"{label} {lane} ({receipt['status']}): {data['result_path']}"
    if command == "scan":
        lines = [
            f"scan: {len(data['results'])} records "
            f"has_more={str(data['has_more']).lower()}"
            + (f" next_after={data['next_after']!r}" if data["next_after"] else "")
        ]
        for item in data["results"]:
            line = f"{item['key']} payload={json.dumps(item['payload'])}"
            if "vector" in item:
                line += f" vector={json.dumps(item['vector'])}"
            lines.append(line)
        return "\n".join(lines)
    if command == "warm-index":
        return (
            f"warmed {data['index']} index for {data['path']} "
            f"({data['count']} records, {data['snapshot_bytes']} bytes)"
        )
    if command == "build-payload-index":
        return (
            f"built payload index for {data['path']} "
            f"({data['fields']} fields, {data['values']} values, "
            f"{data['postings']} postings, persisted={str(data['persisted']).lower()})"
        )
    if command == "compact":
        text = (
            f"compacted {data['wal_bytes']} WAL bytes into "
            f"{data['snapshot_bytes']} snapshot bytes ({data['count']} records)"
        )
        selection = data.get("lane_selection")
        if isinstance(selection, dict):
            lane = selection.get("selected_lane") or "default"
            text += f" [lane: {lane} ({selection.get('reason')})]"
        return text
    if command == "stats":
        return "\n".join(
            f"{key}: {value}"
            for key, value in data.items()
            if key not in {"schema", "ok", "command"}
        )
    if command == "export":
        return (
            f"exported {data['count']} records to {data['output']} "
            f"({data['format']}, {data['file_mb']} MB, "
            f"visibility={data['lane_visibility']})"
        )
    if command == "import":
        return (
            f"imported {data['count']} records from {data['source']} "
            f"into {data['path']} dim={data['dim']}"
        )
    if command == "backup":
        return (
            f"backed up {data['count']} records to {data['output']} "
            f"({data['bytes']} bytes)"
        )
    if command == "restore":
        return (
            f"restored {data['backup']} to {data['path']} "
            f"({data['count']} records, dim {data['dim']})"
        )
    if command == "verify":
        return (
            f"verified {data['path']} ({data['kind']}, "
            f"{data['count']} records, dim {data['dim']})"
        )
    if command == "forage-work":
        if not data["receipts"]:
            return f"work {data['dir']}: no receipts"
        lines = [
            f"work {data['dir']}: {data['receipts']} receipts "
            f"({data['signed']} signed, {data['unsigned']} unsigned)"
        ]
        for row in data["forays"]:
            lines.append(
                f"{row['pool'] or '-':<24} {row['foray']:<36} "
                f"units {row['units']:>4} signed {row['signed']:>4} "
                f"lane {', '.join(row['lanes'])}"
            )
        return "\n".join(lines)
    if command == "forage-devices":
        lines = [
            f"devices on {data['chain']}: {data['roster']} "
            f"(this device: {data['thisDevice']})"
        ]
        for row in data["devices"]:
            lines.append(
                f"{'*' if row['this'] else ' '} {row['name']:<24} "
                f"{row['id']:<16} claims {row['claims']:>3} "
                f"receipts {row['receipts']:>4} shard {row['currentShard'] or '-'}"
            )
        return "\n".join(lines)
    if command == "forage-pools" and "done" in data:
        lines = [
            f"pools: {data['done']}/{data['units']} units done, "
            f"{data['receipts']} receipts in {data['dir']}"
        ]
        for row in data["pools"]:
            lines.append(
                f"{row['id']:<12} {row['foray']:<36} "
                f"done {row['done']:>3}/{row['units']:<3} signed {row['signed']:>3}"
            )
        return "\n".join(lines)
    if command == "forage-symbiont":
        return (
            f"symbiont ran {data['units']} unit(s), "
            f"{data['activeSeconds']:.1f}s active, stopped={data['stopped']}"
        )
    return json.dumps(data)


def _emit(data: dict, json_mode: bool) -> None:
    if json_mode:
        print(json.dumps(data, indent=2))
    else:
        print(_human(data))


def _emit_error(error: CliError, json_mode: bool, command) -> None:
    if json_mode:
        print(
            json.dumps(
                {
                    "schema": SCHEMA,
                    "ok": False,
                    "command": command,
                    "error": {"code": error.code, "message": str(error)},
                },
                indent=2,
            )
        )
    else:
        print(f"mycelium: {error}", file=sys.stderr)


def main(argv=None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    json_mode = "--json" in arguments
    command = None
    try:
        args = build_parser().parse_args(arguments)
        json_mode = bool(getattr(args, "json", False))
        command = args.command
        data = args.handler(args)
        _emit(data, json_mode)
        return EXIT_OK
    except SystemExit as exc:  # --help and --version
        return int(exc.code or 0)
    except CliError as exc:
        error = exc
    except DatabaseLockedError as exc:
        error = LockedError(str(exc))
    except KeyError as exc:
        key = exc.args[0] if exc.args else ""
        error = NotFoundError(f"key not found: {key!r}")
    except FileNotFoundError as exc:
        error = NotFoundError(str(exc))
    except PermissionError as exc:
        error = ConflictError(str(exc))
    except ReplicationConflict as exc:
        error = ConflictError(str(exc))
    except ReplicationError as exc:
        resume = getattr(exc, "resume_after", None)
        suffix = f" (resume after {resume!r})" if resume else ""
        error = IntegrityError(f"{exc}{suffix}")
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        error = ValidationError(str(exc))
    except OSError as exc:
        error = ValidationError(str(exc))
    except Exception as exc:  # pragma: no cover - unexpected bug
        error = InternalError(f"internal error: {exc}")
    _emit_error(error, json_mode, command)
    return error.exit_code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
