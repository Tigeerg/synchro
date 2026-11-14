//! Synchro desktop agent (Step 3, Э2).
//!
//! Connects to the Synchro server over an outbound WebSocket and executes
//! `run` tasks safely: commands are validated against an allowlist, confined
//! to a root working directory, run without a shell, under a time limit and
//! with output truncation. Reconnects with exponential backoff.
//!
//! The agent also runs a **local IPC server** (`synchro-ipc`) so the desktop
//! window can subscribe to live status and trigger "стоп-кран". Status is a
//! single `tokio::sync::watch` feed shared by the connection loop, the task
//! executor and the IPC server; a small watcher additionally persists it to a
//! JSON file for backwards-compatible fallback.

// Hide the console window on Windows (runs as a background daemon).
#![cfg_attr(windows, windows_subsystem = "windows")]

mod autostart;
mod exec;
mod mcp;
mod skill;

use std::collections::{HashMap, VecDeque};
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use anyhow::Result;
use clap::Parser;
use futures_util::{SinkExt, StreamExt};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use synchro_ipc::{now_millis, Status, TaskInfo};
use tokio::io::{AsyncReadExt, BufReader};
#[cfg(unix)]
use tokio::process::unix::CommandExt as _;
use tokio::process::Command;
use tokio::sync::{mpsc, watch};
use tokio::time::{interval, MissedTickBehavior};
use tokio_tungstenite::{connect_async, tungstenite::Message};
use tracing::{info, warn};

const PROTOCOL_VERSION: u32 = 1;
const PING_INTERVAL: Duration = Duration::from_secs(20);
const MAX_BACKOFF: Duration = Duration::from_secs(60);
const DEFAULT_MAX_OUTPUT_BYTES: usize = 102_400;
const DEFAULT_TIMEOUT_SECONDS: u64 = 60;
const MAX_TIMEOUT_SECONDS: u64 = 600;
const REAP_GRACE: Duration = Duration::from_secs(3);

#[derive(Parser, Debug)]
#[command(name = "synchro-agent", about = "Synchro desktop agent")]
struct Args {
    /// WebSocket URL of the Synchro server, e.g. ws://127.0.0.1:8000/api/v1/agent/ws
    ///
    /// Optional: when omitted the agent reads `agent-config.json` from the
    /// state dir (written by `synchro-desktop` during login). The CLI/env value
    /// always wins when present.
    #[arg(long, env = "SYNCHRO_AGENT_URL")]
    server: Option<String>,

    /// Device key issued by the server.
    ///
    /// Optional: when omitted the agent reads it from `agent-config.json`.
    #[arg(long, env = "SYNCHRO_DEVICE_KEY")]
    device_key: Option<String>,

    /// Human-readable device name.
    #[arg(long, env = "SYNCHRO_DEVICE_NAME", default_value = "desktop")]
    name: String,

    /// Working root directory for agent tasks (defaults to the current dir).
    #[arg(long, env = "SYNCHRO_AGENT_ROOT", default_value = ".")]
    root: PathBuf,

    /// Allowed executable name (bare name, no path). Repeatable.
    #[arg(
        long = "allow-command",
        env = "SYNCHRO_AGENT_ALLOW_COMMANDS",
        value_delimiter = ',',
        action = clap::ArgAction::Append
    )]
    allow_commands: Vec<String>,

    /// Allowed MCP tool name for `kind=mcp` tasks (e.g. `speech.stt`).
    /// Repeatable. Defaults to the agent's built-in MCP tool set.
    #[arg(
        long = "allow-mcp-tool",
        env = "SYNCHRO_AGENT_ALLOW_MCP_TOOLS",
        value_delimiter = ',',
        action = clap::ArgAction::Append
    )]
    allow_mcp_tools: Vec<String>,

    /// Capability ids this device can execute (advertised to the server on
    /// `hello`). The agent can run build/shell tasks, so it declares
    /// `code.compile` by default. When omitted, the ids are taken from
    /// `agent-config.json` (written by `synchro-desktop`), falling back to
    /// `code.compile`.
    #[arg(
        long = "capability",
        env = "SYNCHRO_AGENT_CAPABILITIES",
        value_delimiter = ',',
        action = clap::ArgAction::Append
    )]
    capabilities: Vec<String>,

    /// Maximum captured output bytes per task before truncation.
    #[arg(long, default_value_t = DEFAULT_MAX_OUTPUT_BYTES)]
    max_output_bytes: usize,

    /// Default per-task timeout in seconds when the server sends none.
    #[arg(long, default_value_t = DEFAULT_TIMEOUT_SECONDS)]
    default_timeout: u64,

    /// What to do with OS autostart registration on launch.
    ///
    /// `auto` tries once (first run only); `on` forces enable; `off` disables;
    /// `never` leaves it untouched.
    #[arg(long, env = "SYNCHRO_AUTOSTART", default_value = "auto")]
    autostart: String,
}

/// Immutable execution configuration shared by all task runs.
#[derive(Clone)]
struct ExecConfig {
    root: PathBuf,
    allow: Vec<String>,
    allow_mcp: Vec<String>,
    max_output: usize,
    default_timeout: u64,
}

/// A validated, ready-to-run task. Distinguishes the classic shell `run` task
/// from an MCP tool call so the executor can route to the right runner.
#[derive(Clone)]
struct QueuedTask {
    id: String,
    kind: TaskKind,
    timeout: u64,
}

#[derive(Clone)]
enum TaskKind {
    /// `kind=run`: a bare command + arguments under a confined working dir.
    Run { argv: Vec<String>, cwd: PathBuf },
    /// `kind=mcp`: invoke a local tool via the `synchro-mcp` binary over stdio.
    Mcp { tool: String, arguments: Value },
    /// `kind=skill_run`: execute user/community skill code in a reduced local
    /// sandbox (scrubbed env, confined workdir, timeout, truncation, best-effort
    /// rlimits). The script travels as `arguments.code` (or `arguments.path`).
    SkillRun { tool: String, arguments: Value },
}

impl QueuedTask {
    /// The argv-shaped description published in task status (active/queue).
    fn display_argv(&self) -> Vec<String> {
        match &self.kind {
            TaskKind::Run { argv, .. } => argv.clone(),
            TaskKind::Mcp { tool, .. } => vec![format!("mcp:{tool}")],
            TaskKind::SkillRun { tool, .. } => vec![format!("skill:{tool}")],
        }
    }
}

/// Messages handled by the single-threaded task executor.
enum ExecMsg {
    Task {
        task: QueuedTask,
    },
    Cancel {
        id: String,
    },
    /// Stop every task (running and queued) — the local half of "стоп-кран".
    CancelAll,
    Finished {
        id: String,
    },
}

/// Outbound frames; kept as an enum so the forwarder can send binary Pong/Ping.
enum OutMsg {
    Text(String),
    Pong(Vec<u8>),
}

/// Shared handle used to cancel/kill the active child process.
#[derive(Clone)]
struct TaskControl {
    canceled: Arc<AtomicBool>,
    child: Arc<Mutex<Option<tokio::process::Child>>>,
}

impl TaskControl {
    fn new() -> Self {
        Self {
            canceled: Arc::new(AtomicBool::new(false)),
            child: Arc::new(Mutex::new(None)),
        }
    }

    fn store_child(&self, child: tokio::process::Child) {
        *self.child.lock().unwrap() = Some(child);
    }

    fn is_canceled(&self) -> bool {
        self.canceled.load(Ordering::SeqCst)
    }

    fn kill(&self) {
        self.canceled.store(true, Ordering::SeqCst);
        if let Some(child) = self.child.lock().unwrap().as_mut() {
            let _ = child.start_kill();
        }
    }

    fn take_child(&self) -> Option<tokio::process::Child> {
        self.child.lock().unwrap().take()
    }
}

struct ActiveTask {
    id: String,
    argv: Vec<String>,
    control: TaskControl,
}

/// The current session's channels, so the IPC stop handler can reach the running
/// executor without owning the connection.
#[derive(Clone)]
struct Session {
    exec: mpsc::UnboundedSender<ExecMsg>,
}

type SessionSlot = Arc<Mutex<Option<Session>>>;

#[tokio::main]
async fn main() -> Result<()> {
    // Both ring and aws-lc-rs may be present transitively; pick one explicitly.
    let _ = rustls::crypto::ring::default_provider().install_default();
    tracing_subscriber::fmt()
        .with_env_filter(
            tracing_subscriber::EnvFilter::try_from_default_env()
                .unwrap_or_else(|_| "synchro_agent=info".into()),
        )
        .init();

    let state_dir = state_dir();
    let _ = std::fs::create_dir_all(&state_dir);
    let status_file = state_dir.join("agent-status.json");
    let stop_file = state_dir.join("agent-stop.flag");

    // `--server`/`--device-key` (or env) win; otherwise fall back to the config
    // file that `synchro-desktop` writes during login.
    let args = resolve_endpoint(Args::parse(), &state_dir);

    // Autostart registration (Windows / Linux), best-effort. `auto` runs once.
    autostart::handle(&args, &state_dir);

    // Single source of truth for the live status the window sees.
    let (status_tx, status_rx) = watch::channel(Status::new());
    let session_slot: SessionSlot = Arc::new(Mutex::new(None));

    // IPC server: subscribe windows get status updates; "stop_all" -> stop_tx.
    let ipc_dir = state_dir.clone();
    let (stop_tx, stop_rx) = mpsc::unbounded_channel::<()>();
    tokio::spawn(async move {
        if let Err(error) = synchro_ipc::server::serve(&ipc_dir, status_rx, stop_tx).await {
            warn!(%error, "IPC server stopped");
        }
    });

    // Stop handler: reacts to "стоп-кран" from the window at any time.
    {
        let session_slot = Arc::clone(&session_slot);
        let status_tx = status_tx.clone();
        let stop_file = stop_file.clone();
        let state_dir = state_dir.clone();
        tokio::spawn(async move {
            let mut stop_rx = stop_rx;
            while let Some(()) = stop_rx.recv().await {
                apply_stop(&session_slot, &status_tx, &state_dir, &stop_file);
            }
        });
    }

    // File watcher: persist status JSON for any still-file-based consumers.
    {
        let status_file = status_file.clone();
        let mut status_rx = status_tx.subscribe();
        tokio::spawn(async move {
            while status_rx.changed().await.is_ok() {
                let status = status_rx.borrow_and_update().clone();
                write_status_file(&status_file, &status);
            }
        });
    }

    set_status(&status_tx, "unknown", "Агент запускается", None).await;

    let mut backoff = Duration::from_secs(1);
    loop {
        match run_session(&args, &status_tx, &session_slot).await {
            Ok(()) => {
                info!("connection closed by server; reconnecting");
                backoff = Duration::from_secs(1);
            }
            Err(error) => {
                warn!(%error, "connection failed; retrying");
            }
        }
        set_status(
            &status_tx,
            "disconnected",
            "Нет соединения с сервером",
            None,
        )
        .await;
        tokio::time::sleep(backoff).await;
        backoff = (backoff * 2).min(MAX_BACKOFF);
    }
}

fn state_dir() -> PathBuf {
    if let Some(dir) = std::env::var_os("LOCALAPPDATA") {
        return PathBuf::from(dir).join("Synchro");
    }
    if let Some(dir) = std::env::var_os("XDG_RUNTIME_DIR") {
        return PathBuf::from(dir).join("synchro");
    }
    std::env::temp_dir().join("synchro")
}

/// Config file written by `synchro-desktop` during login.
#[derive(Debug, Deserialize)]
struct AgentFileConfig {
    server_ws: String,
    device_key: String,
    #[serde(default)]
    capabilities: Vec<String>,
    /// Local voice paths (written when the user enables voice in the window).
    /// Forwarded to `synchro-mcp` as `SYNCHRO_*` env vars for speech.stt/tts.
    #[serde(default)]
    piper_bin: Option<String>,
    #[serde(default)]
    piper_voice: Option<String>,
    #[serde(default)]
    whisper_bin: Option<String>,
    #[serde(default)]
    whisper_model: Option<String>,
    /// Qwen3-TTS (llama.cpp `llama-tts`) paths written by the desktop client.
    /// Forwarded to `synchro-mcp` as `SYNCHRO_QWEN3_TTS_*`.
    #[serde(default)]
    qwen3_bin: Option<String>,
    #[serde(default)]
    qwen3_model: Option<String>,
    #[serde(default)]
    qwen3_mmproj: Option<String>,
    #[serde(default)]
    qwen3_speaker_file: Option<String>,
}

/// The `SYNCHRO_*` env pairs a config's voice paths map to, skipping any empty
/// value. Pure so it can be unit-tested without touching the process env.
fn voice_env_pairs(cfg: &AgentFileConfig) -> Vec<(&'static str, String)> {
    let entries = [
        ("SYNCHRO_PIPER_BIN", cfg.piper_bin.as_deref()),
        ("SYNCHRO_PIPER_VOICE", cfg.piper_voice.as_deref()),
        ("SYNCHRO_WHISPER_BIN", cfg.whisper_bin.as_deref()),
        ("SYNCHRO_WHISPER_MODEL", cfg.whisper_model.as_deref()),
        ("SYNCHRO_QWEN3_TTS_BIN", cfg.qwen3_bin.as_deref()),
        ("SYNCHRO_QWEN3_TTS_MODEL", cfg.qwen3_model.as_deref()),
        ("SYNCHRO_QWEN3_TTS_MMPROJ", cfg.qwen3_mmproj.as_deref()),
        (
            "SYNCHRO_QWEN3_TTS_SPEAKER_FILE",
            cfg.qwen3_speaker_file.as_deref(),
        ),
    ];
    entries
        .into_iter()
        .filter_map(|(var, value)| {
            value
                .filter(|v| !v.is_empty())
                .map(|value| (var, value.to_string()))
        })
        .collect()
}

/// Inject the voice paths from the desktop-written config into `SYNCHRO_*` env
/// vars so `forward_synchro_env` (in `mcp.rs`) carries them to `synchro-mcp`.
/// Any explicitly-set machine env vars still win (they are not overwritten).
fn apply_voice_env(file_cfg: Option<&AgentFileConfig>) {
    let Some(cfg) = file_cfg else {
        return;
    };
    let mut updated = false;
    for (var, value) in voice_env_pairs(cfg) {
        if std::env::var_os(var).is_none() {
            std::env::set_var(var, value);
            updated = true;
        }
    }
    if updated {
        info!("applied local voice paths from agent-config.json");
    }
}

/// Prefer `--server`/`--device-key` (or env vars), falling back to the config
/// file. Capabilities also fall back to the config (then `code.compile`).
/// Exits with a clear message when neither server nor key is available.
fn resolve_endpoint(mut args: Args, state_dir: &Path) -> Args {
    let file_cfg = read_agent_config(state_dir);
    // Surface the desktop-written voice paths as SYNCHRO_* env so speech tools
    // work from the window's "Включить голос" without manual configuration.
    apply_voice_env(file_cfg.as_ref());
    if args.server.is_none() {
        args.server = file_cfg.as_ref().map(|c| c.server_ws.clone());
    }
    if args.device_key.is_none() {
        args.device_key = file_cfg.as_ref().map(|c| c.device_key.clone());
    }
    if args.capabilities.is_empty() {
        let from_config = file_cfg
            .as_ref()
            .and_then(|c| (!c.capabilities.is_empty()).then(|| c.capabilities.clone()));
        args.capabilities = from_config.unwrap_or_else(|| vec!["code.compile".to_string()]);
    }
    if args.server.is_none() || args.device_key.is_none() {
        eprintln!(
            "\nОшибка: не задан адрес сервера и/или ключ устройства.\n\
             Укажите --server и --device-key, задайте переменные окружения\n\
             SYNCHRO_AGENT_URL / SYNCHRO_DEVICE_KEY, либо сперва выполните вход\n\
             в synchro-desktop — он запишет настройки в agent-config.json.\n"
        );
        std::process::exit(2);
    }
    args
}

/// Best-effort read of the agent config written by the desktop client.
fn read_agent_config(dir: &Path) -> Option<AgentFileConfig> {
    let path = dir.join("agent-config.json");
    let bytes = std::fs::read(&path).ok()?;
    serde_json::from_slice(&bytes).ok()
}

// ---------------------------------------------------------------------------
// User skills sync (S3): mirror the user's skills (key + version) into a local
// JSON cache. The server pushes `skills_changed`; we pull a diff with `get_diff`
// and persist the reply (`skills_diff`) to `user_skills-cache.json`. Deletions
// are not sent by the server, so a full refresh (since=null) replaces the cache.
// ---------------------------------------------------------------------------

/// A single mirrored skill. Only `key` is guaranteed; the rest are optional.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
struct UserSkill {
    key: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    name: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    updated_at: Option<String>,
}

/// The on-disk user-skills mirror: keyed skills plus the last `server_time`,
/// used as the next `since` when pulling a diff.
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
struct SkillsCache {
    #[serde(default)]
    skills: HashMap<String, UserSkill>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    server_time: Option<String>,
}

/// Local mirror of the user's skills (key + version only, kept small).
fn skills_cache_path(dir: &Path) -> PathBuf {
    dir.join("user_skills-cache.json")
}

/// Best-effort read of the skills cache. Missing or corrupt file -> empty cache.
fn read_skills_cache(dir: &Path) -> SkillsCache {
    let path = skills_cache_path(dir);
    match std::fs::read(&path) {
        Ok(bytes) => serde_json::from_slice(&bytes).unwrap_or_default(),
        Err(_) => SkillsCache::default(),
    }
}

/// Persist the skills cache. Best-effort; a failure only logs a warning.
fn write_skills_cache(dir: &Path, cache: &SkillsCache) {
    let path = skills_cache_path(dir);
    let Ok(bytes) = serde_json::to_vec(cache) else {
        warn!("failed to serialize skills cache");
        return;
    };
    if let Err(error) = std::fs::write(&path, bytes) {
        warn!(%error, "failed to write skills cache");
    }
}

/// Send a `get_diff` frame requesting the user's skills newer than `since`
/// (None/null -> full refresh). The `skills_diff` reply is handled by the
/// inbound `handle_inbound` arm; no blocking wait is needed.
fn pull_skill_diff(out: &mpsc::UnboundedSender<OutMsg>, since: Option<String>) {
    let request = json!({
        "type": "get_diff",
        "since": since,
    });
    let _ = out.send(OutMsg::Text(request.to_string()));
}

/// Extract the list of skill descriptors from an `added`/`updated` array.
/// Items without a `key` are skipped defensively.
fn parse_skills(value: Option<&Value>) -> Vec<UserSkill> {
    let Some(array) = value.and_then(Value::as_array) else {
        return Vec::new();
    };
    array
        .iter()
        .filter_map(|item| {
            let key = item.get("key").and_then(Value::as_str)?.to_string();
            Some(UserSkill {
                key,
                name: item.get("name").and_then(Value::as_str).map(String::from),
                updated_at: item
                    .get("updated_at")
                    .and_then(Value::as_str)
                    .map(String::from),
            })
        })
        .collect()
}

/// Merge a `skills_diff` frame into the cache. On a `full_refresh` (requested
/// with since=null) the cache is replaced by the union of `added`/`updated`
/// (those are all current skills); otherwise keys are merged in place. The
/// returned `server_time` becomes the next `since`. Pure so it can be unit-tested.
fn merge_skills_diff(cache: &mut SkillsCache, value: &Value, full_refresh: bool) {
    if full_refresh {
        cache.skills.clear();
    }
    for skill in parse_skills(value.get("added"))
        .into_iter()
        .chain(parse_skills(value.get("updated")))
    {
        cache.skills.insert(skill.key.clone(), skill);
    }
    if let Some(ts) = value.get("server_time").and_then(Value::as_str) {
        cache.server_time = Some(ts.to_string());
    }
}

/// Update the watch feed with a new connection-level status, preserving tasks.
async fn set_status(
    status_tx: &watch::Sender<Status>,
    state: &str,
    detail: &str,
    device_id: Option<String>,
) {
    let mut st = status_tx.subscribe().borrow().clone();
    st.state = state.to_string();
    st.detail = detail.to_string();
    if let Some(id) = device_id {
        st.device_id = Some(id);
    }
    st.updated_at = now_millis();
    let _ = status_tx.send(st);
}

/// Write the JSON status file (kept for fallback readers).
fn write_status_file(path: &Path, status: &Status) {
    if let Err(error) = std::fs::write(
        path,
        json!({
            "state": status.state,
            "detail": status.detail,
            "device_id": status.device_id,
            "tasks": status.tasks,
            "updated_at": status.updated_at,
            "protocol_version": PROTOCOL_VERSION,
        })
        .to_string(),
    ) {
        warn!(%error, "failed to write agent status");
    }
}

/// The local half of "стоп-кран": mark stopped, drop a flag, cancel all tasks.
fn apply_stop(
    session_slot: &SessionSlot,
    status_tx: &watch::Sender<Status>,
    state_dir: &Path,
    stop_file: &Path,
) {
    let _ = std::fs::write(stop_file, b"stop");
    if let Some(session) = session_slot.lock().unwrap().as_ref() {
        let _ = session.exec.send(ExecMsg::CancelAll);
    }
    info!("stop requested over IPC; cancelling all tasks");
    let _ = state_dir;
    // Schedule the status update; state_file persisted by the watcher.
    let mut st = status_tx.subscribe().borrow().clone();
    st.state = "stopped".to_string();
    st.detail = "Все задачи остановлены (стоп-кран)".to_string();
    st.updated_at = now_millis();
    let _ = status_tx.send(st);
}

fn stop_requested(path: &Path) -> bool {
    path.exists()
}

async fn run_session(
    args: &Args,
    status_tx: &watch::Sender<Status>,
    session_slot: &SessionSlot,
) -> Result<()> {
    let state_dir = state_dir();
    let stop_file = state_dir.join("agent-stop.flag");

    let server = args.server.as_deref().expect("server resolved in main");
    let device_key = args
        .device_key
        .as_deref()
        .expect("device key resolved in main");

    info!(server = %server, "connecting");
    let (socket, _response) = connect_async(server).await?;
    let (mut write, mut read) = socket.split();

    let (out_tx, mut out_rx) = mpsc::unbounded_channel::<OutMsg>();
    let (exec_tx, exec_rx) = mpsc::unbounded_channel::<ExecMsg>();

    // Tracks whether the in-flight `get_diff` request on this connection was a
    // full refresh (since=null), so the `skills_diff` reply replaces the cache
    // instead of merging incrementally.
    let full_refresh_pending = Arc::new(AtomicBool::new(false));

    // Forwarder: drains the outbound queue onto the websocket.
    tokio::spawn(async move {
        while let Some(frame) = out_rx.recv().await {
            let message = match frame {
                OutMsg::Text(text) => Message::Text(text),
                OutMsg::Pong(payload) => Message::Pong(payload),
            };
            if write.send(message).await.is_err() {
                break;
            }
        }
    });

    let root = args
        .root
        .canonicalize()
        .unwrap_or_else(|_| args.root.clone());
    // An empty `--allow-mcp-tool` falls back to the agent's built-in set.
    let allow_mcp = if args.allow_mcp_tools.is_empty() {
        mcp::DEFAULT_MCP_TOOLS
            .iter()
            .map(|s| s.to_string())
            .collect()
    } else {
        args.allow_mcp_tools.iter().map(String::clone).collect()
    };

    let cfg = ExecConfig {
        root,
        allow: args.allow_commands.iter().map(String::clone).collect(),
        allow_mcp,
        max_output: args.max_output_bytes,
        default_timeout: args.default_timeout.clamp(1, MAX_TIMEOUT_SECONDS),
    };

    // Publish the exec channel so the IPC stop handler can cancel everything.
    *session_slot.lock().unwrap() = Some(Session {
        exec: exec_tx.clone(),
    });

    let executor_status_rx = status_tx.subscribe();
    let executor = tokio::spawn(executor_loop(
        exec_rx,
        exec_tx.clone(),
        out_tx.clone(),
        cfg.clone(),
        status_tx.clone(),
        executor_status_rx,
    ));
    std::mem::drop(executor);

    let hello = json!({
        "type": "hello",
        "protocol_version": PROTOCOL_VERSION,
        "device_key": device_key,
        "name": args.name,
        "capabilities": &args.capabilities,
    });
    let _ = out_tx.send(OutMsg::Text(hello.to_string()));
    set_status(status_tx, "connected", "Подключено к серверу", None).await;
    info!("hello sent");

    let mut ticker = interval(PING_INTERVAL);
    ticker.set_missed_tick_behavior(MissedTickBehavior::Delay);
    let mut stop_ticker = interval(Duration::from_secs(1));
    stop_ticker.set_missed_tick_behavior(MissedTickBehavior::Delay);

    loop {
        tokio::select! {
            _ = stop_ticker.tick() => {
                if stop_requested(&stop_file) {
                    let _ = std::fs::remove_file(&stop_file);
                    // Legacy file stop: also cancel the running executor.
                    let _ = exec_tx.send(ExecMsg::CancelAll);
                    set_status(status_tx, "stopped", "Все задачи остановлены (стоп-кран)", None).await;
                    info!("stop flag detected; stopping tasks");
                }
            }
            _ = ticker.tick() => {
                let ping = json!({"type": "ping", "ts": now_millis()});
                let _ = out_tx.send(OutMsg::Text(ping.to_string()));
            }
            incoming = read.next() => {
                let Some(frame) = incoming else { break };
                let frame = frame?;
                match frame {
                    Message::Text(text) => {
                        if handle_inbound(
                            &text,
                            &out_tx,
                            &exec_tx,
                            &cfg,
                            status_tx,
                            &full_refresh_pending,
                        )
                        .await?
                        {
                            return Ok(());
                        }
                    }
                    Message::Ping(payload) => {
                        let _ = out_tx.send(OutMsg::Pong(payload));
                    }
                    Message::Close(_) => return Ok(()),
                    _ => {}
                }
            }
        }
    }

    Ok(())
}

/// Handle one inbound text frame. Returns `true` when the connection should close.
async fn handle_inbound(
    text: &str,
    out: &mpsc::UnboundedSender<OutMsg>,
    exec: &mpsc::UnboundedSender<ExecMsg>,
    cfg: &ExecConfig,
    status_tx: &watch::Sender<Status>,
    full_refresh_pending: &Arc<AtomicBool>,
) -> Result<bool> {
    let value: Value = match serde_json::from_str(text) {
        Ok(value) => value,
        Err(error) => {
            warn!(%error, "ignoring malformed frame");
            return Ok(false);
        }
    };

    match value.get("type").and_then(Value::as_str) {
        Some("ping") => {
            let pong = json!({"type": "pong", "ts": now_millis()});
            let _ = out.send(OutMsg::Text(pong.to_string()));
        }
        // hello_ok only carries the device id; status update for the window.
        Some("hello_ok") => {
            let device_id = value
                .get("device_id")
                .and_then(Value::as_str)
                .unwrap_or_default()
                .to_string();
            info!(device_id = %device_id, "registered with server");
            set_status(
                status_tx,
                "connected",
                "Подключено к серверу",
                Some(device_id),
            )
            .await;
            // On connect populate the skills cache with a full refresh.
            info!("requesting initial skills snapshot");
            full_refresh_pending.store(true, Ordering::SeqCst);
            pull_skill_diff(out, None);
        }
        Some("task") => {
            let id = value
                .get("id")
                .and_then(Value::as_str)
                .unwrap_or_default()
                .to_string();
            let kind = value.get("kind").and_then(Value::as_str).unwrap_or("run");
            let timeout = value
                .get("timeout_seconds")
                .and_then(Value::as_i64)
                .map(exec::clamp_timeout)
                .unwrap_or(cfg.default_timeout)
                .clamp(1, MAX_TIMEOUT_SECONDS);

            let task = match kind {
                "run" => {
                    let argv: Vec<String> =
                        serde_json::from_value(value.get("argv").cloned().unwrap_or(Value::Null))
                            .unwrap_or_default();
                    if let Err(error) = exec::validate_argv(&argv, &cfg.allow) {
                        send_task_result(out, &id, "failed", None, None, Some(&error));
                        return Ok(false);
                    }
                    let cwd = value.get("cwd").and_then(Value::as_str).map(String::from);
                    let resolved = match exec::resolve_cwd(&cfg.root, cwd.as_deref()) {
                        Ok(path) => path,
                        Err(error) => {
                            send_task_result(out, &id, "failed", None, None, Some(&error));
                            return Ok(false);
                        }
                    };
                    QueuedTask {
                        id: id.clone(),
                        kind: TaskKind::Run {
                            argv,
                            cwd: resolved,
                        },
                        timeout,
                    }
                }
                "mcp" => {
                    let tool = value
                        .get("tool")
                        .and_then(Value::as_str)
                        .unwrap_or_default()
                        .to_string();
                    if let Err(error) = mcp::validate_tool(&tool, &cfg.allow_mcp) {
                        send_task_result(out, &id, "failed", None, None, Some(&error));
                        return Ok(false);
                    }
                    let arguments = value.get("arguments").cloned().unwrap_or_else(|| json!({}));
                    QueuedTask {
                        id: id.clone(),
                        kind: TaskKind::Mcp { tool, arguments },
                        timeout,
                    }
                }
                "skill_run" => match build_skill_run(&value, cfg, &skill_allowlist()) {
                    Ok(task) => task,
                    Err(error) => {
                        send_task_result(out, &id, "failed", None, None, Some(&error));
                        return Ok(false);
                    }
                },
                other => {
                    let message = format!("unknown task kind: {other}");
                    send_task_result(out, &id, "failed", None, None, Some(&message));
                    return Ok(false);
                }
            };

            let ack = json!({"type": "task_ack", "id": id, "status": "accepted"});
            let _ = out.send(OutMsg::Text(ack.to_string()));
            let _ = exec.send(ExecMsg::Task { task });
        }
        Some("cancel") => {
            let id = value
                .get("id")
                .and_then(Value::as_str)
                .unwrap_or_default()
                .to_string();
            let _ = exec.send(ExecMsg::Cancel { id });
        }
        Some("shutdown") => {
            info!("server requested shutdown");
            return Ok(true);
        }
        // S3 user-skills sync: the server tells us the user's skills changed.
        Some("skills_changed") => {
            let dir = state_dir();
            let since = read_skills_cache(&dir).server_time;
            info!(since = ?since, "skills changed; pulling diff");
            // A full refresh (no stored server_time yet) replaces the cache.
            full_refresh_pending.store(since.is_none(), Ordering::SeqCst);
            pull_skill_diff(out, since);
        }
        // The reply to `get_diff`: merge into the local skills cache and persist.
        Some("skills_diff") => {
            let dir = state_dir();
            let mut cache = read_skills_cache(&dir);
            let was_full_refresh = full_refresh_pending.swap(false, Ordering::SeqCst);
            merge_skills_diff(&mut cache, &value, was_full_refresh);
            write_skills_cache(&dir, &cache);
            info!(
                skills = cache.skills.len(),
                server_time = ?cache.server_time,
                "skills cache updated"
            );
        }
        other => {
            warn!(kind = ?other, "unhandled frame");
        }
    }

    Ok(false)
}

/// The allowlist for `skill_run` tasks: the keys of the locally mirrored user
/// skills (S3). The server only sends runs for skills the user owns, and this
/// mirror is defense-in-depth so a run can only ever reach a known skill.
fn skill_allowlist() -> Vec<String> {
    read_skills_cache(&state_dir())
        .skills
        .keys()
        .cloned()
        .collect()
}

/// Parse and validate a `kind=skill_run` frame into a `QueuedTask`.
///
/// Only shape is checked at parse time (tool against the skill allowlist); the
/// script source and interpreter presence are validated later by the runner,
/// degrading to a clean `task_result` error rather than a panic.
fn build_skill_run(
    value: &Value,
    cfg: &ExecConfig,
    allow: &[String],
) -> Result<QueuedTask, String> {
    let id = value
        .get("id")
        .and_then(Value::as_str)
        .unwrap_or_default()
        .to_string();
    let tool = value
        .get("tool")
        .and_then(Value::as_str)
        .unwrap_or_default()
        .to_string();
    skill::validate_tool(&tool, allow)?;
    let arguments = value.get("arguments").cloned().unwrap_or_else(|| json!({}));
    let timeout = value
        .get("timeout_seconds")
        .and_then(Value::as_i64)
        .map(exec::clamp_timeout)
        .unwrap_or(cfg.default_timeout)
        .clamp(1, MAX_TIMEOUT_SECONDS);
    Ok(QueuedTask {
        id,
        kind: TaskKind::SkillRun { tool, arguments },
        timeout,
    })
}

/// Single-threaded executor: runs at most one task at a time, queueing the rest.
async fn executor_loop(
    mut rx: mpsc::UnboundedReceiver<ExecMsg>,
    notify: mpsc::UnboundedSender<ExecMsg>,
    out: mpsc::UnboundedSender<OutMsg>,
    cfg: ExecConfig,
    status_tx: watch::Sender<Status>,
    status_rx: watch::Receiver<Status>,
) {
    let mut active: Option<ActiveTask> = None;
    let mut queue: VecDeque<QueuedTask> = VecDeque::new();

    while let Some(msg) = rx.recv().await {
        match msg {
            ExecMsg::Task { task } => {
                if active.is_none() {
                    active = Some(spawn_active(task, notify.clone(), out.clone(), cfg.clone()));
                } else {
                    info!(task = %task.id, "queued task");
                    queue.push_back(task);
                }
                publish_tasks(&status_tx, &status_rx, &active, &queue);
            }
            ExecMsg::Cancel { id } => {
                let active_matched = active.as_ref().is_some_and(|a| a.id == id);
                if active_matched {
                    info!(task = %id, "cancelling active task");
                    if let Some(a) = active.as_ref() {
                        a.control.kill();
                    }
                }
                if queue.iter().any(|t| t.id == id) {
                    info!(task = %id, "cancelling queued task");
                    queue.retain(|t| t.id != id);
                    send_task_result(&out, &id, "cancelled", None, None, Some("cancelled"));
                }
                publish_tasks(&status_tx, &status_rx, &active, &queue);
            }
            ExecMsg::CancelAll => {
                info!("стоп-кран: cancelling all tasks");
                if let Some(a) = active.as_ref() {
                    a.control.kill();
                }
                for task in queue.drain(..) {
                    send_task_result(&out, &task.id, "cancelled", None, None, Some("cancelled"));
                }
                publish_tasks(&status_tx, &status_rx, &active, &queue);
            }
            ExecMsg::Finished { id } => {
                if active.as_ref().is_some_and(|a| a.id == id) {
                    active = None;
                    if let Some(next) = queue.pop_front() {
                        active = Some(spawn_active(next, notify.clone(), out.clone(), cfg.clone()));
                    }
                }
                publish_tasks(&status_tx, &status_rx, &active, &queue);
            }
        }
    }
}

/// Reflect the current active+queued task set into the status feed.
fn publish_tasks(
    status_tx: &watch::Sender<Status>,
    status_rx: &watch::Receiver<Status>,
    active: &Option<ActiveTask>,
    queue: &VecDeque<QueuedTask>,
) {
    let mut tasks: Vec<TaskInfo> = Vec::with_capacity(queue.len() + usize::from(active.is_some()));
    if let Some(a) = active.as_ref() {
        tasks.push(TaskInfo {
            id: a.id.clone(),
            argv: a.argv.clone(),
        });
    }
    for task in queue {
        tasks.push(TaskInfo {
            id: task.id.clone(),
            argv: task.display_argv(),
        });
    }
    let mut st = status_rx.borrow().clone();
    st.tasks = tasks;
    st.updated_at = now_millis();
    let _ = status_tx.send(st);
}

fn spawn_active(
    task: QueuedTask,
    notify: mpsc::UnboundedSender<ExecMsg>,
    out: mpsc::UnboundedSender<OutMsg>,
    cfg: ExecConfig,
) -> ActiveTask {
    let control = TaskControl::new();
    let run_control = control.clone();
    let id = task.id.clone();
    let argv = task.display_argv();
    tokio::spawn(async move {
        run_task(&task, notify, out, run_control, cfg).await;
    });
    ActiveTask { id, argv, control }
}

async fn run_task(
    task: &QueuedTask,
    notify: mpsc::UnboundedSender<ExecMsg>,
    out: mpsc::UnboundedSender<OutMsg>,
    control: TaskControl,
    cfg: ExecConfig,
) {
    match &task.kind {
        TaskKind::Run { argv, cwd } => {
            run_exec_task(task, argv, cwd, notify, out, control, cfg).await
        }
        TaskKind::Mcp { tool, arguments } => {
            run_mcp_task(task, tool, arguments, notify, out, control, cfg).await
        }
        TaskKind::SkillRun { tool, arguments } => {
            run_skill_run_task(task, tool, arguments, notify, out, control, cfg).await
        }
    }
}

async fn run_exec_task(
    task: &QueuedTask,
    argv: &[String],
    cwd: &Path,
    notify: mpsc::UnboundedSender<ExecMsg>,
    out: mpsc::UnboundedSender<OutMsg>,
    control: TaskControl,
    cfg: ExecConfig,
) {
    info!(task = %task.id, argv = ?argv, "executing task");

    let mut cmd = Command::new(&argv[0]);
    cmd.args(&argv[1..])
        .current_dir(cwd)
        .env_clear()
        .envs(exec::sanitized_env())
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());

    let mut child = match cmd.spawn() {
        Ok(child) => child,
        Err(error) => {
            send_task_result(
                &out,
                &task.id,
                "failed",
                None,
                None,
                Some(&error.to_string()),
            );
            notify_finished(&notify, &task.id);
            return;
        }
    };

    let mut stdout = match child.stdout.take() {
        Some(stream) => stream,
        None => {
            control.store_child(child);
            send_task_result(&out, &task.id, "failed", None, None, Some("no stdout pipe"));
            notify_finished(&notify, &task.id);
            return;
        }
    };
    let mut stderr = match child.stderr.take() {
        Some(stream) => stream,
        None => {
            control.store_child(child);
            send_task_result(&out, &task.id, "failed", None, None, Some("no stderr pipe"));
            notify_finished(&notify, &task.id);
            return;
        }
    };
    control.store_child(child);

    let deadline = Instant::now() + Duration::from_secs(task.timeout);
    let mut limiter = exec::LimitAccumulator::new(cfg.max_output);
    let mut seq: u64 = 0;
    let mut sent_any_log = false;
    let mut timed_out = false;
    let mut captured: Vec<u8> = Vec::new();
    let mut out_eof = false;
    let mut err_eof = false;
    let mut buf_out = [0u8; 4096];
    let mut buf_err = [0u8; 4096];

    loop {
        if out_eof && err_eof {
            break;
        }
        if control.is_canceled() || limiter.truncated() || timed_out {
            break;
        }
        let remaining = deadline.saturating_duration_since(Instant::now());
        if remaining.is_zero() {
            timed_out = true;
            control.kill();
            break;
        }

        tokio::select! {
            read = stdout.read(&mut buf_out), if !out_eof => {
                match read {
                    Ok(0) | Err(_) => out_eof = true,
                    Ok(n) => forward_chunk(&buf_out[..n], &out, &task.id, "stdout", &mut limiter, &mut captured, &mut seq, &mut sent_any_log),
                }
            }
            read = stderr.read(&mut buf_err), if !err_eof => {
                match read {
                    Ok(0) | Err(_) => err_eof = true,
                    Ok(n) => forward_chunk(&buf_err[..n], &out, &task.id, "stderr", &mut limiter, &mut captured, &mut seq, &mut sent_any_log),
                }
            }
            _ = tokio::time::sleep(remaining) => {
                timed_out = true;
                control.kill();
            }
        }
    }

    let mut child = control.take_child().expect("child is stored");
    if control.is_canceled() || timed_out {
        let _ = child.start_kill();
    }
    let wait_result = tokio::time::timeout(REAP_GRACE, child.wait()).await;

    let canceled = control.is_canceled();
    let exit_code = wait_result
        .as_ref()
        .ok()
        .and_then(|res| res.as_ref().ok())
        .and_then(|status| status.code());

    let (status, error) = if canceled {
        ("cancelled", Some("cancelled".to_string()))
    } else if timed_out {
        ("failed", Some("timeout".to_string()))
    } else {
        match wait_result {
            Ok(Ok(status)) if status.success() => ("ok", None),
            Ok(Ok(_)) => (
                "failed",
                Some(
                    exit_code
                        .map(|c| format!("exit code {c}"))
                        .unwrap_or_else(|| "non-zero exit".to_string()),
                ),
            ),
            _ => ("failed", Some("process did not exit".to_string())),
        }
    };

    info!(task = %task.id, status, exit_code, "task finished");

    let output = if sent_any_log {
        None
    } else {
        Some(String::from_utf8_lossy(&captured).into_owned())
    };
    send_task_result(
        &out,
        &task.id,
        status,
        exit_code,
        output.as_deref(),
        error.as_deref(),
    );
    notify_finished(&notify, &task.id);
}

/// Execute a `kind=skill_run` task: run user/community skill code in a reduced
/// local sandbox.
///
/// Mirrors `run_exec_task` (secret-free env, confined workdir, deadline + kill,
/// `LimitAccumulator` truncation) but drives an interpreter instead of an
/// allowlisted CLI command. The script comes from `arguments.code` (or a
/// caller-supplied path confined to `cfg.root`). A missing Python interpreter
/// fails fast with a clear message — no silent fallback.
#[allow(clippy::too_many_arguments)]
async fn run_skill_run_task(
    task: &QueuedTask,
    tool: &str,
    arguments: &Value,
    notify: mpsc::UnboundedSender<ExecMsg>,
    out: mpsc::UnboundedSender<OutMsg>,
    control: TaskControl,
    cfg: ExecConfig,
) {
    info!(task = %task.id, tool = %tool, "executing skill_run task");

    // Defense in depth: re-check the allowlist (like run_mcp_task) so a queued
    // task can never run a skill that fell out of the mirrored cache.
    if let Err(error) = skill::validate_tool(tool, &skill_allowlist()) {
        send_task_result(&out, &task.id, "failed", None, None, Some(&error));
        notify_finished(&notify, &task.id);
        return;
    }

    // Script source: arguments.code (preferred) or a caller-supplied file path.
    let script = match skill::script_source(arguments, &cfg.root) {
        Ok(source) => source,
        Err(error) => {
            send_task_result(&out, &task.id, "failed", None, None, Some(&error));
            notify_finished(&notify, &task.id);
            return;
        }
    };

    // Fail fast when no interpreter is installed — never a silent fallback.
    let Some(python) = skill::find_python() else {
        warn!(task = %task.id, "skill.run: no python interpreter on PATH");
        send_task_result(&out, &task.id, "failed", None, None, Some(skill::NO_PYTHON));
        notify_finished(&notify, &task.id);
        return;
    };

    // A fresh confined temp workdir per run: the child's env is scrubbed and its
    // cwd is this scratch dir, so it cannot reach the repo/state.
    let nanos = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_nanos())
        .unwrap_or_default();
    let workdir =
        std::env::temp_dir().join(format!("synchro-skillrun-{}-{nanos}", std::process::id()));
    if let Err(error) = std::fs::create_dir_all(&workdir) {
        let message = format!("skill.run: cannot create workdir: {error}");
        send_task_result(&out, &task.id, "failed", None, None, Some(&message));
        notify_finished(&notify, &task.id);
        return;
    }
    let script_path = workdir.join("script.py");
    // Prelude puts the confined workdir on sys.path under `python -I` (which
    // otherwise drops it), mirroring code_sandbox.py while staying isolated.
    let with_prelude =
        format!("import sys as _s, os as _o; _s.path.insert(0, _o.getcwd())\n{script}");
    if let Err(error) = std::fs::write(&script_path, with_prelude) {
        let _ = std::fs::remove_dir_all(&workdir);
        let message = format!("skill.run: cannot write script: {error}");
        send_task_result(&out, &task.id, "failed", None, None, Some(&message));
        notify_finished(&notify, &task.id);
        return;
    }

    let mut cmd = Command::new(&python);
    cmd.arg("-I")
        .arg("-X")
        .arg("utf8")
        .arg(&script_path)
        .current_dir(&workdir)
        .env_clear()
        .envs(exec::sanitized_env())
        .env("PYTHONIOENCODING", "utf-8")
        .env("PYTHONUTF8", "1")
        .env("TMP", &workdir)
        .env("TMPDIR", &workdir)
        .env("TEMP", &workdir)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    #[cfg(unix)]
    {
        // Best-effort POSIX rlimits (CPU time / file size / address space) are
        // applied inside the child via pre_exec, mirroring code_sandbox.py.
        cmd.pre_exec(|| {
            skill::child_limits::apply();
            Ok(())
        });
    }
    // Make the reduced-sandbox ceiling explicit where rlimits can't be applied.
    #[cfg(not(unix))]
    {
        warn!(
            task = %task.id,
            "skill.run: hard rlimits unavailable on this OS; sandbox relies on timeout + truncation"
        );
    }

    let mut child = match cmd.spawn() {
        Ok(child) => child,
        Err(error) => {
            let _ = std::fs::remove_dir_all(&workdir);
            send_task_result(
                &out,
                &task.id,
                "failed",
                None,
                None,
                Some(&error.to_string()),
            );
            notify_finished(&notify, &task.id);
            return;
        }
    };

    let mut stdout = match child.stdout.take() {
        Some(stream) => stream,
        None => {
            control.store_child(child);
            let _ = std::fs::remove_dir_all(&workdir);
            send_task_result(&out, &task.id, "failed", None, None, Some("no stdout pipe"));
            notify_finished(&notify, &task.id);
            return;
        }
    };
    let mut stderr = match child.stderr.take() {
        Some(stream) => stream,
        None => {
            control.store_child(child);
            let _ = std::fs::remove_dir_all(&workdir);
            send_task_result(&out, &task.id, "failed", None, None, Some("no stderr pipe"));
            notify_finished(&notify, &task.id);
            return;
        }
    };
    control.store_child(child);

    let deadline = Instant::now() + Duration::from_secs(task.timeout);
    let mut limiter = exec::LimitAccumulator::new(cfg.max_output);
    let mut seq: u64 = 0;
    let mut sent_any_log = false;
    let mut timed_out = false;
    let mut captured: Vec<u8> = Vec::new();
    let mut out_eof = false;
    let mut err_eof = false;
    let mut buf_out = [0u8; 4096];
    let mut buf_err = [0u8; 4096];

    loop {
        if out_eof && err_eof {
            break;
        }
        if control.is_canceled() || limiter.truncated() || timed_out {
            break;
        }
        let remaining = deadline.saturating_duration_since(Instant::now());
        if remaining.is_zero() {
            timed_out = true;
            control.kill();
            break;
        }

        tokio::select! {
            read = stdout.read(&mut buf_out), if !out_eof => {
                match read {
                    Ok(0) | Err(_) => out_eof = true,
                    Ok(n) => forward_chunk(&buf_out[..n], &out, &task.id, "stdout", &mut limiter, &mut captured, &mut seq, &mut sent_any_log),
                }
            }
            read = stderr.read(&mut buf_err), if !err_eof => {
                match read {
                    Ok(0) | Err(_) => err_eof = true,
                    Ok(n) => forward_chunk(&buf_err[..n], &out, &task.id, "stderr", &mut limiter, &mut captured, &mut seq, &mut sent_any_log),
                }
            }
            _ = tokio::time::sleep(remaining) => {
                timed_out = true;
                control.kill();
            }
        }
    }

    let mut child = control.take_child().expect("child is stored");
    if control.is_canceled() || timed_out {
        let _ = child.start_kill();
    }
    let wait_result = tokio::time::timeout(REAP_GRACE, child.wait()).await;

    let canceled = control.is_canceled();
    let exit_code = wait_result
        .as_ref()
        .ok()
        .and_then(|res| res.as_ref().ok())
        .and_then(|status| status.code());

    let (status, error) = if canceled {
        ("cancelled", Some("cancelled".to_string()))
    } else if timed_out {
        ("failed", Some("timeout".to_string()))
    } else {
        match wait_result {
            Ok(Ok(status)) if status.success() => ("ok", None),
            Ok(Ok(_)) => (
                "failed",
                Some(
                    exit_code
                        .map(|c| format!("exit code {c}"))
                        .unwrap_or_else(|| "non-zero exit".to_string()),
                ),
            ),
            _ => ("failed", Some("process did not exit".to_string())),
        }
    };

    info!(task = %task.id, status, exit_code, "skill_run finished");

    let output = if sent_any_log {
        None
    } else {
        Some(String::from_utf8_lossy(&captured).into_owned())
    };
    let _ = std::fs::remove_dir_all(&workdir);
    send_task_result(
        &out,
        &task.id,
        status,
        exit_code,
        output.as_deref(),
        error.as_deref(),
    );
    notify_finished(&notify, &task.id);
}

fn notify_finished(notify: &mpsc::UnboundedSender<ExecMsg>, id: &str) {
    let _ = notify.send(ExecMsg::Finished { id: id.to_string() });
}

/// Execute an MCP tool call by driving `synchro-mcp` over stdio.
///
/// Sequence: `initialize`, then `tools/call` for the requested tool. The child
/// is stored in `control` so "стоп-кран" and the deadline can kill it mid-call.
/// Missing binary, protocol error, tool error and timeout all surface as a
/// clean `task_result` instead of a crash.
async fn run_mcp_task(
    task: &QueuedTask,
    tool: &str,
    arguments: &Value,
    notify: mpsc::UnboundedSender<ExecMsg>,
    out: mpsc::UnboundedSender<OutMsg>,
    control: TaskControl,
    cfg: ExecConfig,
) {
    info!(task = %task.id, tool = %tool, "executing mcp task");

    // Defense in depth: parse-time validation already ran, but re-check so a
    // queued task can never reach a tool outside the allowlist.
    if let Err(error) = mcp::validate_tool(tool, &cfg.allow_mcp) {
        send_task_result(&out, &task.id, "failed", None, None, Some(&error));
        notify_finished(&notify, &task.id);
        return;
    }

    let mut child = match mcp::spawn_mcp(&cfg.root).await {
        Ok(child) => child,
        Err(error) => {
            send_task_result(&out, &task.id, "failed", None, None, Some(&error));
            notify_finished(&notify, &task.id);
            return;
        }
    };

    let mut stdin = match child.stdin.take() {
        Some(stream) => stream,
        None => {
            control.store_child(child);
            send_task_result(
                &out,
                &task.id,
                "failed",
                None,
                None,
                Some("mcp stdin pipe unavailable"),
            );
            notify_finished(&notify, &task.id);
            return;
        }
    };
    let stdout = match child.stdout.take() {
        Some(stream) => stream,
        None => {
            control.store_child(child);
            send_task_result(
                &out,
                &task.id,
                "failed",
                None,
                None,
                Some("mcp stdout pipe unavailable"),
            );
            notify_finished(&notify, &task.id);
            return;
        }
    };
    // Bound the bytes read from the child so a runaway tool cannot exhaust us.
    let mut reader = BufReader::new(stdout.take(cfg.max_output as u64));
    control.store_child(child);

    let deadline = Instant::now() + Duration::from_secs(task.timeout);
    let mut buf = String::new();

    // 1) Handshake with the protocol server.
    let init_request = mcp::build_initialize(1);
    let init_resp =
        mcp::exchange(&mut stdin, &mut reader, &mut buf, deadline, init_request, 1).await;
    let early = match init_resp {
        mcp::Exchange::Reply(value) => match mcp::extract_jsonrpc_error(&value) {
            Ok(()) => None,
            Err(error) => Some(mcp::Exit::Io(error)),
        },
        mcp::Exchange::Timeout => Some(mcp::Exit::Timeout),
        mcp::Exchange::Io(error) => Some(mcp::Exit::Io(error)),
    };
    if let Some(exit) = early {
        finish_mcp(exit, &out, task, &notify, &control).await;
        return;
    }

    // 2) Call the requested tool and reduce its result to the task payload.
    let call_request = mcp::build_call_request(2, tool, arguments);
    let call_resp =
        mcp::exchange(&mut stdin, &mut reader, &mut buf, deadline, call_request, 2).await;
    let exit = match call_resp {
        mcp::Exchange::Reply(value) => match mcp::extract_result(&value) {
            Ok(text) => mcp::Exit::Ok(mcp::output_for_tool(tool, &text)),
            Err(error) => mcp::Exit::Io(error),
        },
        mcp::Exchange::Timeout => mcp::Exit::Timeout,
        mcp::Exchange::Io(error) => mcp::Exit::Io(error),
    };
    finish_mcp(exit, &out, task, &notify, &control).await;
}

/// Send the `task_result` for an MCP run and reap the (killed) child.
async fn finish_mcp(
    exit: mcp::Exit,
    out: &mpsc::UnboundedSender<OutMsg>,
    task: &QueuedTask,
    notify: &mpsc::UnboundedSender<ExecMsg>,
    control: &TaskControl,
) {
    let (status, output, error) = match &exit {
        mcp::Exit::Ok(text) => ("ok", Some(text.clone()), None),
        mcp::Exit::Timeout => ("failed", None, Some("timeout".to_string())),
        mcp::Exit::Io(message) => ("failed", None, Some(message.clone())),
    };
    if !matches!(&exit, mcp::Exit::Ok(_)) {
        control.kill();
    }
    if let Some(mut child) = control.take_child() {
        let _ = child.start_kill();
        let _ = child.wait().await;
    }
    send_task_result(
        out,
        &task.id,
        status,
        None,
        output.as_deref(),
        error.as_deref(),
    );
    notify_finished(notify, &task.id);
}

#[allow(clippy::too_many_arguments)]
fn forward_chunk(
    chunk: &[u8],
    out: &mpsc::UnboundedSender<OutMsg>,
    id: &str,
    stream: &str,
    limiter: &mut exec::LimitAccumulator,
    captured: &mut Vec<u8>,
    seq: &mut u64,
    sent_any_log: &mut bool,
) {
    let allowed = limiter.take(chunk.len());
    if allowed == 0 {
        return;
    }
    let text = String::from_utf8_lossy(&chunk[..allowed]).into_owned();
    captured.extend_from_slice(&chunk[..allowed]);
    let log = json!({
        "type": "task_log",
        "id": id,
        "stream": stream,
        "text": text,
        "seq": *seq,
    });
    *seq += 1;
    *sent_any_log = true;
    let _ = out.send(OutMsg::Text(log.to_string()));
}

fn send_task_result(
    out: &mpsc::UnboundedSender<OutMsg>,
    id: &str,
    status: &str,
    exit_code: Option<i32>,
    output: Option<&str>,
    error: Option<&str>,
) {
    let result = json!({
        "type": "task_result",
        "id": id,
        "status": status,
        "exit_code": exit_code,
        "output": output,
        "error": error,
    });
    let _ = out.send(OutMsg::Text(result.to_string()));
}

/// Simple seconds-since-epoch helper used by tests.
#[cfg(test)]
fn epoch_secs() -> u64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn epoch_secs_is_monotonic() {
        let a = epoch_secs();
        let b = epoch_secs();
        assert!(b >= a);
    }

    #[test]
    fn capabilities_fall_back_to_config_file() {
        let dir =
            std::env::temp_dir().join(format!("synchro-agent-caps-test-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(
            dir.join("agent-config.json"),
            json!({
                "server_ws": "ws://s/api/v1/agent/ws",
                "device_key": "sk_test",
                "capabilities": ["speech.stt", "speech.tts", "code.compile"],
            })
            .to_string(),
        )
        .unwrap();

        let args = Args::parse_from([
            "synchro-agent",
            "--server",
            "ws://cli/api/v1/agent/ws",
            "--device-key",
            "sk_cli",
        ]);
        let resolved = resolve_endpoint(args, &dir);
        assert_eq!(
            resolved.capabilities,
            vec!["speech.stt", "speech.tts", "code.compile"]
        );
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn capabilities_default_to_code_compile_without_config() {
        let dir =
            std::env::temp_dir().join(format!("synchro-agent-nocaps-test-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(
            dir.join("agent-config.json"),
            json!({
                "server_ws": "ws://s/api/v1/agent/ws",
                "device_key": "sk_test",
            })
            .to_string(),
        )
        .unwrap();

        let args = Args::parse_from(["synchro-agent", "--server", "ws://s", "--device-key", "k"]);
        let resolved = resolve_endpoint(args, &dir);
        assert_eq!(resolved.capabilities, vec!["code.compile"]);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn voice_env_pairs_maps_only_nonempty_paths() {
        let cfg = AgentFileConfig {
            server_ws: "ws://s/api/v1/agent/ws".into(),
            device_key: "k".into(),
            capabilities: vec![],
            piper_bin: Some("C:/Synchro/piper/piper/piper.exe".into()),
            piper_voice: None,
            whisper_bin: Some("C:/Synchro/whisper/Release/whisper-cli.exe".into()),
            whisper_model: Some(String::new()),
            qwen3_bin: Some("C:/Synchro/qwen3/llama/llama-tts.exe".into()),
            qwen3_model: Some("C:/Synchro/qwen3/models/m.gguf".into()),
            qwen3_mmproj: None,
            qwen3_speaker_file: None,
        };
        let pairs = voice_env_pairs(&cfg);
        let map: std::collections::HashMap<_, _> = pairs.into_iter().collect();
        assert_eq!(
            map.get("SYNCHRO_PIPER_BIN").map(String::as_str),
            Some("C:/Synchro/piper/piper/piper.exe")
        );
        assert_eq!(
            map.get("SYNCHRO_WHISPER_BIN").map(String::as_str),
            Some("C:/Synchro/whisper/Release/whisper-cli.exe")
        );
        // Empty and absent values are omitted; PIPER_VOICE and MODEL must be missing.
        assert!(!map.contains_key("SYNCHRO_PIPER_VOICE"));
        assert!(!map.contains_key("SYNCHRO_WHISPER_MODEL"));
        assert_eq!(
            map.get("SYNCHRO_QWEN3_TTS_BIN").map(String::as_str),
            Some("C:/Synchro/qwen3/llama/llama-tts.exe")
        );
        assert_eq!(
            map.get("SYNCHRO_QWEN3_TTS_MODEL").map(String::as_str),
            Some("C:/Synchro/qwen3/models/m.gguf")
        );
        assert!(!map.contains_key("SYNCHRO_QWEN3_TTS_MMPROJ"));
        assert!(!map.contains_key("SYNCHRO_QWEN3_TTS_SPEAKER_FILE"));
        assert_eq!(map.len(), 4);
    }

    #[test]
    fn publish_tasks_snapshot_matches_active_queue() {
        let (tx, rx) = watch::channel(Status::new());
        let active = Some(ActiveTask {
            id: "a".into(),
            argv: vec!["git".into(), "status".into()],
            control: TaskControl::new(),
        });
        let queue: VecDeque<QueuedTask> = vec![QueuedTask {
            id: "b".into(),
            kind: TaskKind::Run {
                argv: vec!["python".into(), "-V".into()],
                cwd: PathBuf::from("."),
            },
            timeout: 60,
        }]
        .into_iter()
        .collect();
        publish_tasks(&tx, &rx, &active, &queue);
        let st = rx.borrow().clone();
        assert_eq!(st.tasks.len(), 2);
        assert_eq!(st.tasks[0].id, "a");
        assert_eq!(st.tasks[1].id, "b");
        // Existing fields are preserved, not clobbered.
        tx.send(Status {
            state: "connected".into(),
            detail: "x".into(),
            device_id: Some("d".into()),
            tasks: vec![],
            updated_at: 1,
        })
        .unwrap();
        publish_tasks(&tx, &rx, &active, &queue);
        let st = rx.borrow().clone();
        assert_eq!(st.state, "connected");
        assert_eq!(st.device_id.as_deref(), Some("d"));
        assert!(!st.tasks.is_empty());
    }

    #[test]
    fn skills_diff_incremental_merge_keeps_unrelated_keys() {
        let mut cache = SkillsCache::default();
        cache.skills.insert(
            "alpha".into(),
            UserSkill {
                key: "alpha".into(),
                name: Some("Alpha".into()),
                updated_at: Some("t0".into()),
            },
        );

        let frame = json!({
            "type": "skills_diff",
            "added": [{"key": "beta", "name": "Beta"}],
            "updated": [{"key": "alpha", "updated_at": "t1"}],
            "removed": [],
            "server_time": "2026-11-15T00:00:00Z",
        });
        merge_skills_diff(&mut cache, &frame, false);

        // Incremental merge never prunes unrelated keys.
        assert!(cache.skills.contains_key("alpha"));
        assert!(cache.skills.contains_key("beta"));
        assert_eq!(cache.skills["alpha"].updated_at.as_deref(), Some("t1"));
        assert_eq!(cache.skills["beta"].name.as_deref(), Some("Beta"));
        // server_time becomes the next since.
        assert_eq!(cache.server_time.as_deref(), Some("2026-11-15T00:00:00Z"));
    }

    #[test]
    fn skills_diff_full_refresh_replaces_cache_and_drops_missing() {
        let mut cache = SkillsCache::default();
        cache.skills.insert(
            "stale".into(),
            UserSkill {
                key: "stale".into(),
                name: None,
                updated_at: None,
            },
        );

        // Full refresh (requested with since=null): union replaces the cache,
        // so keys the server no longer sends are pruned.
        let frame = json!({
            "type": "skills_diff",
            "added": [{"key": "a"}],
            "updated": [{"key": "b", "name": "B"}],
            "removed": [],
            "server_time": "2026-11-15T00:00:01Z",
        });
        merge_skills_diff(&mut cache, &frame, true);

        assert_eq!(cache.skills.len(), 2);
        assert!(cache.skills.contains_key("a"));
        assert!(cache.skills.contains_key("b"));
        assert!(!cache.skills.contains_key("stale"));
    }

    #[test]
    fn skills_diff_ignores_malformed_arrays() {
        let mut cache = SkillsCache::default();
        cache.skills.insert(
            "only".into(),
            UserSkill {
                key: "only".into(),
                name: None,
                updated_at: None,
            },
        );

        let frame = json!({
            "type": "skills_diff",
            "added": "not-an-array",
            "updated": [{"no_key_here": true}],
            "server_time": "2026-11-15T00:00:02Z",
        });
        merge_skills_diff(&mut cache, &frame, false);

        // Non-array / key-less items are skipped; existing content is untouched.
        assert_eq!(cache.skills.len(), 1);
        assert!(cache.skills.contains_key("only"));
        // A server_time is still adopted when present.
        assert_eq!(cache.server_time.as_deref(), Some("2026-11-15T00:00:02Z"));
    }

    fn test_cfg() -> ExecConfig {
        ExecConfig {
            root: PathBuf::from("."),
            allow: vec![],
            allow_mcp: vec![],
            max_output: 4096,
            default_timeout: 60,
        }
    }

    #[test]
    fn skill_run_parses_into_skill_run_task_kind() {
        let frame = json!({
            "type": "task",
            "id": "t1",
            "kind": "skill_run",
            "tool": "run_python",
            "arguments": {"code": "print(1)"},
            "timeout_seconds": 30,
        });
        let task = build_skill_run(&frame, &test_cfg(), &["run_python".to_string()])
            .expect("well-formed skill_run parses");
        match &task.kind {
            TaskKind::SkillRun { tool, arguments } => {
                assert_eq!(tool, "run_python");
                assert_eq!(arguments["code"], "print(1)");
            }
            _ => panic!("expected SkillRun variant"),
        }
        assert_eq!(task.timeout, 30);
    }

    #[test]
    fn skill_run_missing_arguments_still_parses_then_runtime_errors() {
        // Only `tool` present: argument shape is validated later, at run time.
        let frame = json!({
            "type": "task",
            "id": "t2",
            "kind": "skill_run",
            "tool": "run_python",
        });
        let task = build_skill_run(&frame, &test_cfg(), &["run_python".to_string()])
            .expect("tool-only frame parses (arguments default to {})");
        let TaskKind::SkillRun { arguments, .. } = &task.kind else {
            panic!("expected SkillRun");
        };
        // No code/path: script_source must error rather than panic.
        let error = skill::script_source(arguments, Path::new(".")).unwrap_err();
        assert!(error.contains("missing arguments.code"));
    }

    #[test]
    fn skill_run_unknown_skill_is_rejected() {
        let frame = json!({
            "type": "task",
            "id": "t3",
            "kind": "skill_run",
            "tool": "evil_shell",
            "arguments": {},
        });
        let error = match build_skill_run(&frame, &test_cfg(), &["run_python".to_string()]) {
            Ok(_) => panic!("expected an error for an unknown skill"),
            Err(error) => error,
        };
        assert_eq!(error, skill::SKILL_NOT_ALLOWED);
    }
}
