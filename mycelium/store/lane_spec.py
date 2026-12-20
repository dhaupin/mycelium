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
from .codecs import make_codec
from .transforms import IDENTITY, SUPPORTED_TRANSFORMS, make_transform

KERNEL_BLOCKS = {"d4": 4, "e8": 8, "e8-hp": 8, "e8-e8": 8}
KERNEL_FAMILIES = {kernel: kernel.split("-", 1)[0] for kernel in KERNEL_BLOCKS}
KERNEL_CODECS = {
    "d4": "packed-d4",
    "e8": "packed-residual-e8",
    "e8-hp": "packed-residual-e8-hp",
    "e8-e8": "packed-residual-e8-e8",
}
SUPPORTED_FITS = {"per-block-center-scale"}
SUPPORTED_PACKING = {"little-endian-contiguous"}
SEARCH_POLICIES = {"flat", "adc", "ivf", "graph", "exact"}
RERANK_MODES = {"none", "decoded", "exact"}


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
    fit: str = "per-block-center-scale"
    packing: str = "little-endian-contiguous"
    spec: int = 1
    transform: str = IDENTITY
    transform_seed: int = 0
    transform_spec: int = 1
    search: SearchSpec = field(default_factory=SearchSpec)
    visibility: str = PUBLIC

    def __post_init__(self) -> None:
        kernel = self.kernel.lower()
        object.__setattr__(self, "kernel", kernel)
        if kernel not in KERNEL_BLOCKS:
            raise ValueError(f"unsupported lane kernel: {self.kernel}")
        expected_block = KERNEL_BLOCKS[kernel]
        if self.block not in (0, expected_block):
            raise ValueError(f"{kernel} lanes use block={expected_block}")
        object.__setattr__(self, "block", expected_block)
        if self.spec != 1:
            raise ValueError(f"unsupported lane spec version: {self.spec}")
        if self.dim <= 0 or self.dim % expected_block:
            raise ValueError(f"dim must be a positive multiple of {expected_block}")
        if not 2 <= int(self.base_bits) <= 8:
            raise ValueError("base_bits must be between 2 and 8")
        if kernel == "d4":
            if self.residual_bits not in (0, None):
                raise ValueError("packed-d4 does not support residual bits")
            object.__setattr__(self, "residual_bits", 0)
        elif kernel == "e8":
            if not 2 <= int(self.residual_bits) <= 8:
                raise ValueError("e8 residual_bits must be between 2 and 8")
        elif not 2 <= int(self.residual_bits) <= 16:
            raise ValueError(f"{kernel} residual_bits must be between 2 and 16")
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
        return KERNEL_FAMILIES[self.kernel]

    @property
    def codec_name(self) -> str:
        return KERNEL_CODECS[self.kernel]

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
        return json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))

    def spec_hash(self) -> str:
        return hashlib.sha256(self.canonical_json().encode("utf-8")).hexdigest()

    def lane_id(self) -> str:
        suffix = f".r{self.residual_bits}" if self.kernel != "d4" else ""
        lane = (
            f"{self.kernel}.v{self.spec}.d{self.dim}.b{self.block}"
            f".q{self.base_bits}{suffix}"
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
