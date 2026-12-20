//! D4 and packed-residual-E8 codecs.
//!
//! These are the byte-level kernels from `docs/FORMAT.md`. The Rust output is
//! compared against the Python golden vectors in `tests/parity.rs`.

use serde_json::Value;

use crate::bits::{BitReader, BitWriter};
use crate::error::{Error, Result};
use crate::manifest::{ceil_div, checked_mask, ManifestView};

pub fn round_even(value: f64) -> f64 {
    let floor = value.floor();
    let fraction = value - floor;
    if fraction < 0.5 {
        floor
    } else if fraction > 0.5 {
        floor + 1.0
    } else if floor.rem_euclid(2.0) == 0.0 {
        floor
    } else {
        floor + 1.0
    }
}

const MAX_SCALED: f64 = 9_007_199_254_740_992.0;

fn validate_scaled(values: &[f64]) -> Result<()> {
    for (index, value) in values.iter().enumerate() {
        if !value.is_finite() || value.abs() > MAX_SCALED {
            return Err(Error::new(format!(
                "scaled coordinate {index} is outside the safe quantization range"
            )));
        }
    }
    Ok(())
}

fn nearest_d4(point: &[f64; 4]) -> [i64; 4] {
    let mut rounded = [0i64; 4];
    let mut sum = 0i128;
    let mut selected = 0usize;
    let mut deviation = -1.0f64;
    for index in 0..4 {
        rounded[index] = round_even(point[index]) as i64;
        sum += rounded[index] as i128;
        let current = (point[index] - rounded[index] as f64).abs();
        if current > deviation {
            deviation = current;
            selected = index;
        }
    }
    if sum % 2 != 0 {
        rounded[selected] += if point[selected] >= rounded[selected] as f64 {
            1
        } else {
            -1
        };
    }
    rounded
}

fn nearest_d8(point: &[f64; 8]) -> [f64; 8] {
    let mut rounded = [0.0f64; 8];
    let mut sum = 0i128;
    let mut selected = 0usize;
    let mut deviation = -1.0f64;
    for index in 0..8 {
        rounded[index] = round_even(point[index]);
        sum += rounded[index] as i128;
        let current = (point[index] - rounded[index]).abs();
        if current > deviation {
            deviation = current;
            selected = index;
        }
    }
    if sum % 2 != 0 {
        rounded[selected] += if point[selected] - rounded[selected] >= 0.0 {
            1.0
        } else {
            -1.0
        };
    }
    rounded
}

#[inline]
fn repair_parity(units: &mut [i64; 8], limit: i64) {
    // Match the stable descending-|unit| order: ties keep the lower coordinate.
    let mut selected = 0usize;
    let mut best = units[0].abs();
    for (index, unit) in units.iter().enumerate().skip(1) {
        let candidate = unit.abs();
        if candidate > best {
            best = candidate;
            selected = index;
        }
    }
    if units[selected] < limit {
        units[selected] += 1;
    } else {
        units[selected] -= 1;
    }
}

fn nearest_e8(point: &[f64; 8]) -> [f64; 8] {
    let integer = nearest_d8(point);
    let mut shifted = [0.0f64; 8];
    for index in 0..8 {
        shifted[index] = point[index] - 0.5;
    }
    let half_raw = nearest_d8(&shifted);
    let mut half = [0.0f64; 8];
    let mut integer_distance = 0.0f64;
    let mut half_distance = 0.0f64;
    for index in 0..8 {
        half[index] = half_raw[index] + 0.5;
        let a = point[index] - integer[index];
        let b = point[index] - half[index];
        integer_distance += a * a;
        half_distance += b * b;
    }
    if integer_distance <= half_distance {
        integer
    } else {
        half
    }
}

fn validate_vector(vector: &[f64], dim: usize) -> Result<()> {
    if vector.len() != dim {
        return Err(Error::new(format!(
            "vector must be {dim}D, got {}D",
            vector.len()
        )));
    }
    for (index, value) in vector.iter().enumerate() {
        if !value.is_finite() {
            return Err(Error::new(format!(
                "vector contains a non-finite value at {index}"
            )));
        }
    }
    Ok(())
}

#[derive(Debug, Clone)]
pub struct D4Codec {
    pub dim: usize,
    pub bits: u32,
    pub blocks: usize,
    pub limit: i64,
    pub offset: u32,
    pub center: Vec<f64>,
    pub scale: Vec<f64>,
}

impl D4Codec {
    pub fn new(dim: usize, bits: u32) -> Result<Self> {
        if dim == 0 || dim % 4 != 0 {
            return Err(Error::new("dim must be a positive multiple of 4"));
        }
        checked_mask(bits as u64)?;
        Ok(Self {
            dim,
            bits,
            blocks: dim / 4,
            limit: (1i64 << (bits - 1)) - 1,
            offset: 1u32 << (bits - 1),
            center: Vec::new(),
            scale: Vec::new(),
        })
    }

    pub fn from_manifest(value: &Value) -> Result<Self> {
        let view = ManifestView::new(value);
        if view.string("codec")? != "packed-d4" {
            return Err(Error::new("manifest codec is not packed-d4"));
        }
        let dim = view.usize("dim")?;
        let bits =
            u32::try_from(view.u64("bits")?).map_err(|_| Error::new("bits does not fit in u32"))?;
        let mut codec = Self::new(dim, bits)?;
        let blocks = view.usize("n_blocks")?;
        if blocks != codec.blocks {
            return Err(Error::new("packed-d4 n_blocks does not match dim"));
        }
        let offset = view.u64("offset")?;
        let mask = view.u64("mask")?;
        if offset != 1u64 << (bits - 1) || mask != checked_mask(bits as u64)? {
            return Err(Error::new("packed-d4 offset or mask is inconsistent"));
        }
        let nbytes = view.usize("code_nbytes")?;
        if nbytes != codec.code_nbytes() {
            return Err(Error::new("packed-d4 code_nbytes is inconsistent"));
        }
        codec.center = view.f64_array("center", dim)?;
        codec.scale = view.f64_array("scale", codec.blocks)?;
        Ok(codec)
    }

    pub fn code_nbytes(&self) -> usize {
        ceil_div(self.dim * self.bits as usize, 8)
    }

    pub fn fit(&mut self, vectors: &[Vec<f64>]) -> Result<()> {
        if vectors.is_empty() {
            return Err(Error::new("cannot fit an empty vector set"));
        }
        for vector in vectors {
            validate_vector(vector, self.dim)?;
        }
        let mut center = vec![0.0f64; self.dim];
        for vector in vectors {
            for index in 0..self.dim {
                center[index] += vector[index];
            }
        }
        for value in &mut center {
            *value /= vectors.len() as f64;
        }
        let mut scale = vec![0.0f64; self.blocks];
        for (block, slot) in scale.iter_mut().enumerate() {
            let start = block * 4;
            let mut max_abs = 0.0f64;
            for vector in vectors {
                for index in 0..4 {
                    max_abs = max_abs.max((vector[start + index] - center[start + index]).abs());
                }
            }
            *slot = (max_abs / self.limit as f64).max(1e-9);
        }
        self.center = center;
        self.scale = scale;
        Ok(())
    }

    pub fn encode(&self, vector: &[f64]) -> Result<Vec<u8>> {
        if self.center.len() != self.dim || self.scale.len() != self.blocks {
            return Err(Error::new("fit the codec before encoding"));
        }
        validate_vector(vector, self.dim)?;
        let mut writer = BitWriter::with_capacity(self.code_nbytes());
        for block in 0..self.blocks {
            let start = block * 4;
            let mut scaled = [0.0f64; 4];
            for index in 0..4 {
                scaled[index] =
                    (vector[start + index] - self.center[start + index]) / self.scale[block];
            }
            validate_scaled(&scaled)?;
            let mut point = nearest_d4(&scaled);
            for value in &mut point {
                *value = (*value).clamp(-self.limit, self.limit);
            }
            if point.iter().sum::<i64>() % 2 != 0 {
                let mut selected = 0usize;
                let mut best = -1i64;
                for (index, value) in point.iter().enumerate() {
                    if value.abs() > best {
                        best = value.abs();
                        selected = index;
                    }
                }
                if point[selected] > -self.limit {
                    point[selected] -= 1;
                } else {
                    point[selected] += 1;
                }
            }
            for value in point {
                writer.write((value + self.offset as i64) as u32, self.bits as usize);
            }
        }
        Ok(writer.into_bytes())
    }

    pub fn decode(&self, code: &[u8]) -> Result<Vec<f64>> {
        let mut output = vec![0.0f64; self.dim];
        self.decode_into(code, &mut output)?;
        Ok(output)
    }

    pub fn decode_into(&self, code: &[u8], output: &mut [f64]) -> Result<()> {
        if self.center.len() != self.dim || self.scale.len() != self.blocks {
            return Err(Error::new("fit the codec before decoding"));
        }
        if code.len() < self.code_nbytes() {
            return Err(Error::new("packed-d4 code is truncated"));
        }
        if output.len() != self.dim {
            return Err(Error::new("output length does not match the codec"));
        }
        let mut reader = BitReader::new(code);
        for block in 0..self.blocks {
            for index in 0..4 {
                let value = reader.read(self.bits as usize)? as i64 - self.offset as i64;
                let position = block * 4 + index;
                output[position] = value as f64 * self.scale[block] + self.center[position];
            }
        }
        Ok(())
    }
}

#[derive(Debug, Clone)]
pub struct E8Codec {
    pub dim: usize,
    pub base_bits: u32,
    pub residual_bits: u32,
    pub blocks: usize,
    pub limit: i64,
    pub residual_limit: i64,
    pub base_offset: u32,
    pub residual_offset: u32,
    pub base_nbytes: usize,
    pub residual_nbytes: usize,
    pub base_center: Vec<f64>,
    pub base_scale: Vec<f64>,
}

impl E8Codec {
    pub fn new(dim: usize, base_bits: u32, residual_bits: u32) -> Result<Self> {
        if dim == 0 || dim % 8 != 0 {
            return Err(Error::new("dim must be a positive multiple of 8"));
        }
        checked_mask(base_bits as u64)?;
        checked_mask(residual_bits as u64)?;
        let blocks = dim / 8;
        Ok(Self {
            dim,
            base_bits,
            residual_bits,
            blocks,
            limit: (1i64 << (base_bits - 1)) - 1,
            residual_limit: (1i64 << (residual_bits - 1)) - 1,
            base_offset: 1u32 << (base_bits - 1),
            residual_offset: 1u32 << (residual_bits - 1),
            base_nbytes: ceil_div(blocks * (8 * base_bits as usize + 1), 8),
            residual_nbytes: ceil_div(dim * residual_bits as usize, 8),
            base_center: Vec::new(),
            base_scale: Vec::new(),
        })
    }

    pub fn from_manifest(value: &Value) -> Result<Self> {
        let view = ManifestView::new(value);
        if view.string("codec")? != "packed-residual-e8" {
            return Err(Error::new("manifest codec is not packed-residual-e8"));
        }
        let dim = view.usize("dim")?;
        let base_bits = u32::try_from(view.u64("base_bits")?)
            .map_err(|_| Error::new("base_bits does not fit in u32"))?;
        let residual_bits = u32::try_from(view.u64("residual_bits")?)
            .map_err(|_| Error::new("residual_bits does not fit in u32"))?;
        let mut codec = Self::new(dim, base_bits, residual_bits)?;
        if view.usize("base_nbytes")? != codec.base_nbytes {
            return Err(Error::new("packed-residual-e8 base_nbytes is inconsistent"));
        }
        if view.usize("residual_nbytes")? != codec.residual_nbytes {
            return Err(Error::new(
                "packed-residual-e8 residual_nbytes is inconsistent",
            ));
        }
        if view.usize("code_nbytes")? != codec.code_nbytes() {
            return Err(Error::new("packed-residual-e8 code_nbytes is inconsistent"));
        }
        if view.u64("base_offset")? != 1u64 << (base_bits - 1)
            || view.u64("residual_offset")? != 1u64 << (residual_bits - 1)
        {
            return Err(Error::new("packed-residual-e8 offsets are inconsistent"));
        }
        if view.u64("base_mask")? != checked_mask(base_bits as u64)?
            || view.u64("residual_mask")? != checked_mask(residual_bits as u64)?
        {
            return Err(Error::new("packed-residual-e8 masks are inconsistent"));
        }
        codec.base_center = view.f64_array("base_center", dim)?;
        codec.base_scale = view.f64_array("base_scale", codec.blocks)?;
        Ok(codec)
    }

    pub fn code_nbytes(&self) -> usize {
        self.base_nbytes + self.residual_nbytes + 4
    }

    pub fn fit(&mut self, vectors: &[Vec<f64>]) -> Result<()> {
        if vectors.is_empty() {
            return Err(Error::new("cannot fit an empty vector set"));
        }
        for vector in vectors {
            validate_vector(vector, self.dim)?;
        }
        let mut center = vec![0.0f64; self.dim];
        for vector in vectors {
            for index in 0..self.dim {
                center[index] += vector[index];
            }
        }
        for value in &mut center {
            *value /= vectors.len() as f64;
        }
        let mut scale = vec![0.0f64; self.blocks];
        for (block, slot) in scale.iter_mut().enumerate() {
            let start = block * 8;
            let mut max_abs = 0.0f64;
            for vector in vectors {
                for index in 0..8 {
                    max_abs = max_abs.max((vector[start + index] - center[start + index]).abs());
                }
            }
            *slot = (max_abs / self.limit as f64).max(1e-9);
        }
        self.base_center = center;
        self.base_scale = scale;
        Ok(())
    }

    pub fn encode(&self, vector: &[f64]) -> Result<Vec<u8>> {
        if self.base_center.len() != self.dim || self.base_scale.len() != self.blocks {
            return Err(Error::new("fit the codec before encoding"));
        }
        validate_vector(vector, self.dim)?;
        let mut writer = BitWriter::with_capacity(self.code_nbytes());
        let mut base = vec![0.0f64; self.dim];
        for block in 0..self.blocks {
            let start = block * 8;
            let mut scaled = [0.0f64; 8];
            for index in 0..8 {
                scaled[index] = (vector[start + index] - self.base_center[start + index])
                    / self.base_scale[block];
            }
            validate_scaled(&scaled)?;
            let point = nearest_e8(&scaled);
            let parity = if point
                .iter()
                .any(|value| (*value - round_even(*value)).abs() > 1e-9)
            {
                1u32
            } else {
                0u32
            };
            let mut units = [0i64; 8];
            for index in 0..8 {
                units[index] = (point[index].floor() as i64).clamp(-self.limit, self.limit);
            }
            if units.iter().sum::<i64>() % 2 != 0 {
                repair_parity(&mut units, self.limit);
            }
            for unit in units {
                writer.write(
                    (unit + self.base_offset as i64) as u32,
                    self.base_bits as usize,
                );
            }
            writer.write(parity, 1);
            for index in 0..8 {
                base[start + index] = (units[index] as f64 + parity as f64 * 0.5)
                    * self.base_scale[block]
                    + self.base_center[start + index];
            }
        }
        writer.pad_to(self.base_nbytes * 8);
        let mut residual = vec![0.0f64; self.dim];
        let mut max_abs = 0.0f64;
        for index in 0..self.dim {
            residual[index] = vector[index] - base[index];
            max_abs = max_abs.max(residual[index].abs());
        }
        let scale = (max_abs / self.residual_limit as f64).max(1e-12);
        for value in residual {
            let quantized = round_even(value / scale).clamp(
                -(self.residual_limit as f64) - 1.0,
                self.residual_limit as f64,
            ) as i64;
            writer.write(
                (quantized + self.residual_offset as i64) as u32,
                self.residual_bits as usize,
            );
        }
        writer.pad_to((self.base_nbytes + self.residual_nbytes) * 8);
        let mut code = writer.into_bytes();
        code.extend_from_slice(&(scale as f32).to_le_bytes());
        Ok(code)
    }

    pub fn decode(&self, code: &[u8]) -> Result<Vec<f64>> {
        let mut output = vec![0.0f64; self.dim];
        self.decode_into(code, &mut output)?;
        Ok(output)
    }

    pub fn decode_into(&self, code: &[u8], output: &mut [f64]) -> Result<()> {
        if self.base_center.len() != self.dim || self.base_scale.len() != self.blocks {
            return Err(Error::new("fit the codec before decoding"));
        }
        if code.len() < self.code_nbytes() {
            return Err(Error::new("packed-residual-e8 code is truncated"));
        }
        if output.len() != self.dim {
            return Err(Error::new("output length does not match the codec"));
        }
        let scale_offset = self.base_nbytes + self.residual_nbytes;
        let scale = f32::from_le_bytes([
            code[scale_offset],
            code[scale_offset + 1],
            code[scale_offset + 2],
            code[scale_offset + 3],
        ]) as f64;
        let mut reader = BitReader::new(code);
        for block in 0..self.blocks {
            let start = block * 8;
            let mut units = [0i64; 8];
            for unit in &mut units {
                *unit = reader.read(self.base_bits as usize)? as i64 - self.base_offset as i64;
            }
            let parity = reader.read(1)?;
            for index in 0..8 {
                output[start + index] = (units[index] as f64 + parity as f64 * 0.5)
                    * self.base_scale[block]
                    + self.base_center[start + index];
            }
        }
        let padding = self.base_nbytes * 8 - reader.bit_offset();
        reader.skip(padding)?;
        for slot in &mut output[..self.dim] {
            let value =
                reader.read(self.residual_bits as usize)? as i64 - self.residual_offset as i64;
            *slot += value as f64 * scale;
        }
        Ok(())
    }
    /// Decode in Node's order: round the base to float32 before adding the
    /// residual. The Python product path uses [`Self::decode`] instead.
    pub fn decode_f32(&self, code: &[u8]) -> Result<Vec<f32>> {
        if self.base_center.len() != self.dim || self.base_scale.len() != self.blocks {
            return Err(Error::new("fit the codec before decoding"));
        }
        if code.len() < self.code_nbytes() {
            return Err(Error::new("packed-residual-e8 code is truncated"));
        }
        let scale_offset = self.base_nbytes + self.residual_nbytes;
        let scale = f32::from_le_bytes([
            code[scale_offset],
            code[scale_offset + 1],
            code[scale_offset + 2],
            code[scale_offset + 3],
        ]) as f64;
        let mut reader = BitReader::new(code);
        let mut output = vec![0.0f32; self.dim];
        for block in 0..self.blocks {
            let start = block * 8;
            let mut units = [0i64; 8];
            for unit in &mut units {
                *unit = reader.read(self.base_bits as usize)? as i64 - self.base_offset as i64;
            }
            let parity = reader.read(1)?;
            for index in 0..8 {
                output[start + index] =
                    ((units[index] as f64 + parity as f64 * 0.5) * self.base_scale[block]
                        + self.base_center[start + index]) as f32;
            }
        }
        let padding = self.base_nbytes * 8 - reader.bit_offset();
        reader.skip(padding)?;
        for slot in &mut output {
            let value =
                reader.read(self.residual_bits as usize)? as i64 - self.residual_offset as i64;
            *slot = (*slot as f64 + value as f64 * scale) as f32;
        }
        Ok(output)
    }
}

#[derive(Debug, Clone)]
pub struct E8BaseCodec {
    pub dim: usize,
    pub bits: u32,
    pub blocks: usize,
    pub limit: i64,
    pub offset: u32,
    pub nbytes: usize,
    pub center: Vec<f64>,
    pub scale: Vec<f64>,
}

impl E8BaseCodec {
    pub fn new(dim: usize, bits: u32) -> Result<Self> {
        if dim == 0 || dim % 8 != 0 {
            return Err(Error::new("dim must be a positive multiple of 8"));
        }
        checked_mask(bits as u64)?;
        let blocks = dim / 8;
        Ok(Self {
            dim,
            bits,
            blocks,
            limit: (1i64 << (bits - 1)) - 1,
            offset: 1u32 << (bits - 1),
            nbytes: ceil_div(blocks * (8 * bits as usize + 1), 8),
            center: Vec::new(),
            scale: Vec::new(),
        })
    }

    pub fn from_manifest(value: &Value) -> Result<Self> {
        let view = ManifestView::new(value);
        if view.string("codec")? != "packed-e8" {
            return Err(Error::new("manifest codec is not packed-e8"));
        }
        let dim = view.usize("dim")?;
        let bits =
            u32::try_from(view.u64("bits")?).map_err(|_| Error::new("bits does not fit in u32"))?;
        let mut codec = Self::new(dim, bits)?;
        if view.usize("n_blocks")? != codec.blocks {
            return Err(Error::new("packed-e8 n_blocks is inconsistent"));
        }
        if view.usize("code_nbytes")? != codec.nbytes {
            return Err(Error::new("packed-e8 code_nbytes is inconsistent"));
        }
        if view.u64("offset")? != 1u64 << (bits - 1) {
            return Err(Error::new("packed-e8 offset is inconsistent"));
        }
        if view.u64("mask")? != checked_mask(bits as u64)? {
            return Err(Error::new("packed-e8 mask is inconsistent"));
        }
        codec.center = view.f64_array("center", dim)?;
        codec.scale = view.f64_array("scale", codec.blocks)?;
        Ok(codec)
    }

    pub fn code_nbytes(&self) -> usize {
        self.nbytes
    }

    pub fn fit(&mut self, vectors: &[Vec<f64>]) -> Result<()> {
        if vectors.is_empty() {
            return Err(Error::new("cannot fit an empty vector set"));
        }
        for vector in vectors {
            validate_vector(vector, self.dim)?;
        }
        let mut center = vec![0.0f64; self.dim];
        for vector in vectors {
            for index in 0..self.dim {
                center[index] += vector[index];
            }
        }
        for value in &mut center {
            *value /= vectors.len() as f64;
        }
        let mut scale = vec![0.0f64; self.blocks];
        for (block, slot) in scale.iter_mut().enumerate() {
            let start = block * 8;
            let mut max_abs = 0.0f64;
            for vector in vectors {
                for index in 0..8 {
                    max_abs = max_abs.max((vector[start + index] - center[start + index]).abs());
                }
            }
            *slot = (max_abs / self.limit as f64).max(1e-9);
        }
        self.center = center;
        self.scale = scale;
        Ok(())
    }

    pub fn encode(&self, vector: &[f64]) -> Result<Vec<u8>> {
        if self.center.len() != self.dim || self.scale.len() != self.blocks {
            return Err(Error::new("fit the codec before encoding"));
        }
        validate_vector(vector, self.dim)?;
        let mut writer = BitWriter::with_capacity(self.nbytes);
        for block in 0..self.blocks {
            let start = block * 8;
            let mut scaled = [0.0f64; 8];
            for index in 0..8 {
                scaled[index] =
                    (vector[start + index] - self.center[start + index]) / self.scale[block];
            }
            validate_scaled(&scaled)?;
            let point = nearest_e8(&scaled);
            let parity = if point
                .iter()
                .any(|value| (*value - round_even(*value)).abs() > 1e-9)
            {
                1u32
            } else {
                0u32
            };
            let mut units = [0i64; 8];
            for index in 0..8 {
                units[index] = (point[index].floor() as i64).clamp(-self.limit, self.limit);
            }
            if units.iter().sum::<i64>() % 2 != 0 {
                repair_parity(&mut units, self.limit);
            }
            for unit in units {
                writer.write((unit + self.offset as i64) as u32, self.bits as usize);
            }
            writer.write(parity, 1);
        }
        writer.pad_to(self.nbytes * 8);
        Ok(writer.into_bytes())
    }

    pub fn decode(&self, code: &[u8]) -> Result<Vec<f64>> {
        let mut output = vec![0.0f64; self.dim];
        self.decode_into(code, &mut output)?;
        Ok(output)
    }

    pub fn decode_into(&self, code: &[u8], output: &mut [f64]) -> Result<()> {
        if self.center.len() != self.dim || self.scale.len() != self.blocks {
            return Err(Error::new("fit the codec before decoding"));
        }
        if code.len() < self.nbytes {
            return Err(Error::new("packed-e8 code is truncated"));
        }
        if output.len() != self.dim {
            return Err(Error::new("output length does not match the codec"));
        }
        let mut reader = BitReader::new(code);
        for block in 0..self.blocks {
            let start = block * 8;
            let mut units = [0i64; 8];
            for unit in &mut units {
                *unit = reader.read(self.bits as usize)? as i64 - self.offset as i64;
            }
            let parity = reader.read(1)?;
            for index in 0..8 {
                output[start + index] = (units[index] as f64 + parity as f64 * 0.5)
                    * self.scale[block]
                    + self.center[start + index];
            }
        }
        Ok(())
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum E8ResidualMode {
    Scalar,
    E8,
}

impl E8ResidualMode {
    fn name(self) -> &'static str {
        match self {
            Self::Scalar => "scalar",
            Self::E8 => "e8",
        }
    }
}

fn encode_e8_base_into(
    center: &[f64],
    scale: &[f64],
    base_bits: u32,
    base_nbytes: usize,
    vector: &[f64],
    writer: &mut BitWriter,
    base: &mut [f64],
) -> Result<()> {
    let limit = (1i64 << (base_bits - 1)) - 1;
    let base_offset = 1u32 << (base_bits - 1);
    writer.clear();
    for (block, &block_scale) in scale.iter().enumerate() {
        let start = block * 8;
        let mut scaled = [0.0f64; 8];
        for index in 0..8 {
            scaled[index] = (vector[start + index] - center[start + index]) / block_scale;
        }
        validate_scaled(&scaled)?;
        let point = nearest_e8(&scaled);
        let parity = if point
            .iter()
            .any(|value| (*value - round_even(*value)).abs() > 1e-9)
        {
            1u32
        } else {
            0u32
        };
        let mut units = [0i64; 8];
        for index in 0..8 {
            units[index] = (point[index].floor() as i64).clamp(-limit, limit);
        }
        if units.iter().sum::<i64>() % 2 != 0 {
            repair_parity(&mut units, limit);
        }
        for unit in units {
            writer.write((unit + base_offset as i64) as u32, base_bits as usize);
        }
        writer.write(parity, 1);
        for index in 0..8 {
            base[start + index] =
                (units[index] as f64 + parity as f64 * 0.5) * block_scale + center[start + index];
        }
    }
    writer.pad_to(base_nbytes * 8);
    Ok(())
}

struct E8HighScratch {
    base_writer: BitWriter,
    residual_writer: BitWriter,
    base: Vec<f64>,
    residual: Vec<f64>,
}

impl E8HighScratch {
    fn new(codec: &E8HighCodec) -> Self {
        Self {
            base_writer: BitWriter::with_capacity(codec.base_nbytes),
            residual_writer: BitWriter::with_capacity(codec.residual_nbytes),
            base: vec![0.0f64; codec.dim],
            residual: vec![0.0f64; codec.dim],
        }
    }
}

#[derive(Debug, Clone)]
pub struct E8HighCodec {
    pub dim: usize,
    pub base_bits: u32,
    pub residual_bits: u32,
    pub residual_mode: E8ResidualMode,
    pub blocks: usize,
    pub limit: i64,
    pub residual_limit: i64,
    pub base_offset: u32,
    pub residual_offset: u32,
    pub base_nbytes: usize,
    pub residual_nbytes: usize,
    pub base_center: Vec<f64>,
    pub base_scale: Vec<f64>,
}

impl E8HighCodec {
    fn new(
        dim: usize,
        base_bits: u32,
        residual_bits: u32,
        residual_mode: E8ResidualMode,
    ) -> Result<Self> {
        if dim == 0 || dim % 8 != 0 {
            return Err(Error::new("dim must be a positive multiple of 8"));
        }
        checked_mask(base_bits as u64)?;
        if !(2..=16).contains(&residual_bits) {
            return Err(Error::new("residual_bits must be between 2 and 16"));
        }
        let blocks = dim / 8;
        let base_nbytes = ceil_div(blocks * (8 * base_bits as usize + 1), 8);
        let residual_nbytes = match residual_mode {
            E8ResidualMode::Scalar => ceil_div(dim * residual_bits as usize, 8),
            E8ResidualMode::E8 => ceil_div(blocks * (8 * residual_bits as usize + 1), 8),
        };
        Ok(Self {
            dim,
            base_bits,
            residual_bits,
            residual_mode,
            blocks,
            limit: (1i64 << (base_bits - 1)) - 1,
            residual_limit: (1i64 << (residual_bits - 1)) - 1,
            base_offset: 1u32 << (base_bits - 1),
            residual_offset: 1u32 << (residual_bits - 1),
            base_nbytes,
            residual_nbytes,
            base_center: Vec::new(),
            base_scale: Vec::new(),
        })
    }

    pub fn codec_id(&self) -> &'static str {
        match self.residual_mode {
            E8ResidualMode::Scalar => "packed-residual-e8-hp",
            E8ResidualMode::E8 => "packed-residual-e8-e8",
        }
    }

    fn from_manifest_with(
        value: &Value,
        codec_id: &str,
        residual_mode: E8ResidualMode,
    ) -> Result<Self> {
        let view = ManifestView::new(value);
        if view.string("codec")? != codec_id {
            return Err(Error::new(format!("manifest codec is not {codec_id}")));
        }
        if view.string("residual_mode")? != residual_mode.name() {
            return Err(Error::new(format!("{codec_id} residual_mode is invalid")));
        }
        let dim = view.usize("dim")?;
        let base_bits = u32::try_from(view.u64("base_bits")?)
            .map_err(|_| Error::new("base_bits does not fit in u32"))?;
        let residual_bits = u32::try_from(view.u64("residual_bits")?)
            .map_err(|_| Error::new("residual_bits does not fit in u32"))?;
        let mut codec = Self::new(dim, base_bits, residual_bits, residual_mode)?;
        if view.usize("n_blocks")? != codec.blocks {
            return Err(Error::new(format!(
                "{codec_id} n_blocks does not match dim"
            )));
        }
        if view.usize("base_nbytes")? != codec.base_nbytes {
            return Err(Error::new(format!(
                "{codec_id} base_nbytes is inconsistent"
            )));
        }
        if view.usize("residual_nbytes")? != codec.residual_nbytes {
            return Err(Error::new(format!(
                "{codec_id} residual_nbytes is inconsistent"
            )));
        }
        if view.usize("code_nbytes")? != codec.code_nbytes() {
            return Err(Error::new(format!(
                "{codec_id} code_nbytes is inconsistent"
            )));
        }
        if view.u64("base_offset")? != 1u64 << (base_bits - 1)
            || view.u64("residual_offset")? != 1u64 << (residual_bits - 1)
        {
            return Err(Error::new(format!("{codec_id} offsets are inconsistent")));
        }
        let residual_mask = (1u64 << residual_bits) - 1;
        if view.u64("base_mask")? != checked_mask(base_bits as u64)?
            || view.u64("residual_mask")? != residual_mask
        {
            return Err(Error::new(format!("{codec_id} masks are inconsistent")));
        }
        codec.base_center = view.f64_array("base_center", dim)?;
        codec.base_scale = view.f64_array("base_scale", codec.blocks)?;
        Ok(codec)
    }

    pub fn code_nbytes(&self) -> usize {
        self.base_nbytes + self.residual_nbytes + 4
    }

    pub fn fit(&mut self, vectors: &[Vec<f64>]) -> Result<()> {
        if vectors.is_empty() {
            return Err(Error::new("cannot fit an empty vector set"));
        }
        for vector in vectors {
            validate_vector(vector, self.dim)?;
        }
        let mut center = vec![0.0f64; self.dim];
        for vector in vectors {
            for index in 0..self.dim {
                center[index] += vector[index];
            }
        }
        for value in &mut center {
            *value /= vectors.len() as f64;
        }
        let mut scale = vec![0.0f64; self.blocks];
        for (block, slot) in scale.iter_mut().enumerate() {
            let start = block * 8;
            let mut max_abs = 0.0f64;
            for vector in vectors {
                for index in 0..8 {
                    max_abs = max_abs.max((vector[start + index] - center[start + index]).abs());
                }
            }
            *slot = (max_abs / self.limit as f64).max(1e-9);
        }
        self.base_center = center;
        self.base_scale = scale;
        Ok(())
    }

    fn encode_into(&self, vector: &[f64], scratch: &mut E8HighScratch) -> Result<Vec<u8>> {
        let E8HighScratch {
            base_writer,
            residual_writer,
            base,
            residual,
        } = scratch;
        validate_vector(vector, self.dim)?;
        encode_e8_base_into(
            &self.base_center,
            &self.base_scale,
            self.base_bits,
            self.base_nbytes,
            vector,
            base_writer,
            base,
        )?;
        let mut max_abs = 0.0f64;
        for index in 0..self.dim {
            residual[index] = vector[index] - base[index];
            max_abs = max_abs.max(residual[index].abs());
        }
        let scale32 = (max_abs / self.residual_limit as f64).max(1e-12) as f32;
        let scale = scale32 as f64;
        residual_writer.clear();
        match self.residual_mode {
            E8ResidualMode::Scalar => {
                for &value in residual.iter() {
                    let quantized = round_even(value / scale).clamp(
                        -(self.residual_limit as f64) - 1.0,
                        self.residual_limit as f64,
                    ) as i64;
                    residual_writer.write(
                        (quantized + self.residual_offset as i64) as u32,
                        self.residual_bits as usize,
                    );
                }
            }
            E8ResidualMode::E8 => {
                for block in 0..self.blocks {
                    let start = block * 8;
                    let mut scaled = [0.0f64; 8];
                    for index in 0..8 {
                        scaled[index] = residual[start + index] / scale;
                    }
                    let point = nearest_e8(&scaled);
                    let half = if point
                        .iter()
                        .any(|value| (*value - round_even(*value)).abs() > 1e-9)
                    {
                        1u32
                    } else {
                        0u32
                    };
                    let mut units = [0i64; 8];
                    for index in 0..8 {
                        units[index] = (point[index].floor() as i64)
                            .clamp(-self.residual_limit, self.residual_limit);
                    }
                    if units.iter().sum::<i64>() % 2 != 0 {
                        repair_parity(&mut units, self.residual_limit);
                    }
                    for unit in units {
                        residual_writer.write(
                            (unit + self.residual_offset as i64) as u32,
                            self.residual_bits as usize,
                        );
                    }
                    residual_writer.write(half, 1);
                }
            }
        }
        residual_writer.pad_to(self.residual_nbytes * 8);
        let mut code = Vec::with_capacity(self.code_nbytes());
        code.extend_from_slice(base_writer.as_slice());
        code.extend_from_slice(residual_writer.as_slice());
        code.extend_from_slice(&scale32.to_le_bytes());
        Ok(code)
    }

    pub fn encode(&self, vector: &[f64]) -> Result<Vec<u8>> {
        if self.base_center.len() != self.dim || self.base_scale.len() != self.blocks {
            return Err(Error::new("fit the codec before encoding"));
        }
        let mut scratch = E8HighScratch::new(self);
        self.encode_into(vector, &mut scratch)
    }

    pub fn encode_batch(&self, vectors: &[f64]) -> Result<Vec<Vec<u8>>> {
        if vectors.is_empty() {
            return Ok(Vec::new());
        }
        if self.base_center.len() != self.dim || self.base_scale.len() != self.blocks {
            return Err(Error::new("fit the codec before encoding"));
        }
        let mut scratch = E8HighScratch::new(self);
        let mut codes = Vec::with_capacity(vectors.len() / self.dim);
        for vector in vectors.chunks_exact(self.dim) {
            codes.push(self.encode_into(vector, &mut scratch)?);
        }
        Ok(codes)
    }

    pub fn decode(&self, code: &[u8]) -> Result<Vec<f64>> {
        let mut output = vec![0.0f64; self.dim];
        self.decode_into(code, &mut output)?;
        Ok(output)
    }

    pub fn decode_into(&self, code: &[u8], output: &mut [f64]) -> Result<()> {
        if self.base_center.len() != self.dim || self.base_scale.len() != self.blocks {
            return Err(Error::new("fit the codec before decoding"));
        }
        if code.len() < self.code_nbytes() {
            return Err(Error::new(format!("{} code is truncated", self.codec_id())));
        }
        if output.len() != self.dim {
            return Err(Error::new("output length does not match the codec"));
        }
        let scale_offset = self.base_nbytes + self.residual_nbytes;
        let scale = f32::from_le_bytes([
            code[scale_offset],
            code[scale_offset + 1],
            code[scale_offset + 2],
            code[scale_offset + 3],
        ]) as f64;
        let mut reader = BitReader::new(code);
        for block in 0..self.blocks {
            let start = block * 8;
            let mut units = [0i64; 8];
            for unit in &mut units {
                *unit = reader.read(self.base_bits as usize)? as i64 - self.base_offset as i64;
            }
            let parity = reader.read(1)?;
            for index in 0..8 {
                output[start + index] = (units[index] as f64 + parity as f64 * 0.5)
                    * self.base_scale[block]
                    + self.base_center[start + index];
            }
        }
        let padding = self.base_nbytes * 8 - reader.bit_offset();
        reader.skip(padding)?;
        match self.residual_mode {
            E8ResidualMode::Scalar => {
                for slot in &mut output[..self.dim] {
                    let value = reader.read(self.residual_bits as usize)? as i64
                        - self.residual_offset as i64;
                    *slot += value as f64 * scale;
                }
            }
            E8ResidualMode::E8 => {
                for block in 0..self.blocks {
                    let start = block * 8;
                    let mut units = [0i64; 8];
                    for unit in &mut units {
                        *unit = reader.read(self.residual_bits as usize)? as i64
                            - self.residual_offset as i64;
                    }
                    let half = reader.read(1)?;
                    for index in 0..8 {
                        let point = units[index] as f64 + half as f64 * 0.5;
                        output[start + index] += point * scale;
                    }
                }
            }
        }
        Ok(())
    }

    /// Decode in Node's order: round the base to float32 before adding the
    /// residual. The Python product path uses [`Self::decode`] instead.
    pub fn decode_f32(&self, code: &[u8]) -> Result<Vec<f32>> {
        if self.base_center.len() != self.dim || self.base_scale.len() != self.blocks {
            return Err(Error::new("fit the codec before decoding"));
        }
        if code.len() < self.code_nbytes() {
            return Err(Error::new(format!("{} code is truncated", self.codec_id())));
        }
        let scale_offset = self.base_nbytes + self.residual_nbytes;
        let scale = f32::from_le_bytes([
            code[scale_offset],
            code[scale_offset + 1],
            code[scale_offset + 2],
            code[scale_offset + 3],
        ]) as f64;
        let mut reader = BitReader::new(code);
        let mut output = vec![0.0f32; self.dim];
        for block in 0..self.blocks {
            let start = block * 8;
            let mut units = [0i64; 8];
            for unit in &mut units {
                *unit = reader.read(self.base_bits as usize)? as i64 - self.base_offset as i64;
            }
            let parity = reader.read(1)?;
            for index in 0..8 {
                output[start + index] =
                    ((units[index] as f64 + parity as f64 * 0.5) * self.base_scale[block]
                        + self.base_center[start + index]) as f32;
            }
        }
        let padding = self.base_nbytes * 8 - reader.bit_offset();
        reader.skip(padding)?;
        match self.residual_mode {
            E8ResidualMode::Scalar => {
                for slot in &mut output {
                    let value = reader.read(self.residual_bits as usize)? as i64
                        - self.residual_offset as i64;
                    *slot = (*slot as f64 + value as f64 * scale) as f32;
                }
            }
            E8ResidualMode::E8 => {
                for block in 0..self.blocks {
                    let start = block * 8;
                    let mut units = [0i64; 8];
                    for unit in &mut units {
                        *unit = reader.read(self.residual_bits as usize)? as i64
                            - self.residual_offset as i64;
                    }
                    let half = reader.read(1)?;
                    for index in 0..8 {
                        let point = units[index] as f64 + half as f64 * 0.5;
                        output[start + index] =
                            (output[start + index] as f64 + point * scale) as f32;
                    }
                }
            }
        }
        Ok(output)
    }
}

macro_rules! e8_high_wrapper {
    ($name:ident, $codec_id:literal, $mode:expr) => {
        #[derive(Debug, Clone)]
        pub struct $name {
            inner: E8HighCodec,
        }

        impl $name {
            pub fn new(dim: usize, base_bits: u32, residual_bits: u32) -> Result<Self> {
                Ok(Self {
                    inner: E8HighCodec::new(dim, base_bits, residual_bits, $mode)?,
                })
            }

            pub fn from_manifest(value: &Value) -> Result<Self> {
                Ok(Self {
                    inner: E8HighCodec::from_manifest_with(value, $codec_id, $mode)?,
                })
            }

            pub fn dim(&self) -> usize {
                self.inner.dim
            }

            pub fn code_nbytes(&self) -> usize {
                self.inner.code_nbytes()
            }

            pub fn fit(&mut self, vectors: &[Vec<f64>]) -> Result<()> {
                self.inner.fit(vectors)
            }

            pub fn encode(&self, vector: &[f64]) -> Result<Vec<u8>> {
                self.inner.encode(vector)
            }

            pub fn encode_batch(&self, vectors: &[f64]) -> Result<Vec<Vec<u8>>> {
                self.inner.encode_batch(vectors)
            }

            pub fn decode(&self, code: &[u8]) -> Result<Vec<f64>> {
                self.inner.decode(code)
            }

            pub fn decode_into(&self, code: &[u8], output: &mut [f64]) -> Result<()> {
                self.inner.decode_into(code, output)
            }

            pub fn decode_f32(&self, code: &[u8]) -> Result<Vec<f32>> {
                self.inner.decode_f32(code)
            }
        }
    };
}

e8_high_wrapper!(E8HPCodec, "packed-residual-e8-hp", E8ResidualMode::Scalar);
e8_high_wrapper!(E8E8Codec, "packed-residual-e8-e8", E8ResidualMode::E8);
