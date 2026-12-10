//! Optional PyO3 binding. Build with `--features python`.

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyBytes;
use serde_json::Value;

use crate::codec::{D4Codec, E8Codec};
use crate::delta::{encode_journal, read_delta, DeltaRecord};
use crate::error::Error;
use crate::format::{read_snapshot, write_snapshot};

fn py_error(error: Error) -> PyErr {
    PyValueError::new_err(error.to_string())
}

fn parse_manifest(text: &str) -> PyResult<Value> {
    serde_json::from_str(text).map_err(|error| PyValueError::new_err(error.to_string()))
}

#[pyfunction]
fn crc32(data: &[u8]) -> u32 {
    crate::crc32::crc32(data)
}

#[pyfunction]
fn encode_d4(manifest_json: &str, vector: Vec<f64>) -> PyResult<Vec<u8>> {
    let manifest = parse_manifest(manifest_json)?;
    D4Codec::from_manifest(&manifest)
        .and_then(|codec| codec.encode(&vector))
        .map_err(py_error)
}

#[pyfunction]
fn decode_d4(manifest_json: &str, code: &[u8]) -> PyResult<Vec<f64>> {
    let manifest = parse_manifest(manifest_json)?;
    D4Codec::from_manifest(&manifest)
        .and_then(|codec| codec.decode(code))
        .map_err(py_error)
}

#[pyfunction]
fn encode_e8(manifest_json: &str, vector: Vec<f64>) -> PyResult<Vec<u8>> {
    let manifest = parse_manifest(manifest_json)?;
    E8Codec::from_manifest(&manifest)
        .and_then(|codec| codec.encode(&vector))
        .map_err(py_error)
}

#[pyfunction]
fn decode_e8(manifest_json: &str, code: &[u8]) -> PyResult<Vec<f64>> {
    let manifest = parse_manifest(manifest_json)?;
    E8Codec::from_manifest(&manifest)
        .and_then(|codec| codec.decode(code))
        .map_err(py_error)
}

#[pyfunction]
fn read_snapshot_manifest(data: &[u8]) -> PyResult<String> {
    read_snapshot(data)
        .map(|snapshot| String::from_utf8_lossy(&snapshot.manifest_bytes).into_owned())
        .map_err(py_error)
}

#[pyfunction]
fn read_snapshot_codes(py: Python<'_>, data: &[u8]) -> PyResult<Py<PyBytes>> {
    let snapshot = read_snapshot(data).map_err(py_error)?;
    Ok(PyBytes::new(py, &snapshot.codes).unbind())
}

#[pyfunction]
fn snapshot_code_nbytes(data: &[u8]) -> PyResult<usize> {
    read_snapshot(data)
        .and_then(|snapshot| snapshot.codec().map(|codec| codec.code_nbytes()))
        .map_err(py_error)
}

#[pyfunction]
fn write_portable_snapshot(
    py: Python<'_>,
    manifest_json: &str,
    codes: &[u8],
) -> PyResult<Py<PyBytes>> {
    let manifest = parse_manifest(manifest_json)?;
    let manifest_bytes =
        serde_json::to_vec(&manifest).map_err(|error| PyValueError::new_err(error.to_string()))?;
    let output = write_snapshot(&manifest_bytes, codes).map_err(py_error)?;
    Ok(PyBytes::new(py, &output).unbind())
}

#[pyfunction]
fn read_delta_records(data: &[u8]) -> PyResult<Vec<(u8, String, Vec<u8>, Option<Vec<f32>>)>> {
    let journal = read_delta(data).map_err(py_error)?;
    Ok(journal
        .records
        .into_iter()
        .map(|record| (record.op, record.key, record.payload, record.vector))
        .collect())
}

#[pyfunction]
fn write_delta_records(records: Vec<(u8, String, Vec<u8>, Option<Vec<f32>>)>) -> PyResult<Vec<u8>> {
    let records = records
        .into_iter()
        .map(|(op, key, payload, vector)| DeltaRecord {
            op,
            key,
            payload,
            vector,
        })
        .collect::<Vec<_>>();
    encode_journal(&records).map_err(py_error)
}

#[pymodule]
fn mycelium_core(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add("__version__", env!("CARGO_PKG_VERSION"))?;
    module.add_function(wrap_pyfunction!(crc32, module)?)?;
    module.add_function(wrap_pyfunction!(encode_d4, module)?)?;
    module.add_function(wrap_pyfunction!(decode_d4, module)?)?;
    module.add_function(wrap_pyfunction!(encode_e8, module)?)?;
    module.add_function(wrap_pyfunction!(decode_e8, module)?)?;
    module.add_function(wrap_pyfunction!(read_snapshot_manifest, module)?)?;
    module.add_function(wrap_pyfunction!(read_snapshot_codes, module)?)?;
    module.add_function(wrap_pyfunction!(snapshot_code_nbytes, module)?)?;
    module.add_function(wrap_pyfunction!(write_portable_snapshot, module)?)?;
    module.add_function(wrap_pyfunction!(read_delta_records, module)?)?;
    module.add_function(wrap_pyfunction!(write_delta_records, module)?)?;
    Ok(())
}
