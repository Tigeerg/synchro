//! Async IPC server run inside the `synchro-agent` daemon.
//!
//! Owns a `TcpListener` on `127.0.0.1`, authenticates connections with the
//! control-file token, then streams live [`Status`] snapshots and forwards
//! `stop_all` requests to the agent's stop channel.

use std::path::Path;
use std::sync::Arc;

use anyhow::{Context, Result};
use serde_json::json;
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::net::{TcpListener, TcpStream};
use tokio::sync::{mpsc, watch};

use crate::control::{self, ControlFile};
use crate::proto;
use crate::Status;

/// Spawn the IPC server. `status_rx` is the daemon's live status feed and
/// `stop_tx` receives a unit when a client requests "стоп-кран".
pub async fn serve(
    dir: &Path,
    status_rx: watch::Receiver<Status>,
    stop_tx: mpsc::UnboundedSender<()>,
) -> Result<()> {
    let (port, token) = control::prepare(dir)?;
    let listener = TcpListener::bind(("127.0.0.1", port))
        .await
        .with_context(|| format!("failed to bind 127.0.0.1:{port}"))?;

    let record = ControlFile {
        port,
        token: token.clone(),
        pid: std::process::id(),
    };
    control::write_record(dir, &record).context("write IPC control file")?;

    tracing::info!(port, "IPC control file written; waiting for window");

    let stop_tx = Arc::new(stop_tx);
    loop {
        let (socket, peer) = match listener.accept().await {
            Ok(accepted) => accepted,
            Err(error) => {
                tracing::warn!(%error, "IPC accept failed");
                continue;
            }
        };
        let stop_tx = Arc::clone(&stop_tx);
        let status_rx = status_rx.clone();
        let token = token.clone();
        tokio::spawn(async move {
            if let Err(error) = handle_conn(socket, peer, &token, status_rx, &stop_tx).await {
                tracing::debug!(%error, "IPC connection closed");
            }
        });
    }
}

/// Serve a single subscriber connection: authenticate, send current status,
/// then stream updates and answer stop requests until the client or status feed
/// goes away.
async fn handle_conn(
    socket: TcpStream,
    peer: std::net::SocketAddr,
    token: &str,
    mut status_rx: watch::Receiver<Status>,
    stop_tx: &mpsc::UnboundedSender<()>,
) -> Result<()> {
    let (read, write) = socket.into_split();
    let mut writer = write;
    let mut reader = BufReader::new(read);

    // First frame must be `{"type":"hello","token":"..."}`.
    let mut line = String::new();
    if reader.read_line(&mut line).await? == 0 {
        return Ok(());
    }
    if line.len() > proto::MAX_FRAME {
        tracing::warn!(%peer, "IPC hello frame too large");
        return Ok(());
    }
    let frame: serde_json::Value = serde_json::from_str(&line).context("malformed hello")?;
    let presented = frame
        .get("type")
        .and_then(|v| v.as_str())
        .unwrap_or_default();
    let presented_token = frame.get("token").and_then(|v| v.as_str()).unwrap_or("");

    if presented != proto::HELLO || !timing_safe_equal(presented_token, token) {
        tracing::warn!(%peer, "IPC auth rejected");
        return Ok(()); // drop the connection
    }

    // Next frame: subscribe, then start the read/send loop.
    let mut line = String::new();
    if reader.read_line(&mut line).await? == 0 {
        return Ok(());
    }
    let sub: serde_json::Value = serde_json::from_str(&line).context("malformed subscribe")?;
    let sub_type = sub.get("type").and_then(|v| v.as_str()).unwrap_or_default();
    if sub_type != proto::SUBSCRIBE {
        tracing::warn!(%peer, "IPC expected subscribe");
        return Ok(());
    }

    // Push the current snapshot immediately.
    let initial = status_rx.borrow_and_update().clone();
    send_status(&mut writer, &initial).await?;

    // Reader task: forward every client frame into a channel so framing is
    // isolated from the status stream (and no buffer is shared across the two).
    let (frame_tx, mut frame_rx) = mpsc::unbounded_channel::<String>();
    tokio::spawn(async move {
        let mut reader = reader;
        let mut buf = String::new();
        loop {
            buf.clear();
            match reader.read_line(&mut buf).await {
                Ok(0) => break,
                Ok(_) if buf.len() > proto::MAX_FRAME => break,
                Ok(_) => {
                    if frame_tx.send(buf.trim_end().to_string()).is_err() {
                        break;
                    }
                }
                Err(_) => break,
            }
        }
    });

    loop {
        tokio::select! {
            changed = status_rx.changed() => {
                match changed {
                    Ok(()) => {
                        let status = status_rx.borrow_and_update().clone();
                        send_status(&mut writer, &status).await?;
                    }
                    Err(_) => return Ok(()), // status feed dropped (daemon exiting)
                }
            }
            frame = frame_rx.recv() => {
                let Some(text) = frame else { return Ok(()) }; // reader closed
                let value: serde_json::Value =
                    serde_json::from_str(&text).context("malformed IPC frame")?;
                if value.get("type").and_then(|v| v.as_str()) == Some(proto::STOP_ALL) {
                    tracing::info!(%peer, "IPC stop_all requested by window");
                    let _ = stop_tx.send(());
                    send_frame(
                        &mut writer,
                        &json!({"type": proto::ACK, "op": proto::STOP_ALL, "ok": true}),
                    )
                    .await?;
                }
            }
        }
    }
}

async fn send_status(writer: &mut tokio::net::tcp::OwnedWriteHalf, status: &Status) -> Result<()> {
    send_frame(writer, &json!({"type": proto::STATUS, "status": status})).await
}

async fn send_frame(
    writer: &mut tokio::net::tcp::OwnedWriteHalf,
    value: &serde_json::Value,
) -> Result<()> {
    let mut buf = serde_json::to_vec(value).context("serialize frame")?;
    buf.push(b'\n');
    writer.write_all(&buf).await?;
    Ok(())
}

/// Constant-time-ish token comparison (both are hex strings; length equal).
fn timing_safe_equal(a: &str, b: &str) -> bool {
    if a.len() != b.len() {
        return false;
    }
    a.as_bytes()
        .iter()
        .zip(b.as_bytes())
        .fold(0u8, |acc, (x, y)| acc | (x ^ y))
        == 0
}

#[cfg(test)]
mod tests {
    use super::*;
    use tokio::io::{AsyncReadExt, AsyncWriteExt};
    use tokio::sync::watch;

    fn temp_dir() -> std::path::PathBuf {
        std::env::temp_dir().join(format!("synchro-ipc-srv-{}", std::process::id()))
    }

    /// Connect as a subscriber. (Kept for future reuse; not called today.)
    #[tokio::test]
    async fn rejects_bad_token_and_serves_good_client() {
        let dir = temp_dir();
        std::fs::create_dir_all(&dir).unwrap();

        let (status_tx, status_rx) = watch::channel(crate::Status::new());
        let (stop_tx, mut stop_rx) = mpsc::unbounded_channel::<()>();

        let dir_serve = dir.clone();
        let server = tokio::spawn(async move {
            serve(&dir_serve, status_rx, stop_tx).await.unwrap();
        });

        // Read the control file to learn the real port + token (retry briefly
        // since `serve` writes it asynchronously).
        let record = tokio::time::timeout(std::time::Duration::from_secs(3), async {
            loop {
                if let Ok(record) = control::read_record(&dir) {
                    break record;
                }
                tokio::time::sleep(std::time::Duration::from_millis(20)).await;
            }
        })
        .await
        .expect("control file written by server");
        let addr = format!("127.0.0.1:{}", record.port);

        // 1) A client with the wrong token must be dropped without a frame.
        let bad = tokio::net::TcpStream::connect(&addr).await.unwrap();
        let (mut r, mut w) = bad.into_split();
        w.write_all(b"{\"type\":\"hello\",\"token\":\"wrong!\"}\n")
            .await
            .unwrap();
        let _ = tokio::time::timeout(
            std::time::Duration::from_millis(300),
            r.read(&mut [0u8; 16]),
        )
        .await;
        // Stream closed (0) because auth failed.
        let mut probe = [0u8; 4];
        let n = r.read(&mut probe).await.unwrap_or(0);
        assert_eq!(n, 0, "server must drop unauthenticated clients");
        let good = tokio::net::TcpStream::connect(&addr).await.unwrap();
        let (gr, mut gw) = good.into_split();
        let mut gr = tokio::io::BufReader::new(gr);
        gw.write_all(format!("{{\"type\":\"hello\",\"token\":\"{}\"}}\n", record.token).as_bytes())
            .await
            .unwrap();
        gw.write_all(format!("{{\"type\":\"{}\"}}\n", proto::SUBSCRIBE).as_bytes())
            .await
            .unwrap();

        // First frame is the current status.
        let mut line = String::new();
        gr.read_line(&mut line).await.unwrap();
        let first: serde_json::Value = serde_json::from_str(&line).unwrap();
        assert_eq!(first["type"], proto::STATUS);
        assert_eq!(first["status"]["state"], "unknown");

        // Request stop_all; server must ack and forward to the daemon.
        gw.write_all(format!("{{\"type\":\"{}\"}}\n", proto::STOP_ALL).as_bytes())
            .await
            .unwrap();

        // The client must receive an ack (proves the server read the frame).
        let mut ack_line = String::new();
        let ack = tokio::time::timeout(
            std::time::Duration::from_secs(2),
            gr.read_line(&mut ack_line),
        )
        .await
        .expect("ack received")
        .unwrap();
        assert!(ack > 0, "ack frame should be non-empty");
        let ack_frame: serde_json::Value = serde_json::from_str(&ack_line).unwrap();
        assert_eq!(ack_frame["type"], proto::ACK);
        assert_eq!(ack_frame["op"], proto::STOP_ALL);

        // ...and the daemon's stop channel must have been signalled.
        let forwarded: Option<()> =
            tokio::time::timeout(std::time::Duration::from_secs(2), stop_rx.recv())
                .await
                .expect("stop forwarded");
        assert!(forwarded.is_some(), "stop must be forwarded to the daemon");

        // Push a status update; the subscribed client must receive it.
        let st = Status {
            state: "connected".into(),
            detail: "ок".into(),
            device_id: Some("dev-1".into()),
            tasks: vec![crate::TaskInfo {
                id: "t1".into(),
                argv: vec!["git".into(), "status".into()],
            }],
            updated_at: 1,
        };
        status_tx.send(st).unwrap();
        let mut upd = String::new();
        gr.read_line(&mut upd).await.unwrap();
        let upd_frame: serde_json::Value = serde_json::from_str(&upd).unwrap();
        assert_eq!(upd_frame["status"]["state"], "connected");
        assert_eq!(upd_frame["status"]["device_id"], "dev-1");
        assert_eq!(upd_frame["status"]["tasks"][0]["id"], "t1");

        server.abort();
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn timing_safe_equal_matches_and_mismatches() {
        assert!(timing_safe_equal("abc", "abc"));
        assert!(!timing_safe_equal("abc", "abd"));
        assert!(!timing_safe_equal("abc", "abcd"));
        assert!(!timing_safe_equal("abc", ""));
    }
}
