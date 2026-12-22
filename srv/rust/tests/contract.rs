use std::fs;
use std::io::{Read, Write};
use std::net::TcpStream;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use mycelium_core::{write_snapshot, E8HPCodec};
use mycelium_rust_srv::{bind, call_function, handle, manifest, serve, SrvState};
use serde_json::{json, Value as Json};

fn state() -> SrvState {
    SrvState::new(PathBuf::from("."), String::new())
}

fn temp_root(tag: &str) -> PathBuf {
    let nanos = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map_or(0, |d| d.as_nanos());
    let root = std::env::temp_dir().join(format!(
        "mycelium-rust-srv-{tag}-{}-{nanos}",
        std::process::id()
    ));
    fs::create_dir_all(&root).expect("temp root");
    root
}

fn fixture(root: &Path) -> usize {
    let golden: Json = serde_json::from_str(
        &fs::read_to_string("../../labs/data/codec_golden/packed_residual_e8_hp.json")
            .expect("golden"),
    )
    .expect("golden json");
    let case = &golden["cases"][0];
    let mut manifest = case["manifest"].clone();
    manifest["format"] = json!("mycelium-snapshot");
    manifest["version"] = json!(2);
    manifest["metric"] = json!("l2");
    let codec = E8HPCodec::from_manifest(&manifest).expect("codec");
    let dim = codec.dim();
    let mut codes = codec.encode(&vec![0.0; dim]).expect("encode zero");
    codes.extend(codec.encode(&vec![10.0; dim]).expect("encode ten"));
    let raw = write_snapshot(&serde_json::to_vec(&manifest).expect("manifest"), &codes)
        .expect("snapshot");
    fs::write(root.join("fixture.mycs3"), raw).expect("write fixture");
    dim
}

#[test]
fn l2_topk_matches_the_golden_vector() {
    let out = call_function(
        "l2_topk",
        &json!({"query": [0, 0], "rows": [[1, 0], [0, 2]], "k": 2}),
        &state(),
    )
    .expect("l2_topk");
    assert_eq!(out["indices"], json!([0, 1]));
    assert_eq!(out["distances"], json!([1.0, 4.0]));
}

#[test]
fn echo_returns_the_arguments() {
    let out = call_function("echo", &json!({"a": 1, "b": "two"}), &state()).expect("echo");
    assert_eq!(out, json!({"a": 1, "b": "two"}));
}

#[test]
fn reserved_and_unknown_are_rejected() {
    assert!(call_function("eval", &json!({}), &state()).is_err());
    assert!(call_function("missing", &json!({}), &state()).is_err());
}

#[test]
fn manifest_lists_the_sidecar_functions() {
    let names: Vec<String> = manifest()
        .as_array()
        .expect("manifest")
        .iter()
        .map(|item| item["name"].as_str().unwrap().to_string())
        .collect();
    assert_eq!(
        names,
        vec![
            "echo",
            "l2_topk",
            "snapshot_stats",
            "search",
            "search_batch"
        ]
    );
}

#[test]
fn snapshot_stats_and_search_read_a_mycs3_file() {
    let root = temp_root("search");
    let dim = fixture(&root);
    let state = SrvState::new(root.clone(), String::new());
    let stats =
        call_function("snapshot_stats", &json!({"name": "fixture.mycs3"}), &state).expect("stats");
    assert_eq!(stats["count"], json!(2));
    assert_eq!(stats["dim"], json!(dim));
    assert_eq!(stats["codec"], json!("packed-residual-e8-hp"));
    let hits = call_function(
        "search",
        &json!({"name": "fixture.mycs3", "query": vec![0.0; dim], "k": 2}),
        &state,
    )
    .expect("search");
    assert_eq!(hits["indices"], json!([0, 1]));
    let distances = hits["distances"].as_array().unwrap();
    assert!(distances[0].as_f64().unwrap() <= distances[1].as_f64().unwrap());
    let _ = fs::remove_dir_all(&root);
}

#[test]
fn search_batch_answers_every_query() {
    let root = temp_root("batch");
    let dim = fixture(&root);
    let state = SrvState::new(root.clone(), String::new());
    let out = call_function(
        "search_batch",
        &json!({"name": "fixture.mycs3", "queries": [vec![0.0; dim], vec![10.0; dim]], "k": 1}),
        &state,
    )
    .expect("search_batch");
    let results = out["results"].as_array().unwrap();
    assert_eq!(results.len(), 2);
    assert_eq!(results[0]["indices"], json!([0]));
    assert_eq!(results[1]["indices"], json!([1]));
    let _ = fs::remove_dir_all(&root);
}

#[test]
fn snapshot_paths_cannot_escape_the_root() {
    let root = temp_root("traversal");
    let state = SrvState::new(root.clone(), String::new());
    assert!(call_function("snapshot_stats", &json!({"name": "../etc/passwd"}), &state).is_err());
    assert!(call_function("snapshot_stats", &json!({"name": "/etc/passwd"}), &state).is_err());
    let _ = fs::remove_dir_all(&root);
}

fn http(addr: std::net::SocketAddr, request: &str) -> String {
    let mut stream = TcpStream::connect(addr).expect("connect");
    stream.write_all(request.as_bytes()).unwrap();
    let mut response = String::new();
    stream.read_to_string(&mut response).unwrap();
    response
}

#[test]
fn http_health_call_and_token() {
    let root = temp_root("http");
    let state = Arc::new(SrvState::new(root.clone(), String::new()));
    let (listener, addr) = bind("127.0.0.1:0").expect("bind");
    let server_state = Arc::clone(&state);
    std::thread::spawn(move || serve(listener, server_state));

    let health = http(
        addr,
        &format!("GET /health HTTP/1.1\r\nHost: {addr}\r\nConnection: close\r\n\r\n"),
    );
    assert!(health.starts_with("HTTP/1.1 200"), "{health}");
    assert!(health.contains("mycelium-rust-srv"), "{health}");
    assert!(health.contains("l2_topk"), "{health}");

    let body =
        json!({"function": "l2_topk", "args": {"query": [0, 0], "rows": [[1, 0], [0, 2]], "k": 2}})
            .to_string();
    let request = format!("POST /call HTTP/1.1\r\nHost: {addr}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}", body.len());
    let call = http(addr, &request);
    assert!(call.starts_with("HTTP/1.1 200"), "{call}");
    assert!(call.contains("\"indices\":[0,1]"), "{call}");

    let body = json!({"function": "eval", "args": {}}).to_string();
    let request = format!("POST /call HTTP/1.1\r\nHost: {addr}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}", body.len());
    let refused = http(addr, &request);
    assert!(refused.starts_with("HTTP/1.1 400"), "{refused}");

    let locked = SrvState::new(root.clone(), "secret".to_string());
    assert_eq!(handle(&locked, "GET", "/health", "", b"").0, 401);
    assert_eq!(
        handle(&locked, "GET", "/health", "X-Mycelium-Token: secret", b"").0,
        200
    );
    assert_eq!(
        handle(
            &locked,
            "GET",
            "/health",
            "Authorization: Bearer secret",
            b""
        )
        .0,
        200
    );
    let _ = fs::remove_dir_all(&root);
}

fn payload_fixture(root: &Path) -> usize {
    let golden: Json = serde_json::from_str(
        &fs::read_to_string("../../labs/data/codec_golden/packed_residual_e8_hp.json")
            .expect("golden"),
    )
    .expect("golden json");
    let case = &golden["cases"][0];
    let mut manifest = case["manifest"].clone();
    manifest["format"] = json!("mycelium-snapshot");
    manifest["version"] = json!(2);
    manifest["metric"] = json!("l2");
    manifest["keys"] = json!(["k0", "k1"]);
    manifest["payloads"] = json!([{"kind": "a"}, {"kind": "b"}]);
    let codec = E8HPCodec::from_manifest(&manifest).expect("codec");
    let dim = codec.dim();
    let mut codes = codec.encode(&vec![0.0; dim]).expect("encode zero");
    codes.extend(codec.encode(&vec![10.0; dim]).expect("encode ten"));
    let raw = write_snapshot(&serde_json::to_vec(&manifest).expect("manifest"), &codes)
        .expect("snapshot");
    fs::write(root.join("payload.mycs3"), raw).expect("write fixture");
    dim
}

#[test]
fn search_filters_by_payload() {
    let root = temp_root("filter");
    let dim = payload_fixture(&root);
    let state = SrvState::new(root.clone(), String::new());
    let out = call_function(
        "search",
        &json!({"name": "payload.mycs3", "query": vec![0.0; dim], "k": 1, "where": {"kind": "b"}}),
        &state,
    )
    .expect("search");
    assert_eq!(out["indices"], json!([1]));
    assert!(call_function(
        "search",
        &json!({"name": "payload.mycs3", "query": vec![0.0; dim], "k": 1, "where": {"kind": "z"}}),
        &state,
    )
    .is_err());
    let _ = fs::remove_dir_all(&root);
}

#[test]
fn search_batch_filters_by_payload() {
    let root = temp_root("filter-batch");
    let dim = payload_fixture(&root);
    let state = SrvState::new(root.clone(), String::new());
    let out = call_function(
        "search_batch",
        &json!({"name": "payload.mycs3", "queries": [vec![0.0; dim], vec![10.0; dim]], "k": 1, "where": {"kind": "a"}}),
        &state,
    )
    .expect("search_batch");
    let results = out["results"].as_array().unwrap();
    assert_eq!(results.len(), 2);
    for result in results {
        assert_eq!(result["indices"], json!([0]));
    }
    let _ = fs::remove_dir_all(&root);
}

#[test]
fn committed_fixture_matches_expected() {
    let fixture_dir = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures");
    let expected: Json = serde_json::from_str(
        &fs::read_to_string(fixture_dir.join("expected.json")).expect("expected.json"),
    )
    .expect("expected json");
    let state = SrvState::new(fixture_dir.clone(), String::new());
    let stats =
        call_function("snapshot_stats", &json!({"name": "corpus.mycs3"}), &state).expect("stats");
    assert_eq!(stats["count"], expected["count"]);
    assert_eq!(stats["dim"], expected["dim"]);
    for query in expected["queries"].as_array().unwrap() {
        let out = call_function(
            "search",
            &json!({"name": "corpus.mycs3", "query": query["vector"], "k": 3}),
            &state,
        )
        .expect("search");
        assert_eq!(out["indices"], query["indices"]);
        assert!(out["distances"][0].as_f64().unwrap() <= 1e-6);
    }
}
