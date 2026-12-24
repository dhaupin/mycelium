"""Data-only algorithm registry for community codec lanes.

The registry describes built-in codec families and their parameter grids. It
never imports or executes code named by a manifest, submission, or corpus file.
Third-party proposals are JSON metadata plus measurements; they can be
evaluated only after a maintainer registers an in-process implementation.
"""

from __future__ import annotations

import copy
import importlib
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ALGORITHM_SCHEMA = "mycelium-algo-submission@1"
SCHEMA_VERSION = 1
SCHEMA_PATH = (
    Path(__file__).resolve().parents[2] / "schemas" / "algo_submission.schema.json"
)

ID_PATTERN = re.compile(r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)+$")
FAMILY_PATTERN = re.compile(r"^[a-z][a-z0-9_-]*$")
CODEC_ID_PATTERN = re.compile(r"^[a-z][a-z0-9-]*$")
PARAM_KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
FORBIDDEN_KEYS = frozenset(
    {
        "callable",
        "class",
        "code",
        "command",
        "commands",
        "entrypoint",
        "entry_point",
        "eval",
        "exec",
        "factory",
        "function",
        "hook",
        "hooks",
        "import",
        "imports",
        "lambda",
        "module",
        "modules",
        "path",
        "paths",
        "script",
        "scripts",
        "shell",
        "source",
        "sources",
        "subprocess",
        "url",
        "urls",
    }
)
STATUS_VALUES = frozenset({"stable", "pilot", "experimental", "submission"})
PROPOSAL_TYPES = ("codec", "transform", "fit")
TRANSFORM_NAMES = ("identity", "hadamard", "orthogonal", "permutation", "dct")
FIT_NAMES = (
    "per-block-center-scale",
    "coordinate-standardize",
    "global-standardize",
    "per-block-standardize",
)
SEEDLESS_TRANSFORMS = ("identity", "dct")
DEFAULT_PROPOSAL_TYPE = "codec"
DEFAULT_TRANSFORM = "identity"
DEFAULT_TRANSFORM_SEED = 0
DEFAULT_FIT = "per-block-center-scale"
MAX_DEPTH = 8
MAX_NODES = 4096
MAX_STRING = 8192
MAX_CONFIGS = 128


class ManifestError(ValueError):
    """A manifest or data-only submission is malformed or unsafe."""


def _check_json_value(
    value: Any,
    path: str,
    *,
    depth: int = 0,
    state: dict[str, int] | None = None,
) -> None:
    if state is None:
        state = {"nodes": 0, "stack": set()}
    state["nodes"] += 1
    if state["nodes"] > MAX_NODES:
        raise ManifestError(f"{path} exceeds the {MAX_NODES} node limit")
    if depth > MAX_DEPTH:
        raise ManifestError(f"{path} exceeds the {MAX_DEPTH} depth limit")
    if value is None or isinstance(value, bool):
        return
    if isinstance(value, int):
        if abs(value) > 2**53:
            raise ManifestError(f"{path} is outside safe JSON integer range")
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ManifestError(f"{path} must be finite JSON data")
        return
    if isinstance(value, str):
        if len(value) > MAX_STRING:
            raise ManifestError(f"{path} exceeds the string length limit")
        return
    if isinstance(value, (list, tuple)):
        identity = id(value)
        if identity in state["stack"]:
            raise ManifestError(f"{path} is circular")
        state["stack"].add(identity)
        try:
            if len(value) > MAX_NODES:
                raise ManifestError(f"{path} is too large")
            for index, item in enumerate(value):
                _check_json_value(
                    item, f"{path}[{index}]", depth=depth + 1, state=state
                )
        finally:
            state["stack"].remove(identity)
        return
    if isinstance(value, dict):
        identity = id(value)
        if identity in state["stack"]:
            raise ManifestError(f"{path} is circular")
        state["stack"].add(identity)
        try:
            if len(value) > MAX_NODES:
                raise ManifestError(f"{path} is too large")
            for key, item in value.items():
                if not isinstance(key, str):
                    raise ManifestError(f"{path} has a non-string object key")
                if key.lower() in FORBIDDEN_KEYS:
                    raise ManifestError(
                        f"{path}.{key} is a forbidden data-only field"
                    )
                _check_json_value(
                    item, f"{path}.{key}", depth=depth + 1, state=state
                )
        finally:
            state["stack"].remove(identity)
        return
    raise ManifestError(f"{path} has unsupported JSON type {type(value).__name__}")


def validate_json_safe(value: Any, path: str = "manifest") -> Any:
    """Validate strict JSON shape and reject executable/importable fields."""
    _check_json_value(value, path)
    return value


@dataclass(frozen=True)
class AlgorithmEntry:
    """One algorithm family in the data-only registry.

    ``configs`` are parameter objects, not executable payloads. The arena
    resolves ``codec_id`` through the in-process codec registry.
    """

    id: str
    version: int
    family: str
    codec_id: str
    status: str
    description: str
    bytes_formula: str
    dim_multiple: int = 1
    configs: tuple[dict[str, Any], ...] = ()
    source: str = "builtin"
    notes: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_manifest(self) -> dict[str, Any]:
        data = {
            "id": self.id,
            "version": self.version,
            "family": self.family,
            "codec_id": self.codec_id,
            "status": self.status,
            "description": self.description,
            "bytes_formula": self.bytes_formula,
            "dim_multiple": self.dim_multiple,
            "configs": [copy.deepcopy(dict(config)) for config in self.configs],
            "source": self.source,
            "notes": self.notes,
            "metadata": copy.deepcopy(self.metadata),
        }
        # ``source`` is an internal registry fact (builtin/optional/submission),
        # not executable submission data. Validate every other field strictly.
        validate_json_safe(
            {key: value for key, value in data.items() if key != "source"},
            f"algorithm {self.id!r}",
        )
        if not isinstance(self.source, str) or len(self.source) > 64:
            raise ManifestError("algorithm source must be a short string")
        return data


def _config(bits: int | None = None, base_bits: int | None = None, residual_bits: int | None = None) -> dict[str, int]:
    config: dict[str, int] = {}
    if bits is not None:
        config["bits"] = int(bits)
    if base_bits is not None:
        config["base_bits"] = int(base_bits)
    if residual_bits is not None:
        config["residual_bits"] = int(residual_bits)
    return config


def _builtin_entries() -> dict[str, AlgorithmEntry]:
    d4_bits = [_config(bits=value) for value in range(2, 9)]
    e8_bits = [_config(bits=value) for value in range(2, 9)]
    residual_pairs = [
        (4, 4),
        (5, 3),
        (5, 5),
        (5, 7),
        (6, 2),
        (6, 4),
        (6, 5),
        (6, 6),
        (6, 7),
        (6, 8),
        (7, 4),
        (7, 5),
        (7, 7),
        (8, 3),
        (8, 5),
        (8, 8),
    ]
    return {
        "d4.packed": AlgorithmEntry(
            id="d4.packed",
            version=1,
            family="d4",
            codec_id="packed-d4",
            status="stable",
            description="Packed D4 lattice code with per-block center and scale.",
            bytes_formula="ceil(dim * bits / 8)",
            dim_multiple=4,
            configs=tuple(d4_bits),
            metadata={"supported_bits": "2..8", "default_bits": 6},
        ),
        "e8.packed": AlgorithmEntry(
            id="e8.packed",
            version=1,
            family="e8",
            codec_id="packed-e8",
            status="stable",
            description="Packed E8 base codec with per-block center and scale.",
            bytes_formula="ceil((dim / 8) * (8 * bits + 1) / 8)",
            dim_multiple=8,
            configs=tuple(e8_bits),
            metadata={"supported_bits": "2..8", "default_bits": 6},
        ),
        "e8.residual": AlgorithmEntry(
            id="e8.residual",
            version=1,
            family="e8",
            codec_id="packed-residual-e8",
            status="stable",
            description="E8 base code plus per-vector packed scalar residual.",
            bytes_formula=(
                "ceil((dim / 8) * (8 * base_bits + 1) / 8) "
                "+ ceil(dim * residual_bits / 8) + 4"
            ),
            dim_multiple=8,
            configs=tuple(
                _config(base_bits=base, residual_bits=residual)
                for base, residual in residual_pairs
            ),
            metadata={
                "supported_base_bits": "2..8",
                "supported_residual_bits": "2..8",
                "default": {"base_bits": 6, "residual_bits": 5},
            },
            notes="Default compact lane family. The arena grid is curated for speed.",
        ),
        "scalar.int8": AlgorithmEntry(
            id="scalar.int8",
            version=1,
            family="scalar",
            codec_id="scalar-int8",
            status="pilot",
            description="Per-dimension scalar int8 quantization with affine fit.",
            bytes_formula="dim",
            dim_multiple=1,
            configs=({},),
            metadata={"supported_bits": "8"},
            notes="Pilot codec; not a default lane.",
        ),
    }


def _normalize_config(config: Any) -> dict[str, Any]:
    if config is None:
        return {}
    if not isinstance(config, dict):
        raise ManifestError("algorithm config must be an object")
    validate_json_safe(config, "algorithm config")
    for key in config:
        if not isinstance(key, str) or not PARAM_KEY_PATTERN.match(key):
            raise ManifestError(f"invalid algorithm parameter name: {key!r}")
    return copy.deepcopy(config)


def _entry_from_object(item: Any) -> AlgorithmEntry:
    if isinstance(item, AlgorithmEntry):
        return item
    if isinstance(item, dict):
        configs = item.get("configs")
        if configs is None:
            configs = [{}]
        return AlgorithmEntry(
            id=item.get("id", ""),
            version=item.get("version", 1),
            family=item.get("family", ""),
            codec_id=item.get("codec_id", item.get("codec", "")),
            status=item.get("status", "experimental"),
            description=item.get("description", ""),
            bytes_formula=item.get("bytes_formula", "codec-defined"),
            dim_multiple=item.get("dim_multiple", 1),
            configs=tuple(_normalize_config(config) for config in configs),
            source=item.get("source", "optional"),
            notes=item.get("notes", ""),
            metadata=copy.deepcopy(item.get("metadata") or {}),
        )
    return AlgorithmEntry(
        id=getattr(item, "id", ""),
        version=getattr(item, "version", 1),
        family=getattr(item, "family", ""),
        codec_id=getattr(item, "codec_id", getattr(item, "codec", "")),
        status=getattr(item, "status", "experimental"),
        description=getattr(item, "description", ""),
        bytes_formula=getattr(item, "bytes_formula", "codec-defined"),
        dim_multiple=getattr(item, "dim_multiple", 1),
        configs=tuple(
            _normalize_config(config)
            for config in (getattr(item, "configs", None) or [{}])
        ),
        source=getattr(item, "source", "optional"),
        notes=getattr(item, "notes", ""),
        metadata=copy.deepcopy(getattr(item, "metadata", None) or {}),
    )


def _discover_codec_hp() -> list[AlgorithmEntry]:
    """Include an optional in-process high-precision codec if it is present.

    The hook is intentionally narrow: only data-only declarations from the
    module or entries already registered in the codec registry are accepted.
    No code is loaded from submission data.
    """
    try:
        hp = importlib.import_module("mycelium.store.codec_hp")
    except Exception:
        return []
    found: list[AlgorithmEntry] = []
    for hook_name in ("algorithm_entries", "algo_entries"):
        hook = getattr(hp, hook_name, None)
        if callable(hook):
            try:
                declared = hook()
            except Exception:
                continue
            if isinstance(declared, dict):
                declared = list(declared.values())
            if isinstance(declared, (list, tuple)):
                for item in declared:
                    try:
                        found.append(_entry_from_object(item))
                    except Exception:
                        continue
    for attr in ("ALGORITHM_ENTRIES", "ALGORITHMS", "REGISTRY", "ENTRIES"):
        declared = getattr(hp, attr, None)
        if isinstance(declared, dict):
            declared = list(declared.values())
        if isinstance(declared, (list, tuple)):
            for item in declared:
                try:
                    found.append(_entry_from_object(item))
                except Exception:
                    continue

    try:
        from . import codec_registry

        known = {
            "packed-d4",
            "packed-e8",
            "packed-residual-e8",
            "scalar-int8",
        }
        configs: Any = None
        for attr in ("ALGORITHM_CONFIGS", "CONFIGS", "PARAMETER_GRID"):
            value = getattr(hp, attr, None)
            if value is not None:
                configs = value
                break
        for codec_id, registered in codec_registry.ENTRIES.items():
            if codec_id in known:
                continue
            chosen = configs
            if isinstance(configs, dict) and codec_id in configs:
                chosen = configs[codec_id]
            if chosen is None:
                chosen = (
                    [
                        _config(base_bits=6, residual_bits=bits)
                        for bits in (8, 10, 12, 14, 16)
                    ]
                    if "residual" in codec_id
                    else [{}]
                )
            if isinstance(chosen, dict):
                chosen = [chosen]
            if not isinstance(chosen, (list, tuple)) or not chosen:
                chosen = [{}]
            family = (
                "e8"
                if "e8" in codec_id
                else "d4"
                if "d4" in codec_id
                else "experimental"
            )
            found.append(
                AlgorithmEntry(
                    id=f"{family}.{codec_id}",
                    version=1,
                    family=family,
                    codec_id=codec_id,
                    status=getattr(registered, "status", "experimental"),
                    description=f"Optional registered codec {codec_id}.",
                    bytes_formula="codec-defined",
                    dim_multiple=8 if "e8" in codec_id else 4 if "d4" in codec_id else 1,
                    configs=tuple(_normalize_config(c) for c in chosen),
                    source="optional",
                    notes="Discovered from mycelium.store.codec_hp and the codec registry.",
                )
            )
    except Exception:
        pass
    return found


_REGISTERED: dict[str, AlgorithmEntry] = {}


def validate_algorithm_entry(entry: AlgorithmEntry) -> AlgorithmEntry:
    if not isinstance(entry, AlgorithmEntry):
        raise ManifestError("algorithm entry must be an AlgorithmEntry")
    if not isinstance(entry.id, str) or not ID_PATTERN.match(entry.id):
        raise ManifestError(f"invalid algorithm id: {entry.id!r}")
    if (
        isinstance(entry.version, bool)
        or not isinstance(entry.version, int)
        or not 1 <= entry.version <= 1_000_000
    ):
        raise ManifestError("algorithm version must be a positive integer")
    if not isinstance(entry.family, str) or not FAMILY_PATTERN.match(entry.family):
        raise ManifestError(f"invalid algorithm family: {entry.family!r}")
    if entry.id.split(".", 1)[0] != entry.family:
        raise ManifestError("algorithm id must start with its family")
    if not isinstance(entry.codec_id, str) or not CODEC_ID_PATTERN.match(entry.codec_id):
        raise ManifestError(f"invalid codec id: {entry.codec_id!r}")
    if entry.status not in STATUS_VALUES:
        raise ManifestError(f"invalid algorithm status: {entry.status!r}")
    if not isinstance(entry.description, str) or not entry.description.strip():
        raise ManifestError("algorithm description must not be empty")
    if len(entry.description) > 2000:
        raise ManifestError("algorithm description is too long")
    if not isinstance(entry.bytes_formula, str) or not entry.bytes_formula.strip():
        raise ManifestError("bytes_formula must not be empty")
    if len(entry.bytes_formula) > 500:
        raise ManifestError("bytes_formula is too long")
    if (
        isinstance(entry.dim_multiple, bool)
        or not isinstance(entry.dim_multiple, int)
        or not 1 <= entry.dim_multiple <= 1024
    ):
        raise ManifestError("dim_multiple must be an integer between 1 and 1024")
    if not isinstance(entry.configs, tuple) or not 1 <= len(entry.configs) <= MAX_CONFIGS:
        raise ManifestError(f"configs must hold 1..{MAX_CONFIGS} parameter objects")
    for config in entry.configs:
        _normalize_config(config)
    if not isinstance(entry.notes, str) or len(entry.notes) > 4000:
        raise ManifestError("algorithm notes must be a short string")
    if not isinstance(entry.metadata, dict):
        raise ManifestError("algorithm metadata must be an object")
    validate_json_safe(entry.metadata, f"algorithm {entry.id!r} metadata")
    # ``to_manifest`` validates every output field except the internal
    # registry-only ``source`` tag.
    entry.to_manifest()
    return entry


def all_entries(*, include_optional: bool = True) -> dict[str, AlgorithmEntry]:
    entries = _builtin_entries()
    if include_optional:
        for entry in _discover_codec_hp():
            try:
                validate_algorithm_entry(entry)
            except Exception:
                continue
            entries.setdefault(entry.id, entry)
    for entry in _REGISTERED.values():
        entries[entry.id] = entry
    return entries


def register_algorithm(entry: AlgorithmEntry, *, replace: bool = False) -> None:
    """Register an in-process algorithm declaration; replaces nothing by default."""
    validate_algorithm_entry(entry)
    if entry.id in all_entries(include_optional=False) and not replace:
        raise ManifestError(f"algorithm already registered: {entry.id}")
    _REGISTERED[entry.id] = entry


def registry_manifest() -> list[dict[str, Any]]:
    entries = all_entries()
    return [entries[key].to_manifest() for key in sorted(entries)]


def _validate_params(params: Any) -> dict[str, Any]:
    if not isinstance(params, dict):
        raise ManifestError("params must be an object")
    if len(params) > 16:
        raise ManifestError("params accepts at most 16 entries")
    validated: dict[str, Any] = {}
    for key, value in params.items():
        if not isinstance(key, str) or not PARAM_KEY_PATTERN.match(key):
            raise ManifestError(f"invalid parameter name: {key!r}")
        if isinstance(value, bool):
            validated[key] = value
        elif isinstance(value, int):
            if abs(value) > 2**31:
                raise ManifestError(f"parameter {key} is out of range")
            validated[key] = value
        elif isinstance(value, float):
            if not math.isfinite(value):
                raise ManifestError(f"parameter {key} must be finite")
            validated[key] = value
        elif isinstance(value, str):
            if len(value) > 64:
                raise ManifestError(f"parameter {key} string is too long")
            validated[key] = value
        else:
            raise ManifestError(f"parameter {key} must be a JSON scalar")
    return validated


def proposal_axes(data: dict[str, Any]) -> dict[str, Any]:
    """Validate and return the data-only proposal axes with defaults."""
    proposal_type = data.get("proposal_type", DEFAULT_PROPOSAL_TYPE)
    if not isinstance(proposal_type, str) or proposal_type not in PROPOSAL_TYPES:
        raise ManifestError(
            f"proposal_type must be one of: {', '.join(PROPOSAL_TYPES)}"
        )
    transform = data.get("transform", DEFAULT_TRANSFORM)
    if not isinstance(transform, str) or transform not in TRANSFORM_NAMES:
        raise ManifestError(
            f"transform must be one of: {', '.join(TRANSFORM_NAMES)}"
        )
    if "proposal_type" in data and proposal_type == "transform" and "transform" not in data:
        raise ManifestError("proposal_type 'transform' requires a transform field")
    if "transform_seed" in data:
        transform_seed = data["transform_seed"]
        if (
            isinstance(transform_seed, bool)
            or not isinstance(transform_seed, int)
            or not 0 <= transform_seed <= 0xFFFFFFFF
        ):
            raise ManifestError(
                "transform_seed must be an integer between 0 and 4294967295"
            )
    else:
        transform_seed = DEFAULT_TRANSFORM_SEED
    if transform in SEEDLESS_TRANSFORMS and transform_seed != 0:
        raise ManifestError(
            f"{transform} transform cannot take a nonzero transform_seed"
        )
    fit = data.get("fit", DEFAULT_FIT)
    if not isinstance(fit, str) or fit not in FIT_NAMES:
        raise ManifestError(f"fit must be one of: {', '.join(FIT_NAMES)}")
    if "proposal_type" in data and proposal_type == "fit" and "fit" not in data:
        raise ManifestError("proposal_type 'fit' requires a fit field")
    return {
        "proposal_type": proposal_type,
        "transform": transform,
        "transform_seed": transform_seed,
        "fit": fit,
    }


def validate_submission(data: Any) -> dict[str, Any]:
    """Validate one data-only submission object and return a JSON-safe copy."""
    if not isinstance(data, dict):
        raise ManifestError("submission must be a JSON object")
    validate_json_safe(data, "submission")
    allowed = {
        "schema",
        "id",
        "version",
        "family",
        "codec_id",
        "params",
        "description",
        "notes",
        "bytes_formula",
        "dim_multiple",
        "self_reported",
        "proposal_type",
        "transform",
        "transform_seed",
        "fit",
    }
    unknown = sorted(set(data) - allowed)
    if unknown:
        raise ManifestError(f"submission has unknown fields: {', '.join(unknown)}")
    missing = [
        key
        for key in (
            "schema",
            "id",
            "version",
            "family",
            "codec_id",
            "params",
            "description",
        )
        if key not in data
    ]
    if missing:
        raise ManifestError(f"submission is missing fields: {', '.join(missing)}")
    if data["schema"] != ALGORITHM_SCHEMA:
        raise ManifestError(f"submission schema must be {ALGORITHM_SCHEMA!r}")
    if not isinstance(data["id"], str) or not ID_PATTERN.match(data["id"]):
        raise ManifestError(
            "submission id must be namespaced like <family>.<name>"
        )
    if (
        isinstance(data["version"], bool)
        or not isinstance(data["version"], int)
        or not 1 <= data["version"] <= 1_000_000
    ):
        raise ManifestError("submission version must be a positive integer")
    if not isinstance(data["family"], str) or not FAMILY_PATTERN.match(data["family"]):
        raise ManifestError("submission family is invalid")
    if data["id"].split(".", 1)[0] != data["family"]:
        raise ManifestError("submission id must start with its family")
    if not isinstance(data["codec_id"], str) or not CODEC_ID_PATTERN.match(data["codec_id"]):
        raise ManifestError("submission codec_id is invalid")
    if not isinstance(data["description"], str) or not data["description"].strip():
        raise ManifestError("submission description must not be empty")
    if len(data["description"]) > 2000:
        raise ManifestError("submission description is too long")
    if "notes" in data and (
        not isinstance(data["notes"], str) or len(data["notes"]) > 4000
    ):
        raise ManifestError("submission notes must be a short string")
    if "bytes_formula" in data and (
        not isinstance(data["bytes_formula"], str)
        or not data["bytes_formula"].strip()
        or len(data["bytes_formula"]) > 500
    ):
        raise ManifestError("submission bytes_formula must be a short string")
    if "dim_multiple" in data and (
        isinstance(data["dim_multiple"], bool)
        or not isinstance(data["dim_multiple"], int)
        or not 1 <= data["dim_multiple"] <= 1024
    ):
        raise ManifestError("submission dim_multiple must be an integer 1..1024")
    proposal_axes(data)
    params = _validate_params(data["params"])
    if "self_reported" in data:
        self_reported = data["self_reported"]
        if not isinstance(self_reported, dict):
            raise ManifestError("self_reported must be an object")
        if len(self_reported) > 32:
            raise ManifestError("self_reported accepts at most 32 entries")
        validate_json_safe(self_reported, "submission self_reported")

    normalized = copy.deepcopy(data)
    normalized["params"] = params
    return normalized


def load_submission(path, *, require_registered: bool = False) -> dict[str, Any]:
    def _reject_constant(value: str):
        raise ManifestError(f"submission has a non-finite number: {value}")

    try:
        raw = json.loads(
            Path(path).read_text(encoding="utf-8"),
            parse_constant=_reject_constant,
        )
    except ManifestError:
        raise
    except Exception as error:
        raise ManifestError(f"cannot read submission {path}: {error}") from error
    submission = validate_submission(raw)
    if require_registered:
        submission_codec_entry(submission)
    return submission


def submission_codec_entry(submission: dict[str, Any]) -> AlgorithmEntry:
    """Resolve a validated submission to a runnable in-process algorithm entry.

    The submission can only select a codec already registered in the core
    registry. Unknown codecs fail closed; no data-named module is imported.
    """
    submission = validate_submission(submission)
    from . import codec_registry

    try:
        registered = codec_registry.resolve(submission["codec_id"])
    except Exception as error:
        raise ManifestError(
            f"submission codec_id is not registered in-process: {submission['codec_id']}"
        ) from error
    codec_id = registered.codec_id
    dim_multiple = int(submission.get("dim_multiple", 1))
    if "dim_multiple" not in submission:
        if codec_id in {"packed-e8", "packed-residual-e8"} or "e8" in codec_id:
            dim_multiple = 8
        elif codec_id == "packed-d4" or "d4" in codec_id:
            dim_multiple = 4
        else:
            dim_multiple = 1
    bytes_formula = submission.get("bytes_formula") or "codec-defined"
    metadata = {
        "self_reported": copy.deepcopy(submission.get("self_reported", {})),
        **proposal_axes(submission),
    }
    return validate_algorithm_entry(
        AlgorithmEntry(
            id=submission["id"],
            version=submission["version"],
            family=submission["family"],
            codec_id=codec_id,
            status="submission",
            description=submission["description"],
            bytes_formula=bytes_formula,
            dim_multiple=dim_multiple,
            configs=(copy.deepcopy(submission["params"]),),
            source="submission",
            notes=submission.get("notes", ""),
            metadata=metadata,
        )
    )


__all__ = [
    "ALGORITHM_SCHEMA",
    "SCHEMA_VERSION",
    "SCHEMA_PATH",
    "DEFAULT_FIT",
    "DEFAULT_PROPOSAL_TYPE",
    "DEFAULT_TRANSFORM",
    "DEFAULT_TRANSFORM_SEED",
    "FIT_NAMES",
    "PROPOSAL_TYPES",
    "SEEDLESS_TRANSFORMS",
    "TRANSFORM_NAMES",
    "ManifestError",
    "AlgorithmEntry",
    "all_entries",
    "register_algorithm",
    "registry_manifest",
    "proposal_axes",
    "validate_algorithm_entry",
    "validate_submission",
    "load_submission",
    "submission_codec_entry",
    "validate_json_safe",
]
