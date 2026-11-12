---
name: Synchro Rust
description: Write idiomatic Rust for the Synchro desktop agent (desktop/) that reads naturally, not like translated Python. Reference: BeautifulRust + clippy config.
---

# Synchro Rust

Use when editing the Rust codebase under `desktop/` (agent, mcp, desktop shell).
The goal: Rust that is idiomatic — compiles, but reads like Rust, not like
translated Python. Style references: `BeautifulRust` (Morgan Linton) and its
clippy lint configuration.

## Rules

1. Run checks from `desktop/`:
   - `cargo fmt --check`
   - `cargo clippy --all-targets -- -D warnings`
   - `cargo test`
   - `cargo build --release`
2. Match the crate conventions already used in `desktop/` (thiserror/anyhow,
   `tokio` where async, `tracing` over `println!`).
3. Write idiomatic Rust instead of Python-like transliteration:
   - use `enum` + `match` for state/command kinds, not string flags;
   - prefer small `struct`s and `impl`, avoid long deep-nested function bodies;
   - use `Option`/`Result` and the `?` operator, don't mimic "early return None";
   - prefer iterators (`into_iter().map(...).collect()`) over manual loops;
   - name errors via `thiserror` and convert boundary errors explicitly.
4. Respect the existing isolation model: allowlists, `SYNCHRO_MCP_ROOT` sandbox,
   subprocess timeouts, no secrets in logs.
5. Do not add Python into the desktop crates; C is allowed only through FFI where
   no mature Rust crate exists (per `docs/design/step-3-design.md`).
6. Report files changed, commands with exit codes, and any deviation from crate style.