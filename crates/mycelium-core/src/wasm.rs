//! Optional wasm-bindgen binding. Build with `--features wasm` and the
//! `wasm32-unknown-unknown` target.

use wasm_bindgen::prelude::*;

use crate::codec::{D4Codec, E8BaseCodec, E8Codec, E8E8Codec, E8HPCodec};
#[cfg(feature = "format")]
use crate::delta::read_delta;
use crate::error::Error;
#[cfg(feature = "format")]
use crate::format::read_snapshot;

fn js_error(error: Error) -> JsValue {
    JsValue::from_str(&error.to_string())
}

fn manifest(text: &str) -> Result<serde_json::Value, JsValue> {
    serde_json::from_str(text).map_err(|error| JsValue::from_str(&error.to_string()))
}

#[wasm_bindgen]
pub fn crc32(data: &[u8]) -> u32 {
    crate::crc32::crc32(data)
}

#[wasm_bindgen]
pub fn encode_d4(manifest_json: &str, vector: &[f64]) -> Result<Vec<u8>, JsValue> {
    D4Codec::from_manifest(&manifest(manifest_json)?)
        .and_then(|codec| codec.encode(vector))
        .map_err(js_error)
}

#[wasm_bindgen]
pub fn decode_d4(manifest_json: &str, code: &[u8]) -> Result<Vec<f64>, JsValue> {
    D4Codec::from_manifest(&manifest(manifest_json)?)
        .and_then(|codec| codec.decode(code))
        .map_err(js_error)
}

#[wasm_bindgen]
pub fn encode_e8(manifest_json: &str, vector: &[f64]) -> Result<Vec<u8>, JsValue> {
    E8Codec::from_manifest(&manifest(manifest_json)?)
        .and_then(|codec| codec.encode(vector))
        .map_err(js_error)
}

#[wasm_bindgen]
pub fn decode_e8(manifest_json: &str, code: &[u8]) -> Result<Vec<f64>, JsValue> {
    E8Codec::from_manifest(&manifest(manifest_json)?)
        .and_then(|codec| codec.decode(code))
        .map_err(js_error)
}

#[wasm_bindgen]
pub fn encode_e8_base(manifest_json: &str, vector: &[f64]) -> Result<Vec<u8>, JsValue> {
    E8BaseCodec::from_manifest(&manifest(manifest_json)?)
        .and_then(|codec| codec.encode(vector))
        .map_err(js_error)
}

#[wasm_bindgen]
pub fn decode_e8_base(manifest_json: &str, code: &[u8]) -> Result<Vec<f64>, JsValue> {
    E8BaseCodec::from_manifest(&manifest(manifest_json)?)
        .and_then(|codec| codec.decode(code))
        .map_err(js_error)
}

macro_rules! wasm_e8_high_functions {
    ($encode:ident, $decode:ident, $codec:ty) => {
        #[wasm_bindgen]
        pub fn $encode(manifest_json: &str, vector: &[f64]) -> Result<Vec<u8>, JsValue> {
            <$codec>::from_manifest(&manifest(manifest_json)?)
                .and_then(|codec| codec.encode(vector))
                .map_err(js_error)
        }

        #[wasm_bindgen]
        pub fn $decode(manifest_json: &str, code: &[u8]) -> Result<Vec<f64>, JsValue> {
            <$codec>::from_manifest(&manifest(manifest_json)?)
                .and_then(|codec| codec.decode(code))
                .map_err(js_error)
        }
    };
}

wasm_e8_high_functions!(encode_e8_hp, decode_e8_hp, E8HPCodec);
wasm_e8_high_functions!(encode_e8_e8, decode_e8_e8, E8E8Codec);

#[cfg(feature = "format")]
#[wasm_bindgen]
pub fn snapshot_code_nbytes(data: &[u8]) -> Result<usize, JsValue> {
    read_snapshot(data)
        .and_then(|snapshot| snapshot.codec().map(|codec| codec.code_nbytes()))
        .map_err(js_error)
}

#[cfg(feature = "format")]
#[wasm_bindgen]
pub fn delta_record_count(data: &[u8]) -> Result<usize, JsValue> {
    read_delta(data)
        .map(|journal| journal.records.len())
        .map_err(js_error)
}

#[wasm_bindgen]
pub struct WasmD4 {
    codec: D4Codec,
}

#[wasm_bindgen]
impl WasmD4 {
    #[wasm_bindgen(constructor)]
    pub fn new(manifest_json: &str) -> Result<WasmD4, JsValue> {
        Ok(Self {
            codec: D4Codec::from_manifest(&manifest(manifest_json)?).map_err(js_error)?,
        })
    }

    pub fn encode(&self, vector: &[f64]) -> Result<Vec<u8>, JsValue> {
        self.codec.encode(vector).map_err(js_error)
    }

    pub fn decode(&self, code: &[u8]) -> Result<Vec<f64>, JsValue> {
        self.codec.decode(code).map_err(js_error)
    }

    #[wasm_bindgen(getter)]
    pub fn code_nbytes(&self) -> usize {
        self.codec.code_nbytes()
    }
}

#[wasm_bindgen]
pub struct WasmE8 {
    codec: E8Codec,
}

#[wasm_bindgen]
impl WasmE8 {
    #[wasm_bindgen(constructor)]
    pub fn new(manifest_json: &str) -> Result<WasmE8, JsValue> {
        Ok(Self {
            codec: E8Codec::from_manifest(&manifest(manifest_json)?).map_err(js_error)?,
        })
    }

    pub fn encode(&self, vector: &[f64]) -> Result<Vec<u8>, JsValue> {
        self.codec.encode(vector).map_err(js_error)
    }

    pub fn decode(&self, code: &[u8]) -> Result<Vec<f64>, JsValue> {
        self.codec.decode(code).map_err(js_error)
    }

    pub fn decode_f32(&self, code: &[u8]) -> Result<Vec<f32>, JsValue> {
        self.codec.decode_f32(code).map_err(js_error)
    }

    #[wasm_bindgen(getter)]
    pub fn code_nbytes(&self) -> usize {
        self.codec.code_nbytes()
    }
}

macro_rules! wasm_e8_high_struct {
    ($name:ident, $codec:ty) => {
        #[wasm_bindgen]
        pub struct $name {
            codec: $codec,
        }

        #[wasm_bindgen]
        impl $name {
            #[wasm_bindgen(constructor)]
            pub fn new(manifest_json: &str) -> Result<Self, JsValue> {
                Ok(Self {
                    codec: <$codec>::from_manifest(&manifest(manifest_json)?).map_err(js_error)?,
                })
            }

            pub fn encode(&self, vector: &[f64]) -> Result<Vec<u8>, JsValue> {
                self.codec.encode(vector).map_err(js_error)
            }

            pub fn decode(&self, code: &[u8]) -> Result<Vec<f64>, JsValue> {
                self.codec.decode(code).map_err(js_error)
            }

            pub fn decode_f32(&self, code: &[u8]) -> Result<Vec<f32>, JsValue> {
                self.codec.decode_f32(code).map_err(js_error)
            }

            #[wasm_bindgen(getter)]
            pub fn code_nbytes(&self) -> usize {
                self.codec.code_nbytes()
            }
        }
    };
}

wasm_e8_high_struct!(WasmE8HP, E8HPCodec);
wasm_e8_high_struct!(WasmE8E8, E8E8Codec);

#[wasm_bindgen]
pub struct WasmE8Base {
    codec: E8BaseCodec,
}

#[wasm_bindgen]
impl WasmE8Base {
    #[wasm_bindgen(constructor)]
    pub fn new(manifest_json: &str) -> Result<WasmE8Base, JsValue> {
        Ok(Self {
            codec: E8BaseCodec::from_manifest(&manifest(manifest_json)?).map_err(js_error)?,
        })
    }

    pub fn encode(&self, vector: &[f64]) -> Result<Vec<u8>, JsValue> {
        self.codec.encode(vector).map_err(js_error)
    }

    pub fn decode(&self, code: &[u8]) -> Result<Vec<f64>, JsValue> {
        self.codec.decode(code).map_err(js_error)
    }

    #[wasm_bindgen(getter)]
    pub fn code_nbytes(&self) -> usize {
        self.codec.code_nbytes()
    }
}
