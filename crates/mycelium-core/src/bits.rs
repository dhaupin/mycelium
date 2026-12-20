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

    pub fn write(&mut self, value: u32, count: usize) {
        debug_assert!(count <= 32);
        for index in 0..count {
            if (value >> index) & 1 == 1 {
                let bit = self.bit_len + index;
                let byte = bit >> 3;
                if byte >= self.data.len() {
                    self.data.resize(byte + 1, 0);
                }
                self.data[byte] |= 1 << (bit & 7);
            }
        }
        self.bit_len += count;
        self.ensure_storage();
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
        for index in 0..count {
            let bit = self.bit_offset + index;
            value |= (((self.data[bit >> 3] >> (bit & 7)) & 1) as u32) << index;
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
