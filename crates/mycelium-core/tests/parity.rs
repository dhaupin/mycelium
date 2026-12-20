use std::path::{Path, PathBuf};

use mycelium_core::codec::{D4Codec, E8BaseCodec, E8Codec, E8E8Codec, E8HPCodec};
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
fn packed_residual_e8_high_golden_vectors_match() {
    for (filename, expected_codec) in [
        ("packed_residual_e8_hp.json", "packed-residual-e8-hp"),
        ("packed_residual_e8_e8.json", "packed-residual-e8-e8"),
    ] {
        let golden = read_json(root().join("labs/data/codec_golden").join(filename));
        let cases = golden["cases"].as_array().expect("cases");
        assert!(cases.len() >= 6);
        for case in cases {
            let name = case["name"].as_str().unwrap();
            let manifest = &case["manifest"];
            assert_eq!(manifest["codec"].as_str().unwrap(), expected_codec);
            let vectors = case["vectors"].as_array().unwrap();
            let codes = case["codes_hex"].as_array().unwrap();
            let decoded = case["decoded_hex"].as_array().unwrap();
            enum GoldenCodec {
                Hp(E8HPCodec),
                E8(E8E8Codec),
            }
            let codec = if expected_codec == "packed-residual-e8-hp" {
                GoldenCodec::Hp(E8HPCodec::from_manifest(manifest).unwrap())
            } else {
                GoldenCodec::E8(E8E8Codec::from_manifest(manifest).unwrap())
            };
            for (index, vector) in vectors.iter().enumerate() {
                let vector = f64s(vector);
                let encoded = match &codec {
                    GoldenCodec::Hp(codec) => codec.encode(&vector).unwrap(),
                    GoldenCodec::E8(codec) => codec.encode(&vector).unwrap(),
                };
                assert_eq!(
                    hex::encode(&encoded),
                    codes[index].as_str().unwrap(),
                    "{name} encode {index}"
                );
                let output = match &codec {
                    GoldenCodec::Hp(codec) => codec.decode_f32(&encoded).unwrap(),
                    GoldenCodec::E8(codec) => codec.decode_f32(&encoded).unwrap(),
                };
                let expected = hex::decode(decoded[index].as_str().unwrap()).unwrap();
                let mut actual = Vec::new();
                for value in output {
                    actual.extend_from_slice(&value.to_le_bytes());
                }
                assert_eq!(actual, expected, "{name} decode_f32 {index}");
                let decoded64 = match &codec {
                    GoldenCodec::Hp(codec) => codec.decode(&encoded).unwrap(),
                    GoldenCodec::E8(codec) => codec.decode(&encoded).unwrap(),
                };
                assert_eq!(decoded64.len(), vector.len());
                assert!(decoded64.iter().all(|value| value.is_finite()));
            }
        }
    }
}

#[test]
fn packed_residual_e8_high_manifests_and_snapshots_round_trip() {
    for filename in ["packed_residual_e8_hp.json", "packed_residual_e8_e8.json"] {
        let golden = read_json(root().join("labs/data/codec_golden").join(filename));
        let case = &golden["cases"][0];
        let mut manifest = case["manifest"].clone();
        manifest["format"] = serde_json::json!("mycelium-snapshot");
        manifest["version"] = serde_json::json!(2);
        manifest["metric"] = serde_json::json!("l2");
        manifest["count"] = serde_json::json!(1);
        manifest["keys"] = serde_json::json!(["v0"]);
        manifest["payloads"] = serde_json::json!([{}]);
        let vector = f64s(&case["vectors"][0]);
        let expected_code = hex::decode(case["codes_hex"][0].as_str().unwrap()).unwrap();
        let manifest_bytes = serde_json::to_vec(&manifest).unwrap();
        let raw = write_snapshot(&manifest_bytes, &expected_code).unwrap();
        let snapshot = read_snapshot(&raw).unwrap();
        let codec = snapshot.codec().unwrap();
        assert_eq!(codec.code_nbytes(), expected_code.len());
        assert_eq!(codec.encode(&vector).unwrap(), expected_code);
        let decoded = codec.decode(&expected_code).unwrap();
        assert_eq!(decoded.len(), vector.len());
    }
}

#[test]
fn packed_residual_e8_high_rejects_bad_manifests_and_inputs() {
    for (filename, codec_id, other_mode) in [
        ("packed_residual_e8_hp.json", "packed-residual-e8-hp", "e8"),
        (
            "packed_residual_e8_e8.json",
            "packed-residual-e8-e8",
            "scalar",
        ),
    ] {
        let golden = read_json(root().join("labs/data/codec_golden").join(filename));
        let manifest = golden["cases"][0]["manifest"].clone();
        for (field, value) in [
            ("residual_mode", serde_json::json!(other_mode)),
            ("residual_bits", serde_json::json!(17)),
            ("residual_bits", serde_json::json!(1)),
            ("base_bits", serde_json::json!(9)),
            ("n_blocks", serde_json::json!(2)),
            ("code_nbytes", serde_json::json!(99)),
        ] {
            let mut broken = manifest.clone();
            broken[field] = value;
            let accepted = if codec_id == "packed-residual-e8-hp" {
                E8HPCodec::from_manifest(&broken).is_ok()
            } else {
                E8E8Codec::from_manifest(&broken).is_ok()
            };
            assert!(!accepted, "{codec_id} accepted invalid {field}");
        }
        let vector = f64s(&golden["cases"][0]["vectors"][0]);
        let mut bad = vector.clone();
        bad[0] = f64::NAN;
        if codec_id == "packed-residual-e8-hp" {
            let codec = E8HPCodec::from_manifest(&manifest).unwrap();
            assert!(codec.encode(&bad).is_err());
            assert!(codec.decode(b"short").is_err());
        } else {
            let codec = E8E8Codec::from_manifest(&manifest).unwrap();
            assert!(codec.encode(&bad).is_err());
            assert!(codec.decode(b"short").is_err());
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

#[test]
fn default_codec_decode_into_matches_scalar() {
    let vectors: Vec<Vec<f64>> = (0..10)
        .map(|row| {
            (0..16)
                .map(|column| {
                    ((row * 17 + column * 7) % 23) as f64 - 11.0 + (row + 1) as f64 * 0.125
                })
                .collect()
        })
        .collect();
    macro_rules! check_codec {
        ($codec:expr) => {{
            let mut codec = $codec;
            codec.fit(&vectors).unwrap();
            for (index, vector) in vectors.iter().enumerate() {
                let code = codec.encode(vector).unwrap();
                let mut decoded = vec![0.0; codec.dim];
                codec.decode_into(&code, &mut decoded).unwrap();
                assert_eq!(decoded, codec.decode(&code).unwrap(), "row {index}");
                let mut bad = vec![0.0; codec.dim];
                assert!(codec
                    .decode_into(&code[..code.len() - 1], &mut bad)
                    .is_err());
                assert!(codec
                    .decode_into(&code, &mut bad[..codec.dim - 1])
                    .is_err());
            }
        }};
    }
    check_codec!(D4Codec::new(16, 6).unwrap());
    check_codec!(E8BaseCodec::new(16, 6).unwrap());
    check_codec!(E8Codec::new(16, 6, 5).unwrap());
}
