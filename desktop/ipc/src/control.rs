//! Control-file read/write and token handling for the agent's local IPC.
//!
//! The file lives at `<state_dir>/agent-ipc.json` and carries the ephemeral
//! listening port and a per-run random token. Only the same OS user can read it
//! (the state dir is user-scoped), and the token additionally prevents stray
//! local processes from driving the daemon.

use std::fs;
use std::path::Path;

use anyhow::{Context, Result};
use serde::{Deserialize, Serialize};

use crate::proto;

/// The discovery record an agent leaves for the desktop window.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct ControlFile {
    /// Listening port on 127.0.0.1.
    pub port: u16,
    /// Per-run random token the client must present first.
    pub token: String,
    /// Agent process id, for the window to detect a stale record.
    pub pid: u32,
}

/// Bind `127.0.0.1:0` on a tokio listener and return its bound address plus a
/// fresh random token. The caller then writes the control file and serves.
pub fn prepare(dir: &Path) -> Result<(u16, String)> {
    // Bind with the OS standard listener to learn the port before serving.
    let listener = std::net::TcpListener::bind(("127.0.0.1", 0))
        .with_context(|| "failed to bind localhost IPC socket")?;
    let port = listener
        .local_addr()
        .context("failed to read IPC socket address")?
        .port();

    fs::create_dir_all(dir).with_context(|| format!("failed to create {}", dir.display()))?;
    drop_listener(listener, port)
}

fn drop_listener(listener: std::net::TcpListener, port: u16) -> Result<(u16, String)> {
    // The listener exists only to reserve a free ephemeral port; we close it
    // immediately and re-bind in the async server. This is racy in principle
    // but the atomic control-file write makes the actual token authoritative.
    drop(listener);
    Ok((port, random_token()?))
}

/// Read the discovery record left by a running agent.
pub fn read_record(dir: &Path) -> Result<ControlFile> {
    let path = dir.join(proto::CONTROL_FILE);
    let bytes = fs::read(&path)
        .with_context(|| format!("cannot read IPC control file {}", path.display()))?;
    let record: ControlFile =
        serde_json::from_slice(&bytes).context("malformed IPC control file")?;
    Ok(record)
}

/// Persist `record` to the control file atomically (temp file + rename) so the
/// window never observes a half-written record.
pub fn write_record(dir: &Path, record: &ControlFile) -> Result<()> {
    let path = dir.join(proto::CONTROL_FILE);
    let tmp = dir.join(format!("{}.tmp", proto::CONTROL_FILE));
    let bytes = serde_json::to_vec_pretty(record).context("serialize control record")?;

    {
        let mut file = fs::File::create(&tmp)
            .with_context(|| format!("failed to create {}", tmp.display()))?;
        use std::io::Write;
        #[cfg(unix)]
        set_perms(&tmp);
        file.write_all(&bytes)
            .with_context(|| format!("failed to write {}", tmp.display()))?;
        file.flush().context("flush temp control file")?;
    }

    fs::rename(&tmp, &path).with_context(|| {
        format!(
            "failed to move {} into place ({} -> {})",
            proto::CONTROL_FILE,
            tmp.display(),
            path.display()
        )
    })?;
    Ok(())
}

#[cfg(unix)]
fn set_perms(path: &Path) {
    use std::os::unix::fs::PermissionsExt;
    let _ = fs::set_permissions(path, fs::Permissions::from_mode(0o600));
}

/// Best-effort cleanup of the control file on shutdown.
pub fn remove_record(dir: &Path) {
    let _ = fs::remove_file(dir.join(proto::CONTROL_FILE));
}

/// `n` cryptographically random bytes.
pub fn rand_bytes<const N: usize>() -> Result<[u8; N]> {
    let mut buf = [0u8; N];
    getrandom::getrandom(&mut buf).map_err(|e| anyhow::anyhow!("system RNG unavailable: {e:?}"))?;
    Ok(buf)
}

/// A hex-encoded 32-byte random token (64 hex chars).
fn random_token() -> Result<String> {
    let bytes = rand_bytes::<32>()?;
    Ok(hex(bytes.as_slice()))
}

fn hex(bytes: &[u8]) -> String {
    let mut s = String::with_capacity(bytes.len() * 2);
    for b in bytes {
        let _ = std::fmt::Write::write_fmt(&mut s, format_args!("{b:02x}"));
    }
    s
}

/// The state directory must already exist; this asserts invariant for callers.
pub fn ensure_dir(dir: &Path) -> Result<()> {
    fs::create_dir_all(dir).with_context(|| format!("failed to create {}", dir.display()))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn hex_encodes() {
        assert_eq!(hex(&[0x00, 0xab, 0xff]), "00abff");
        assert_eq!(hex(&[]), "");
    }

    #[test]
    fn random_draws_differ() {
        let a = rand_bytes::<32>().unwrap();
        let b = rand_bytes::<32>().unwrap();
        assert_ne!(a, b);
        assert!(a.iter().any(|b| *b != 0));
    }

    #[test]
    fn token_is_64_hex_chars() {
        let t = random_token().unwrap();
        assert_eq!(t.len(), 64);
        assert!(t.chars().all(|c| c.is_ascii_hexdigit()));
    }

    #[test]
    fn record_round_trip_and_removal() {
        let dir = temp_dir();
        ensure_dir(&dir).unwrap();
        let record = ControlFile {
            port: 40001,
            token: "abc".into(),
            pid: 42,
        };
        write_record(&dir, &record).unwrap();
        assert_eq!(read_record(&dir).unwrap(), record);
        remove_record(&dir);
        assert!(read_record(&dir).is_err());
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn binding_yields_a_port_and_token() {
        let dir = temp_dir();
        ensure_dir(&dir).unwrap();
        let (port, token) = prepare(&dir).unwrap();
        assert!(port > 0);
        assert_eq!(token.len(), 64);
        let _ = std::fs::remove_dir_all(&dir);
    }

    fn temp_dir() -> std::path::PathBuf {
        std::env::temp_dir().join(format!("synchro-ipc-test-{}", std::process::id()))
    }
}
