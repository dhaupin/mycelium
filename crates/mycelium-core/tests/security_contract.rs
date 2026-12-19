use mycelium_core::codec::E8BaseCodec;
use mycelium_core::format::{build_snapshot_parts, read_snapshot, write_snapshot};
use mycelium_core::manifest::ManifestView;
use serde_json::json;

fn packed_e8_manifest() -> serde_json::Value {
    json!({
        "format": "mycelium-snapshot",
        "version": 2,
        "dim": 8,
        "count": 1,
        "metric": "l2",
        "codec": "packed-e8",
        "bits": 6,
        "n_blocks": 1,
        "offset": 32,
        "mask": 63,
        "code_nbytes": 7,
        "center": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        "scale": [1.0],
        "keys": ["a"],
        "payloads": [{}]
    })
}

#[test]
fn packed_e8_manifest_and_snapshot_envelope_are_supported() {
    let manifest = packed_e8_manifest();
    let bytes = serde_json::to_vec(&manifest).unwrap();
    ManifestView::new(&manifest).validate(7).unwrap();
    let codec = E8BaseCodec::from_manifest(&manifest).unwrap();
    assert_eq!(codec.code_nbytes(), 7);
    let encoded = codec.encode(&[0.0; 8]).unwrap();
    assert_eq!(encoded.len(), 7);

    let raw = write_snapshot(&bytes, &encoded).unwrap();
    let snapshot = read_snapshot(&raw).unwrap();
    let decoded = snapshot.codec().unwrap();
    assert_eq!(decoded.code_nbytes(), 7);
    assert_eq!(decoded.encode(&[0.0; 8]).unwrap(), encoded);
}

#[test]
fn snapshot_builder_round_trips_typed_sections() {
    let manifest = packed_e8_manifest();
    let bytes = serde_json::to_vec(&manifest).unwrap();
    let codec = E8BaseCodec::from_manifest(&manifest).unwrap();
    let encoded = codec.encode(&[0.0; 8]).unwrap();
    let raw = write_snapshot(&bytes, &encoded).unwrap();
    let snapshot = read_snapshot(&raw).unwrap();
    assert_eq!(snapshot.codes, encoded);
    assert_eq!(
        build_snapshot_parts(&snapshot.manifest_zlib, &snapshot.codes).unwrap(),
        raw
    );
}
