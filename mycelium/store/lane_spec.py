"""Versioned, data-only codec lane specifications.

A LaneSpec is the manifest-level description of a parameterized codec lane. It
is intentionally smaller than a plugin: kernel, dimension, bits, fit, and packing
must all be implemented by the reader before a spec can be encoded.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

from .codecs import make_codec
from .transforms import IDENTITY, SUPPORTED_TRANSFORMS, make_transform

KERNEL_BLOCKS = {"d4": 4, "e8": 8}
SUPPORTED_FITS = {"per-block-center-scale"}
SUPPORTED_PACKING = {"little-endian-contiguous"}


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
        elif not 2 <= int(self.residual_bits) <= 8:
            raise ValueError("e8 residual_bits must be between 2 and 8")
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
            if self.dim & (self.dim - 1):
                raise ValueError("hadamard transform requires a power-of-two dimension")
            if not 0 <= int(self.transform_seed) <= 0xFFFFFFFF:
                raise ValueError("transform_seed must be an unsigned 32-bit integer")
        object.__setattr__(self, "transform_seed", int(self.transform_seed))
        object.__setattr__(self, "transform_spec", int(self.transform_spec))

    @property
    def codec_name(self) -> str:
        return "packed-d4" if self.kernel == "d4" else "packed-residual-e8"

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
        )

    @classmethod
    def from_lane_id(cls, lane_id: str) -> "LaneSpec":
        parts = lane_id.split(".")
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
        )
        if spec.lane_id() != lane_id:
            raise ValueError(f"non-canonical lane id: {lane_id}")
        return spec

    def canonical_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))

    def spec_hash(self) -> str:
        return hashlib.sha256(self.canonical_json().encode("utf-8")).hexdigest()

    def lane_id(self) -> str:
        suffix = f".r{self.residual_bits}" if self.kernel == "e8" else ""
        lane = (
            f"{self.kernel}.v{self.spec}.d{self.dim}.b{self.block}"
            f".q{self.base_bits}{suffix}"
        )
        if self.transform != IDENTITY:
            lane += f".t{self.transform_spec}-{self.transform}-s{self.transform_seed}"
        return lane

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
            }
        )
        return manifest
