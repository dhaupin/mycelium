//! MYCW2 write-ahead-log frame assembly.
//!
//! The Python encoder owns the payload JSON: CPython's `json.dumps` escaping
//! and float repr are the bytes every existing WAL was written with, and a
//! second implementation of that contract here would only drift from it. This
//! module owns the ROW ASSEMBLY around the payload -- key length prefixes, the
//! float32 vector copy, the frame header and its CRC32 -- which is the part a
//! Python interpreter has to loop over once per row.
//!
//! Frame layout (`MYCW2`): `<u32 body length><u32 crc32><body>`, body starting
//! with the operation byte. `MYCW1` is the same without the checksum.

use crate::crc32::crc32;
use crate::error::{Error, Result};

pub const OP_PUT: u8 = 1;
pub const OP_PUT_MANY: u8 = 2;
pub const WAL_VERSION_1: u8 = 1;
pub const WAL_VERSION_2: u8 = 2;

/// A `None` payload is stored as the four bytes `null`, not as a zero length.
const NONE_PAYLOAD: &[u8] = b"null";

/// One row of a `put_many` frame.
pub struct Row<'a> {
    pub key: &'a [u8],
    pub payload: Option<&'a [u8]>,
    pub vector: &'a [f32],
}

fn push_key(out: &mut Vec<u8>, key: &[u8]) -> Result<()> {
    if key.len() > 0xffff {
        return Err(Error::new("key is too long"));
    }
    out.extend_from_slice(&(key.len() as u16).to_le_bytes());
    out.extend_from_slice(key);
    Ok(())
}

fn push_payload(out: &mut Vec<u8>, payload: Option<&[u8]>) -> Result<()> {
    let body = payload.unwrap_or(NONE_PAYLOAD);
    if body.len() > u32::MAX as usize {
        return Err(Error::new("payload is too long"));
    }
    out.extend_from_slice(&(body.len() as u32).to_le_bytes());
    out.extend_from_slice(body);
    Ok(())
}

fn push_vector(out: &mut Vec<u8>, vector: &[f32]) -> Result<()> {
    if vector.len() > 0xffff {
        return Err(Error::new("vector is too long"));
    }
    if vector.iter().any(|value| !value.is_finite()) {
        return Err(Error::new("WAL vector contains a non-finite number"));
    }
    out.extend_from_slice(&(vector.len() as u16).to_le_bytes());
    for value in vector {
        out.extend_from_slice(&value.to_le_bytes());
    }
    Ok(())
}

fn frame(body: Vec<u8>, version: u8) -> Result<Vec<u8>> {
    if body.len() > u32::MAX as usize {
        return Err(Error::new("frame is too long"));
    }
    let header = match version {
        WAL_VERSION_1 => 4,
        WAL_VERSION_2 => 8,
        other => return Err(Error::new(format!("unknown WAL version: {other}"))),
    };
    let mut out = Vec::with_capacity(header + body.len());
    out.extend_from_slice(&(body.len() as u32).to_le_bytes());
    if version == WAL_VERSION_2 {
        out.extend_from_slice(&crc32(&body).to_le_bytes());
    }
    out.extend_from_slice(&body);
    Ok(out)
}

/// One `put` record as one frame.
pub fn encode_put(
    key: &[u8],
    payload: Option<&[u8]>,
    vector: &[f32],
    version: u8,
) -> Result<Vec<u8>> {
    let mut body = Vec::with_capacity(key.len() + vector.len() * 4 + 32);
    body.push(OP_PUT);
    push_key(&mut body, key)?;
    push_payload(&mut body, payload)?;
    push_vector(&mut body, vector)?;
    frame(body, version)
}

/// A whole `put_many` batch as one frame, so the batch costs one write.
pub fn encode_put_many(rows: &[Row<'_>], version: u8) -> Result<Vec<u8>> {
    if rows.len() > u32::MAX as usize {
        return Err(Error::new("too many rows in one frame"));
    }
    let mut body = Vec::with_capacity(64 + rows.len() * 64);
    body.push(OP_PUT_MANY);
    body.extend_from_slice(&(rows.len() as u32).to_le_bytes());
    for row in rows {
        push_key(&mut body, row.key)?;
        push_payload(&mut body, row.payload)?;
        push_vector(&mut body, row.vector)?;
    }
    frame(body, version)
}

/// The byte range of every element of a JSON array, `null` included.
///
/// This is a structural scan, not a parser: it never re-serializes a value, so
/// the slices are byte-for-byte what encoding each element alone would produce.
/// The caller hands over one `json.dumps` of the whole list (one C call instead
/// of one per row) and the elements are cut back out here.
pub fn split_json_array(text: &[u8]) -> Result<Vec<&[u8]>> {
    let mut out = Vec::new();
    let mut index = skip_whitespace(text, 0);
    if text.get(index) != Some(&b'[') {
        return Err(Error::new("payload blob is not a JSON array"));
    }
    index = skip_whitespace(text, index + 1);
    if text.get(index) == Some(&b']') {
        return Ok(out);
    }
    loop {
        let start = skip_whitespace(text, index);
        index = end_of_value(text, start)?;
        out.push(&text[start..index]);
        index = skip_whitespace(text, index);
        match text.get(index) {
            Some(b',') => index += 1,
            Some(b']') => break,
            _ => return Err(Error::new("payload blob is not a JSON array")),
        }
    }
    if skip_whitespace(text, index + 1) != text.len() {
        return Err(Error::new("payload blob has trailing bytes"));
    }
    Ok(out)
}

fn skip_whitespace(text: &[u8], mut index: usize) -> usize {
    while matches!(
        text.get(index),
        Some(b' ') | Some(b'\t') | Some(b'\n') | Some(b'\r')
    ) {
        index += 1;
    }
    index
}

/// The index one past the end of the JSON value starting at `start`.
fn end_of_value(text: &[u8], start: usize) -> Result<usize> {
    let mut depth = 0usize;
    let mut in_string = false;
    let mut escaped = false;
    let mut index = start;
    while let Some(byte) = text.get(index) {
        if in_string {
            if escaped {
                escaped = false;
            } else if *byte == b'\\' {
                escaped = true;
            } else if *byte == b'"' {
                in_string = false;
            }
            index += 1;
            continue;
        }
        match byte {
            b'"' => in_string = true,
            b'[' | b'{' => depth += 1,
            b']' | b'}' => {
                if depth == 0 {
                    return if index == start {
                        Err(Error::new("empty value in payload blob"))
                    } else {
                        Ok(index)
                    };
                }
                depth -= 1;
                if depth == 0 {
                    return Ok(index + 1);
                }
            }
            b',' if depth == 0 => {
                return if index == start {
                    Err(Error::new("empty value in payload blob"))
                } else {
                    Ok(index)
                };
            }
            _ => {}
        }
        index += 1;
    }
    Err(Error::new("payload blob ended inside a value"))
}

/// A `put_many` frame from one JSON array of payloads and one flat matrix.
///
/// `payload_blob` is a single `json.dumps` of every payload, in row order;
/// `vectors` is `keys.len() * dim` floats, row-major. A `null` element is the
/// no-payload sentinel, which is exactly the four bytes the Python encoder
/// writes for `None`.
pub fn encode_put_many_json(
    keys: &[&[u8]],
    payload_blob: &[u8],
    vectors: &[f32],
    dim: usize,
    version: u8,
) -> Result<Vec<u8>> {
    let payloads = split_json_array(payload_blob)?;
    if payloads.len() != keys.len() {
        return Err(Error::new("payload blob does not have one element per key"));
    }
    if keys.len().checked_mul(dim) != Some(vectors.len()) {
        return Err(Error::new("vector matrix does not match the row count"));
    }
    let rows = keys
        .iter()
        .zip(payloads.iter())
        .enumerate()
        .map(|(index, (key, payload))| Row {
            key,
            payload: if *payload == NONE_PAYLOAD {
                None
            } else {
                Some(*payload)
            },
            vector: &vectors[index * dim..(index + 1) * dim],
        })
        .collect::<Vec<_>>();
    encode_put_many(&rows, version)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// One row as the tests spell it: key, payload, vector.
    type RowSpec<'a> = (&'a [u8], Option<&'a [u8]>, &'a [f32]);

    fn expected_put_many(rows: &[RowSpec<'_>], version: u8) -> Vec<u8> {
        let mut body = vec![OP_PUT_MANY];
        body.extend_from_slice(&(rows.len() as u32).to_le_bytes());
        for (key, payload, vector) in rows {
            body.extend_from_slice(&(key.len() as u16).to_le_bytes());
            body.extend_from_slice(key);
            let stored = payload.unwrap_or(b"null");
            body.extend_from_slice(&(stored.len() as u32).to_le_bytes());
            body.extend_from_slice(stored);
            body.extend_from_slice(&(vector.len() as u16).to_le_bytes());
            for value in *vector {
                body.extend_from_slice(&value.to_le_bytes());
            }
        }
        let mut out = (body.len() as u32).to_le_bytes().to_vec();
        if version == WAL_VERSION_2 {
            out.extend_from_slice(&crc32(&body).to_le_bytes());
        }
        out.extend_from_slice(&body);
        out
    }

    #[test]
    fn put_many_matches_the_documented_layout() {
        let a = [1.0f32, -2.5, 3.25];
        let b = [0.0f32];
        let rows: Vec<RowSpec<'_>> =
            vec![(b"row:1", Some(br#"{"n":1}"#), &a), (b"row:2", None, &b)];
        let built = encode_put_many(
            &rows
                .iter()
                .map(|(key, payload, vector)| Row {
                    key,
                    payload: *payload,
                    vector,
                })
                .collect::<Vec<_>>(),
            WAL_VERSION_2,
        )
        .expect("encode");
        assert_eq!(built, expected_put_many(&rows, WAL_VERSION_2));
    }

    #[test]
    fn a_none_payload_is_the_word_null() {
        let v = [1.0f32];
        let frame = encode_put(b"k", None, &v, WAL_VERSION_2).expect("encode");
        // u32 length, u32 crc, op, u16 key length, key, u32 payload length, payload...
        let body = &frame[8..];
        assert_eq!(body[0], OP_PUT);
        assert_eq!(&body[1..3], &1u16.to_le_bytes());
        assert_eq!(&body[3..4], b"k");
        assert_eq!(&body[4..8], &4u32.to_le_bytes());
        assert_eq!(&body[8..12], b"null");
    }

    #[test]
    fn version_one_has_no_checksum() {
        let v = [1.0f32];
        let v2 = encode_put(b"k", Some(b"1"), &v, WAL_VERSION_2).expect("v2");
        let v1 = encode_put(b"k", Some(b"1"), &v, WAL_VERSION_1).expect("v1");
        assert_eq!(v2.len(), v1.len() + 4);
        assert_eq!(&v2[8..], &v1[4..]);
        assert_eq!(&v1[0..4], &v2[0..4]);
    }

    #[test]
    fn a_non_finite_vector_is_refused() {
        let v = [f32::NAN];
        assert!(encode_put(b"k", None, &v, WAL_VERSION_2).is_err());
        let v = [f32::INFINITY];
        assert!(encode_put(b"k", None, &v, WAL_VERSION_2).is_err());
    }

    #[test]
    fn an_over_long_key_is_refused() {
        let key = vec![b'k'; 0x10000];
        let v = [0.0f32];
        assert!(encode_put(&key, None, &v, WAL_VERSION_2).is_err());
    }

    #[test]
    fn an_unknown_version_is_refused() {
        let v = [0.0f32];
        assert!(encode_put(b"k", None, &v, 9).is_err());
    }

    #[test]
    fn split_json_array_cuts_top_level_values() {
        let elements = split_json_array(br#"[{"n":1},null,[1,[2]],"s",1.5,true]"#).unwrap();
        assert_eq!(
            elements,
            vec![
                &br#"{"n":1}"#[..],
                b"null",
                b"[1,[2]]",
                br#""s""#,
                b"1.5",
                b"true",
            ]
        );
        assert!(split_json_array(b"[]").unwrap().is_empty());
        assert!(split_json_array(b" [ ] ").unwrap().is_empty());
    }

    #[test]
    fn split_json_array_respects_strings_and_nesting() {
        // Commas inside strings, escaped quotes, and a bracket in a string are
        // all content, not structure.
        let elements = split_json_array(br#"["a,b","q\"r",{"x":"]},{"},{"y":[1,2]}]"#).unwrap();
        assert_eq!(
            elements,
            vec![
                &br#""a,b""#[..],
                br#""q\"r""#,
                br#"{"x":"]},{"}"#,
                br#"{"y":[1,2]}"#,
            ]
        );
    }

    #[test]
    fn split_json_array_refuses_a_non_array() {
        assert!(split_json_array(br#"{"a":1}"#).is_err());
        assert!(split_json_array(b"[1,2").is_err());
        assert!(split_json_array(b"[1,,2]").is_err());
        assert!(split_json_array(b"[1] x").is_err());
        assert!(split_json_array(b"").is_err());
    }

    #[test]
    fn put_many_json_matches_the_row_encoder() {
        let a = [1.0f32, 2.0];
        let b = [3.0f32, 4.0];
        let rows = vec![
            Row {
                key: b"a",
                payload: Some(br#"{"i":0}"#),
                vector: &a,
            },
            Row {
                key: b"b",
                payload: None,
                vector: &b,
            },
        ];
        let direct = encode_put_many(&rows, WAL_VERSION_2).expect("direct");
        let blob = br#"[{"i":0},null]"#;
        let flat = [1.0f32, 2.0, 3.0, 4.0];
        let keys: Vec<&[u8]> = vec![b"a", b"b"];
        let via_json = encode_put_many_json(&keys, blob, &flat, 2, WAL_VERSION_2).expect("json");
        assert_eq!(direct, via_json);
    }

    #[test]
    fn put_many_json_refuses_a_row_count_mismatch() {
        let keys: Vec<&[u8]> = vec![b"a"];
        let flat = [1.0f32, 2.0];
        assert!(
            encode_put_many_json(&keys, br#"[{"i":0},null]"#, &flat, 2, WAL_VERSION_2).is_err()
        );
        assert!(encode_put_many_json(&keys, br#"[{"i":0}]"#, &flat, 4, WAL_VERSION_2).is_err());
    }
}
