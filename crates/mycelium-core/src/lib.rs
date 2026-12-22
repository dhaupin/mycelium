//! Byte-level core for Mycelium's D4/E8 codecs and portable formats.
//!
//! The crate deliberately owns bytes, not files. It has no filesystem,
//! network, or platform assumptions and builds for native and
//! `wasm32-unknown-unknown`.

pub mod bits;
pub mod codec;
pub mod crc32;
#[cfg(feature = "format")]
pub mod delta;
pub mod error;
#[cfg(feature = "format")]
pub mod format;
pub mod manifest;
pub mod wal;

pub use codec::{D4Codec, E8BaseCodec, E8Codec, E8E8Codec, E8HPCodec};
pub use error::{Error, Result};
#[cfg(feature = "format")]
pub use format::{read_snapshot, write_snapshot, Snapshot};

#[cfg(feature = "python")]
mod python;
#[cfg(feature = "wasm")]
mod wasm;
