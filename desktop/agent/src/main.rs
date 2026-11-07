//! Synchro desktop agent (Step 3, Э0 skeleton).
//!
//! Connects to the Synchro server over an outbound WebSocket, announces itself,
//! keeps the link alive with pings, and receives task envelopes. Execution is
//! intentionally not implemented yet (read-only skeleton): tasks are logged and
//! acknowledged. Reconnects with exponential backoff.

use std::time::Duration;

use anyhow::Result;
use clap::Parser;
use futures_util::{SinkExt, StreamExt};
use serde_json::{json, Value};
use tokio::time::{interval, MissedTickBehavior};
use tokio_tungstenite::{connect_async, tungstenite::Message};
use tracing::{info, warn};

const PROTOCOL_VERSION: u32 = 1;
const PING_INTERVAL: Duration = Duration::from_secs(20);
const MAX_BACKOFF: Duration = Duration::from_secs(60);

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

    /// Where the agent writes its status JSON (read by the desktop window).
    #[arg(long, env = "SYNCHRO_AGENT_STATUS_FILE")]
    status_file: Option<std::path::PathBuf>,

    /// A file whose presence asks the agent to stop all tasks ("стоп-кран").
    #[arg(long, env = "SYNCHRO_AGENT_STOP_FILE")]
    stop_file: Option<std::path::PathBuf>,
}

#[tokio::main]
async fn main() -> Result<()> {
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

fn state_dir() -> std::path::PathBuf {
    if let Some(dir) = std::env::var_os("LOCALAPPDATA") {
        return std::path::PathBuf::from(dir).join("Synchro");
    }
    if let Some(dir) = std::env::var_os("XDG_RUNTIME_DIR") {
        return std::path::PathBuf::from(dir).join("synchro");
    }
    std::env::temp_dir().join("synchro")
}

fn write_status(path: &std::path::Path, state: &str, detail: &str) {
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

fn stop_requested(path: &std::path::Path) -> bool {
    path.exists()
}

async fn run_session(
    args: &Args,
    status_file: &std::path::Path,
    stop_file: &std::path::Path,
) -> Result<()> {
    info!(server = %args.server, "connecting");
    let (socket, _response) = connect_async(&args.server).await?;
    let (mut write, mut read) = socket.split();

    let hello = json!({
        "type": "hello",
        "protocol_version": PROTOCOL_VERSION,
        "device_key": args.device_key,
        "name": args.name,
    });
    write.send(Message::Text(hello.to_string())).await?;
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
                write.send(Message::Text(ping.to_string())).await?;
            }
            incoming = read.next() => {
                let Some(frame) = incoming else { break };
                let frame = frame?;
                match frame {
                    Message::Text(text) => {
                        if handle_message(&text, &mut write).await? {
                            return Ok(());
                        }
                    }
                    Message::Ping(payload) => write.send(Message::Pong(payload)).await?,
                    Message::Close(_) => return Ok(()),
                    _ => {}
                }
            }
        }
    }

    Ok(())
}

/// Returns `true` when the server asked the agent to stop.
async fn handle_message<S>(text: &str, write: &mut S) -> Result<bool>
where
    S: SinkExt<Message> + Unpin,
    S::Error: std::error::Error + Send + Sync + 'static,
{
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
            write.send(Message::Text(pong.to_string())).await?;
        }
        Some("task") => {
            let id = value.get("id").cloned().unwrap_or(Value::Null);
            // Э0: execution is not implemented yet — acknowledge and log only.
            info!(task = %id, "received task (read-only skeleton)");
            let ack = json!({"type": "task_ack", "id": id, "status": "accepted"});
            write.send(Message::Text(ack.to_string())).await?;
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

fn now_millis() -> u128 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_millis())
        .unwrap_or(0)
}
