//! Local IPC between the `synchro-agent` daemon and the `synchro-desktop` window.
//!
//! Transport is a **localhost TCP socket** on an ephemeral port with a per-run
//! random token. The agent (the server) writes its listening address into a
//! control file (`<state_dir>/agent-ipc.json`); the window (the client) reads
//! that file to discover the port and to learn the token. Clients must present
//! the token before the server accepts their connection, so unrelated local
//! processes and other OS users cannot drive the daemon.
//!
//! Messages are JSON objects, one per line (newline delimited), so both the
//! async (tokio) server and the blocking `std::net` client can frame them
//! trivially and there is no length-prefix bookkeeping to get wrong.

pub mod client;
pub mod control;
pub mod server;

use serde::{Deserialize, Serialize};

/// A single task the agent currently knows about (running or queued).
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct TaskInfo {
    pub id: String,
    pub argv: Vec<String>,
}

/// Live status snapshot the daemon publishes to subscribed windows.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Status {
    /// One of `connected`, `disconnected`, `stopped`, `unknown`.
    pub state: String,
    /// Human-readable detail line (kept free-form for the UI).
    pub detail: String,
    /// Server-issued device id once `hello_ok` has been received.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub device_id: Option<String>,
    /// Tasks the daemon is running or has queued.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub tasks: Vec<TaskInfo>,
    /// Epoch millis when this snapshot was produced.
    pub updated_at: u128,
}

impl Status {
    /// A sensible initial value before the agent has done anything useful.
    pub fn new() -> Self {
        Self {
            state: "unknown".to_string(),
            detail: "Агент запускается".to_string(),
            device_id: None,
            tasks: Vec::new(),
            updated_at: now_millis(),
        }
    }
}

impl Default for Status {
    fn default() -> Self {
        Self::new()
    }
}

/// Monotonic-ish wall-clock millis, used for `updated_at`.
pub fn now_millis() -> u128 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_millis())
        .unwrap_or(0)
}

/// The per-user state directory that both the agent and the window share.
///
/// On Windows this is `%LOCALAPPDATA%\Synchro`, on Linux `$XDG_RUNTIME_DIR/synchro`
/// (falling back to the system temp dir). It is the single well-known place the
/// control file is written to and read from.
pub fn state_dir() -> std::path::PathBuf {
    if let Some(dir) = std::env::var_os("LOCALAPPDATA") {
        return std::path::PathBuf::from(dir).join("Synchro");
    }
    if let Some(dir) = std::env::var_os("XDG_RUNTIME_DIR") {
        return std::path::PathBuf::from(dir).join("synchro");
    }
    std::env::temp_dir().join("synchro")
}

/// Protocol constants shared by server and client.
pub mod proto {
    /// Control file name inside `state_dir()`.
    pub const CONTROL_FILE: &str = "agent-ipc.json";
    /// Connect/write timeout used by the blocking client (millis).
    pub const CLIENT_TIMEOUT_MS: u64 = 500;
    /// Maximum size of a single framed message we accept (256 KiB).
    pub const MAX_FRAME: usize = 256 * 1024;

    // Frame "type" discriminators.
    pub const HELLO: &str = "hello";
    pub const SUBSCRIBE: &str = "subscribe";
    pub const STOP_ALL: &str = "stop_all";
    pub const STATUS: &str = "status";
    pub const ACK: &str = "ack";
}
