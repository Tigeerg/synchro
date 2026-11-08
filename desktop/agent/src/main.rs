//! Synchro desktop agent (Step 3, Э2).
//!
//! Connects to the Synchro server over an outbound WebSocket and executes
//! `run` tasks safely: commands are validated against an allowlist, confined
//! to a root working directory, run without a shell, under a time limit and
//! with output truncation. Reconnects with exponential backoff.

mod exec;

use std::collections::VecDeque;
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use anyhow::Result;
use clap::Parser;
use futures_util::{SinkExt, StreamExt};
use serde_json::{json, Value};
use tokio::io::AsyncReadExt;
use tokio::process::Command;
use tokio::sync::mpsc;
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
    #[arg(long, env = "SYNCHRO_AGENT_URL")]
    server: String,

    /// Device key issued by the server.
    #[arg(long, env = "SYNCHRO_DEVICE_KEY")]
    device_key: String,

    /// Human-readable device name.
    #[arg(long, env = "SYNCHRO_DEVICE_NAME", default_value = "desktop")]
    name: String,

    /// Working root directory for agent tasks (defaults to the current dir).
    #[arg(long, env = "SYNCHRO_AGENT_ROOT", default_value = ".")]
    root: PathBuf,

    /// Allowed executable name (bare name, no path). Repeatable; the
    /// SYNCHRO_AGENT_ALLOW_COMMANDS env var may carry a comma-separated list.
    #[arg(
        long = "allow-command",
        env = "SYNCHRO_AGENT_ALLOW_COMMANDS",
        value_delimiter = ',',
        action = clap::ArgAction::Append
    )]
    allow_commands: Vec<String>,

    /// Maximum captured output bytes per task before truncation.
    #[arg(long, default_value_t = DEFAULT_MAX_OUTPUT_BYTES)]
    max_output_bytes: usize,

    /// Default per-task timeout in seconds when the server sends none.
    #[arg(long, default_value_t = DEFAULT_TIMEOUT_SECONDS)]
    default_timeout: u64,

    /// Where the agent writes its status JSON (read by the desktop window).
    #[arg(long, env = "SYNCHRO_AGENT_STATUS_FILE")]
    status_file: Option<PathBuf>,

    /// A file whose presence asks the agent to stop all tasks ("стоп-кран").
    #[arg(long, env = "SYNCHRO_AGENT_STOP_FILE")]
    stop_file: Option<PathBuf>,
}

/// Immutable execution configuration shared by all task runs.
#[derive(Clone)]
struct ExecConfig {
    root: PathBuf,
    allow: Vec<String>,
    max_output: usize,
    default_timeout: u64,
}

/// A validated, ready-to-run task.
#[derive(Clone)]
struct QueuedTask {
    id: String,
    argv: Vec<String>,
    cwd: PathBuf,
    timeout: u64,
}

/// Messages handled by the single-threaded task executor.
enum ExecMsg {
    Task { task: QueuedTask },
    Cancel { id: String },
    Finished { id: String },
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
    control: TaskControl,
}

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

    let args = Args::parse();
    let state_dir = state_dir();
    let status_file = args
        .status_file
        .clone()
        .unwrap_or_else(|| state_dir.join("agent-status.json"));
    let stop_file = args
        .stop_file
        .clone()
        .unwrap_or_else(|| state_dir.join("agent-stop.flag"));
    let _ = std::fs::create_dir_all(&state_dir);
    let mut backoff = Duration::from_secs(1);

    loop {
        match run_session(&args, &status_file, &stop_file).await {
            Ok(()) => {
                info!("connection closed by server; reconnecting");
                backoff = Duration::from_secs(1);
            }
            Err(error) => {
                warn!(%error, "connection failed; retrying");
            }
        }
        write_status(&status_file, "disconnected", "Нет соединения с сервером");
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

fn write_status(path: &Path, state: &str, detail: &str) {
    let payload = json!({
        "state": state,
        "detail": detail,
        "updated_at": now_millis(),
        "protocol_version": PROTOCOL_VERSION,
    });
    if let Err(error) = std::fs::write(path, payload.to_string()) {
        warn!(%error, "failed to write agent status");
    }
}

fn stop_requested(path: &Path) -> bool {
    path.exists()
}

async fn run_session(args: &Args, status_file: &Path, stop_file: &Path) -> Result<()> {
    info!(server = %args.server, "connecting");
    let (socket, _response) = connect_async(&args.server).await?;
    let (mut write, mut read) = socket.split();

    let (out_tx, mut out_rx) = mpsc::unbounded_channel::<OutMsg>();
    let (exec_tx, exec_rx) = mpsc::unbounded_channel::<ExecMsg>();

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
    let cfg = ExecConfig {
        root,
        allow: args.allow_commands.iter().map(String::clone).collect(),
        max_output: args.max_output_bytes,
        default_timeout: args.default_timeout.clamp(1, MAX_TIMEOUT_SECONDS),
    };
    let executor = tokio::spawn(executor_loop(
        exec_rx,
        exec_tx.clone(),
        out_tx.clone(),
        cfg.clone(),
    ));
    std::mem::drop(executor);

    let hello = json!({
        "type": "hello",
        "protocol_version": PROTOCOL_VERSION,
        "device_key": args.device_key,
        "name": args.name,
    });
    let _ = out_tx.send(OutMsg::Text(hello.to_string()));
    write_status(status_file, "connected", "Подключено к серверу");
    info!("hello sent");

    let mut ticker = interval(PING_INTERVAL);
    ticker.set_missed_tick_behavior(MissedTickBehavior::Delay);
    let mut stop_ticker = interval(Duration::from_secs(1));
    stop_ticker.set_missed_tick_behavior(MissedTickBehavior::Delay);

    loop {
        tokio::select! {
            _ = stop_ticker.tick() => {
                if stop_requested(stop_file) {
                    let _ = std::fs::remove_file(stop_file);
                    write_status(status_file, "stopped", "Все задачи остановлены (стоп-кран)");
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
                        if handle_inbound(&text, &out_tx, &exec_tx, &cfg).await? {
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
        Some("task") => {
            let id = value
                .get("id")
                .and_then(Value::as_str)
                .unwrap_or_default()
                .to_string();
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

            let timeout = value
                .get("timeout_seconds")
                .and_then(Value::as_i64)
                .map(exec::clamp_timeout)
                .unwrap_or(cfg.default_timeout)
                .clamp(1, MAX_TIMEOUT_SECONDS);

            let task = QueuedTask {
                id: id.clone(),
                argv,
                cwd: resolved,
                timeout,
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
        other => {
            warn!(kind = ?other, "unhandled frame");
        }
    }

    Ok(false)
}

/// Single-threaded executor: runs at most one task at a time, queueing the rest.
async fn executor_loop(
    mut rx: mpsc::UnboundedReceiver<ExecMsg>,
    notify: mpsc::UnboundedSender<ExecMsg>,
    out: mpsc::UnboundedSender<OutMsg>,
    cfg: ExecConfig,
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
            }
            ExecMsg::Finished { id } => {
                if active.as_ref().is_some_and(|a| a.id == id) {
                    active = None;
                    if let Some(next) = queue.pop_front() {
                        active = Some(spawn_active(next, notify.clone(), out.clone(), cfg.clone()));
                    }
                }
            }
        }
    }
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
    tokio::spawn(async move {
        run_task(&task, notify, out, run_control, cfg).await;
    });
    ActiveTask { id, control }
}

async fn run_task(
    task: &QueuedTask,
    notify: mpsc::UnboundedSender<ExecMsg>,
    out: mpsc::UnboundedSender<OutMsg>,
    control: TaskControl,
    cfg: ExecConfig,
) {
    info!(task = %task.id, argv = ?task.argv, "executing task");

    let mut cmd = Command::new(&task.argv[0]);
    cmd.args(&task.argv[1..])
        .current_dir(&task.cwd)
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

fn notify_finished(notify: &mpsc::UnboundedSender<ExecMsg>, id: &str) {
    let _ = notify.send(ExecMsg::Finished { id: id.to_string() });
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

fn now_millis() -> u128 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_millis())
        .unwrap_or(0)
}
