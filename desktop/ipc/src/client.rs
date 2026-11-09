//! Blocking (`std::net`) IPC client for the desktop window.
//!
//! The window has no async runtime — it runs inside Slint's event loop with a
//! `Timer`. So the client is deliberately synchronous: it performs short,
//! time-boxed operations (`connect`, `read_status`, `stop_all`) that the window
//! drives once per tick. The socket is non-blocking once connected, so reads
//! never stall the UI thread.

use std::io::{BufRead, BufReader, Write};
use std::net::{TcpStream, ToSocketAddrs};
use std::path::Path;
use std::time::Duration;

use anyhow::{bail, Context, Result};
use serde_json::json;

use crate::control;
use crate::proto;
use crate::Status;

/// A connected (and subscribed) view of the agent daemon.
pub struct IpcClient {
    reader: BufReader<TcpStream>,
    writer: TcpStream,
    /// The status snapshot captured on connect (already pushed by the server).
    pending_status: Option<Status>,
}

impl IpcClient {
    /// Try to reach a running agent in `dir` and subscribe.
    ///
    /// Fails fast with an error when no agent is up, so the window can show
    /// "агент не запущен" on that same tick.
    pub fn connect(dir: &Path) -> Result<Self> {
        let record = control::read_record(dir)?;
        let addr = format!("127.0.0.1:{}", record.port);
        let addrs: Vec<_> = addr
            .to_socket_addrs()
            .context("resolve IPC address")?
            .collect();
        let addr = addrs
            .first()
            .ok_or_else(|| anyhow::anyhow!("no IPC address"))?;

        let stream =
            TcpStream::connect_timeout(addr, Duration::from_millis(proto::CLIENT_TIMEOUT_MS))
                .context("agent not reachable over IPC")?;
        stream.set_nonblocking(true).context("set non-blocking")?;
        let writer = stream.try_clone().context("clone IPC stream")?;

        let mut client = IpcClient {
            reader: BufReader::new(stream),
            writer,
            pending_status: None,
        };

        write_line(
            &mut client.writer,
            &json!({"type": proto::HELLO, "token": record.token}),
        )?;
        write_line(&mut client.writer, &json!({"type": proto::SUBSCRIBE}))?;

        // Wait for the initial status frame (proves auth succeeded).
        client
            .wait_initial_status()
            .context("IPC authentication failed")?;
        Ok(client)
    }

    /// Read buffered status frames, returning the latest `Status` (or the
    /// initial one) or `None` when the socket is idle. `Err` means the agent
    /// went away and the caller should drop this client and retry.
    pub fn read_status(&mut self) -> Result<Option<Status>> {
        let mut latest = self.pending_status.take();
        loop {
            match self.read_available()? {
                Some(status) => latest = Some(status),
                None => return Ok(latest),
            }
        }
    }

    /// Send a "стоп-кран" request and wait briefly for the ack.
    pub fn stop_all(&mut self) -> Result<bool> {
        write_line(&mut self.writer, &json!({"type": proto::STOP_ALL}))?;
        let deadline = std::time::Instant::now() + Duration::from_millis(proto::CLIENT_TIMEOUT_MS);
        loop {
            let mut line = String::new();
            match self.reader.read_line(&mut line) {
                Ok(0) => return Ok(false),
                Ok(_) if line.trim().is_empty() => {}
                Ok(_) => {
                    let frame: serde_json::Value =
                        serde_json::from_str(&line).context("bad ack frame")?;
                    if frame["type"] == proto::ACK && frame["op"] == proto::STOP_ALL {
                        return Ok(frame["ok"].as_bool().unwrap_or(false));
                    }
                }
                Err(ref error)
                    if error.kind() == std::io::ErrorKind::WouldBlock
                        || error.kind() == std::io::ErrorKind::TimedOut =>
                {
                    if std::time::Instant::now() >= deadline {
                        return Ok(true); // assume accepted if ack not yet seen
                    }
                }
                Err(error) => return Err(error).context("IPC ack read failed"),
            }
        }
    }

    /// Block (bounded) until the first status frame arrives after subscribing.
    fn wait_initial_status(&mut self) -> Result<()> {
        let deadline = std::time::Instant::now() + Duration::from_millis(proto::CLIENT_TIMEOUT_MS);
        loop {
            if let Some(status) = self.read_available()? {
                self.pending_status = Some(status);
                return Ok(());
            }
            if std::time::Instant::now() >= deadline {
                bail!("timeout waiting for agent status");
            }
            std::thread::sleep(Duration::from_millis(10));
        }
    }

    /// Read every currently-buffered frame and return the last Status seen.
    fn read_available(&mut self) -> Result<Option<Status>> {
        let mut line = String::new();
        match self.reader.read_line(&mut line) {
            Ok(0) => bail!("IPC connection closed"),
            Ok(_) if line.trim().is_empty() => Ok(None),
            Ok(_) => {
                let frame: serde_json::Value =
                    serde_json::from_str(&line).context("malformed IPC frame")?;
                if frame["type"] == proto::STATUS {
                    Ok(Some(
                        serde_json::from_value(frame["status"].clone()).context("bad status")?,
                    ))
                } else {
                    Ok(None)
                }
            }
            Err(ref error)
                if error.kind() == std::io::ErrorKind::WouldBlock
                    || error.kind() == std::io::ErrorKind::TimedOut =>
            {
                Ok(None)
            }
            Err(error) => Err(error).context("IPC read failed"),
        }
    }
}

fn write_line(writer: &mut impl Write, value: &serde_json::Value) -> Result<()> {
    let mut line = serde_json::to_vec(value).context("serialize IPC frame")?;
    line.push(b'\n');
    writer.write_all(&line).context("send IPC frame")?;
    writer.flush().context("flush IPC frame")?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn write_line_terminates_with_newline() {
        let mut out = Vec::new();
        write_line(&mut out, &json!({"type": "ping"})).unwrap();
        let text = String::from_utf8(out).unwrap();
        assert!(text.ends_with('\n'));
        assert!(text.contains("\"ping\""));
    }

    #[test]
    fn connect_fails_when_no_agent() {
        let dir = std::env::temp_dir().join(format!("synchro-ipc-none-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        assert!(IpcClient::connect(&dir).is_err());
        let _ = std::fs::remove_dir_all(&dir);
    }
}
