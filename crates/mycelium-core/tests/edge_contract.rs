//! Adversarial edge-contract tests for the Rust core.
//!
//! The green tests lock in reader strictness the Rust core already enforces
//! (reject truncation, bad checksums, bad magic, non-finite vectors, duplicate
//! keys, malformed delta frames). The two former failures in
//! `labs/reports/e1-rust-edge-hunt.md` are now fixed and covered here.

use std::io::Write;
use std::panic::{catch_unwind, AssertUnwindSafe};

use mycelium_core::codec::{D4Codec, E8Codec};
use mycelium_core::crc32::crc32;
use mycelium_core::delta::{encode_journal, read_delta, DeltaRecord};
use mycelium_core::format::{read_snapshot, write_snapshot};
use serde_json::{json, Value};

const D4_BITS: u32 = 6;
const D4_CODE_NBYTES: usize = 6;

fn d4_manifest() -> Value {
    json!({
        "format": "mycelium-snapshot",
        "version": 2,
        "dim": 8,
        "metric": "l2",
        "codec": "packed-d4",
        "bits": D4_BITS,
        "n_blocks": 2,
        "offset": 1u32 << (D4_BITS - 1),
        "mask": (1u32 << D4_BITS) - 1,
        "code_nbytes": D4_CODE_NBYTES,
        "center": vec![0.0f64; 8],
        "scale": vec![1.0f64; 2],
    })
}

fn e8_manifest() -> Value {
    json!({
        "format": "mycelium-snapshot",
        "version": 2,
        "dim": 8,
        "metric": "l2",
        "codec": "packed-residual-e8",
        "base_bits": 6,
        "residual_bits": 5,
        "base_nbytes": 7,
        "residual_nbytes": 5,
        "code_nbytes": 16,
        "base_offset": 32,
        "residual_offset": 16,
        "base_mask": 63,
        "residual_mask": 31,
        "base_center": vec![0.0f64; 8],
        "base_scale": vec![1.0f64; 1],
    })
}

fn with_records(mut manifest: Value, count: usize) -> Value {
    manifest["count"] = json!(count);
    manifest["keys"] = json!((0..count)
        .map(|index| format!("k{index}"))
        .collect::<Vec<_>>());
    manifest["payloads"] = json!(vec![Value::Null; count]);
    manifest
}

fn mycs3(manifest: &Value, codes: &[u8]) -> Vec<u8> {
    let text = serde_json::to_vec(manifest).expect("manifest json");
    write_snapshot(&text, codes).expect("write snapshot")
}

fn legacy(magic: &[u8; 6], manifest: &Value, codes: &[u8], compress: bool) -> Vec<u8> {
    let text = serde_json::to_vec(manifest).expect("manifest json");
    let mbytes = if compress {
        let mut encoder =
            flate2::write::ZlibEncoder::new(Vec::new(), flate2::Compression::default());
        encoder.write_all(&text).expect("zlib write");
        encoder.finish().expect("zlib finish")
    } else {
        text
    };
    let mut out = Vec::new();
    out.extend_from_slice(magic);
    out.extend_from_slice(&(mbytes.len() as u32).to_le_bytes());
    out.extend_from_slice(&mbytes);
    out.extend_from_slice(&(codes.len() as u32).to_le_bytes());
    out.extend_from_slice(codes);
    out
}

fn record(
    op: u8,
    key: &[u8],
    payload: &[u8],
    vector: &[f32],
    version: u8,
    crc_ok: bool,
) -> Vec<u8> {
    let mut body = Vec::new();
    if version == 3 {
        body.push(op);
    }
    body.extend_from_slice(&(key.len() as u16).to_le_bytes());
    body.extend_from_slice(&(payload.len() as u32).to_le_bytes());
    body.extend_from_slice(&((vector.len()) as u32).to_le_bytes());
    body.extend_from_slice(key);
    body.extend_from_slice(payload);
    for value in vector {
        body.extend_from_slice(&value.to_le_bytes());
    }
    if version >= 2 {
        let mut checksum = crc32(&body);
        if !crc_ok {
            checksum ^= 0xffff_ffff;
        }
        body.extend_from_slice(&checksum.to_le_bytes());
    }
    body
}

#[test]
fn snapshot_rejects_empty_short_and_unknown_magic() {
    assert!(read_snapshot(b"").is_err());
    assert!(read_snapshot(b"MYCS").is_err());
    assert!(read_snapshot(b"MYCS3\n").is_err());
    assert!(read_snapshot(b"MYCS4\n\x00\x00\x00\x00").is_err());
    assert!(read_snapshot(b"XXXXXX\x00\x00\x00\x00").is_err());
}

#[test]
fn snapshot_rejects_truncation_trailing_and_tamper() {
    let manifest = with_records(e8_manifest(), 1);
    let codec = E8Codec::from_manifest(&manifest).unwrap();
    let codes = codec.encode(&[0.0; 8]).unwrap();
    let raw = mycs3(&manifest, &codes);

    assert!(read_snapshot(&raw).is_ok());
    assert!(
        read_snapshot(&raw[..raw.len() - 1]).is_err(),
        "truncated checksum"
    );
    assert!(
        read_snapshot(&raw[..raw.len() - 20]).is_err(),
        "truncated codes"
    );

    let mut trailing = raw.clone();
    trailing.push(0);
    assert!(read_snapshot(&trailing).is_err(), "trailing byte");

    let mut checksum = raw.clone();
    let last = checksum.len() - 1;
    checksum[last] ^= 0xff;
    assert!(read_snapshot(&checksum).is_err(), "checksum flip");

    let mut body = raw.clone();
    body[12] ^= 0xff;
    assert!(read_snapshot(&body).is_err(), "manifest byte flip");
}

#[test]
fn snapshot_accepts_legacy_variants_and_rejects_trailing() {
    let manifest = with_records(d4_manifest(), 1);
    let codec = D4Codec::from_manifest(&manifest).unwrap();
    let codes = codec.encode(&[0.0; 8]).unwrap();

    let v1 = legacy(b"MYCS1\n", &manifest, &codes, false);
    let v2 = legacy(b"MYCS2\n", &manifest, &codes, true);

    let parsed_v1 = read_snapshot(&v1).unwrap();
    assert_eq!(parsed_v1.magic, *b"MYCS1\n");
    assert!(parsed_v1.checksum.is_none());
    assert_eq!(parsed_v1.codes, codes);

    let parsed_v2 = read_snapshot(&v2).unwrap();
    assert_eq!(parsed_v2.magic, *b"MYCS2\n");
    assert!(parsed_v2.checksum.is_none());
    assert_eq!(parsed_v2.codes, codes);

    let mut v1_trailing = v1.clone();
    v1_trailing.push(0);
    assert!(read_snapshot(&v1_trailing).is_err());
    let mut v2_trailing = v2.clone();
    v2_trailing.push(0);
    assert!(read_snapshot(&v2_trailing).is_err());
}

#[test]
fn snapshot_rejects_semantic_manifest_errors() {
    let codes = vec![0u8; D4_CODE_NBYTES];
    let base = with_records(d4_manifest(), 1);

    let mut duplicate = base.clone();
    duplicate["count"] = json!(2);
    duplicate["keys"] = json!(["dup", "dup"]);
    duplicate["payloads"] = json!([null, null]);
    let raw = legacy(b"MYCS1\n", &duplicate, &[0u8; D4_CODE_NBYTES * 2], false);
    assert!(read_snapshot(&raw).is_err(), "duplicate keys");

    let mut count_mismatch = base.clone();
    count_mismatch["count"] = json!(2);
    let raw = legacy(b"MYCS1\n", &count_mismatch, &codes, false);
    assert!(read_snapshot(&raw).is_err(), "count mismatch");

    for (field, value) in [
        ("dim", json!(0)),
        ("version", json!(1)),
        ("format", json!("other")),
        ("metric", json!("cosine")),
        ("codec", json!("unknown-codec")),
    ] {
        let mut broken = base.clone();
        broken[field] = value;
        let raw = legacy(b"MYCS1\n", &broken, &codes, false);
        assert!(read_snapshot(&raw).is_err(), "invalid {field}");
    }

    let mut missing_payloads = base.clone();
    missing_payloads.as_object_mut().unwrap().remove("payloads");
    let raw = legacy(b"MYCS1\n", &missing_payloads, &codes, false);
    assert!(read_snapshot(&raw).is_err(), "missing payloads");

    let mut missing_keys = base.clone();
    missing_keys.as_object_mut().unwrap().remove("keys");
    let raw = legacy(b"MYCS1\n", &missing_keys, &codes, false);
    assert!(read_snapshot(&raw).is_err(), "missing keys");
}

#[test]
fn snapshot_rejects_code_nbytes_that_disagree_with_the_codec() {
    // count * code_nbytes == codes_len passes the structural check, but the
    // codec-specific width disagrees, so decoding must be refused.
    let mut manifest = with_records(d4_manifest(), 4);
    manifest["code_nbytes"] = json!(1);
    let raw = legacy(b"MYCS1\n", &manifest, &[0u8; 4], false);
    let snapshot = read_snapshot(&raw).expect("structural parse");
    assert!(snapshot.codec().is_err(), "codec width mismatch");
}

#[test]
fn codecs_reject_non_finite_vectors() {
    let mut d4 = D4Codec::from_manifest(&d4_manifest()).unwrap();
    let mut e8 = E8Codec::from_manifest(&e8_manifest()).unwrap();
    for bad in [f64::NAN, f64::INFINITY, f64::NEG_INFINITY] {
        let mut vector = [0.0f64; 8];
        vector[3] = bad;
        assert!(d4.encode(&vector).is_err(), "d4 accepted {bad}");
        assert!(e8.encode(&vector).is_err(), "e8 accepted {bad}");
    }
    assert!(d4.fit(&[vec![f64::NAN; 8]]).is_err());
    assert!(e8.fit(&[vec![f64::INFINITY; 8]]).is_err());
}

#[test]
fn snapshot_empty_and_single_record_round_trip() {
    let empty_manifest = with_records(d4_manifest(), 0);
    let empty = mycs3(&empty_manifest, b"");
    let parsed = read_snapshot(&empty).unwrap();
    assert!(parsed.codes.is_empty());
    assert!(parsed.codec_codes().unwrap().is_empty());

    let one_manifest = with_records(e8_manifest(), 1);
    let codec = E8Codec::from_manifest(&one_manifest).unwrap();
    let vector = [0.25, -0.5, 1.0, 2.0, -3.0, 0.0, 0.5, -0.25];
    let codes = codec.encode(&vector).unwrap();
    let raw = mycs3(&one_manifest, &codes);
    let parsed = read_snapshot(&raw).unwrap();
    let chunks = parsed.codec_codes().unwrap();
    assert_eq!(chunks.len(), 1);
    assert_eq!(chunks[0], codes.as_slice());
    assert_eq!(
        parsed.codec().unwrap().decode(chunks[0]).unwrap(),
        codec.decode(&codes).unwrap()
    );
}

#[test]
fn delta_rejects_malformed_frames() {
    assert!(read_delta(b"").is_err());
    assert!(read_delta(b"MYCD").is_err());
    assert!(read_delta(b"MYCD4\n").is_err());

    let put = record(1, b"k", b"{}", &[1.0, 2.0], 3, true);
    let mut journal = b"MYCD3\n".to_vec();
    journal.extend_from_slice(&put[..put.len() - 1]);
    assert!(read_delta(&journal).is_err(), "truncated crc");

    let mut journal = b"MYCD3\n".to_vec();
    journal.extend_from_slice(&record(1, b"k", b"{}", &[1.0, 2.0], 3, false));
    assert!(read_delta(&journal).is_err(), "bad crc");

    let mut journal = b"MYCD3\n".to_vec();
    journal.extend_from_slice(&record(3, b"k", b"", &[], 3, true));
    assert!(read_delta(&journal).is_err(), "unknown op");

    let mut journal = b"MYCD3\n".to_vec();
    journal.extend_from_slice(&record(2, b"k", b"{}", &[], 3, true));
    assert!(read_delta(&journal).is_err(), "delete with payload");

    let mut journal = b"MYCD3\n".to_vec();
    journal.extend_from_slice(&record(2, b"k", b"", &[1.0], 3, true));
    assert!(read_delta(&journal).is_err(), "delete with vector");

    let mut journal = b"MYCD3\n".to_vec();
    journal.extend_from_slice(&record(1, b"\xff\xfe", b"", &[1.0], 3, true));
    assert!(read_delta(&journal).is_err(), "invalid utf8 key");

    // Declared lengths larger than the frame must fail closed, not panic.
    let mut journal = b"MYCD3\n".to_vec();
    journal.extend_from_slice(&[
        1, 4, 0, 0, 0xff, 0xff, 0xff, 0xff, 0, 0, 0, b'k', 0, 0, 0, 0,
    ]);
    assert!(read_delta(&journal).is_err(), "huge vector length");
}

#[test]
fn delta_accepts_all_versions_and_round_trips_v3() {
    let empty = read_delta(b"MYCD3\n").unwrap();
    assert_eq!(empty.version, 3);
    assert!(empty.records.is_empty());
    assert!(empty.deletes.is_empty());

    let put = record(1, b"vec-0", b"{\"a\":1}", &[1.0, 2.0, 3.0, 4.0], 3, true);
    let delete = record(2, b"vec-1", b"", &[], 3, true);
    let mut raw = b"MYCD3\n".to_vec();
    raw.extend_from_slice(&put);
    raw.extend_from_slice(&delete);
    let journal = read_delta(&raw).unwrap();
    assert_eq!(journal.version, 3);
    assert_eq!(journal.records.len(), 2);
    assert_eq!(journal.records[0].op, 1);
    assert_eq!(journal.records[1].op, 2);
    assert_eq!(journal.deletes, vec!["vec-1".to_owned()]);
    assert_eq!(encode_journal(&journal.records).unwrap(), raw);

    for (magic, version) in [(b"MYCD1\n", 1u8), (b"MYCD2\n", 2u8)] {
        let mut raw = magic.to_vec();
        raw.extend_from_slice(&record(
            1,
            b"legacy",
            b"{\"a\":1}",
            &[1.0, 2.0],
            version,
            true,
        ));
        let journal = read_delta(&raw).unwrap();
        assert_eq!(journal.version, version);
        assert_eq!(journal.records.len(), 1);
        assert_eq!(journal.records[0].op, 1);
        assert_eq!(
            journal.records[0].vector.as_deref(),
            Some(&[1.0f32, 2.0][..])
        );
    }

    let single = DeltaRecord::put("only", vec![1, 2], vec![0.5, -0.5]);
    let encoded = encode_journal(&[single]).unwrap();
    let parsed = read_delta(&encoded).unwrap();
    assert_eq!(parsed.records.len(), 1);
    assert_eq!(parsed.records[0].key, "only");
    assert_eq!(parsed.records[0].payload, vec![1, 2]);
}

// --- Regression coverage for the edge-hunt findings. ---

#[test]
fn finite_extreme_vector_encode_must_not_panic() {
    // A zero-variance fit floors `scale` at 1e-9, so a moderate value scales
    // past i64::MAX. Debug builds panic in `nearest_d4`/`nearest_d8`; release
    // builds wrap and can emit a different code than the Python oracle.
    let mut manifest = d4_manifest();
    manifest["scale"] = json!([1e-9f64, 1e-9f64]);
    let d4 = D4Codec::from_manifest(&manifest).unwrap();
    let outcome = catch_unwind(AssertUnwindSafe(|| d4.encode(&[1e18; 8])));
    assert!(
        outcome.is_ok(),
        "packed-d4 encode panicked on a finite vector"
    );
    assert!(
        outcome.unwrap().is_err(),
        "packed-d4 must return a named error for out-of-range input"
    );

    let mut manifest = e8_manifest();
    manifest["base_scale"] = json!([1e-9f64]);
    let e8 = E8Codec::from_manifest(&manifest).unwrap();
    let outcome = catch_unwind(AssertUnwindSafe(|| e8.encode(&[1e18; 8])));
    assert!(
        outcome.is_ok(),
        "packed-residual-e8 encode panicked on a finite vector"
    );
    assert!(
        outcome.unwrap().is_err(),
        "packed-residual-e8 must return a named error for out-of-range input"
    );
}

#[test]
fn zlib_manifest_trailing_bytes_must_be_rejected() {
    let manifest = with_records(d4_manifest(), 1);
    let codes = vec![0u8; D4_CODE_NBYTES];
    let text = serde_json::to_vec(&manifest).unwrap();
    let mut encoder = flate2::write::ZlibEncoder::new(Vec::new(), flate2::Compression::default());
    encoder.write_all(&text).unwrap();
    let mut mbytes = encoder.finish().unwrap();
    mbytes.extend_from_slice(b"GARBAGE");

    let mut raw = b"MYCS2\n".to_vec();
    raw.extend_from_slice(&(mbytes.len() as u32).to_le_bytes());
    raw.extend_from_slice(&mbytes);
    raw.extend_from_slice(&(codes.len() as u32).to_le_bytes());
    raw.extend_from_slice(&codes);

    assert!(
        read_snapshot(&raw).is_err(),
        "trailing bytes after the zlib stream must be rejected (Python oracle does)"
    );
}
