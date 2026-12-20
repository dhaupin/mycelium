//! Little-endian LSB-first bit packing used by the packed codecs.

use crate::error::{Error, Result};

#[derive(Debug, Clone, Default)]
pub struct BitWriter {
    data: Vec<u8>,
    bit_len: usize,
}

impl BitWriter {
    pub fn with_capacity(bytes: usize) -> Self {
        Self {
            data: Vec::with_capacity(bytes),
            bit_len: 0,
        }
    }

    pub fn clear(&mut self) {
        self.data.clear();
        self.bit_len = 0;
    }

    pub fn as_slice(&self) -> &[u8] {
        &self.data
    }

    pub fn write(&mut self, value: u32, count: usize) {
        debug_assert!(count <= 32);
        let needed = (self.bit_len + count).div_ceil(8);
        if self.data.len() < needed {
            self.data.resize(needed, 0);
        }
        let mask = if count == 32 {
            u32::MAX
        } else {
            (1u32 << count) - 1
        };
        let mut value = value & mask;
        let mut bit = self.bit_len;
        let mut remaining = count;
        while remaining > 0 {
            let offset = bit & 7;
            let take = remaining.min(8 - offset);
            let piece = (value & ((1u32 << take) - 1)) as u8;
            self.data[bit >> 3] |= piece << offset;
            value >>= take;
            bit += take;
            remaining -= take;
        }
        self.bit_len += count;
    }

    pub fn pad_to(&mut self, bit_len: usize) {
        if bit_len > self.bit_len {
            self.bit_len = bit_len;
            self.ensure_storage();
        }
    }

    fn ensure_storage(&mut self) {
        let needed = self.bit_len.div_ceil(8);
        if self.data.len() < needed {
            self.data.resize(needed, 0);
        }
    }

    pub fn bit_len(&self) -> usize {
        self.bit_len
    }

    pub fn into_bytes(self) -> Vec<u8> {
        self.data
    }
}

pub struct BitReader<'a> {
    data: &'a [u8],
    bit_len: usize,
    bit_offset: usize,
}

impl<'a> BitReader<'a> {
    pub fn new(data: &'a [u8]) -> Self {
        Self {
            data,
            bit_len: data.len() * 8,
            bit_offset: 0,
        }
    }

    pub fn read(&mut self, count: usize) -> Result<u32> {
        if count > 32 || self.bit_offset + count > self.bit_len {
            return Err(Error::new("truncated packed code"));
        }
        let mut value = 0u32;
        let mut bit = self.bit_offset;
        let mut shift = 0u32;
        let mut remaining = count;
        while remaining > 0 {
            let offset = bit & 7;
            let take = remaining.min(8 - offset);
            let piece = ((self.data[bit >> 3] as u32) >> offset) & ((1u32 << take) - 1);
            value |= piece << shift;
            shift += take as u32;
            bit += take;
            remaining -= take;
        }
        self.bit_offset += count;
        Ok(value)
    }

    pub fn skip(&mut self, count: usize) -> Result<()> {
        if self.bit_offset + count > self.bit_len {
            return Err(Error::new("truncated packed code"));
        }
        self.bit_offset += count;
        Ok(())
    }

    pub fn bit_offset(&self) -> usize {
        self.bit_offset
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn writes_and_reads_lsb_first() {
        let mut writer = BitWriter::default();
        writer.write(0b101, 3);
        writer.write(0b11, 2);
        let bytes = writer.into_bytes();
        assert_eq!(bytes, vec![0b0001_1101]);

        let mut reader = BitReader::new(&bytes);
        assert_eq!(reader.read(3).unwrap(), 0b101);
        assert_eq!(reader.read(2).unwrap(), 0b11);
        assert!(reader.read(4).is_err());
    }
}
