//! `MYCD1`/`MYCD2`/`MYCD3` delta journal framing.

use crate::crc32::crc32;
use crate::error::{Error, Result};

pub const DELTA_MAGIC: &[u8; 6] = b"MYCD3\n";
pub const DELTA_MAGIC_V2: &[u8; 6] = b"MYCD2\n";
pub const DELTA_MAGIC_V1: &[u8; 6] = b"MYCD1\n";

#[derive(Debug, Clone, PartialEq)]
pub struct DeltaRecord {
    pub op: u8,
    pub key: String,
    pub payload: Vec<u8>,
    pub vector: Option<Vec<f32>>,
}

impl DeltaRecord {
    pub fn put(key: impl Into<String>, payload: Vec<u8>, vector: Vec<f32>) -> Self {
        Self {
            op: 1,
            key: key.into(),
            payload,
            vector: Some(vector),
        }
    }

    pub fn delete(key: impl Into<String>) -> Self {
        Self {
            op: 2,
            key: key.into(),
            payload: Vec::new(),
            vector: None,
        }
    }
}

#[derive(Debug, Clone)]
pub struct DeltaJournal {
    pub version: u8,
    pub records: Vec<DeltaRecord>,
    pub deletes: Vec<String>,
}

fn read_u16(raw: &[u8], offset: usize) -> Result<u16> {
    if offset + 2 > raw.len() {
        return Err(Error::new("truncated mycelium delta journal"));
    }
    Ok(u16::from_le_bytes([raw[offset], raw[offset + 1]]))
}

fn read_u32(raw: &[u8], offset: usize) -> Result<u32> {
    if offset + 4 > raw.len() {
        return Err(Error::new("truncated mycelium delta journal"));
    }
    Ok(u32::from_le_bytes([
        raw[offset],
        raw[offset + 1],
        raw[offset + 2],
        raw[offset + 3],
    ]))
}

pub fn read_delta(raw: &[u8]) -> Result<DeltaJournal> {
    if raw.len() < 6 {
        return Err(Error::new("truncated mycelium delta journal"));
    }
    let version = match &raw[..6] {
        magic if magic == DELTA_MAGIC.as_slice() => 3,
        magic if magic == DELTA_MAGIC_V2.as_slice() => 2,
        magic if magic == DELTA_MAGIC_V1.as_slice() => 1,
        _ => return Err(Error::new("not a mycelium delta journal")),
    };
    let header = if version == 3 { 11 } else { 10 };
    let has_crc = version >= 2;
    let mut records = Vec::new();
    let mut deletes = Vec::new();
    let mut offset = 6usize;
    while offset < raw.len() {
        let start = offset;
        if offset + header > raw.len() {
            return Err(Error::new("truncated mycelium delta journal"));
        }
        let op = if version == 3 { raw[offset] } else { 1 };
        if op != 1 && op != 2 {
            return Err(Error::new("unknown delta operation"));
        }
        let field = if version == 3 { offset + 1 } else { offset };
        let key_length = read_u16(raw, field)? as usize;
        let payload_length = read_u32(raw, field + 2)? as usize;
        let dim = read_u32(raw, field + 6)? as usize;
        let key_start = start + header;
        let payload_start = key_start
            .checked_add(key_length)
            .ok_or_else(|| Error::new("delta record length overflows"))?;
        let vector_start = payload_start
            .checked_add(payload_length)
            .ok_or_else(|| Error::new("delta record length overflows"))?;
        let body_end = vector_start
            .checked_add(
                dim.checked_mul(4)
                    .ok_or_else(|| Error::new("vector length overflows"))?,
            )
            .ok_or_else(|| Error::new("delta record length overflows"))?;
        let record_end = body_end + if has_crc { 4 } else { 0 };
        if record_end > raw.len() {
            return Err(Error::new("truncated mycelium delta journal"));
        }
        if has_crc {
            let expected = read_u32(raw, body_end)?;
            let actual = crc32(&raw[start..body_end]);
            if expected != actual {
                return Err(Error::new("delta record checksum mismatch"));
            }
        }
        if op == 2 && (payload_length != 0 || dim != 0) {
            return Err(Error::new("delete record must not store payload or vector"));
        }
        let key = std::str::from_utf8(&raw[key_start..payload_start])
            .map_err(|_| Error::new("delta key is not UTF-8"))?
            .to_owned();
        let payload = raw[payload_start..vector_start].to_vec();
        let vector = if dim == 0 {
            None
        } else {
            let mut values = Vec::with_capacity(dim);
            for index in 0..dim {
                let at = vector_start + index * 4;
                values.push(f32::from_le_bytes([
                    raw[at],
                    raw[at + 1],
                    raw[at + 2],
                    raw[at + 3],
                ]));
            }
            Some(values)
        };
        if op == 2 {
            deletes.push(key.clone());
        }
        records.push(DeltaRecord {
            op,
            key,
            payload,
            vector,
        });
        offset = record_end;
    }
    Ok(DeltaJournal {
        version,
        records,
        deletes,
    })
}

pub fn encode_record(record: &DeltaRecord) -> Result<Vec<u8>> {
    if record.op != 1 && record.op != 2 {
        return Err(Error::new("unknown delta operation"));
    }
    let key = record.key.as_bytes();
    if key.len() > u16::MAX as usize {
        return Err(Error::new("delta key is too long"));
    }
    if record.payload.len() > u32::MAX as usize {
        return Err(Error::new("delta payload is too long"));
    }
    let vector = record.vector.as_deref().unwrap_or(&[]);
    if vector.len() > u32::MAX as usize {
        return Err(Error::new("delta vector is too long"));
    }
    if record.op == 2 && (!record.payload.is_empty() || !vector.is_empty()) {
        return Err(Error::new("delete record must not store payload or vector"));
    }
    let mut body = Vec::with_capacity(11 + key.len() + record.payload.len() + vector.len() * 4);
    body.push(record.op);
    body.extend_from_slice(&(key.len() as u16).to_le_bytes());
    body.extend_from_slice(&(record.payload.len() as u32).to_le_bytes());
    body.extend_from_slice(&(vector.len() as u32).to_le_bytes());
    body.extend_from_slice(key);
    body.extend_from_slice(&record.payload);
    for value in vector {
        body.extend_from_slice(&value.to_le_bytes());
    }
    let checksum = crc32(&body);
    body.extend_from_slice(&checksum.to_le_bytes());
    Ok(body)
}

pub fn encode_journal(records: &[DeltaRecord]) -> Result<Vec<u8>> {
    let mut output = Vec::new();
    output.extend_from_slice(DELTA_MAGIC);
    for record in records {
        output.extend_from_slice(&encode_record(record)?);
    }
    Ok(output)
}
