"""Versioned, data-only lane specifications.

A LaneSpec describes a full lane: the codec half (kernel, dimension, bits, fit,
packing, transform) and the search half (policy, candidate budget, probes,
rerank). Both halves are data, not arbitrary code. Visibility belongs here too:
a lane is public or private as a whole, not codec-by-codec.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field, replace

from .lane_scope import PUBLIC, normalize_visibility
from .codecs import CODECS, make_codec
from .transforms import IDENTITY, SUPPORTED_TRANSFORMS, make_transform

DEFAULT_FIT = "per-block-center-scale"
DEFAULT_PACKING = "little-endian-contiguous"
SUPPORTED_FITS = {DEFAULT_FIT}
SUPPORTED_PACKING = {DEFAULT_PACKING}
SEARCH_POLICIES = {"flat", "adc", "ivf", "graph", "exact"}
RERANK_MODES = {"none", "decoded", "exact"}


@dataclass(frozen=True)
class KernelSpec:
    """One kernel's block, codec, bit ranges, and opt-in metadata."""

    kernel: str
    family: str
    block: int
    codec: str
    base_bits: tuple[int, int] = (2, 8)
    residual_bits: tuple[int, int] = (0, 0)
    high_recall: bool = False
    default_residual_bits: int = 0
    base_codec: str | None = None

    def to_dict(self) -> dict:
        return {
            "kernel": self.kernel,
            "family": self.family,
            "block": self.block,
            "codec": self.codec,
            "base_codec": self.base_codec,
            "base_bits": list(self.base_bits),
            "residual_bits": list(self.residual_bits),
            "high_recall": self.high_recall,
            "default_residual_bits": self.default_residual_bits,
        }


KERNEL_TABLE: dict[str, KernelSpec] = {
    "d4": KernelSpec(
        kernel="d4",
        family="d4",
        block=4,
        codec="packed-d4",
        base_bits=(2, 8),
        residual_bits=(0, 0),
        high_recall=False,
        default_residual_bits=0,
    ),
    "e8": KernelSpec(
        kernel="e8",
        family="e8",
        block=8,
        codec="packed-residual-e8",
        base_bits=(2, 8),
        residual_bits=(2, 8),
        high_recall=False,
        default_residual_bits=5,
        base_codec="packed-e8",
    ),
    "e8-hp": KernelSpec(
        kernel="e8-hp",
        family="e8",
        block=8,
        codec="packed-residual-e8-hp",
        base_bits=(2, 8),
        residual_bits=(2, 16),
        high_recall=True,
        default_residual_bits=10,
    ),
    "e8-e8": KernelSpec(
        kernel="e8-e8",
        family="e8",
        block=8,
        codec="packed-residual-e8-e8",
        base_bits=(2, 8),
        residual_bits=(2, 16),
        high_recall=True,
        default_residual_bits=10,
    ),
}
KERNEL_NAMES = tuple(KERNEL_TABLE)
KERNEL_BLOCKS = {name: spec.block for name, spec in KERNEL_TABLE.items()}
KERNEL_FAMILIES = {name: spec.family for name, spec in KERNEL_TABLE.items()}
KERNEL_CODECS = {name: spec.codec for name, spec in KERNEL_TABLE.items()}
HIGH_RECALL_KERNELS = tuple(
    name for name, spec in KERNEL_TABLE.items() if spec.high_recall
)
HIGH_RECALL_CODECS = tuple(
    spec.codec for spec in KERNEL_TABLE.values() if spec.high_recall
)
RESIDUAL_CODECS = frozenset(
    spec.codec for spec in KERNEL_TABLE.values() if spec.residual_bits[1] > 0
)
CODEC_KERNELS: dict[str, KernelSpec] = {}
for _kernel_spec in KERNEL_TABLE.values():
    CODEC_KERNELS[_kernel_spec.codec] = _kernel_spec
    if _kernel_spec.base_codec is not None:
        CODEC_KERNELS[_kernel_spec.base_codec] = _kernel_spec
CODEC_CHOICES = tuple(CODECS)


def kernel_spec_for(kernel: str) -> KernelSpec:
    spec = KERNEL_TABLE.get(str(kernel).lower())
    if spec is None:
        raise ValueError(f"unsupported lane kernel: {kernel}")
    return spec


def validate_kernel_block(spec: KernelSpec, block: int) -> int:
    if block not in (0, spec.block):
        raise ValueError(f"{spec.kernel} lanes use block={spec.block}")
    return spec.block


def validate_kernel_dim(spec: KernelSpec, dim: int, *, label: str | None = None) -> int:
    dim = int(dim)
    if dim <= 0 or dim % spec.block:
        if label is not None:
            raise ValueError(
                f"{label} needs a positive multiple of {spec.block} dimensions"
            )
        raise ValueError(f"dim must be a positive multiple of {spec.block}")
    return dim


def validate_base_bits(spec: KernelSpec, base_bits: int) -> int:
    bits = int(base_bits)
    low, high = spec.base_bits
    if not low <= bits <= high:
        raise ValueError(f"base_bits must be between {low} and {high}")
    return bits


def validate_residual_bits(
    spec: KernelSpec, residual_bits: int | None, *, allow_zero: bool = False
) -> int:
    residual = 0 if residual_bits is None else int(residual_bits)
    low, high = spec.residual_bits
    if high == 0:
        if residual == 0:
            return 0
        raise ValueError(
            f"{spec.codec} does not support residual bits; pass residual_bits=0 "
            f"(use LaneSpec.d4(dim, bits) for kernel '{spec.kernel}')"
        )
    if residual == 0 and allow_zero:
        return 0
    if not low <= residual <= high:
        raise ValueError(
            f"{spec.kernel} residual_bits must be between {low} and {high}"
        )
    return residual


def validate_kernel_fields(
    spec: KernelSpec,
    *,
    dim: int,
    base_bits: int,
    residual_bits: int | None = 0,
    block: int = 0,
    allow_zero_residual: bool = False,
    dim_label: str | None = None,
) -> tuple[int, int, int, int]:
    """Validate and normalize the shared kernel fields for one lane."""
    block = validate_kernel_block(spec, block)
    dim = validate_kernel_dim(spec, dim, label=dim_label)
    base_bits = validate_base_bits(spec, base_bits)
    residual_bits = validate_residual_bits(
        spec, residual_bits, allow_zero=allow_zero_residual
    )
    return block, dim, base_bits, residual_bits


def canonical_json(spec: dict) -> str:
    return json.dumps(spec, sort_keys=True, separators=(",", ":"))


def spec_hash(spec: dict) -> str:
    return hashlib.sha256(canonical_json(spec).encode("utf-8")).hexdigest()


def format_lane_id(
    kernel: str,
    *,
    spec: int = 1,
    dim: int,
    block: int,
    base_bits: int,
    residual_bits: int,
) -> str:
    kernel_spec = kernel_spec_for(kernel)
    suffix = "" if kernel_spec.residual_bits[1] == 0 else f".r{residual_bits}"
    return (
        f"{kernel_spec.kernel}.v{spec}.d{dim}.b{block}"
        f".q{base_bits}{suffix}"
    )


def lane_block(codec: str, dim: int, bits: int, residual_bits: int = 0) -> dict:
    """Return the declared lane for a codec: id, spec, and canonical hash."""
    kernel_spec = CODEC_KERNELS.get(codec)
    if kernel_spec is None:
        raise ValueError(f"unknown mycelium codec: {codec}")
    is_base = codec == kernel_spec.base_codec or kernel_spec.residual_bits[1] == 0
    residual = 0 if is_base else residual_bits
    block, dim, bits, residual = validate_kernel_fields(
        kernel_spec,
        dim=dim,
        base_bits=bits,
        residual_bits=residual,
        block=kernel_spec.block,
        allow_zero_residual=codec == kernel_spec.base_codec,
        dim_label=codec,
    )
    spec = {
        "spec": 1,
        "kernel": kernel_spec.kernel,
        "dim": dim,
        "block": block,
        "base_bits": bits,
        "residual_bits": residual,
        "fit": DEFAULT_FIT,
        "packing": DEFAULT_PACKING,
    }
    return {
        **spec,
        "codec": codec,
        "lane_id": format_lane_id(
            kernel_spec.kernel,
            spec=1,
            dim=dim,
            block=block,
            base_bits=bits,
            residual_bits=residual,
        ),
        "spec_hash": spec_hash(spec),
    }


@dataclass(frozen=True)
class SearchSpec:
    """The search half of a lane. Defaults keep existing lane ids stable."""

    policy: str = "flat"
    candidate_budget: int = 0
    nprobe: int = 0
    rerank: str = "none"
    spec: int = 1

    def __post_init__(self) -> None:
        policy = str(self.policy).lower()
        if policy not in SEARCH_POLICIES:
            raise ValueError(f"unsupported search policy: {self.policy}")
        rerank = str(self.rerank).lower()
        if rerank not in RERANK_MODES:
            raise ValueError(f"unsupported rerank mode: {self.rerank}")
        if int(self.spec) != 1:
            raise ValueError(f"unsupported search spec version: {self.spec}")
        if int(self.candidate_budget) < 0:
            raise ValueError("candidate_budget must be non-negative")
        if int(self.nprobe) < 0:
            raise ValueError("nprobe must be non-negative")
        object.__setattr__(self, "policy", policy)
        object.__setattr__(self, "rerank", rerank)
        object.__setattr__(self, "candidate_budget", int(self.candidate_budget))
        object.__setattr__(self, "nprobe", int(self.nprobe))
        object.__setattr__(self, "spec", int(self.spec))

    @property
    def is_default(self) -> bool:
        return self == SearchSpec()

    def to_dict(self) -> dict:
        return {
            "spec": self.spec,
            "policy": self.policy,
            "candidate_budget": self.candidate_budget,
            "nprobe": self.nprobe,
            "rerank": self.rerank,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "SearchSpec":
        if isinstance(data, cls):
            return data
        return cls(
            policy=data.get("policy", "flat"),
            candidate_budget=int(data.get("candidate_budget", 0)),
            nprobe=int(data.get("nprobe", 0)),
            rerank=data.get("rerank", "none"),
            spec=int(data.get("spec", 1)),
        )

    def search_id(self) -> str:
        return (
            f"{self.policy}.v{self.spec}.c{self.candidate_budget}"
            f".n{self.nprobe}.r{self.rerank}"
        )


@dataclass(frozen=True)
class LaneSpec:
    kernel: str
    dim: int
    base_bits: int
    residual_bits: int = 0
    block: int = 0
    fit: str = DEFAULT_FIT
    packing: str = DEFAULT_PACKING
    spec: int = 1
    transform: str = IDENTITY
    transform_seed: int = 0
    transform_spec: int = 1
    search: SearchSpec = field(default_factory=SearchSpec)
    visibility: str = PUBLIC

    def __post_init__(self) -> None:
        kernel = str(self.kernel).lower()
        kernel_spec = kernel_spec_for(kernel)
        object.__setattr__(self, "kernel", kernel_spec.kernel)
        block, dim, base_bits, residual_bits = validate_kernel_fields(
            kernel_spec,
            dim=self.dim,
            base_bits=self.base_bits,
            residual_bits=self.residual_bits,
            block=self.block,
        )
        object.__setattr__(self, "block", block)
        object.__setattr__(self, "dim", dim)
        object.__setattr__(self, "base_bits", base_bits)
        object.__setattr__(self, "residual_bits", residual_bits)
        if self.spec != 1:
            raise ValueError(f"unsupported lane spec version: {self.spec}")
        if self.fit not in SUPPORTED_FITS:
            raise ValueError(f"unsupported fit: {self.fit}")
        if self.packing not in SUPPORTED_PACKING:
            raise ValueError(f"unsupported packing: {self.packing}")
        transform = str(self.transform or IDENTITY).lower()
        object.__setattr__(self, "transform", transform)
        if transform not in SUPPORTED_TRANSFORMS:
            raise ValueError(f"unsupported transform: {self.transform}")
        if int(self.transform_spec) != 1:
            raise ValueError(f"unsupported transform spec version: {self.transform_spec}")
        if transform == IDENTITY and int(self.transform_seed) != 0:
            raise ValueError("identity transform does not take a seed")
        if transform != IDENTITY:
            if (self.dim & -self.dim) < 2:
                raise ValueError("hadamard transform requires an even dimension")
            if not 0 <= int(self.transform_seed) <= 0xFFFFFFFF:
                raise ValueError("transform_seed must be an unsigned 32-bit integer")
        object.__setattr__(self, "transform_seed", int(self.transform_seed))
        object.__setattr__(self, "transform_spec", int(self.transform_spec))
        if isinstance(self.search, dict):
            object.__setattr__(self, "search", SearchSpec.from_dict(self.search))
        elif not isinstance(self.search, SearchSpec):
            raise TypeError("search must be a SearchSpec or a mapping")
        object.__setattr__(self, "visibility", normalize_visibility(self.visibility))

    @property
    def kernel_family(self) -> str:
        return kernel_spec_for(self.kernel).family

    @property
    def codec_name(self) -> str:
        return kernel_spec_for(self.kernel).codec

    @property
    def codec_id(self) -> str:
        return self.codec_name

    def to_dict(self) -> dict:
        data = {
            "spec": self.spec,
            "kernel": self.kernel,
            "dim": self.dim,
            "block": self.block,
            "base_bits": self.base_bits,
            "residual_bits": self.residual_bits,
            "fit": self.fit,
            "packing": self.packing,
        }
        if self.transform != IDENTITY:
            data.update(
                {
                    "transform": self.transform,
                    "transform_seed": self.transform_seed,
                    "transform_spec": self.transform_spec,
                }
            )
        if not self.search.is_default:
            data["search"] = self.search.to_dict()
        # Public and flat search are the historical defaults, so leaving them
        # out keeps every existing spec hash stable. Private lanes and
        # non-default search policies must be explicit.
        if self.visibility != PUBLIC:
            data["visibility"] = self.visibility
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "LaneSpec":
        return cls(
            kernel=data["kernel"],
            dim=int(data["dim"]),
            base_bits=int(data["base_bits"]),
            residual_bits=int(data.get("residual_bits", 0)),
            block=int(data.get("block", 0)),
            fit=data.get("fit", "per-block-center-scale"),
            packing=data.get("packing", "little-endian-contiguous"),
            spec=int(data.get("spec", 1)),
            transform=data.get("transform", IDENTITY),
            transform_seed=int(data.get("transform_seed", 0)),
            transform_spec=int(data.get("transform_spec", 1)),
            search=(
                SearchSpec.from_dict(data["search"])
                if data.get("search")
                else SearchSpec()
            ),
            visibility=data.get("visibility", PUBLIC),
        )

    @classmethod
    def d4(cls, dim: int, bits: int, **kwargs) -> "LaneSpec":
        """A packed-D4 lane. D4 has no residual section, so residual_bits stays 0."""
        return cls(kernel="d4", dim=dim, base_bits=bits, residual_bits=0, **kwargs)

    @classmethod
    def e8(cls, dim: int, base_bits: int, residual_bits: int, **kwargs) -> "LaneSpec":
        """A packed-residual-E8 lane with an explicit base and residual width."""
        return cls(
            kernel="e8",
            dim=dim,
            base_bits=base_bits,
            residual_bits=residual_bits,
            **kwargs,
        )

    @classmethod
    def from_lane_id(cls, lane_id: str) -> "LaneSpec":
        parts = lane_id.split(".")
        visibility = PUBLIC
        if parts and parts[-1] == "private":
            visibility = "private"
            parts.pop()
        search = SearchSpec()
        if parts and re.fullmatch(
            r"search-v\d+-[a-z]+-c\d+-n\d+-r[a-z]+", parts[-1]
        ):
            tag = parts.pop()
            match = re.fullmatch(
                r"search-v(\d+)-([a-z]+)-c(\d+)-n(\d+)-r([a-z]+)", tag
            )
            assert match is not None
            search = SearchSpec(
                spec=int(match.group(1)),
                policy=match.group(2),
                candidate_budget=int(match.group(3)),
                nprobe=int(match.group(4)),
                rerank=match.group(5),
            )
        transform = IDENTITY
        transform_seed = 0
        transform_spec = 1
        if parts and re.fullmatch(r"t\d+-[a-z0-9_]+-s\d+", parts[-1]):
            tag = parts.pop()
            match = re.fullmatch(r"t(\d+)-([a-z0-9_]+)-s(\d+)", tag)
            assert match is not None
            transform_spec = int(match.group(1))
            transform = match.group(2)
            transform_seed = int(match.group(3))
        if len(parts) not in (5, 6):
            raise ValueError(f"invalid lane id: {lane_id}")
        kernel, version, dim, block, base = parts[:5]
        if not version.startswith("v"):
            raise ValueError(f"invalid lane version: {version}")
        if not dim.startswith("d") or not block.startswith("b") or not base.startswith("q"):
            raise ValueError(f"invalid lane id: {lane_id}")
        residual = parts[5] if len(parts) == 6 else "r0"
        if not residual.startswith("r"):
            raise ValueError(f"invalid lane residual: {residual}")
        spec = cls(
            kernel=kernel,
            dim=int(dim[1:]),
            block=int(block[1:]),
            base_bits=int(base[1:]),
            residual_bits=int(residual[1:]),
            spec=int(version[1:]),
            transform=transform,
            transform_seed=transform_seed,
            transform_spec=transform_spec,
            search=search,
            visibility=visibility,
        )
        if spec.lane_id() != lane_id:
            raise ValueError(f"non-canonical lane id: {lane_id}")
        return spec

    def canonical_json(self) -> str:
        return canonical_json(self.to_dict())

    def spec_hash(self) -> str:
        return spec_hash(self.to_dict())

    def lane_id(self) -> str:
        lane = format_lane_id(
            self.kernel,
            spec=self.spec,
            dim=self.dim,
            block=self.block,
            base_bits=self.base_bits,
            residual_bits=self.residual_bits,
        )
        if self.transform != IDENTITY:
            lane += f".t{self.transform_spec}-{self.transform}-s{self.transform_seed}"
        if not self.search.is_default:
            lane += f".search-v{self.search.spec}-{self.search.policy}"
            lane += f"-c{self.search.candidate_budget}-n{self.search.nprobe}"
            lane += f"-r{self.search.rerank}"
        if self.visibility != PUBLIC:
            lane += ".private"
        return lane

    @property
    def is_private(self) -> bool:
        return self.visibility != PUBLIC

    def with_visibility(self, visibility: str) -> "LaneSpec":
        return replace(self, visibility=normalize_visibility(visibility))

    def release(self) -> "LaneSpec":
        """Return the public copy the owner may publish."""
        return self.with_visibility(PUBLIC)

    def privatize(self) -> "LaneSpec":
        return self.with_visibility("private")

    def make_codec(self):
        return make_codec(
            self.codec_name, self.dim, self.base_bits, self.residual_bits
        )

    def make_transform(self):
        return make_transform(
            self.transform, self.dim, self.transform_seed, self.transform_spec
        )

    def to_manifest(self) -> dict:
        manifest = self.to_dict()
        manifest.update(
            {
                "lane_id": self.lane_id(),
                "spec_hash": self.spec_hash(),
                "codec": self.codec_name,
                "search": self.search.to_dict(),
                "visibility": self.visibility,
            }
        )
        return manifest
