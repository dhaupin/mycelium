//! IEEE CRC-32, polynomial `0xEDB88320`, initial `0xFFFFFFFF`, final XOR.

const CRC_TABLE: [u32; 256] = make_table();

const fn make_table() -> [u32; 256] {
    let mut table = [0u32; 256];
    let mut value = 0usize;
    while value < 256 {
        let mut current = value as u32;
        let mut bit = 0;
        while bit < 8 {
            current = if current & 1 == 1 {
                0xedb8_8320 ^ (current >> 1)
            } else {
                current >> 1
            };
            bit += 1;
        }
        table[value] = current;
        value += 1;
    }
    table
}

pub fn crc32(data: &[u8]) -> u32 {
    let mut crc = 0xffff_ffffu32;
    for byte in data {
        crc = CRC_TABLE[((crc ^ *byte as u32) & 0xff) as usize] ^ (crc >> 8);
    }
    crc ^ 0xffff_ffff
}

#[cfg(test)]
mod tests {
    use super::crc32;

    #[test]
    fn matches_the_standard_vector() {
        assert_eq!(crc32(b"123456789"), 0xcbf4_3926);
    }
}
