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

/// JSON equality with the Python filter rules: booleans are never numbers,
/// numbers compare numerically across int and float, and arrays and objects
/// compare structurally.
fn json_equal(left: &Json, right: &Json) -> bool {
    match (left, right) {
        (Json::Bool(a), Json::Bool(b)) => a == b,
        (Json::Number(a), Json::Number(b)) => a.as_f64() == b.as_f64(),
        (Json::String(a), Json::String(b)) => a == b,
        (Json::Null, Json::Null) => true,
        (Json::Array(a), Json::Array(b)) => {
            a.len() == b.len() && a.iter().zip(b.iter()).all(|(x, y)| json_equal(x, y))
        }
        (Json::Object(a), Json::Object(b)) => {
            a.len() == b.len()
                && a.iter()
                    .all(|(key, value)| b.get(key).is_some_and(|other| json_equal(value, other)))
        }
        _ => false,
    }
}

fn compare_operator(operator: &str, actual: &Json, expected: &Json) -> bool {
    let ordering = match (actual, expected) {
        (Json::Number(a), Json::Number(b)) => match (a.as_f64(), b.as_f64()) {
            (Some(a), Some(b)) => a.partial_cmp(&b),
            _ => None,
        },
        (Json::String(a), Json::String(b)) => Some(a.cmp(b)),
        _ => None,
    };
    let Some(ordering) = ordering else {
        return false;
    };
    match operator {
        "$gt" => ordering.is_gt(),
        "$gte" => ordering.is_ge(),
        "$lt" => ordering.is_lt(),
        "$lte" => ordering.is_le(),
        _ => false,
    }
}

fn apply_operator(operator: &str, operand: &Json, actual: Option<&Json>) -> bool {
    match operator {
        "$exists" => match operand.as_bool() {
            Some(wanted) => actual.is_some() == wanted,
            None => false,
        },
        "$in" | "$nin" => {
            let (Some(entries), Some(actual)) = (operand.as_array(), actual) else {
                return false;
            };
            let found = entries.iter().any(|entry| json_equal(actual, entry));
            if operator == "$in" {
                found
            } else {
                !found
            }
        }
        "$eq" => actual.is_some_and(|actual| json_equal(actual, operand)),
        "$ne" => actual.is_some_and(|actual| !json_equal(actual, operand)),
        "$gt" | "$gte" | "$lt" | "$lte" => {
            actual.is_some_and(|actual| compare_operator(operator, actual, operand))
        }
        _ => false,
    }
}

fn matches_field(actual: Option<&Json>, expected: &Json) -> bool {
    if let Some(object) = expected.as_object() {
        let mut operators = 0usize;
        for key in object.keys() {
            if key.starts_with('$') {
                operators += 1;
            }
        }
        if operators > 0 {
            // A field operator object cannot mix operators and field names.
            if operators != object.len() {
                return false;
            }
            return object
                .iter()
                .all(|(operator, operand)| apply_operator(operator, operand, actual));
        }
        return actual.is_some_and(|actual| json_equal(actual, expected));
    }
    actual.is_some_and(|actual| json_equal(actual, expected))
}

fn matches_node(payload: Option<&Json>, node: &Json) -> bool {
    let Some(wanted) = node.as_object() else {
        return false;
    };
    let fields = payload.and_then(Json::as_object);
    for (key, value) in wanted {
        match key.as_str() {
            "$and" => {
                let Some(children) = value.as_array() else {
                    return false;
                };
                if !children.iter().all(|child| matches_node(payload, child)) {
                    return false;
                }
            }
            "$or" => {
                let Some(children) = value.as_array() else {
                    return false;
                };
                if !children.iter().any(|child| matches_node(payload, child)) {
                    return false;
                }
            }
            operator if operator.starts_with('$') => return false,
            field => {
                let actual = fields.and_then(|fields| fields.get(field));
                if !matches_field(actual, value) {
                    return false;
                }
            }
        }
    }
    true
}

/// Evaluate the shared payload filter language (`mycelium/filters.py`).
///
/// An absent filter matches everything. A malformed or unknown operator matches
/// nothing, so a bad request narrows instead of widening.
fn matches(payload: &Json, filter: Option<&Json>) -> bool {
    match filter {
        None => true,
        Some(filter) => matches_node(Some(payload), filter),
    }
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

#[cfg(test)]
mod filter_tests {
    use super::matches;
    use serde_json::{json, Value as Json};

    fn fixture() -> Vec<Json> {
        (0..8).map(|n| json!({"i": n})).collect()
    }

    fn count(payloads: &[Json], filter: &Json) -> usize {
        payloads
            .iter()
            .filter(|row| matches(row, Some(filter)))
            .count()
    }

    #[test]
    fn the_nine_shared_predicates_select_the_same_counts() {
        let payloads = fixture();
        let cases = [
            (json!({"i": 3}), 1),
            (json!({"i": {"$ne": 3}}), 7),
            (json!({"i": {"$gt": 4}}), 3),
            (json!({"i": {"$gte": 5}}), 3),
            (json!({"i": {"$lt": 2}}), 2),
            (json!({"i": {"$lte": 1}}), 2),
            (json!({"i": {"$in": [1, 6]}}), 2),
            (json!({"$and": [{"i": {"$gt": 4}}, {"i": {"$lt": 7}}]}), 2),
            (json!({"$or": [{"i": 1}, {"i": 6}]}), 2),
        ];
        for (filter, expected) in cases {
            assert_eq!(count(&payloads, &filter), expected, "filter {filter}");
        }
    }

    #[test]
    fn booleans_are_never_numbers() {
        let payload = json!({"flag": true, "n": 1});
        assert!(matches(&payload, Some(&json!({"flag": true}))));
        assert!(!matches(&payload, Some(&json!({"flag": 1}))));
        assert!(!matches(&payload, Some(&json!({"n": true}))));
        assert!(matches(&payload, Some(&json!({"n": {"$in": [1, 2]}}))));
        assert!(!matches(&payload, Some(&json!({"n": {"$in": [true]}}))));
    }

    #[test]
    fn missing_fields_never_match_a_field_operator() {
        let payload = json!({"i": 3});
        assert!(!matches(&payload, Some(&json!({"other": 1}))));
        assert!(!matches(&payload, Some(&json!({"other": {"$ne": 1}}))));
        assert!(!matches(&payload, Some(&json!({"other": {"$in": [1]}}))));
        assert!(!matches(&payload, Some(&json!({"other": {"$nin": [1]}}))));
        assert!(!matches(
            &payload,
            Some(&json!({"other": {"$exists": true}}))
        ));
        assert!(matches(
            &payload,
            Some(&json!({"other": {"$exists": false}}))
        ));
    }

    #[test]
    fn comparisons_are_typed() {
        let payload = json!({"n": 5, "s": "m", "list": [1, 2]});
        assert!(matches(&payload, Some(&json!({"n": {"$gt": 4.5}}))));
        assert!(matches(&payload, Some(&json!({"n": {"$gte": 5}}))));
        assert!(matches(&payload, Some(&json!({"s": {"$lt": "n"}}))));
        assert!(!matches(&payload, Some(&json!({"s": {"$gt": 1}}))));
        assert!(!matches(&payload, Some(&json!({"n": {"$gt": true}}))));
        assert!(!matches(&payload, Some(&json!({"list": {"$gt": 1}}))));
        assert!(matches(&payload, Some(&json!({"list": [1, 2]}))));
        assert!(!matches(&payload, Some(&json!({"list": [1, 3]}))));
    }

    #[test]
    fn nested_combinators_and_empty_filters() {
        let payload = json!({"i": 3, "tag": "a"});
        assert!(matches(&payload, Some(&json!({}))));
        assert!(matches(&payload, None));
        assert!(matches(
            &payload,
            Some(&json!({"$or": [{"tag": "b"}, {"$and": [{"i": 3}, {"tag": "a"}]}]}))
        ));
        assert!(!matches(
            &payload,
            Some(&json!({"$or": [{"tag": "b"}, {"i": 4}]}))
        ));
        assert!(!matches(
            &payload,
            Some(&json!({"$and": [{"i": 3}, {"tag": "b"}]}))
        ));
    }

    #[test]
    fn malformed_filters_narrow_instead_of_widening() {
        let payload = json!({"i": 3});
        assert!(!matches(&payload, Some(&json!({"i": {"$bogus": 3}}))));
        assert!(!matches(&payload, Some(&json!({"$bogus": 3}))));
        assert!(!matches(&payload, Some(&json!({"$and": {"i": 3}}))));
        assert!(!matches(&payload, Some(&json!({"i": {"$in": 3}}))));
        assert!(!matches(&payload, Some(&json!({"i": {"$exists": "yes"}}))));
        assert!(!matches(&payload, Some(&json!({"i": {"$gt": 1, "j": 2}}))));
        assert!(!matches(&json!([1, 2]), Some(&json!({"i": 3}))));
    }
}
