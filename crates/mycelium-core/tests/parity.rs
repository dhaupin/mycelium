use std::path::{Path, PathBuf};

use mycelium_core::codec::E8Codec;
use mycelium_core::delta::{encode_journal, read_delta};
use mycelium_core::format::{build_snapshot_parts, read_snapshot, write_snapshot};
use serde_json::Value;
use sha2::{Digest, Sha256};

fn root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn read_json(path: impl AsRef<Path>) -> Value {
    let raw = std::fs::read(path).expect("read json");
    serde_json::from_slice(&raw).expect("parse json")
}

fn f64s(value: &Value) -> Vec<f64> {
    value
        .as_array()
        .expect("array")
        .iter()
        .map(|item| item.as_f64().expect("number"))
        .collect()
}

fn decoded_digest(decoded: &[Vec<f64>]) -> String {
    let mut hash = Sha256::new();
    for vector in decoded {
        for value in vector {
            hash.update(value.to_le_bytes());
        }
    }
    let mut output = String::new();
    for byte in hash.finalize() {
        output.push_str(&format!("{byte:02x}"));
    }
    output
}

#[test]
fn manifest_float_parsing_preserves_bits() {
    // Regression: default serde_json parsing moved this value by one ULP.
    let original = f64::from_bits(0xbfc9_2a47_4011_f933);
    let text = format!("{{\"x\":{original}}}");
    let parsed: Value = serde_json::from_str(&text).unwrap();
    assert_eq!(parsed["x"].as_f64().unwrap().to_bits(), original.to_bits());
}

#[test]
fn packed_e8_golden_vectors_match() {
    let golden = read_json(root().join("labs/data/codec_golden/packed_e8.json"));
    let cases = golden["cases"].as_array().expect("cases");
    assert!(!cases.is_empty());
    for case in cases {
        let name = case["name"].as_str().unwrap();
        let codec = E8Codec::from_manifest(&case["manifest"]).unwrap();
        let vectors = case["vectors"].as_array().unwrap();
        let codes = case["codes_hex"].as_array().unwrap();
        let decoded = case["decoded_hex"].as_array().unwrap();
        for (index, vector) in vectors.iter().enumerate() {
            let encoded = codec.encode(&f64s(vector)).unwrap();
            assert_eq!(
                hex::encode(&encoded),
                codes[index].as_str().unwrap(),
                "{name} encode {index}"
            );
            let output = codec.decode_f32(&encoded).unwrap();
            let expected = hex::decode(decoded[index].as_str().unwrap()).unwrap();
            let mut actual = Vec::new();
            for value in output {
                actual.extend_from_slice(&value.to_le_bytes());
            }
            assert_eq!(actual, expected, "{name} decode {index}");
        }
    }
}

#[test]
fn conformance_lanes_match_codes_and_decoded_digest() {
    let corpus = read_json(root().join("experiments/conformance/golden/corpus.json"));
    let vectors = corpus["vectors"]
        .as_array()
        .unwrap()
        .iter()
        .map(f64s)
        .collect::<Vec<_>>();
    for (name, lane) in corpus["lanes"].as_object().unwrap() {
        let snapshot_path = root()
            .join("experiments/conformance/golden")
            .join(lane["snapshot"].as_str().unwrap());
        let raw = std::fs::read(&snapshot_path).unwrap();
        let snapshot = read_snapshot(&raw).unwrap();
        let codec = snapshot.codec().unwrap();
        assert_eq!(
            codec.code_nbytes(),
            lane["code_nbytes"].as_u64().unwrap() as usize
        );

        let mut encoded = Vec::new();
        for vector in &vectors {
            encoded.extend_from_slice(&codec.encode(vector).unwrap());
        }
        let expected_codes = lane["codes_hex"]
            .as_array()
            .unwrap()
            .iter()
            .flat_map(|code| hex::decode(code.as_str().unwrap()).unwrap())
            .collect::<Vec<_>>();
        assert_eq!(encoded, expected_codes, "{name} codes");

        let chunks = snapshot.codec_codes().unwrap();
        let decoded = chunks
            .iter()
            .map(|code| codec.decode(code).unwrap())
            .collect::<Vec<_>>();
        assert_eq!(
            decoded_digest(&decoded),
            lane["decoded_sha256"].as_str().unwrap(),
            "{name} decoded digest"
        );
    }
}

#[test]
fn snapshot_envelope_rebuilds_and_validates() {
    let corpus = read_json(root().join("experiments/conformance/golden/corpus.json"));
    for lane in corpus["lanes"].as_object().unwrap().values() {
        let path = root()
            .join("experiments/conformance/golden")
            .join(lane["snapshot"].as_str().unwrap());
        let raw = std::fs::read(&path).unwrap();
        let snapshot = read_snapshot(&raw).unwrap();
        assert_eq!(
            build_snapshot_parts(&snapshot.manifest_zlib, &snapshot.codes).unwrap(),
            raw
        );
        let rewritten = write_snapshot(&snapshot.manifest_bytes, &snapshot.codes).unwrap();
        let reparsed = read_snapshot(&rewritten).unwrap();
        assert_eq!(reparsed.manifest, snapshot.manifest);
        assert_eq!(reparsed.codes, snapshot.codes);
        assert!(reparsed.checksum.is_some());

        let mut corrupt = raw.clone();
        let last = corrupt.len() - 1;
        corrupt[last] ^= 0xff;
        assert!(read_snapshot(&corrupt).is_err());
        assert!(read_snapshot(&raw[..raw.len() - 1]).is_err());
    }
}

#[test]
fn delta_golden_round_trips_byte_for_byte() {
    let corpus = read_json(root().join("experiments/conformance/golden/corpus.json"));
    let path = root()
        .join("experiments/conformance/golden")
        .join(corpus["delta"]["file"].as_str().unwrap());
    let raw = std::fs::read(&path).unwrap();
    let journal = read_delta(&raw).unwrap();
    assert_eq!(journal.version, 3);
    assert_eq!(
        journal.records.len(),
        corpus["delta"]["records"].as_array().unwrap().len()
    );
    assert_eq!(journal.deletes, vec!["vec-002".to_owned()]);
    assert_eq!(encode_journal(&journal.records).unwrap(), raw);

    let mut corrupt = raw.clone();
    corrupt[6 + 11] ^= 0xff;
    assert!(read_delta(&corrupt).is_err());
}
