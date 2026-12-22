// Every entry point validates its pointers before dereferencing them, and the
// C caller owns the validity of what it passes -- that is the ABI contract.
// Marking each `extern "C"` fn `unsafe` would only move it onto Rust callers,
// which are not the audience of this crate.
#![allow(clippy::not_unsafe_ptr_arg_deref)]

//! C ABI v2 for Mycelium (read side).
//!
//! A handle owns a data root; snapshots are named relative to it. Every
//! function returns a status code and JSON results are owned by the caller
//! until `myc_free`. Panics never cross the boundary: each entry point is
//! wrapped in `catch_unwind` and reports `MYC_E_INTERNAL`.
//!
//! The write door (`myc_tick`, `myc_put_many`) belongs to the authoritative
//! Python store (`mycelium.world.World`); this runtime names that boundary
//! instead of pretending to own a writer.

use std::cell::RefCell;
use std::ffi::{CStr, CString};
use std::os::raw::{c_char, c_double};
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::path::PathBuf;
use std::ptr;

use mycelium_rust_srv::{search, snapshot_stats, SrvState};
use serde_json::{json, Value};

pub const MYC_OK: i32 = 0;
pub const MYC_E_HANDLE: i32 = 1;
pub const MYC_E_ARG: i32 = 2;
pub const MYC_E_IO: i32 = 3;
pub const MYC_E_UNSUPPORTED: i32 = 4;
pub const MYC_E_INTERNAL: i32 = 5;

pub struct MycDb {
    state: SrvState,
}

thread_local! {
    static LAST_ERROR: RefCell<String> = const { RefCell::new(String::new()) };
}

fn set_error(message: &str) {
    LAST_ERROR.with(|slot| *slot.borrow_mut() = message.replace('\0', " "));
}

/// The most recent error on this thread, valid until the next call. Never null.
#[no_mangle]
pub extern "C" fn myc_last_error() -> *const c_char {
    LAST_ERROR.with(|slot| slot.borrow().as_ptr() as *const c_char)
}

/// Open a data root. Returns null on a bad argument or a panic.
#[no_mangle]
pub extern "C" fn myc_open(root: *const c_char) -> *mut MycDb {
    if root.is_null() {
        set_error("root must not be null");
        return ptr::null_mut();
    }
    let text = match unsafe { CStr::from_ptr(root) }.to_str() {
        Ok(value) => value,
        Err(_) => {
            set_error("root is not UTF-8");
            return ptr::null_mut();
        }
    };
    let root_path = PathBuf::from(text);
    if !root_path.exists() {
        set_error("root does not exist");
        return ptr::null_mut();
    }
    match catch_unwind(|| MycDb {
        state: SrvState::new(root_path, String::new()),
    }) {
        Ok(db) => Box::into_raw(Box::new(db)),
        Err(_) => {
            set_error("panic while opening the root");
            ptr::null_mut()
        }
    }
}

/// Close a handle. Null is a no-op, so callers may close in a cleanup path.
#[no_mangle]
pub extern "C" fn myc_close(db: *mut MycDb) {
    if db.is_null() {
        return;
    }
    unsafe {
        drop(Box::from_raw(db));
    }
}

/// Release a JSON result returned by this library.
#[no_mangle]
pub extern "C" fn myc_free(text: *mut c_char) {
    if text.is_null() {
        return;
    }
    unsafe {
        drop(CString::from_raw(text));
    }
}

fn read_name(name: *const c_char) -> Result<String, i32> {
    if name.is_null() {
        set_error("name must not be null");
        return Err(MYC_E_ARG);
    }
    match unsafe { CStr::from_ptr(name) }.to_str() {
        Ok(value) if !value.is_empty() => Ok(value.to_owned()),
        Ok(_) => {
            set_error("name must not be empty");
            Err(MYC_E_ARG)
        }
        Err(_) => {
            set_error("name is not UTF-8");
            Err(MYC_E_ARG)
        }
    }
}

fn write_out(value: Value, out: *mut *mut c_char) -> i32 {
    let text = value.to_string();
    match CString::new(text) {
        Ok(text) => {
            unsafe {
                *out = text.into_raw();
            }
            MYC_OK
        }
        Err(_) => {
            set_error("result contained a NUL");
            MYC_E_INTERNAL
        }
    }
}

fn qualify<T>(result: Result<Result<T, String>, Box<dyn std::any::Any + Send>>) -> Result<T, i32> {
    match result {
        Ok(Ok(value)) => Ok(value),
        Ok(Err(message)) => {
            set_error(&message);
            Err(MYC_E_IO)
        }
        Err(_) => {
            set_error("panic inside the runtime");
            Err(MYC_E_INTERNAL)
        }
    }
}

#[no_mangle]
pub extern "C" fn myc_stats(db: *mut MycDb, name: *const c_char, out: *mut *mut c_char) -> i32 {
    if db.is_null() || out.is_null() {
        set_error("handle and out must not be null");
        return MYC_E_ARG;
    }
    let name = match read_name(name) {
        Ok(value) => value,
        Err(code) => return code,
    };
    let db = unsafe { &*db };
    let args = json!({"name": name});
    match qualify(catch_unwind(AssertUnwindSafe(|| {
        snapshot_stats(&args, &db.state)
    }))) {
        Ok(value) => write_out(value, out),
        Err(code) => code,
    }
}

#[no_mangle]
pub extern "C" fn myc_search(
    db: *mut MycDb,
    name: *const c_char,
    query: *const c_double,
    dim: usize,
    k: usize,
    where_json: *const c_char,
    out: *mut *mut c_char,
) -> i32 {
    if db.is_null() || out.is_null() {
        set_error("handle and out must not be null");
        return MYC_E_ARG;
    }
    if query.is_null() || dim == 0 {
        set_error("query must point at at least one component");
        return MYC_E_ARG;
    }
    let name = match read_name(name) {
        Ok(value) => value,
        Err(code) => return code,
    };
    let values = unsafe { std::slice::from_raw_parts(query, dim) }.to_vec();
    let mut args = json!({"name": name, "query": values, "k": k.max(1)});
    if !where_json.is_null() {
        let text = match unsafe { CStr::from_ptr(where_json) }.to_str() {
            Ok(value) => value,
            Err(_) => {
                set_error("where_json is not UTF-8");
                return MYC_E_ARG;
            }
        };
        match serde_json::from_str::<Value>(text) {
            Ok(value) => args["where"] = value,
            Err(error) => {
                set_error(&format!("where_json does not parse: {error}"));
                return MYC_E_ARG;
            }
        }
    }
    let db = unsafe { &*db };
    match qualify(catch_unwind(AssertUnwindSafe(|| search(&args, &db.state)))) {
        Ok(value) => write_out(value, out),
        Err(code) => code,
    }
}

#[no_mangle]
pub extern "C" fn myc_verify(db: *mut MycDb, name: *const c_char, out: *mut *mut c_char) -> i32 {
    if db.is_null() || out.is_null() {
        set_error("handle and out must not be null");
        return MYC_E_ARG;
    }
    let name = match read_name(name) {
        Ok(value) => value,
        Err(code) => return code,
    };
    let db = unsafe { &*db };
    let outcome = qualify(catch_unwind(AssertUnwindSafe(|| {
        let stats = snapshot_stats(&json!({"name": name}), &db.state)?;
        let rows = stats.get("count").and_then(Value::as_u64).unwrap_or(0);
        let dim = stats.get("dim").and_then(Value::as_u64).unwrap_or(0);
        let query = vec![0.0_f64; dim as usize];
        search(&json!({"name": name, "query": query, "k": 1}), &db.state)?;
        Ok::<Value, String>(json!({
            "name": name,
            "rows": rows,
            "dim": dim,
            "verified": true
        }))
    })));
    match outcome {
        Ok(value) => write_out(value, out),
        Err(code) => code,
    }
}

/// The write door is the authoritative Python store; this runtime is a reader.
#[no_mangle]
pub extern "C" fn myc_tick(
    _db: *mut MycDb,
    _tick: u64,
    _state_hash: *const c_char,
    _actions_json: *const c_char,
) -> i32 {
    set_error("the write door is the Python store: mycelium.world.World.record_tick");
    MYC_E_UNSUPPORTED
}

#[no_mangle]
pub extern "C" fn myc_put_many(
    _db: *mut MycDb,
    _keys_json: *const c_char,
    _payloads_json: *const c_char,
) -> i32 {
    set_error("the write door is the Python store: MyceliumDB.write_batch");
    MYC_E_UNSUPPORTED
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn open_refuses_a_missing_root() {
        let path = CString::new("/nonexistent-mycelium-root").unwrap();
        assert!(myc_open(path.as_ptr()).is_null());
    }

    #[test]
    fn write_door_is_named() {
        assert_eq!(
            myc_tick(ptr::null_mut(), 0, ptr::null(), ptr::null()),
            MYC_E_UNSUPPORTED
        );
        let message = unsafe { CStr::from_ptr(myc_last_error()) }
            .to_str()
            .unwrap();
        assert!(message.contains("Python store"));
    }
}
