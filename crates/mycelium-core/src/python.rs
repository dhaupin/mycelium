//! Optional PyO3 binding. Build with `--features python`.

use std::cmp::Ordering;
use std::collections::BinaryHeap;

use numpy::ndarray::{Array1, Array2};
use numpy::{IntoPyArray, PyArray1, PyArray2, PyArrayMethods, PyReadonlyArray1, PyReadonlyArray2};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyBytes;
use rayon::prelude::*;
use serde_json::Value;

use crate::codec::{D4Codec, E8BaseCodec, E8Codec, E8E8Codec, E8HPCodec};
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
fn quantize_i8_f32(
    py: Python<'_>,
    matrix: PyReadonlyArray2<f32>,
) -> PyResult<(Py<PyArray2<i8>>, Py<PyArray1<f32>>)> {
    let rows = matrix.as_array();
    let data = rows
        .as_slice()
        .ok_or_else(|| PyValueError::new_err("matrix must be contiguous"))?;
    let count = rows.shape()[0];
    let dim = rows.shape()[1];
    let (quantized, scale) = py.detach(|| {
        let mut maxima = data
            .par_chunks(dim)
            .fold(
                || vec![0.0f32; dim],
                |mut acc, row| {
                    for (index, value) in row.iter().enumerate() {
                        acc[index] = acc[index].max(value.abs());
                    }
                    acc
                },
            )
            .reduce(
                || vec![0.0f32; dim],
                |mut left, right| {
                    for (index, value) in right.iter().enumerate() {
                        left[index] = left[index].max(*value);
                    }
                    left
                },
            );
        for value in &mut maxima {
            *value /= 127.0;
            if *value == 0.0 {
                *value = 1.0;
            }
        }
        let mut quantized = vec![0i8; count * dim];
        quantized
            .par_chunks_mut(dim)
            .enumerate()
            .for_each(|(row_index, output)| {
                let row = &data[row_index * dim..(row_index + 1) * dim];
                for (index, value) in row.iter().enumerate() {
                    output[index] = (value / maxima[index])
                        .round_ties_even()
                        .clamp(-127.0, 127.0) as i8;
                }
            });
        (quantized, maxima)
    });
    let quantized = Array2::from_shape_vec((count, dim), quantized)
        .map_err(|error| PyValueError::new_err(error.to_string()))?;
    let scale = Array1::from_vec(scale);
    Ok((
        quantized.into_pyarray(py).unbind(),
        scale.into_pyarray(py).unbind(),
    ))
}

#[pyfunction]
fn nearest_l2(
    py: Python<'_>,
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
    let result = py.detach(|| {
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
        (
            scored.iter().map(|(_, index)| *index).collect::<Vec<_>>(),
            scored
                .iter()
                .map(|(distance, _)| *distance)
                .collect::<Vec<_>>(),
        )
    });
    Ok(result)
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
    let mut sum0 = _mm256_setzero_ps();
    let mut sum1 = _mm256_setzero_ps();
    let mut sum2 = _mm256_setzero_ps();
    let mut sum3 = _mm256_setzero_ps();
    let mut offset = 0;
    while offset + 32 <= row.len() {
        let left0 = _mm256_loadu_ps(row.as_ptr().add(offset));
        let left1 = _mm256_loadu_ps(row.as_ptr().add(offset + 8));
        let left2 = _mm256_loadu_ps(row.as_ptr().add(offset + 16));
        let left3 = _mm256_loadu_ps(row.as_ptr().add(offset + 24));
        let right0 = _mm256_loadu_ps(query.as_ptr().add(offset));
        let right1 = _mm256_loadu_ps(query.as_ptr().add(offset + 8));
        let right2 = _mm256_loadu_ps(query.as_ptr().add(offset + 16));
        let right3 = _mm256_loadu_ps(query.as_ptr().add(offset + 24));
        let delta0 = _mm256_sub_ps(left0, right0);
        let delta1 = _mm256_sub_ps(left1, right1);
        let delta2 = _mm256_sub_ps(left2, right2);
        let delta3 = _mm256_sub_ps(left3, right3);
        sum0 = _mm256_fmadd_ps(delta0, delta0, sum0);
        sum1 = _mm256_fmadd_ps(delta1, delta1, sum1);
        sum2 = _mm256_fmadd_ps(delta2, delta2, sum2);
        sum3 = _mm256_fmadd_ps(delta3, delta3, sum3);
        offset += 32;
    }
    let mut sum = _mm256_add_ps(_mm256_add_ps(sum0, sum1), _mm256_add_ps(sum2, sum3));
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
    let mut sum0 = vdupq_n_f32(0.0);
    let mut sum1 = vdupq_n_f32(0.0);
    let mut sum2 = vdupq_n_f32(0.0);
    let mut sum3 = vdupq_n_f32(0.0);
    let mut offset = 0;
    while offset + 16 <= row.len() {
        let left0 = vld1q_f32(row.as_ptr().add(offset));
        let left1 = vld1q_f32(row.as_ptr().add(offset + 4));
        let left2 = vld1q_f32(row.as_ptr().add(offset + 8));
        let left3 = vld1q_f32(row.as_ptr().add(offset + 12));
        let right0 = vld1q_f32(query.as_ptr().add(offset));
        let right1 = vld1q_f32(query.as_ptr().add(offset + 4));
        let right2 = vld1q_f32(query.as_ptr().add(offset + 8));
        let right3 = vld1q_f32(query.as_ptr().add(offset + 12));
        let delta0 = vsubq_f32(left0, right0);
        let delta1 = vsubq_f32(left1, right1);
        let delta2 = vsubq_f32(left2, right2);
        let delta3 = vsubq_f32(left3, right3);
        sum0 = vmlaq_f32(sum0, delta0, delta0);
        sum1 = vmlaq_f32(sum1, delta1, delta1);
        sum2 = vmlaq_f32(sum2, delta2, delta2);
        sum3 = vmlaq_f32(sum3, delta3, delta3);
        offset += 16;
    }
    let mut sum = vaddq_f32(vaddq_f32(sum0, sum1), vaddq_f32(sum2, sum3));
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
    py: Python<'_>,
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
    let result = py.detach(|| {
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
        (
            scored.iter().map(|(_, index)| *index).collect::<Vec<_>>(),
            scored
                .iter()
                .map(|(distance, _)| *distance)
                .collect::<Vec<_>>(),
        )
    });
    Ok(result)
}

#[cfg(target_arch = "x86_64")]
#[target_feature(enable = "avx2,fma")]
unsafe fn l2_i8_avx2(row: &[i8], scales: &[f32], query: &[f32]) -> f32 {
    use std::arch::x86_64::*;
    let mut sum0 = _mm256_setzero_ps();
    let mut sum1 = _mm256_setzero_ps();
    let mut sum2 = _mm256_setzero_ps();
    let mut sum3 = _mm256_setzero_ps();
    let mut offset = 0;
    while offset + 32 <= row.len() {
        let r0 = _mm256_cvtepi8_epi32(_mm_loadl_epi64(row.as_ptr().add(offset) as *const __m128i));
        let r1 = _mm256_cvtepi8_epi32(_mm_loadl_epi64(
            row.as_ptr().add(offset + 8) as *const __m128i
        ));
        let r2 = _mm256_cvtepi8_epi32(_mm_loadl_epi64(
            row.as_ptr().add(offset + 16) as *const __m128i
        ));
        let r3 = _mm256_cvtepi8_epi32(_mm_loadl_epi64(
            row.as_ptr().add(offset + 24) as *const __m128i
        ));
        let s0 = _mm256_loadu_ps(scales.as_ptr().add(offset));
        let s1 = _mm256_loadu_ps(scales.as_ptr().add(offset + 8));
        let s2 = _mm256_loadu_ps(scales.as_ptr().add(offset + 16));
        let s3 = _mm256_loadu_ps(scales.as_ptr().add(offset + 24));
        let q0 = _mm256_loadu_ps(query.as_ptr().add(offset));
        let q1 = _mm256_loadu_ps(query.as_ptr().add(offset + 8));
        let q2 = _mm256_loadu_ps(query.as_ptr().add(offset + 16));
        let q3 = _mm256_loadu_ps(query.as_ptr().add(offset + 24));
        let d0 = _mm256_sub_ps(_mm256_mul_ps(_mm256_cvtepi32_ps(r0), s0), q0);
        let d1 = _mm256_sub_ps(_mm256_mul_ps(_mm256_cvtepi32_ps(r1), s1), q1);
        let d2 = _mm256_sub_ps(_mm256_mul_ps(_mm256_cvtepi32_ps(r2), s2), q2);
        let d3 = _mm256_sub_ps(_mm256_mul_ps(_mm256_cvtepi32_ps(r3), s3), q3);
        sum0 = _mm256_fmadd_ps(d0, d0, sum0);
        sum1 = _mm256_fmadd_ps(d1, d1, sum1);
        sum2 = _mm256_fmadd_ps(d2, d2, sum2);
        sum3 = _mm256_fmadd_ps(d3, d3, sum3);
        offset += 32;
    }
    let mut sum = _mm256_add_ps(_mm256_add_ps(sum0, sum1), _mm256_add_ps(sum2, sum3));
    while offset + 8 <= row.len() {
        let r = _mm256_cvtepi8_epi32(_mm_loadl_epi64(row.as_ptr().add(offset) as *const __m128i));
        let s = _mm256_loadu_ps(scales.as_ptr().add(offset));
        let q = _mm256_loadu_ps(query.as_ptr().add(offset));
        let d = _mm256_sub_ps(_mm256_mul_ps(_mm256_cvtepi32_ps(r), s), q);
        sum = _mm256_fmadd_ps(d, d, sum);
        offset += 8;
    }
    let mut lanes = [0.0f32; 8];
    _mm256_storeu_ps(lanes.as_mut_ptr(), sum);
    let mut total = lanes.iter().sum::<f32>();
    while offset < row.len() {
        let d = row[offset] as f32 * scales[offset] - query[offset];
        total += d * d;
        offset += 1;
    }
    total
}

fn l2_i8_kernel() -> L2I8Kernel {
    #[cfg(target_arch = "x86_64")]
    {
        if std::is_x86_feature_detected!("avx2") && std::is_x86_feature_detected!("fma") {
            return |row, scales, query| unsafe { l2_i8_avx2(row, scales, query) };
        }
    }
    l2_i8_scalar
}

fn l2_i8_scalar(row: &[i8], scales: &[f32], query: &[f32]) -> f32 {
    let mut total = 0.0f32;
    for offset in 0..row.len() {
        let d = row[offset] as f32 * scales[offset] - query[offset];
        total += d * d;
    }
    total
}

type L2I8Kernel = fn(&[i8], &[f32], &[f32]) -> f32;

#[pyfunction]
fn nearest_l2_subset_i8_f32(
    py: Python<'_>,
    matrix: PyReadonlyArray2<i8>,
    scales: PyReadonlyArray1<f32>,
    ids: PyReadonlyArray1<i64>,
    query: PyReadonlyArray1<f32>,
    k: usize,
) -> PyResult<(Vec<usize>, Vec<f64>)> {
    let rows = matrix.as_array();
    let query = query
        .as_slice()
        .map_err(|_| PyValueError::new_err("query must be contiguous"))?;
    let scales = scales
        .as_slice()
        .map_err(|_| PyValueError::new_err("scales must be contiguous"))?;
    if rows.shape()[1] != query.len() || rows.shape()[1] != scales.len() {
        return Err(PyValueError::new_err(
            "query/scales width does not match the matrix",
        ));
    }
    let ids = ids
        .as_slice()
        .map_err(|_| PyValueError::new_err("ids must be contiguous"))?;
    let data = rows
        .as_slice()
        .ok_or_else(|| PyValueError::new_err("matrix must be contiguous"))?;
    if ids
        .iter()
        .any(|id| *id < 0 || *id as usize >= rows.shape()[0])
    {
        return Err(PyValueError::new_err("id is outside the matrix"));
    }
    let dim = query.len();
    let limit = k.min(ids.len());
    let kernel = l2_i8_kernel();
    let result = py.detach(|| {
        let mut scored: Vec<(f64, usize)> = ids
            .par_iter()
            .enumerate()
            .map(|(position, id)| {
                let start = *id as usize * dim;
                let row = &data[start..start + dim];
                (kernel(row, scales, query) as f64, position)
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
        (
            scored
                .iter()
                .map(|(_, position)| *position)
                .collect::<Vec<_>>(),
            scored
                .iter()
                .map(|(distance, _)| *distance)
                .collect::<Vec<_>>(),
        )
    });
    Ok(result)
}

#[pyfunction]
fn nearest_l2_subset_f32(
    py: Python<'_>,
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
    if ids
        .iter()
        .any(|id| *id < 0 || *id as usize >= rows.shape()[0])
    {
        return Err(PyValueError::new_err("id is outside the matrix"));
    }
    let dim = query.len();
    let limit = k.min(ids.len());
    let kernel = l2_kernel();
    let result = py.detach(|| {
        let mut scored: Vec<(f64, usize)> = ids
            .par_iter()
            .enumerate()
            .map(|(position, id)| {
                let start = *id as usize * dim;
                let row = &data[start..start + dim];
                (kernel(row, query) as f64, position)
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
        (
            scored
                .iter()
                .map(|(_, position)| *position)
                .collect::<Vec<_>>(),
            scored
                .iter()
                .map(|(distance, _)| *distance)
                .collect::<Vec<_>>(),
        )
    });
    Ok(result)
}

#[derive(Clone, Copy)]
struct ScoredRow {
    distance: f64,
    position: usize,
}

impl Ord for ScoredRow {
    fn cmp(&self, other: &Self) -> Ordering {
        self.distance
            .partial_cmp(&other.distance)
            .unwrap_or(Ordering::Equal)
            .then(self.position.cmp(&other.position))
    }
}

impl PartialOrd for ScoredRow {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

impl PartialEq for ScoredRow {
    fn eq(&self, other: &Self) -> bool {
        self.cmp(other) == Ordering::Equal
    }
}

impl Eq for ScoredRow {}

fn keep_scored(heap: &mut BinaryHeap<ScoredRow>, limit: usize, item: ScoredRow) {
    if heap.len() < limit {
        heap.push(item);
    } else if heap.peek().is_some_and(|worst| item < *worst) {
        heap.pop();
        heap.push(item);
    }
}

fn heap_to_result(heap: BinaryHeap<ScoredRow>) -> (Vec<usize>, Vec<f64>) {
    let sorted = heap.into_sorted_vec();
    (
        sorted.iter().map(|item| item.position).collect(),
        sorted.iter().map(|item| item.distance).collect(),
    )
}

#[pyfunction]
fn nearest_l2_subset_batch_f32(
    py: Python<'_>,
    matrix: PyReadonlyArray2<f32>,
    ids: PyReadonlyArray1<i64>,
    queries: PyReadonlyArray2<f32>,
    k: usize,
) -> PyResult<Vec<(Vec<usize>, Vec<f64>)>> {
    let rows = matrix.as_array();
    let query_rows = queries.as_array();
    if rows.shape()[1] != query_rows.shape()[1] {
        return Err(PyValueError::new_err(
            "query width does not match the matrix",
        ));
    }
    let ids = ids
        .as_slice()
        .map_err(|_| PyValueError::new_err("ids must be contiguous"))?;
    if ids
        .iter()
        .any(|id| *id < 0 || *id as usize >= rows.shape()[0])
    {
        return Err(PyValueError::new_err("id is outside the matrix"));
    }
    let data = rows
        .as_slice()
        .ok_or_else(|| PyValueError::new_err("matrix must be contiguous"))?;
    let query_data = query_rows
        .as_slice()
        .ok_or_else(|| PyValueError::new_err("queries must be contiguous"))?;
    let query_count = query_rows.shape()[0];
    if query_count == 0 || ids.is_empty() || k == 0 {
        return Ok(vec![(Vec::new(), Vec::new()); query_count]);
    }
    let dim = query_rows.shape()[1];
    let limit = k.min(ids.len());
    let kernel = l2_kernel();
    let result: Vec<(Vec<usize>, Vec<f64>)> = py.detach(|| {
        let queries: Vec<&[f32]> = query_data.chunks_exact(dim).collect();
        let threads = std::thread::available_parallelism()
            .map(|value| value.get())
            .unwrap_or(1);
        let chunk_size = ids.len().div_ceil(threads * 4).max(512);
        let chunk_tops: Vec<Vec<BinaryHeap<ScoredRow>>> = ids
            .par_chunks(chunk_size)
            .enumerate()
            .map(|(chunk_index, chunk)| {
                let mut tops: Vec<BinaryHeap<ScoredRow>> = (0..query_count)
                    .map(|_| BinaryHeap::with_capacity(limit.min(1024)))
                    .collect();
                for (offset, id) in chunk.iter().enumerate() {
                    let position = chunk_index * chunk_size + offset;
                    let start = *id as usize * dim;
                    let row = &data[start..start + dim];
                    for (query_index, query) in queries.iter().enumerate() {
                        let distance = kernel(row, query) as f64;
                        keep_scored(
                            &mut tops[query_index],
                            limit,
                            ScoredRow { distance, position },
                        );
                    }
                }
                tops
            })
            .collect();
        let mut merged: Vec<BinaryHeap<ScoredRow>> = (0..query_count)
            .map(|_| BinaryHeap::with_capacity(limit.min(1024)))
            .collect();
        for chunk_top in chunk_tops {
            for (query_index, heap) in chunk_top.into_iter().enumerate() {
                for item in heap {
                    keep_scored(&mut merged[query_index], limit, item);
                }
            }
        }
        merged.into_iter().map(heap_to_result).collect()
    });
    Ok(result)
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

fn wal_rows<'a>(
    keys: &'a [Vec<u8>],
    payloads: &'a [Option<Vec<u8>>],
    matrix: &'a numpy::ndarray::ArrayView2<'a, f32>,
) -> PyResult<Vec<crate::wal::Row<'a>>> {
    if keys.len() != payloads.len() || keys.len() != matrix.nrows() {
        return Err(PyValueError::new_err(
            "encode_wal_put_many: keys, payloads and vectors must be the same length",
        ));
    }
    let data = matrix
        .as_slice()
        .ok_or_else(|| PyValueError::new_err("encode_wal_put_many: vectors must be C-contiguous"))?;
    let dim = matrix.ncols();
    Ok(keys
        .iter()
        .zip(payloads.iter())
        .enumerate()
        .map(|(index, (key, payload))| crate::wal::Row {
            key: key.as_slice(),
            payload: payload.as_deref(),
            vector: &data[index * dim..(index + 1) * dim],
        })
        .collect())
}

#[pyfunction]
#[pyo3(signature = (keys, payloads, vectors, version = 2))]
fn encode_wal_put_many(
    keys: Vec<Vec<u8>>,
    payloads: Vec<Option<Vec<u8>>>,
    vectors: PyReadonlyArray2<'_, f32>,
    version: u8,
) -> PyResult<Vec<u8>> {
    let matrix = vectors.as_array();
    let rows = wal_rows(&keys, &payloads, &matrix)?;
    crate::wal::encode_put_many(&rows, version).map_err(py_error)
}

#[pyfunction]
#[pyo3(signature = (keys, payload_blob, vectors, version = 2))]
fn encode_wal_put_many_json(
    keys: Vec<Vec<u8>>,
    payload_blob: &[u8],
    vectors: PyReadonlyArray2<'_, f32>,
    version: u8,
) -> PyResult<Vec<u8>> {
    let matrix = vectors.as_array();
    let data = matrix.as_slice().ok_or_else(|| {
        PyValueError::new_err("encode_wal_put_many_json: vectors must be C-contiguous")
    })?;
    let borrowed: Vec<&[u8]> = keys.iter().map(|key| key.as_slice()).collect();
    crate::wal::encode_put_many_json(&borrowed, payload_blob, data, matrix.ncols(), version)
        .map_err(py_error)
}

#[pyfunction]
#[pyo3(signature = (key, payload, vector, version = 2))]
fn encode_wal_put(
    key: &[u8],
    payload: Option<&[u8]>,
    vector: PyReadonlyArray1<'_, f32>,
    version: u8,
) -> PyResult<Vec<u8>> {
    let values = vector.as_slice()?;
    crate::wal::encode_put(key, payload, values, version).map_err(py_error)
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

    fn decode_batch<'py>(
        &self,
        py: Python<'py>,
        codes: Vec<Bound<'py, PyBytes>>,
    ) -> PyResult<Py<PyArray2<f64>>> {
        let rows = codes.len();
        let dim = self.codec.dim;
        let array = PyArray2::<f64>::zeros(py, [rows, dim], false);
        if rows == 0 {
            return Ok(array.unbind());
        }
        let output = unsafe { array.as_slice_mut() }
            .map_err(|error| PyValueError::new_err(error.to_string()))?;
        for (row, code) in codes.iter().enumerate() {
            let start = row * dim;
            self.codec
                .decode_into(code.as_bytes(), &mut output[start..start + dim])
                .map_err(py_error)?;
        }
        Ok(array.unbind())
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

    fn decode_batch<'py>(
        &self,
        py: Python<'py>,
        codes: Vec<Bound<'py, PyBytes>>,
    ) -> PyResult<Py<PyArray2<f64>>> {
        let rows = codes.len();
        let dim = self.codec.dim;
        let array = PyArray2::<f64>::zeros(py, [rows, dim], false);
        if rows == 0 {
            return Ok(array.unbind());
        }
        let output = unsafe { array.as_slice_mut() }
            .map_err(|error| PyValueError::new_err(error.to_string()))?;
        for (row, code) in codes.iter().enumerate() {
            let start = row * dim;
            self.codec
                .decode_into(code.as_bytes(), &mut output[start..start + dim])
                .map_err(py_error)?;
        }
        Ok(array.unbind())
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

    fn decode_batch<'py>(
        &self,
        py: Python<'py>,
        codes: Vec<Bound<'py, PyBytes>>,
    ) -> PyResult<Py<PyArray2<f64>>> {
        let rows = codes.len();
        let dim = self.codec.dim;
        let array = PyArray2::<f64>::zeros(py, [rows, dim], false);
        if rows == 0 {
            return Ok(array.unbind());
        }
        let output = unsafe { array.as_slice_mut() }
            .map_err(|error| PyValueError::new_err(error.to_string()))?;
        for (row, code) in codes.iter().enumerate() {
            let start = row * dim;
            self.codec
                .decode_into(code.as_bytes(), &mut output[start..start + dim])
                .map_err(py_error)?;
        }
        Ok(array.unbind())
    }

    #[getter]
    fn code_nbytes(&self) -> usize {
        self.codec.code_nbytes()
    }
}

macro_rules! native_e8_high {
    ($name:ident, $codec:ty) => {
        #[pyclass]
        pub struct $name {
            codec: $codec,
        }

        #[pymethods]
        impl $name {
            #[new]
            fn new(manifest_json: &str) -> PyResult<Self> {
                let manifest = parse_manifest(manifest_json)?;
                Ok(Self {
                    codec: <$codec>::from_manifest(&manifest).map_err(py_error)?,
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
                if array.shape()[1] != self.codec.dim() {
                    return Err(PyValueError::new_err(
                        "batch width does not match the codec",
                    ));
                }
                let values = array
                    .as_slice()
                    .ok_or_else(|| PyValueError::new_err("vectors must be contiguous"))?;
                self.codec.encode_batch(values).map_err(py_error)
            }

            fn decode_batch<'py>(
                &self,
                py: Python<'py>,
                codes: Vec<Bound<'py, PyBytes>>,
            ) -> PyResult<Py<PyArray2<f64>>> {
                let rows = codes.len();
                let dim = self.codec.dim();
                let array = PyArray2::<f64>::zeros(py, [rows, dim], false);
                if rows == 0 {
                    return Ok(array.unbind());
                }
                let output = unsafe { array.as_slice_mut() }
                    .map_err(|error| PyValueError::new_err(error.to_string()))?;
                for (row, code) in codes.iter().enumerate() {
                    let start = row * dim;
                    self.codec
                        .decode_into(code.as_bytes(), &mut output[start..start + dim])
                        .map_err(py_error)?;
                }
                Ok(array.unbind())
            }

            #[getter]
            fn code_nbytes(&self) -> usize {
                self.codec.code_nbytes()
            }
        }
    };
}

native_e8_high!(NativeE8HP, E8HPCodec);
native_e8_high!(NativeE8E8, E8E8Codec);

#[pymodule]
fn mycelium_core(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add("__version__", env!("CARGO_PKG_VERSION"))?;
    module.add_function(wrap_pyfunction!(crc32, module)?)?;
    module.add_function(wrap_pyfunction!(encode_d4, module)?)?;
    module.add_function(wrap_pyfunction!(decode_d4, module)?)?;
    module.add_function(wrap_pyfunction!(encode_e8, module)?)?;
    module.add_function(wrap_pyfunction!(decode_e8, module)?)?;
    module.add_function(wrap_pyfunction!(quantize_i8_f32, module)?)?;
    module.add_function(wrap_pyfunction!(nearest_l2, module)?)?;
    module.add_function(wrap_pyfunction!(nearest_l2_f32, module)?)?;
    module.add_function(wrap_pyfunction!(nearest_l2_subset_f32, module)?)?;
    module.add_function(wrap_pyfunction!(nearest_l2_subset_batch_f32, module)?)?;
    module.add_function(wrap_pyfunction!(nearest_l2_subset_i8_f32, module)?)?;
    module.add_function(wrap_pyfunction!(read_snapshot_manifest, module)?)?;
    module.add_function(wrap_pyfunction!(read_snapshot_codes, module)?)?;
    module.add_function(wrap_pyfunction!(snapshot_code_nbytes, module)?)?;
    module.add_function(wrap_pyfunction!(write_portable_snapshot, module)?)?;
    module.add_function(wrap_pyfunction!(read_delta_records, module)?)?;
    module.add_function(wrap_pyfunction!(write_delta_records, module)?)?;
    module.add_function(wrap_pyfunction!(encode_wal_put, module)?)?;
    module.add_function(wrap_pyfunction!(encode_wal_put_many, module)?)?;
    module.add_function(wrap_pyfunction!(encode_wal_put_many_json, module)?)?;
    module.add_class::<NativeD4>()?;
    module.add_class::<NativeE8Base>()?;
    module.add_class::<NativeE8>()?;
    module.add_class::<NativeE8HP>()?;
    module.add_class::<NativeE8E8>()?;
    Ok(())
}
