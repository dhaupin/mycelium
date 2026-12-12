//! Optional PyO3 binding. Build with `--features python`.

use numpy::{IntoPyArray, PyArray1, PyArray2, PyReadonlyArray1, PyReadonlyArray2};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyBytes;
use rayon::prelude::*;
use serde_json::Value;

use crate::codec::{D4Codec, E8BaseCodec, E8Codec};
use crate::delta::{encode_journal, read_delta, DeltaRecord};
use crate::error::Error;
use crate::format::{read_snapshot, write_snapshot};

type DeltaTuple = (u8, String, Vec<u8>, Option<Vec<f32>>);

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
fn nearest_l2(
    matrix: PyReadonlyArray2<f64>,
    query: PyReadonlyArray1<f64>,
    k: usize,
) -> PyResult<(Vec<usize>, Vec<f64>)> {
    let rows = matrix.as_array();
    let query = query
        .as_slice()
        .map_err(|_| PyValueError::new_err("query must be contiguous"))?;
    if rows.shape()[1] != query.len() {
        return Err(PyValueError::new_err(
            "query width does not match the matrix",
        ));
    }
    let limit = k.min(rows.shape()[0]);
    let data = rows
        .as_slice()
        .ok_or_else(|| PyValueError::new_err("matrix must be contiguous"))?;
    let mut scored = Vec::with_capacity(rows.shape()[0]);
    for (index, row) in data.chunks_exact(query.len()).enumerate() {
        let mut distance = 0.0;
        for (left, right) in row.iter().zip(query.iter()) {
            let delta = left - right;
            distance += delta * delta;
        }
        scored.push((distance, index));
    }
    let compare = |left: &(f64, usize), right: &(f64, usize)| {
        left.0
            .partial_cmp(&right.0)
            .unwrap_or(std::cmp::Ordering::Equal)
            .then(left.1.cmp(&right.1))
    };
    if limit < scored.len() {
        scored.select_nth_unstable_by(limit, compare);
        scored.truncate(limit);
    }
    scored.sort_unstable_by(compare);
    Ok((
        scored.iter().map(|(_, index)| *index).collect(),
        scored.iter().map(|(distance, _)| *distance).collect(),
    ))
}

#[cfg(not(target_arch = "aarch64"))]
#[inline]
fn l2_f32_scalar(row: &[f32], query: &[f32]) -> f32 {
    let mut distance = 0.0f32;
    for (left, right) in row.iter().zip(query.iter()) {
        let delta = *left - *right;
        distance += delta * delta;
    }
    distance
}

#[cfg(target_arch = "x86_64")]
#[target_feature(enable = "avx2,fma")]
unsafe fn l2_f32_avx2(row: &[f32], query: &[f32]) -> f32 {
    use std::arch::x86_64::*;
    let mut sum = _mm256_setzero_ps();
    let mut offset = 0;
    while offset + 8 <= row.len() {
        let left = _mm256_loadu_ps(row.as_ptr().add(offset));
        let right = _mm256_loadu_ps(query.as_ptr().add(offset));
        let delta = _mm256_sub_ps(left, right);
        sum = _mm256_fmadd_ps(delta, delta, sum);
        offset += 8;
    }
    let mut lanes = [0.0f32; 8];
    _mm256_storeu_ps(lanes.as_mut_ptr(), sum);
    let mut total = lanes.iter().sum::<f32>();
    while offset < row.len() {
        let delta = row[offset] - query[offset];
        total += delta * delta;
        offset += 1;
    }
    total
}

#[cfg(target_arch = "aarch64")]
#[target_feature(enable = "neon")]
unsafe fn l2_f32_neon(row: &[f32], query: &[f32]) -> f32 {
    use std::arch::aarch64::*;
    let mut sum = vdupq_n_f32(0.0);
    let mut offset = 0;
    while offset + 4 <= row.len() {
        let left = vld1q_f32(row.as_ptr().add(offset));
        let right = vld1q_f32(query.as_ptr().add(offset));
        let delta = vsubq_f32(left, right);
        sum = vmlaq_f32(sum, delta, delta);
        offset += 4;
    }
    let mut total = vaddvq_f32(sum);
    while offset < row.len() {
        let delta = row[offset] - query[offset];
        total += delta * delta;
        offset += 1;
    }
    total
}

type L2Kernel = fn(&[f32], &[f32]) -> f32;

fn l2_kernel() -> L2Kernel {
    #[cfg(target_arch = "x86_64")]
    {
        if std::is_x86_feature_detected!("avx2") && std::is_x86_feature_detected!("fma") {
            return |row, query| unsafe { l2_f32_avx2(row, query) };
        }
    }
    #[cfg(target_arch = "aarch64")]
    {
        return |row, query| unsafe { l2_f32_neon(row, query) };
    }
    #[cfg(not(target_arch = "aarch64"))]
    {
        l2_f32_scalar
    }
}

#[pyfunction]
fn nearest_l2_f32(
    matrix: PyReadonlyArray2<f32>,
    query: PyReadonlyArray1<f32>,
    k: usize,
) -> PyResult<(Vec<usize>, Vec<f64>)> {
    let rows = matrix.as_array();
    let query = query
        .as_slice()
        .map_err(|_| PyValueError::new_err("query must be contiguous"))?;
    if rows.shape()[1] != query.len() {
        return Err(PyValueError::new_err(
            "query width does not match the matrix",
        ));
    }
    let limit = k.min(rows.shape()[0]);
    let data = rows
        .as_slice()
        .ok_or_else(|| PyValueError::new_err("matrix must be contiguous"))?;
    let dim = query.len();
    let kernel = l2_kernel();
    let mut scored: Vec<(f64, usize)> = (0..rows.shape()[0])
        .into_par_iter()
        .map(|index| {
            let row = &data[index * dim..(index + 1) * dim];
            (kernel(row, query) as f64, index)
        })
        .collect();
    let compare = |left: &(f64, usize), right: &(f64, usize)| {
        left.0
            .partial_cmp(&right.0)
            .unwrap_or(std::cmp::Ordering::Equal)
            .then(left.1.cmp(&right.1))
    };
    if limit < scored.len() {
        scored.select_nth_unstable_by(limit, compare);
        scored.truncate(limit);
    }
    scored.sort_unstable_by(compare);
    Ok((
        scored.iter().map(|(_, index)| *index).collect(),
        scored.iter().map(|(distance, _)| *distance).collect(),
    ))
}

#[pyfunction]
fn nearest_l2_subset_f32(
    matrix: PyReadonlyArray2<f32>,
    ids: PyReadonlyArray1<i64>,
    query: PyReadonlyArray1<f32>,
    k: usize,
) -> PyResult<(Vec<usize>, Vec<f64>)> {
    let rows = matrix.as_array();
    let query = query
        .as_slice()
        .map_err(|_| PyValueError::new_err("query must be contiguous"))?;
    if rows.shape()[1] != query.len() {
        return Err(PyValueError::new_err(
            "query width does not match the matrix",
        ));
    }
    let ids = ids
        .as_slice()
        .map_err(|_| PyValueError::new_err("ids must be contiguous"))?;
    let data = rows
        .as_slice()
        .ok_or_else(|| PyValueError::new_err("matrix must be contiguous"))?;
    let dim = query.len();
    let limit = k.min(ids.len());
    let kernel = l2_kernel();
    let mut scored: Vec<(f64, usize)> = ids
        .par_iter()
        .enumerate()
        .map(|(position, id)| {
            if *id < 0 || *id as usize >= rows.shape()[0] {
                return Err(PyValueError::new_err("id is outside the matrix"));
            }
            let start = *id as usize * dim;
            let row = &data[start..start + dim];
            Ok((kernel(row, query) as f64, position))
        })
        .collect::<PyResult<Vec<_>>>()?;
    let compare = |left: &(f64, usize), right: &(f64, usize)| {
        left.0
            .partial_cmp(&right.0)
            .unwrap_or(std::cmp::Ordering::Equal)
            .then(left.1.cmp(&right.1))
    };
    if limit < scored.len() {
        scored.select_nth_unstable_by(limit, compare);
        scored.truncate(limit);
    }
    scored.sort_unstable_by(compare);
    Ok((
        scored.iter().map(|(_, position)| *position).collect(),
        scored.iter().map(|(distance, _)| *distance).collect(),
    ))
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
fn read_delta_records(data: &[u8]) -> PyResult<Vec<DeltaTuple>> {
    let journal = read_delta(data).map_err(py_error)?;
    Ok(journal
        .records
        .into_iter()
        .map(|record| (record.op, record.key, record.payload, record.vector))
        .collect())
}

#[pyfunction]
fn write_delta_records(records: Vec<DeltaTuple>) -> PyResult<Vec<u8>> {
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

#[pyclass]
pub struct NativeD4 {
    codec: D4Codec,
}

#[pymethods]
impl NativeD4 {
    #[new]
    fn new(manifest_json: &str) -> PyResult<Self> {
        let manifest = parse_manifest(manifest_json)?;
        Ok(Self {
            codec: D4Codec::from_manifest(&manifest).map_err(py_error)?,
        })
    }

    fn encode(&self, vector: PyReadonlyArray1<f64>) -> PyResult<Vec<u8>> {
        let values = vector
            .as_slice()
            .map_err(|_| PyValueError::new_err("vector must be contiguous"))?;
        self.codec.encode(values).map_err(py_error)
    }

    fn decode(&self, py: Python<'_>, code: &[u8]) -> PyResult<Py<PyArray1<f64>>> {
        let values = self.codec.decode(code).map_err(py_error)?;
        Ok(values.into_pyarray(py).unbind())
    }

    fn encode_batch(&self, vectors: PyReadonlyArray2<f64>) -> PyResult<Vec<Vec<u8>>> {
        let array = vectors.as_array();
        if array.shape()[1] != self.codec.dim {
            return Err(PyValueError::new_err(
                "batch width does not match the codec",
            ));
        }
        let values = array
            .as_slice()
            .ok_or_else(|| PyValueError::new_err("vectors must be contiguous"))?;
        values
            .chunks_exact(self.codec.dim)
            .map(|vector| self.codec.encode(vector).map_err(py_error))
            .collect()
    }

    fn decode_batch(&self, py: Python<'_>, codes: Vec<Vec<u8>>) -> PyResult<Py<PyArray2<f64>>> {
        if codes.is_empty() {
            return Ok(PyArray2::<f64>::zeros(py, [0, self.codec.dim], false).unbind());
        }
        let rows = codes
            .iter()
            .map(|code| self.codec.decode(code).map_err(py_error))
            .collect::<PyResult<Vec<_>>>()?;
        PyArray2::from_vec2(py, &rows)
            .map(|array| array.unbind())
            .map_err(|error| PyValueError::new_err(error.to_string()))
    }

    #[getter]
    fn code_nbytes(&self) -> usize {
        self.codec.code_nbytes()
    }
}

#[pyclass]
pub struct NativeE8Base {
    codec: E8BaseCodec,
}

#[pymethods]
impl NativeE8Base {
    #[new]
    fn new(manifest_json: &str) -> PyResult<Self> {
        let manifest = parse_manifest(manifest_json)?;
        Ok(Self {
            codec: E8BaseCodec::from_manifest(&manifest).map_err(py_error)?,
        })
    }

    fn encode(&self, vector: PyReadonlyArray1<f64>) -> PyResult<Vec<u8>> {
        let values = vector
            .as_slice()
            .map_err(|_| PyValueError::new_err("vector must be contiguous"))?;
        self.codec.encode(values).map_err(py_error)
    }

    fn decode(&self, py: Python<'_>, code: &[u8]) -> PyResult<Py<PyArray1<f64>>> {
        let values = self.codec.decode(code).map_err(py_error)?;
        Ok(values.into_pyarray(py).unbind())
    }

    fn encode_batch(&self, vectors: PyReadonlyArray2<f64>) -> PyResult<Vec<Vec<u8>>> {
        let array = vectors.as_array();
        if array.shape()[1] != self.codec.dim {
            return Err(PyValueError::new_err(
                "batch width does not match the codec",
            ));
        }
        let values = array
            .as_slice()
            .ok_or_else(|| PyValueError::new_err("vectors must be contiguous"))?;
        values
            .chunks_exact(self.codec.dim)
            .map(|vector| self.codec.encode(vector).map_err(py_error))
            .collect()
    }

    fn decode_batch(&self, py: Python<'_>, codes: Vec<Vec<u8>>) -> PyResult<Py<PyArray2<f64>>> {
        if codes.is_empty() {
            return Ok(PyArray2::<f64>::zeros(py, [0, self.codec.dim], false).unbind());
        }
        let rows = codes
            .iter()
            .map(|code| self.codec.decode(code).map_err(py_error))
            .collect::<PyResult<Vec<_>>>()?;
        PyArray2::from_vec2(py, &rows)
            .map(|array| array.unbind())
            .map_err(|error| PyValueError::new_err(error.to_string()))
    }

    #[getter]
    fn code_nbytes(&self) -> usize {
        self.codec.code_nbytes()
    }
}

#[pyclass]
pub struct NativeE8 {
    codec: E8Codec,
}

#[pymethods]
impl NativeE8 {
    #[new]
    fn new(manifest_json: &str) -> PyResult<Self> {
        let manifest = parse_manifest(manifest_json)?;
        Ok(Self {
            codec: E8Codec::from_manifest(&manifest).map_err(py_error)?,
        })
    }

    fn encode(&self, vector: PyReadonlyArray1<f64>) -> PyResult<Vec<u8>> {
        let values = vector
            .as_slice()
            .map_err(|_| PyValueError::new_err("vector must be contiguous"))?;
        self.codec.encode(values).map_err(py_error)
    }

    fn decode(&self, py: Python<'_>, code: &[u8]) -> PyResult<Py<PyArray1<f64>>> {
        let values = self.codec.decode(code).map_err(py_error)?;
        Ok(values.into_pyarray(py).unbind())
    }

    fn decode_f32(&self, py: Python<'_>, code: &[u8]) -> PyResult<Py<PyArray1<f32>>> {
        let values = self.codec.decode_f32(code).map_err(py_error)?;
        Ok(values.into_pyarray(py).unbind())
    }

    fn encode_batch(&self, vectors: PyReadonlyArray2<f64>) -> PyResult<Vec<Vec<u8>>> {
        let array = vectors.as_array();
        if array.shape()[1] != self.codec.dim {
            return Err(PyValueError::new_err(
                "batch width does not match the codec",
            ));
        }
        let values = array
            .as_slice()
            .ok_or_else(|| PyValueError::new_err("vectors must be contiguous"))?;
        values
            .chunks_exact(self.codec.dim)
            .map(|vector| self.codec.encode(vector).map_err(py_error))
            .collect()
    }

    fn decode_batch(&self, py: Python<'_>, codes: Vec<Vec<u8>>) -> PyResult<Py<PyArray2<f64>>> {
        if codes.is_empty() {
            return Ok(PyArray2::<f64>::zeros(py, [0, self.codec.dim], false).unbind());
        }
        let rows = codes
            .iter()
            .map(|code| self.codec.decode(code).map_err(py_error))
            .collect::<PyResult<Vec<_>>>()?;
        PyArray2::from_vec2(py, &rows)
            .map(|array| array.unbind())
            .map_err(|error| PyValueError::new_err(error.to_string()))
    }

    #[getter]
    fn code_nbytes(&self) -> usize {
        self.codec.code_nbytes()
    }
}

#[pymodule]
fn mycelium_core(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add("__version__", env!("CARGO_PKG_VERSION"))?;
    module.add_function(wrap_pyfunction!(crc32, module)?)?;
    module.add_function(wrap_pyfunction!(encode_d4, module)?)?;
    module.add_function(wrap_pyfunction!(decode_d4, module)?)?;
    module.add_function(wrap_pyfunction!(encode_e8, module)?)?;
    module.add_function(wrap_pyfunction!(decode_e8, module)?)?;
    module.add_function(wrap_pyfunction!(nearest_l2, module)?)?;
    module.add_function(wrap_pyfunction!(nearest_l2_f32, module)?)?;
    module.add_function(wrap_pyfunction!(nearest_l2_subset_f32, module)?)?;
    module.add_function(wrap_pyfunction!(read_snapshot_manifest, module)?)?;
    module.add_function(wrap_pyfunction!(read_snapshot_codes, module)?)?;
    module.add_function(wrap_pyfunction!(snapshot_code_nbytes, module)?)?;
    module.add_function(wrap_pyfunction!(write_portable_snapshot, module)?)?;
    module.add_function(wrap_pyfunction!(read_delta_records, module)?)?;
    module.add_function(wrap_pyfunction!(write_delta_records, module)?)?;
    module.add_class::<NativeD4>()?;
    module.add_class::<NativeE8Base>()?;
    module.add_class::<NativeE8>()?;
    Ok(())
}
