# T125: AArch64 NEON float32 distance kernel

Date: 2026-12-12. Scope: the native `float32` L2 scan added in T123.

## Change

`crates/mycelium-core/src/python.rs` adds a `neon` kernel for AArch64:

- four `f32` lanes per iteration;
- `vsubq_f32` plus `vmlaq_f32` for squared distance accumulation;
- a scalar tail for dimensions that are not a multiple of four;
- `l2_kernel()` selects NEON on `target_arch = "aarch64"`.

The x86_64 AVX2/FMA path and the non-AArch64 scalar fallback are unchanged.
AArch64 has NEON in the base architecture, so no runtime feature check is
needed.

## Evidence

- `cargo check --target aarch64-unknown-linux-gnu --features python`: clean.
- `cargo test --workspace`: pass.
- `cargo fmt --all -- --check`: pass.
- ARM CI run `49024576161` passed `native-python (ubuntu-24.04-arm)`, which
  runs `tests/test_native_bridge.py` with `MYCELIUM_NATIVE=on` and exercises
  the f32 full and subset scans. The same run passed every job, including the
  aarch64 native-wheel build.

## Limits

- This sandbox is x86_64; no aarch64 latency number was measured here. The
  ARM CI job proves the kernel builds and matches the Python reference, not a
  speedup.
- The 1M SIFT result remains the x86_64 T123 result.
