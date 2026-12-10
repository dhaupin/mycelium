use std::hint::black_box;
use std::path::{Path, PathBuf};
use std::time::Instant;

use mycelium_core::format::read_snapshot;
use serde_json::{json, Value};

fn root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn f64s(value: &Value) -> Vec<f64> {
    value
        .as_array()
        .unwrap()
        .iter()
        .map(|item| item.as_f64().unwrap())
        .collect()
}

fn main() {
    let iterations = std::env::args()
        .nth(1)
        .and_then(|value| value.parse::<usize>().ok())
        .unwrap_or(1000);
    let corpus: Value = serde_json::from_slice(
        &std::fs::read(root().join("experiments/conformance/golden/corpus.json")).unwrap(),
    )
    .unwrap();
    let vectors = corpus["vectors"]
        .as_array()
        .unwrap()
        .iter()
        .map(f64s)
        .collect::<Vec<_>>();
    let mut lanes = serde_json::Map::new();

    for (name, lane) in corpus["lanes"].as_object().unwrap() {
        let path = root()
            .join("experiments/conformance/golden")
            .join(lane["snapshot"].as_str().unwrap());
        let snapshot = read_snapshot(&std::fs::read(path).unwrap()).unwrap();
        let codec = snapshot.codec().unwrap();
        let codes = vectors
            .iter()
            .map(|vector| codec.encode(vector).unwrap())
            .collect::<Vec<_>>();

        for _ in 0..10 {
            for vector in &vectors {
                black_box(codec.encode(vector).unwrap());
            }
            for code in &codes {
                black_box(codec.decode(code).unwrap());
            }
        }

        let start = Instant::now();
        for _ in 0..iterations {
            for vector in &vectors {
                black_box(codec.encode(vector).unwrap());
            }
        }
        let encode_ns = start.elapsed().as_nanos() as f64 / (iterations * vectors.len()) as f64;

        let start = Instant::now();
        for _ in 0..iterations {
            for code in &codes {
                black_box(codec.decode(code).unwrap());
            }
        }
        let decode_ns = start.elapsed().as_nanos() as f64 / (iterations * codes.len()) as f64;

        lanes.insert(
            name.clone(),
            json!({
                "encode_ns": encode_ns,
                "decode_ns": decode_ns,
                "code_nbytes": codec.code_nbytes(),
            }),
        );
    }

    println!(
        "{}",
        json!({
            "implementation": "rust-native",
            "iterations": iterations,
            "lanes": lanes,
        })
    );
}
