//! Structural validation and typed access for portable snapshot manifests.

use serde_json::Value;

use crate::error::{Error, Result};

pub struct ManifestView<'a> {
    value: &'a Value,
}

impl<'a> ManifestView<'a> {
    pub fn new(value: &'a Value) -> Self {
        Self { value }
    }

    pub fn value(&self) -> &'a Value {
        self.value
    }

    pub fn object(&self) -> Result<&'a serde_json::Map<String, Value>> {
        self.value
            .as_object()
            .ok_or_else(|| Error::new("manifest must be a JSON object"))
    }

    pub fn field(&self, name: &str) -> Result<&'a Value> {
        self.object()?
            .get(name)
            .ok_or_else(|| Error::new(format!("manifest is missing {name}")))
    }

    pub fn string(&self, name: &str) -> Result<&'a str> {
        self.field(name)?
            .as_str()
            .ok_or_else(|| Error::new(format!("manifest {name} must be a string")))
    }

    pub fn u64(&self, name: &str) -> Result<u64> {
        self.field(name)?
            .as_u64()
            .ok_or_else(|| Error::new(format!("manifest {name} must be an unsigned integer")))
    }

    pub fn usize(&self, name: &str) -> Result<usize> {
        usize::try_from(self.u64(name)?)
            .map_err(|_| Error::new(format!("manifest {name} does not fit in usize")))
    }

    pub fn f64_array(&self, name: &str, expected: usize) -> Result<Vec<f64>> {
        let values = self
            .field(name)?
            .as_array()
            .ok_or_else(|| Error::new(format!("manifest {name} must be an array")))?;
        if values.len() != expected {
            return Err(Error::new(format!(
                "manifest {name} has {} values, expected {expected}",
                values.len()
            )));
        }
        values
            .iter()
            .enumerate()
            .map(|(index, value)| {
                value
                    .as_f64()
                    .ok_or_else(|| Error::new(format!("manifest {name}[{index}] must be a number")))
            })
            .collect()
    }

    pub fn string_array(&self, name: &str) -> Result<Vec<String>> {
        let values = self
            .field(name)?
            .as_array()
            .ok_or_else(|| Error::new(format!("manifest {name} must be an array")))?;
        values
            .iter()
            .enumerate()
            .map(|(index, value)| {
                value
                    .as_str()
                    .map(str::to_owned)
                    .ok_or_else(|| Error::new(format!("manifest {name}[{index}] must be a string")))
            })
            .collect()
    }

    pub fn payloads(&self) -> Result<&'a [Value]> {
        self.field("payloads")?
            .as_array()
            .map(Vec::as_slice)
            .ok_or_else(|| Error::new("manifest payloads must be an array"))
    }

    pub fn validate(&self, codes_len: usize) -> Result<()> {
        if self.string("format")? != "mycelium-snapshot" {
            return Err(Error::new("manifest format is not mycelium-snapshot"));
        }
        if self.u64("version")? != 2 {
            return Err(Error::new("unsupported manifest version"));
        }
        if self.string("metric")? != "l2" {
            return Err(Error::new("unsupported metric"));
        }
        let dim = self.usize("dim")?;
        if dim == 0 {
            return Err(Error::new("dim must be positive"));
        }
        let count = self.usize("count")?;
        let keys = self.string_array("keys")?;
        let payloads = self.payloads()?;
        if keys.len() != count || payloads.len() != count {
            return Err(Error::new("manifest count does not match keys or payloads"));
        }
        let mut seen = std::collections::HashSet::with_capacity(keys.len());
        for key in &keys {
            if !seen.insert(key) {
                return Err(Error::new("manifest contains duplicate keys"));
            }
        }
        let code_nbytes = self.usize("code_nbytes")?;
        if code_nbytes == 0 {
            return Err(Error::new("code_nbytes must be positive"));
        }
        let expected = count
            .checked_mul(code_nbytes)
            .ok_or_else(|| Error::new("manifest count * code_nbytes overflows"))?;
        if expected != codes_len {
            return Err(Error::new(format!(
                "codes section is {codes_len} bytes, manifest expects {expected}"
            )));
        }
        match self.string("codec")? {
            "packed-d4"
            | "packed-e8"
            | "packed-residual-e8"
            | "packed-residual-e8-hp"
            | "packed-residual-e8-e8" => Ok(()),
            other => Err(Error::new(format!("unsupported codec: {other}"))),
        }
    }
}

pub fn ceil_div(value: usize, divisor: usize) -> usize {
    value.div_ceil(divisor)
}

pub fn checked_mask(bits: u64) -> Result<u64> {
    if !(2..=8).contains(&bits) {
        return Err(Error::new("bits must be between 2 and 8"));
    }
    Ok((1u64 << bits) - 1)
}
