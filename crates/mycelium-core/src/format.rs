//! `MYCS1`/`MYCS2`/`MYCS3` portable snapshot envelopes.

use std::io::{Read, Write};

use flate2::read::ZlibDecoder;
use flate2::write::ZlibEncoder;
use flate2::Compression;
use serde_json::Value;
use sha2::{Digest, Sha256};

use crate::codec::{D4Codec, E8BaseCodec, E8Codec, E8E8Codec, E8HPCodec};
use crate::error::{Error, Result};
use crate::manifest::ManifestView;

pub const SNAPSHOT_MAGIC: &[u8; 6] = b"MYCS3\n";
pub const SNAPSHOT_MAGIC_V2: &[u8; 6] = b"MYCS2\n";
pub const SNAPSHOT_MAGIC_V1: &[u8; 6] = b"MYCS1\n";
pub const CHECKSUM_BYTES: usize = 32;
pub const MAX_MANIFEST_BYTES: usize = 256 * 1024 * 1024;

#[derive(Debug, Clone)]
pub enum Codec {
    D4(D4Codec),
    E8(E8Codec),
    E8Base(E8BaseCodec),
    E8HP(E8HPCodec),
    E8E8(E8E8Codec),
}

impl Codec {
    pub fn code_nbytes(&self) -> usize {
        match self {
            Self::D4(codec) => codec.code_nbytes(),
            Self::E8(codec) => codec.code_nbytes(),
            Self::E8Base(codec) => codec.code_nbytes(),
            Self::E8HP(codec) => codec.code_nbytes(),
            Self::E8E8(codec) => codec.code_nbytes(),
        }
    }

    pub fn dim(&self) -> usize {
        match self {
            Self::D4(codec) => codec.dim,
            Self::E8(codec) => codec.dim,
            Self::E8Base(codec) => codec.dim,
            Self::E8HP(codec) => codec.dim(),
            Self::E8E8(codec) => codec.dim(),
        }
    }

    pub fn encode(&self, vector: &[f64]) -> Result<Vec<u8>> {
        match self {
            Self::D4(codec) => codec.encode(vector),
            Self::E8(codec) => codec.encode(vector),
            Self::E8Base(codec) => codec.encode(vector),
            Self::E8HP(codec) => codec.encode(vector),
            Self::E8E8(codec) => codec.encode(vector),
        }
    }

    pub fn decode(&self, code: &[u8]) -> Result<Vec<f64>> {
        match self {
            Self::D4(codec) => codec.decode(code),
            Self::E8(codec) => codec.decode(code),
            Self::E8Base(codec) => codec.decode(code),
            Self::E8HP(codec) => codec.decode(code),
            Self::E8E8(codec) => codec.decode(code),
        }
    }
}

#[derive(Debug, Clone)]
pub struct Snapshot {
    pub magic: [u8; 6],
    pub manifest: Value,
    pub manifest_bytes: Vec<u8>,
    pub manifest_zlib: Vec<u8>,
    pub codes: Vec<u8>,
    pub checksum: Option<[u8; 32]>,
}

impl Snapshot {
    pub fn codec(&self) -> Result<Codec> {
        match ManifestView::new(&self.manifest).string("codec")? {
            "packed-d4" => Ok(Codec::D4(D4Codec::from_manifest(&self.manifest)?)),
            "packed-e8" => Ok(Codec::E8Base(E8BaseCodec::from_manifest(&self.manifest)?)),
            "packed-residual-e8" => Ok(Codec::E8(E8Codec::from_manifest(&self.manifest)?)),
            "packed-residual-e8-hp" => Ok(Codec::E8HP(E8HPCodec::from_manifest(&self.manifest)?)),
            "packed-residual-e8-e8" => Ok(Codec::E8E8(E8E8Codec::from_manifest(&self.manifest)?)),
            other => Err(Error::new(format!("unsupported codec: {other}"))),
        }
    }

    pub fn codec_codes(&self) -> Result<Vec<&[u8]>> {
        let codec = self.codec()?;
        let nbytes = codec.code_nbytes();
        if self.codes.len() % nbytes != 0 {
            return Err(Error::new("codes section is not a whole number of codes"));
        }
        Ok(self.codes.chunks_exact(nbytes).collect())
    }
}

fn read_u32(raw: &[u8], offset: usize, message: &str) -> Result<u32> {
    let end = offset.checked_add(4).ok_or_else(|| Error::new(message))?;
    if end > raw.len() {
        return Err(Error::new(message));
    }
    Ok(u32::from_le_bytes([
        raw[offset],
        raw[offset + 1],
        raw[offset + 2],
        raw[offset + 3],
    ]))
}

pub fn read_snapshot(raw: &[u8]) -> Result<Snapshot> {
    if raw.len() < 6 {
        return Err(Error::new("truncated mycelium portable snapshot"));
    }
    let mut magic = [0u8; 6];
    magic.copy_from_slice(&raw[..6]);
    let compressed = match &magic {
        SNAPSHOT_MAGIC => true,
        SNAPSHOT_MAGIC_V2 => true,
        SNAPSHOT_MAGIC_V1 => false,
        _ => return Err(Error::new("not a mycelium portable snapshot")),
    };
    let manifest_length = read_u32(raw, 6, "truncated mycelium portable snapshot")? as usize;
    let manifest_start = 10usize;
    let manifest_end = manifest_start
        .checked_add(manifest_length)
        .ok_or_else(|| Error::new("manifest length overflows"))?;
    if manifest_end + 4 > raw.len() {
        return Err(Error::new("truncated mycelium portable snapshot"));
    }
    let codes_length =
        read_u32(raw, manifest_end, "truncated mycelium portable snapshot")? as usize;
    let codes_start = manifest_end + 4;
    let codes_end = codes_start
        .checked_add(codes_length)
        .ok_or_else(|| Error::new("codes length overflows"))?;
    if codes_end > raw.len() {
        return Err(Error::new("truncated mycelium portable snapshot"));
    }
    let checksum = if &magic == SNAPSHOT_MAGIC {
        if raw.len() != codes_end + CHECKSUM_BYTES {
            return Err(Error::new(
                "trailing bytes after mycelium portable snapshot",
            ));
        }
        let digest = Sha256::digest(&raw[6..codes_end]);
        if digest.as_slice() != &raw[codes_end..codes_end + CHECKSUM_BYTES] {
            return Err(Error::new("mycelium portable snapshot checksum mismatch"));
        }
        let mut stored = [0u8; 32];
        stored.copy_from_slice(&raw[codes_end..codes_end + CHECKSUM_BYTES]);
        Some(stored)
    } else {
        if raw.len() != codes_end {
            return Err(Error::new(
                "trailing bytes after mycelium portable snapshot",
            ));
        }
        None
    };
    let manifest_zlib = raw[manifest_start..manifest_end].to_vec();
    let manifest_bytes = if compressed {
        let mut decoder = ZlibDecoder::new(manifest_zlib.as_slice());
        let mut output = Vec::new();
        {
            let mut limited = (&mut decoder).take(MAX_MANIFEST_BYTES as u64 + 1);
            limited
                .read_to_end(&mut output)
                .map_err(|_| Error::new("manifest is not valid zlib"))?;
        }
        if output.len() > MAX_MANIFEST_BYTES {
            return Err(Error::new(
                "manifest inflates past the 256 MiB decode limit",
            ));
        }
        if decoder.total_in() as usize != manifest_zlib.len() {
            return Err(Error::new(
                "manifest has trailing bytes after the zlib stream",
            ));
        }
        output
    } else {
        manifest_zlib.clone()
    };
    let manifest: Value = serde_json::from_slice(&manifest_bytes)?;
    ManifestView::new(&manifest).validate(codes_length)?;
    Ok(Snapshot {
        magic,
        manifest,
        manifest_bytes,
        manifest_zlib,
        codes: raw[codes_start..codes_end].to_vec(),
        checksum,
    })
}

pub fn build_snapshot_parts(manifest_zlib: &[u8], codes: &[u8]) -> Result<Vec<u8>> {
    let manifest_length = u32::try_from(manifest_zlib.len())
        .map_err(|_| Error::new("manifest section is too large for a snapshot"))?;
    let codes_length = u32::try_from(codes.len())
        .map_err(|_| Error::new("codes section is too large for a snapshot"))?;
    let capacity = 6usize
        .checked_add(4)
        .and_then(|value| value.checked_add(manifest_zlib.len()))
        .and_then(|value| value.checked_add(4))
        .and_then(|value| value.checked_add(codes.len()))
        .and_then(|value| value.checked_add(32))
        .ok_or_else(|| Error::new("snapshot length overflows usize"))?;
    let mut body = Vec::with_capacity(capacity);
    body.extend_from_slice(SNAPSHOT_MAGIC);
    body.extend_from_slice(&manifest_length.to_le_bytes());
    body.extend_from_slice(manifest_zlib);
    body.extend_from_slice(&codes_length.to_le_bytes());
    body.extend_from_slice(codes);
    let digest = Sha256::digest(&body[6..]);
    body.extend_from_slice(&digest);
    Ok(body)
}

pub fn write_snapshot(manifest_bytes: &[u8], codes: &[u8]) -> Result<Vec<u8>> {
    let manifest: Value = serde_json::from_slice(manifest_bytes)?;
    ManifestView::new(&manifest).validate(codes.len())?;
    let mut encoder = ZlibEncoder::new(Vec::new(), Compression::default());
    encoder.write_all(manifest_bytes)?;
    let manifest_zlib = encoder.finish()?;
    build_snapshot_parts(&manifest_zlib, codes)
}

pub fn sha256_hex(data: &[u8]) -> String {
    let digest = Sha256::digest(data);
    let mut output = String::with_capacity(64);
    for byte in digest {
        output.push_str(&format!("{byte:02x}"));
    }
    output
}
