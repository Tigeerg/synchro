//! Minimal LSP client transport (Step 3, Э3).
//!
//! Implements the base protocol framing (`Content-Length: N\r\n\r\n<body>`) and
//! incremental decoding. The agent will spawn a language server (pyright, clangd,
//! rust-analyzer) and use this to speak JSON-RPC with it. No Python is involved:
//! language servers are independent subprocesses.

use std::io::{BufReader, Read, Write};
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};

use anyhow::{anyhow, Result};
use serde_json::Value;

/// Encode a JSON-RPC message with the LSP base-protocol header.
pub fn encode_message(value: &Value) -> Result<Vec<u8>> {
    let body = serde_json::to_vec(value)?;
    let mut out = format!("Content-Length: {}\r\n\r\n", body.len()).into_bytes();
    out.extend_from_slice(&body);
    Ok(out)
}

/// Incremental decoder for the LSP base protocol.
#[derive(Default)]
pub struct MessageDecoder {
    buffer: Vec<u8>,
}

impl MessageDecoder {
    pub fn new() -> Self {
        Self::default()
    }

    /// Feed raw bytes read from the server; returns every complete message.
    pub fn push(&mut self, bytes: &[u8]) -> Result<Vec<Value>> {
        self.buffer.extend_from_slice(bytes);
        let mut messages = Vec::new();

        while let Some(header_end) = find_subsequence(&self.buffer, b"\r\n\r\n") {
            let header = &self.buffer[..header_end];
            let length = parse_content_length(header)?;
            let body_start = header_end + 4;
            if self.buffer.len() < body_start + length {
                break;
            }
            let body = &self.buffer[body_start..body_start + length];
            let value: Value = serde_json::from_slice(body)?;
            messages.push(value);
            self.buffer.drain(..body_start + length);
        }
        Ok(messages)
    }
}

fn parse_content_length(header: &[u8]) -> Result<usize> {
    let text = std::str::from_utf8(header)?;
    for line in text.split("\r\n") {
        let Some((name, value)) = line.split_once(':') else {
            continue;
        };
        if name.trim().eq_ignore_ascii_case("Content-Length") {
            return value
                .trim()
                .parse::<usize>()
                .map_err(|error| anyhow!("invalid Content-Length: {error}"));
        }
    }
    Err(anyhow!("missing Content-Length header"))
}

fn find_subsequence(haystack: &[u8], needle: &[u8]) -> Option<usize> {
    haystack
        .windows(needle.len())
        .position(|window| window == needle)
}

/// A spawned language server with framed stdin/stdout.
pub struct LspClient {
    child: Child,
    stdin: ChildStdin,
    reader: BufReader<ChildStdout>,
    decoder: MessageDecoder,
    next_id: i64,
}

impl LspClient {
    /// Spawn a language server executable.
    pub fn spawn(program: &str, args: &[String]) -> Result<Self> {
        let mut child = Command::new(program)
            .args(args)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()?;
        let stdin = child.stdin.take().ok_or_else(|| anyhow!("no stdin"))?;
        let stdout = child.stdout.take().ok_or_else(|| anyhow!("no stdout"))?;
        Ok(Self {
            child,
            stdin,
            reader: BufReader::new(stdout),
            decoder: MessageDecoder::new(),
            next_id: 1,
        })
    }

    /// Send a request and return its id (the caller reads the response later).
    pub fn send_request(&mut self, method: &str, params: Value) -> Result<i64> {
        let id = self.next_id;
        self.next_id += 1;
        let message = serde_json::json!({
            "jsonrpc": "2.0",
            "id": id,
            "method": method,
            "params": params
        });
        self.write(&message)
            .map_err(|e| anyhow!("write failed: {e}"))?;
        Ok(id)
    }

    /// Send a notification (no id).
    pub fn send_notification(&mut self, method: &str, params: Value) -> Result<()> {
        let message = serde_json::json!({
            "jsonrpc": "2.0",
            "method": method,
            "params": params
        });
        self.write(&message)
            .map_err(|e| anyhow!("write failed: {e}"))
    }

    fn write(&mut self, message: &Value) -> Result<()> {
        self.stdin.write_all(&encode_message(message)?)?;
        self.stdin.flush()?;
        Ok(())
    }

    /// Read one complete message, blocking until it arrives.
    pub fn read_message(&mut self) -> Result<Value> {
        loop {
            let mut chunk = [0u8; 4096];
            let read = self.reader.read(&mut chunk)?;
            if read == 0 {
                return Err(anyhow!("language server closed the stream"));
            }
            let messages = self.decoder.push(&chunk[..read])?;
            if let Some(first) = messages.into_iter().next() {
                return Ok(first);
            }
        }
    }

    /// True while the language server process is still running.
    pub fn is_alive(&mut self) -> bool {
        matches!(self.child.try_wait(), Ok(None))
    }

    /// Terminate the language server.
    pub fn shutdown(mut self) -> Result<()> {
        let _ = self.child.kill();
        let _ = self.child.wait();
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn encodes_content_length_header() {
        let bytes = encode_message(&serde_json::json!({"a": 1})).unwrap();
        let text = String::from_utf8(bytes.clone()).unwrap();
        assert!(text.starts_with("Content-Length: "));
        assert!(text.contains("\r\n\r\n"));
        let body = r#"{"a":1}"#;
        assert!(text.ends_with(body));
    }

    #[test]
    fn decodes_single_message() {
        let mut decoder = MessageDecoder::new();
        let bytes = encode_message(&serde_json::json!({"jsonrpc":"2.0","id":1})).unwrap();
        let messages = decoder.push(&bytes).unwrap();
        assert_eq!(messages.len(), 1);
        assert_eq!(messages[0]["id"], 1);
    }

    #[test]
    fn decodes_two_messages_and_partial_tail() {
        let mut decoder = MessageDecoder::new();
        let first = encode_message(&serde_json::json!({"id": 1})).unwrap();
        let second = encode_message(&serde_json::json!({"id": 2})).unwrap();
        let mut all = first.clone();
        all.extend_from_slice(&second);
        // Split in the middle of the second message's body.
        let split = first.len() + second.len() / 2;
        let messages = decoder.push(&all[..split]).unwrap();
        assert_eq!(messages.len(), 1);
        assert_eq!(messages[0]["id"], 1);
        let rest = decoder.push(&all[split..]).unwrap();
        assert_eq!(rest.len(), 1);
        assert_eq!(rest[0]["id"], 2);
    }

    #[test]
    fn rejects_missing_content_length() {
        let mut decoder = MessageDecoder::new();
        assert!(decoder.push(b"X-Test: 1\r\n\r\n{}").is_err());
    }
}
