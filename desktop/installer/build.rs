//! Build script for `synchro-installer`.
//!
//! When the packaging script sets `SYNCHRO_BUNDLE_DIR` to an absolute path, we
//! emit `--cfg synchro_bundle` so `main.rs` embeds the release binaries with
//! `include_bytes!`, yielding a fully self-contained single `.exe`. Without it
//! (a plain workspace `cargo build`), the installer falls back to copying the
//! three sibling `.exe`s from its own directory — kept so the workspace always
//! builds and the binary still works straight out of `target/release`.

fn main() {
    // Register the custom cfg so `-D warnings` (unexpected_cfgs) stays green.
    println!("cargo:rustc-check-cfg=cfg(synchro_bundle)");
    println!("cargo:rerun-if-env-changed=SYNCHRO_BUNDLE_DIR");
    if let Some(dir) = std::env::var_os("SYNCHRO_BUNDLE_DIR") {
        if !dir.is_empty() {
            println!("cargo:rustc-cfg=synchro_bundle");
        }
    }
}
