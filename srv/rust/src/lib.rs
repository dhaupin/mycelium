//! Rust `/srv` runtime for Mycelium.
//!
//! Implements the `/health`, `/call`, and `/stop` routes from `srv/CONTRACT.md`
//! with a closed registry of typed functions. `l2_topk` matches the Python and
//! Julia golden vector; `snapshot_stats` and `search` read a `MYCS3` snapshot
//! and decode its codes with `mycelium-core`, so the portable format is
//! searchable from Rust without Python or Node.

use std::collections::HashMap;
use std::fs;
use std::io::{Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::path::{Component, Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::SystemTime;

use mycelium_core::{read_snapshot, Snapshot};
use serde_json::{json, Value as Json};

pub const SRV_CONTRACT_VERSION: u64 = 1;
pub const SERVICE: &str = "mycelium-rust-srv";
pub const RESERVED: [&str; 6] = ["eval", "exec", "system", "run", "include", "require"];
pub const MAX_REQUEST_BYTES: usize = 1 << 20;
pub const MAX_SEARCH_ROWS: usize = 200_000;
pub const MAX_K: usize = 10_000;

/// One decoded snapshot, invalidated when the file's length or mtime changes.
struct SnapshotRows {
    dim: usize,
    rows: Vec<Vec<f64>>,
    payloads: Vec<Json>,
}

struct CachedRows {
    modified: Option<SystemTime>,
    len: u64,
    data: Arc<SnapshotRows>,
}

/// Sidecar state: the snapshot root, the optional token, and the decode cache.
pub struct SrvState {
    pub root: PathBuf,
    pub token: String,
    cache: Mutex<HashMap<PathBuf, CachedRows>>,
}

impl SrvState {
    #[must_use]
    pub fn new(root: PathBuf, token: String) -> Self {
        Self {
            root,
            token,
            cache: Mutex::new(HashMap::new()),
        }
    }
}

const MAX_CACHED_SNAPSHOTS: usize = 8;

fn numbers(value: Option<&Json>, name: &str) -> Result<Vec<f64>, String> {
    let array = value
        .and_then(Json::as_array)
        .ok_or_else(|| format!("{name} must be an array"))?;
    array
        .iter()
        .map(|value| {
            value
                .as_f64()
                .ok_or_else(|| format!("{name} must contain numbers"))
        })
        .collect()
}

fn topk(query: &[f64], rows: &[Vec<f64>], k: usize) -> (Vec<usize>, Vec<f64>) {
    let mut distances: Vec<(usize, f64)> = rows
        .iter()
        .enumerate()
        .map(|(index, row)| {
            let distance = row
                .iter()
                .zip(query)
                .map(|(row_value, query_value)| (row_value - query_value).powi(2))
                .sum();
            (index, distance)
        })
        .collect();
    distances.sort_by(|left, right| {
        left.1
            .partial_cmp(&right.1)
            .unwrap_or(std::cmp::Ordering::Equal)
            .then(left.0.cmp(&right.0))
    });
    distances.truncate(k);
    (
        distances.iter().map(|(index, _)| *index).collect(),
        distances.iter().map(|(_, distance)| *distance).collect(),
    )
}

fn topk_indexed(
    query: &[f64],
    candidates: &[(usize, &Vec<f64>)],
    k: usize,
) -> (Vec<usize>, Vec<f64>) {
    let mut scored: Vec<(usize, f64)> = candidates
        .iter()
        .map(|(index, row)| {
            let distance = row
                .iter()
                .zip(query)
                .map(|(row_value, query_value)| (row_value - query_value).powi(2))
                .sum();
            (*index, distance)
        })
        .collect();
    scored.sort_by(|left, right| {
        left.1
            .partial_cmp(&right.1)
            .unwrap_or(std::cmp::Ordering::Equal)
            .then(left.0.cmp(&right.0))
    });
    scored.truncate(k);
    (
        scored.iter().map(|(index, _)| *index).collect(),
        scored.iter().map(|(_, distance)| *distance).collect(),
    )
}

fn matches(payload: &Json, filter: Option<&Json>) -> bool {
    let Some(filter) = filter else {
        return true;
    };
    let (Some(wanted), Some(payload)) = (filter.as_object(), payload.as_object()) else {
        return false;
    };
    wanted
        .iter()
        .all(|(key, value)| payload.get(key) == Some(value))
}

/// Return the arguments unchanged.
pub fn echo(args: &Json) -> Result<Json, String> {
    if args.is_object() {
        Ok(args.clone())
    } else {
        Err("args must be an object".into())
    }
}

/// Stable top-k squared L2 matches. Matches the Python and Julia golden vector.
pub fn l2_topk(args: &Json) -> Result<Json, String> {
    let query = numbers(args.get("query"), "query")?;
    let rows_value = args.get("rows").ok_or("rows is required")?;
    let rows_array = rows_value.as_array().ok_or("rows must be an array")?;
    if rows_array.is_empty() {
        return Err("rows must not be empty".into());
    }
    let mut rows = Vec::with_capacity(rows_array.len());
    for row in rows_array {
        let values = numbers(Some(row), "rows[i]")?;
        if values.len() != query.len() {
            return Err("rows must be N x D and query must be D".into());
        }
        rows.push(values);
    }
    let k = args
        .get("k")
        .and_then(Json::as_u64)
        .map_or(5, |value| value as usize);
    if k < 1 || k > rows.len() {
        return Err("k must be between 1 and the row count".into());
    }
    let (indices, distances) = topk(&query, &rows, k);
    Ok(json!({"indices": indices, "distances": distances}))
}

fn resolve(root: &Path, name: &str) -> Result<PathBuf, String> {
    if name.is_empty() {
        return Err("name is required".into());
    }
    let candidate = Path::new(name);
    if candidate.is_absolute() {
        return Err("name must be relative to the data root".into());
    }
    for component in candidate.components() {
        if !matches!(component, Component::Normal(_)) {
            return Err("name must not contain '..', '.', or a root".into());
        }
    }
    let canonical_root = fs::canonicalize(root).map_err(|error| format!("data root: {error}"))?;
    let path = canonical_root.join(candidate);
    let canonical =
        fs::canonicalize(&path).map_err(|error| format!("snapshot '{name}': {error}"))?;
    if !canonical.starts_with(&canonical_root) {
        return Err("name escapes the data root".into());
    }
    Ok(canonical)
}

fn load(root: &Path, name: &str) -> Result<Snapshot, String> {
    let path = resolve(root, name)?;
    let raw = fs::read(&path).map_err(|error| format!("snapshot '{name}': {error}"))?;
    read_snapshot(&raw).map_err(|error| format!("snapshot '{name}': {error}"))
}

fn cached_rows(state: &SrvState, name: &str) -> Result<Arc<SnapshotRows>, String> {
    let path = resolve(&state.root, name)?;
    let metadata = fs::metadata(&path).map_err(|error| format!("snapshot '{name}': {error}"))?;
    let modified = metadata.modified().ok();
    let len = metadata.len();
    {
        let cache = state.cache.lock().map_err(|_| "snapshot cache poisoned")?;
        if let Some(entry) = cache.get(&path) {
            if entry.modified == modified && entry.len == len {
                return Ok(Arc::clone(&entry.data));
            }
        }
    }
    let snapshot = load(&state.root, name)?;
    let codec = snapshot.codec().map_err(|error| error.to_string())?;
    let codes = snapshot.codec_codes().map_err(|error| error.to_string())?;
    if codes.len() > MAX_SEARCH_ROWS {
        return Err(format!("snapshot has more than {MAX_SEARCH_ROWS} rows"));
    }
    let mut rows = Vec::with_capacity(codes.len());
    for code in codes {
        rows.push(codec.decode(code).map_err(|error| error.to_string())?);
    }
    let mut payloads = snapshot
        .manifest
        .get("payloads")
        .and_then(Json::as_array)
        .cloned()
        .unwrap_or_default();
    payloads.resize(rows.len(), Json::Null);
    let data = Arc::new(SnapshotRows {
        dim: codec.dim(),
        rows,
        payloads,
    });
    let mut cache = state.cache.lock().map_err(|_| "snapshot cache poisoned")?;
    if cache.len() >= MAX_CACHED_SNAPSHOTS {
        cache.clear();
    }
    cache.insert(
        path,
        CachedRows {
            modified,
            len,
            data: Arc::clone(&data),
        },
    );
    Ok(data)
}

/// Codec, count, dimension, byte size, and checksum presence for a snapshot.
pub fn snapshot_stats(args: &Json, state: &SrvState) -> Result<Json, String> {
    let name = args
        .get("name")
        .and_then(Json::as_str)
        .ok_or("name is required")?;
    let snapshot = load(&state.root, name)?;
    let codec = snapshot.codec().map_err(|error| error.to_string())?;
    let nbytes = codec.code_nbytes();
    if nbytes == 0 || snapshot.codes.len() % nbytes != 0 {
        return Err("codes section is not a whole number of codes".into());
    }
    let count = snapshot.codes.len() / nbytes;
    let codec_name = snapshot
        .manifest
        .get("codec")
        .and_then(Json::as_str)
        .unwrap_or("unknown");
    Ok(json!({
        "codec": codec_name,
        "count": count,
        "dim": codec.dim(),
        "codes_bytes": snapshot.codes.len(),
        "checksum": snapshot.checksum.is_some(),
    }))
}

/// Exact squared-L2 top-k over the decoded vectors of a `MYCS3` snapshot.
pub fn search(args: &Json, state: &SrvState) -> Result<Json, String> {
    let name = args
        .get("name")
        .and_then(Json::as_str)
        .ok_or("name is required")?;
    let query = numbers(args.get("query"), "query")?;
    let k = args
        .get("k")
        .and_then(Json::as_u64)
        .map_or(5, |value| value as usize);
    if !(1..=MAX_K).contains(&k) {
        return Err(format!("k must be between 1 and {MAX_K}"));
    }
    let data = cached_rows(state, name)?;
    if query.len() != data.dim {
        return Err(format!("query must be {} dimensional", data.dim));
    }
    let candidates: Vec<(usize, &Vec<f64>)> = data
        .rows
        .iter()
        .enumerate()
        .filter(|(index, _)| matches(&data.payloads[*index], args.get("where")))
        .collect();
    if k > candidates.len() {
        return Err("k must be between 1 and the matching row count".into());
    }
    let (indices, distances) = topk_indexed(&query, &candidates, k);
    Ok(json!({"indices": indices, "distances": distances}))
}

/// Exact squared-L2 top-k for a batch of queries over one snapshot.
pub fn search_batch(args: &Json, state: &SrvState) -> Result<Json, String> {
    let name = args
        .get("name")
        .and_then(Json::as_str)
        .ok_or("name is required")?;
    let queries = args
        .get("queries")
        .and_then(Json::as_array)
        .ok_or("queries must be an array")?;
    if queries.is_empty() {
        return Err("queries must not be empty".into());
    }
    let k = args
        .get("k")
        .and_then(Json::as_u64)
        .map_or(5, |value| value as usize);
    if !(1..=MAX_K).contains(&k) {
        return Err(format!("k must be between 1 and {MAX_K}"));
    }
    let data = cached_rows(state, name)?;
    let candidates: Vec<(usize, &Vec<f64>)> = data
        .rows
        .iter()
        .enumerate()
        .filter(|(index, _)| matches(&data.payloads[*index], args.get("where")))
        .collect();
    if k > candidates.len() {
        return Err("k must be between 1 and the matching row count".into());
    }
    let mut results = Vec::with_capacity(queries.len());
    for query in queries {
        let values = numbers(Some(query), "queries[i]")?;
        if values.len() != data.dim {
            return Err(format!("query must be {} dimensional", data.dim));
        }
        let (indices, distances) = topk_indexed(&values, &candidates, k);
        results.push(json!({"indices": indices, "distances": distances}));
    }
    Ok(json!({"results": results}))
}

/// The typed function manifest reported by `/health`.
#[must_use]
pub fn manifest() -> Json {
    json!([
        {
            "name": "echo",
            "description": "Return the arguments unchanged.",
            "input_schema": {"type": "object"},
            "output_schema": {"type": "object"}
        },
        {
            "name": "l2_topk",
            "description": "Return stable top-k squared L2 matches for a query and rows.",
            "input_schema": {
                "type": "object",
                "required": ["query", "rows"],
                "properties": {
                    "query": {"type": "array", "items": {"type": "number"}},
                    "rows": {"type": "array", "items": {"type": "array"}},
                    "k": {"type": "integer", "minimum": 1}
                }
            },
            "output_schema": {
                "type": "object",
                "properties": {
                    "indices": {"type": "array", "items": {"type": "integer"}},
                    "distances": {"type": "array", "items": {"type": "number"}}
                }
            }
        },
        {
            "name": "snapshot_stats",
            "description": "Return codec, count, dim, bytes, and checksum presence for a MYCS3 snapshot under the data root.",
            "input_schema": {
                "type": "object",
                "required": ["name"],
                "properties": {"name": {"type": "string"}}
            },
            "output_schema": {
                "type": "object",
                "properties": {
                    "codec": {"type": "string"},
                    "count": {"type": "integer"},
                    "dim": {"type": "integer"},
                    "codes_bytes": {"type": "integer"},
                    "checksum": {"type": "boolean"}
                }
            }
        },
        {
            "name": "search",
            "description": "Exact squared-L2 top-k over the decoded vectors of a MYCS3 snapshot under the data root.",
            "input_schema": {
                "type": "object",
                "required": ["name", "query"],
                "properties": {
                    "name": {"type": "string"},
                    "query": {"type": "array", "items": {"type": "number"}},
                    "k": {"type": "integer", "minimum": 1},
                    "where": {"type": "object"}
                }
            },
            "output_schema": {
                "type": "object",
                "properties": {
                    "indices": {"type": "array", "items": {"type": "integer"}},
                    "distances": {"type": "array", "items": {"type": "number"}}
                }
            }
        },
        {
            "name": "search_batch",
            "description": "Exact squared-L2 top-k for a batch of queries over a MYCS3 snapshot under the data root.",
            "input_schema": {
                "type": "object",
                "required": ["name", "queries"],
                "properties": {
                    "name": {"type": "string"},
                    "queries": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}},
                    "k": {"type": "integer", "minimum": 1},
                    "where": {"type": "object"}
                }
            },
            "output_schema": {
                "type": "object",
                "properties": {
                    "results": {"type": "array", "items": {"type": "object"}}
                }
            }
        }
    ])
}

/// Call one registered function. Reserved and unknown names are rejected.
pub fn call_function(name: &str, args: &Json, state: &SrvState) -> Result<Json, String> {
    if RESERVED.contains(&name) {
        return Err(format!("function is not callable: {name}"));
    }
    match name {
        "echo" => echo(args),
        "l2_topk" => l2_topk(args),
        "snapshot_stats" => snapshot_stats(args, state),
        "search" => search(args, state),
        "search_batch" => search_batch(args, state),
        other => Err(format!("unknown function: {other}")),
    }
}

fn authorized(headers: &str, token: &str) -> bool {
    if token.is_empty() {
        return true;
    }
    for line in headers.lines() {
        let Some((name, value)) = line.split_once(':') else {
            continue;
        };
        let value = value.trim();
        if name.eq_ignore_ascii_case("x-mycelium-token") && value == token {
            return true;
        }
        if name.eq_ignore_ascii_case("authorization") {
            if let Some(bearer) = value.strip_prefix("Bearer ") {
                if bearer == token {
                    return true;
                }
            }
        }
    }
    false
}

/// One request in, one `(status, body)` out.
pub fn handle(
    state: &SrvState,
    method: &str,
    target: &str,
    headers: &str,
    body: &[u8],
) -> (u16, Json) {
    let target = target.split('?').next().unwrap_or(target);
    if !authorized(headers, &state.token) {
        return (401, json!({"ok": false, "code": "unauthorized"}));
    }
    if method == "GET" && target == "/health" {
        return (
            200,
            json!({
                "ok": true,
                "service": SERVICE,
                "srv_contract": SRV_CONTRACT_VERSION,
                "functions": manifest(),
            }),
        );
    }
    if method == "POST" && target == "/stop" {
        std::thread::spawn(|| {
            std::thread::sleep(std::time::Duration::from_millis(100));
            std::process::exit(0);
        });
        return (200, json!({"ok": true}));
    }
    if method == "POST" && target == "/call" {
        let parsed: Json = serde_json::from_slice(body).unwrap_or(Json::Null);
        let name = parsed.get("function").and_then(Json::as_str).unwrap_or("");
        let args = parsed.get("args").cloned().unwrap_or_else(|| json!({}));
        return match call_function(name, &args, state) {
            Ok(result) => (200, json!({"ok": true, "function": name, "result": result})),
            Err(error) => (
                400,
                json!({"ok": false, "code": "EFI_BAD_ARGUMENT", "error": error}),
            ),
        };
    }
    (404, json!({"ok": false, "code": "not_found"}))
}

pub fn bind(addr: &str) -> std::io::Result<(TcpListener, SocketAddr)> {
    let listener = TcpListener::bind(addr)?;
    let local = listener.local_addr()?;
    Ok((listener, local))
}

pub fn serve(listener: TcpListener, state: Arc<SrvState>) {
    for stream in listener.incoming().flatten() {
        let state = Arc::clone(&state);
        std::thread::spawn(move || {
            let _ = handle_connection(stream, &state);
        });
    }
}

fn handle_connection(mut stream: TcpStream, state: &SrvState) -> std::io::Result<()> {
    let mut buf = Vec::with_capacity(4096);
    let mut chunk = [0u8; 4096];
    loop {
        let n = stream.read(&mut chunk)?;
        if n == 0 {
            break;
        }
        buf.extend_from_slice(&chunk[..n]);
        if buf.windows(4).any(|window| window == b"\r\n\r\n") || buf.len() > MAX_REQUEST_BYTES {
            break;
        }
    }
    let header_end = buf
        .windows(4)
        .position(|window| window == b"\r\n\r\n")
        .map(|index| index + 4)
        .unwrap_or(buf.len());
    let head = String::from_utf8_lossy(&buf[..header_end]);
    let mut lines = head.lines();
    let request_line = lines.next().unwrap_or("");
    let mut parts = request_line.split_whitespace();
    let method = parts.next().unwrap_or("GET");
    let target = parts.next().unwrap_or("/");
    let headers = lines.collect::<Vec<_>>().join("\n");
    let content_length = headers
        .lines()
        .filter_map(|line| line.split_once(':'))
        .find(|(name, _)| name.eq_ignore_ascii_case("content-length"))
        .and_then(|(_, value)| value.trim().parse::<usize>().ok())
        .unwrap_or(0);
    let mut body = buf[header_end..].to_vec();
    while body.len() < content_length {
        let n = stream.read(&mut chunk)?;
        if n == 0 {
            break;
        }
        body.extend_from_slice(&chunk[..n]);
    }
    let body = &body[..body.len().min(content_length)];
    let (status, payload) = handle(state, method, target, &headers, body);
    let text = payload.to_string();
    let reason = match status {
        200 => "OK",
        400 => "Bad Request",
        401 => "Unauthorized",
        404 => "Not Found",
        _ => "Internal Server Error",
    };
    let response = format!(
        "HTTP/1.1 {status} {reason}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
        text.len(),
        text
    );
    stream.write_all(response.as_bytes())?;
    stream.flush()
}
