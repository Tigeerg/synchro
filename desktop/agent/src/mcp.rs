//! MCP (`kind=mcp`) task execution for the Synchro agent (Step 3, Д1).
//!
//! Spawns the local `synchro-mcp` binary over stdio and drives the JSON-RPC 2.0
//! exchange: `initialize`, then `tools/call` for the requested tool. Everything
//! here is deliberate about the two safety properties the server relies on:
//!
//! - the `tool` name must come from the agent's allowlist (never a raw path);
//! - `arguments` travel as a JSON object over stdio (no shell, no string
//!   interpolation), and the child runs under `SYNCHRO_MCP_ROOT` with a
//!   secret-free environment so it cannot escape the sandbox.
//!
//! The pure helpers (`validate_tool`, frame builders, `extract_result`,
//! `output_for_tool`, `match_response_id`) are unit-tested; anything that
//! spawns a real subprocess (`spawn_mcp`) only degrades to a clean error when
//! `synchro-mcp` is missing, so tests pass without whisper/Piper installed.

use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::time::Instant;

use serde_json::{json, Value};
use tokio::io::{AsyncBufReadExt, AsyncWriteExt};
use tokio::process::{Child, Command};

/// Default set of MCP tools the agent may invoke for `kind=mcp` tasks.
pub const DEFAULT_MCP_TOOLS: &[&str] = &[
    "speech.stt",
    "speech.tts",
    "audio.preprocess",
    "sys_info",
    "fs_list",
    "fs_read",
];

/// The exact error the task requires when a `tool` is not allowed.
pub const TOOL_NOT_ALLOWED: &str = "tool not allowed";

/// JSON-RPC protocol version spoken by `synchro-mcp`.
pub const PROTOCOL_VERSION: &str = "2024-11-05";

/// Locate the `synchro-mcp` binary next to the agent executable, mirroring how
/// the desktop client launches `synchro-agent`.
pub fn mcp_bin_path() -> PathBuf {
    let dir = std::env::current_exe()
        .ok()
        .and_then(|p| p.parent().map(Path::to_path_buf))
        .unwrap_or_default();
    #[cfg(windows)]
    {
        dir.join("synchro-mcp.exe")
    }
    #[cfg(not(windows))]
    {
        dir.join("synchro-mcp")
    }
}

/// Validate a parsed `tool` name against the MCP allowlist.
///
/// Rules: non-empty, no NUL byte, no path separators, and must appear in
/// `allow`. Tool names here are dotted identifiers (e.g. `speech.stt`).
pub fn validate_tool(tool: &str, allow: &[String]) -> Result<(), String> {
    if tool.is_empty() {
        return Err("empty tool name".to_string());
    }
    if tool.contains('\0') {
        return Err("NUL byte in tool name".to_string());
    }
    if tool.contains('/') || tool.contains('\\') {
        return Err("tool name must not contain a path".to_string());
    }
    if !allow.iter().any(|candidate| candidate == tool) {
        return Err(TOOL_NOT_ALLOWED.to_string());
    }
    Ok(())
}

/// Build the JSON-RPC `initialize` request.
pub fn build_initialize(id: u64) -> Value {
    json!({
        "jsonrpc": "2.0",
        "id": id,
        "method": "initialize",
        "params": {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": { "name": "synchro-agent", "version": env!("CARGO_PKG_VERSION") }
        }
    })
}

/// Build the JSON-RPC `tools/call` request for a tool.
///
/// `arguments` is embedded as a JSON object only — never interpolated into a
/// command line.
pub fn build_call_request(id: u64, tool: &str, arguments: &Value) -> Value {
    json!({
        "jsonrpc": "2.0",
        "id": id,
        "method": "tools/call",
        "params": { "name": tool, "arguments": arguments }
    })
}

/// True when the JSON-RPC message carries the expected request id.
pub fn match_response_id(message: &Value, id: u64) -> bool {
    message.get("id").and_then(Value::as_u64) == Some(id)
}

/// Serialize a JSON-RPC request as a single line for `synchro-mcp`.
///
/// MCP reads line-delimited JSON over stdio; without the trailing `\n` the
/// child's `lines()` reader never concludes the frame. The request is serialized
/// compact (single line) so exactly one newline terminates one frame.
pub fn frame_line(request: &Value) -> String {
    let mut line = serde_json::to_string(request).unwrap_or_else(|_| "{}".to_string());
    line.push('\n');
    line
}

/// Detect a JSON-RPC protocol `error` (used for `initialize`).
pub fn extract_jsonrpc_error(response: &Value) -> Result<(), String> {
    if let Some(error) = response.get("error") {
        let message = error
            .get("message")
            .and_then(Value::as_str)
            .unwrap_or("mcp error");
        return Err(message.to_string());
    }
    Ok(())
}

/// Extract the text result from a `tools/call` response.
///
/// Returns `Ok(text)` on success, or the parsed error text otherwise (either a
/// JSON-RPC `error` frame or a tool-level `result.isError`).
pub fn extract_result(response: &Value) -> Result<String, String> {
    if let Some(error) = response.get("error") {
        let message = error
            .get("message")
            .and_then(Value::as_str)
            .unwrap_or("mcp error");
        return Err(message.to_string());
    }
    let result = response
        .get("result")
        .ok_or("mcp response has no result".to_string())?;
    if result
        .get("isError")
        .and_then(Value::as_bool)
        .unwrap_or(false)
    {
        let message = text_content(result).unwrap_or_else(|| "mcp tool error".to_string());
        return Err(message);
    }
    text_content(result).ok_or_else(|| "mcp result has no text content".to_string())
}

/// The first piece of `content` of type `text`.
fn text_content(result: &Value) -> Option<String> {
    result
        .get("content")?
        .as_array()?
        .iter()
        .find(|c| c.get("type").and_then(Value::as_str) == Some("text"))
        .and_then(|c| c.get("text"))
        .and_then(Value::as_str)
        .map(String::from)
}

/// Reduce a raw tool text result to what the WS task should carry.
///
/// For `speech.tts` the tool returns JSON `{"path": ...}`; we send only that
/// path (inside the sandbox root) so no binary audio ever crosses the socket.
/// All other tools keep the raw text result.
pub fn output_for_tool(tool: &str, text: &str) -> String {
    if tool == "speech.tts" {
        if let Ok(value) = serde_json::from_str::<Value>(text) {
            if let Some(path) = value.get("path").and_then(Value::as_str) {
                return path.to_string();
            }
        }
    }
    text.to_string()
}

/// The env vars the agent deliberately passes through to `synchro-mcp`.
///
/// `sanitized_env()` keeps only PATH/HOME/LANG (no secrets). The voice tools in
/// `synchro-mcp` (Э7a) read their binaries/models from `SYNCHRO_*` env vars
/// (`SYNCHRO_WHISPER_BIN`, `SYNCHRO_WHISPER_MODEL`, `SYNCHRO_PIPER_BIN`,
/// `SYNCHRO_PIPER_VOICE`, `SYNCHRO_PIPER_VOICE_<name>`). The user sets those on
/// the machine; unless we forward them, an installed Piper/whisper would be
/// invisible to the MCP subprocess and `speech.tts`/`speech.stt` would report
/// "not configured". We forward the whole `SYNCHRO_` namespace so future voice
/// knobs keep working without a code change. Nothing secret lives there (keys
/// are server-side; the agent carries no secrets to forward).
fn forward_synchro_env() -> Vec<(String, String)> {
    let mut out: Vec<(String, String)> = Vec::new();
    for (key, value) in std::env::vars_os() {
        let key_str = key.to_string_lossy();
        if key_str.starts_with("SYNCHRO_") {
            out.push((key_str.into_owned(), value.to_string_lossy().into_owned()));
        }
    }
    out
}

/// Spawn `synchro-mcp` with stdio stdin/stdout pipes under the sandbox root.
///
/// The child inherits only a secret-free environment (`sanitized_env`) plus
/// `SYNCHRO_MCP_ROOT` and the forwarded `SYNCHRO_*` voice knobs, and runs with
/// the working directory set to the root. A missing or unspawnable binary
/// degrades to a clean error, never a panic.
pub async fn spawn_mcp(root: &Path) -> Result<Child, String> {
    let binary = mcp_bin_path();
    if !binary.is_file() {
        return Err(format!(
            "synchro-mcp binary not found at {}",
            binary.display()
        ));
    }

    let mut cmd = Command::new(&binary);
    cmd.stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .current_dir(root)
        .env_clear()
        .envs(crate::exec::sanitized_env())
        .env("SYNCHRO_MCP_ROOT", root)
        .envs(forward_synchro_env());
    #[cfg(windows)]
    {
        // CREATE_NO_WINDOW keeps a console window from flashing for the child.
        cmd.creation_flags(0x0800_0000);
    }
    cmd.spawn()
        .map_err(|e| format!("failed to spawn synchro-mcp: {e}"))
}

/// Outcome of a single JSON-RPC request/response exchange.
pub enum Exchange {
    Reply(Value),
    Timeout,
    Io(String),
}

/// Terminal outcome of a whole MCP task, mapped straight onto `task_result`.
pub enum Exit {
    /// Success with the text/path payload to send back.
    Ok(String),
    Timeout,
    Io(String),
}

/// Write one JSON-RPC request and read its matching response line.
///
/// Honors the task deadline (write and read are wrapped in `tokio::time`),
/// ignores empty/interleaved lines, and picks the frame whose `id` matches so a
/// stray notification cannot be mistaken for the answer. A failed write/read is
/// reported as `Exchange::Io`; exceeding the deadline reports `Exchange::Timeout`.
pub async fn exchange<S, R>(
    stdin: &mut S,
    reader: &mut R,
    buf: &mut String,
    deadline: Instant,
    request: Value,
    id: u64,
) -> Exchange
where
    S: AsyncWriteExt + Unpin,
    R: AsyncBufReadExt + Unpin,
{
    let line = frame_line(&request);

    let remaining = deadline.saturating_duration_since(Instant::now());
    if remaining.is_zero() {
        return Exchange::Timeout;
    }
    match tokio::time::timeout(remaining, stdin.write_all(line.as_bytes())).await {
        Ok(Ok(())) => {}
        Ok(Err(error)) => return Exchange::Io(format!("mcp stdin write: {error}")),
        Err(_) => return Exchange::Timeout,
    }
    if let Err(error) = stdin.flush().await {
        return Exchange::Io(format!("mcp stdin flush: {error}"));
    }

    loop {
        let remaining = deadline.saturating_duration_since(Instant::now());
        if remaining.is_zero() {
            return Exchange::Timeout;
        }
        buf.clear();
        match tokio::time::timeout(remaining, reader.read_line(buf)).await {
            Ok(Ok(0)) => return Exchange::Io("mcp exited without a response".to_string()),
            Ok(Ok(_)) => {}
            Ok(Err(error)) => return Exchange::Io(format!("mcp stdout read: {error}")),
            Err(_) => return Exchange::Timeout,
        }
        let line = buf.trim();
        if line.is_empty() {
            continue;
        }
        let Ok(value) = serde_json::from_str::<Value>(line) else {
            continue;
        };
        if match_response_id(&value, id) {
            return Exchange::Reply(value);
        }
        // Non-matching line: ignore (notification or leftover from an echo).
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn allow(tools: &[&str]) -> Vec<String> {
        tools.iter().map(|s| s.to_string()).collect()
    }

    #[test]
    fn empty_tool_is_rejected() {
        assert!(validate_tool("", &allow(&["speech.stt"])).is_err());
    }

    #[test]
    fn tool_with_path_is_rejected() {
        assert!(validate_tool("C:\\evil.exe", &allow(&["evil.exe"])).is_err());
        assert!(validate_tool("/usr/bin/x", &allow(&["x"])).is_err());
    }

    #[test]
    fn tool_not_in_allowlist_is_rejected() {
        let error = validate_tool("rm_rf", &allow(&["speech.stt"])).unwrap_err();
        assert_eq!(error, TOOL_NOT_ALLOWED);
    }

    #[test]
    fn allowed_tool_passes() {
        assert!(validate_tool("speech.stt", &allow(DEFAULT_MCP_TOOLS)).is_ok());
        assert!(validate_tool("sys_info", &allow(DEFAULT_MCP_TOOLS)).is_ok());
    }

    #[test]
    fn custom_allowlist_replaces_default() {
        // An mcp task may reach any tool the operator explicitly allows.
        assert!(validate_tool("custom.x", &allow(&["custom.x"])).is_ok());
        assert!(validate_tool("speech.stt", &allow(&["custom.x"])).is_err());
    }

    #[test]
    fn initialize_uses_expected_method() {
        let req = build_initialize(7);
        assert_eq!(req["method"], "initialize");
        assert_eq!(req["params"]["protocolVersion"], PROTOCOL_VERSION);
        assert_eq!(req["id"], 7);
    }

    #[test]
    fn frame_line_is_single_line_with_newline() {
        // MCP reads line-delimited JSON; the frame must be compact and end in
        // `\n` or the child's lines() reader blocks and the request times out.
        let req = build_call_request(2, "speech.stt", &json!({ "path": "a.wav" }));
        let line = frame_line(&req);
        assert!(
            line.ends_with('\n'),
            "frame must end with a newline: {line:?}"
        );
        assert_eq!(line.matches('\n').count(), 1, "must be exactly one line");
        // And the first segment parses back to the same request id.
        let parsed: Value = serde_json::from_str(line.trim_end()).unwrap();
        assert_eq!(parsed["id"], 2);
    }

    #[test]
    fn forward_synchro_env_forwards_only_synchro_namespace() {
        // Set a voice knob and an unrelated variable; only the SYNCHRO_ ones
        // must be forwarded so an installed Piper/whisper reaches synchro-mcp.
        unsafe {
            std::env::set_var("SYNCHRO_PIPER_BIN", "C:/piper.exe");
            std::env::set_var("SYNCHRO_WHISPER_MODEL", "C:/ggml-base.bin");
            std::env::set_var("TEMP_UNRELATED", "xxx");
            std::env::set_var("SYNCHRO_MCP_ROOT", "C:/root");
        }
        let forwarded = forward_synchro_env();
        let map: std::collections::HashMap<_, _> = forwarded.into_iter().collect();
        assert_eq!(
            map.get("SYNCHRO_PIPER_BIN").map(String::as_str),
            Some("C:/piper.exe")
        );
        assert_eq!(
            map.get("SYNCHRO_WHISPER_MODEL").map(String::as_str),
            Some("C:/ggml-base.bin")
        );
        assert!(map.contains_key("SYNCHRO_MCP_ROOT"));
        assert!(!map.contains_key("TEMP_UNRELATED"));
        assert!(!map.contains_key("PATH"));
    }

    #[test]
    fn call_request_carries_tool_and_arguments() {
        let args = json!({ "path": "in.wav", "language": "ru" });
        let req = build_call_request(9, "speech.stt", &args);
        assert_eq!(req["method"], "tools/call");
        assert_eq!(req["params"]["name"], "speech.stt");
        assert_eq!(req["params"]["arguments"]["language"], "ru");
        assert_eq!(req["id"], 9);
    }

    #[test]
    fn call_request_embeds_arguments_as_object_not_string() {
        let args = json!({ "path": "a b; rm -rf" });
        let req = build_call_request(1, "fs_read", &args);
        let embedded = req["params"]["arguments"].as_object().unwrap();
        // The argument is a structured value, not a shell fragment.
        assert_eq!(embedded["path"], "a b; rm -rf");
    }

    #[test]
    fn match_response_id_picks_the_expected_frame() {
        assert!(match_response_id(&json!({"id": 2, "result": {}}), 2));
        assert!(!match_response_id(&json!({"id": 1, "result": {}}), 2));
    }

    #[test]
    fn extract_result_success_returns_text() {
        let resp = json!({
            "jsonrpc": "2.0", "id": 3,
            "result": { "content": [{ "type": "text", "text": "привет" }], "isError": false }
        });
        assert_eq!(extract_result(&resp).unwrap(), "привет");
    }

    #[test]
    fn extract_result_tool_error_returns_message() {
        let resp = json!({
            "jsonrpc": "2.0", "id": 3,
            "result": { "content": [{ "type": "text", "text": "whisper failed" }], "isError": true }
        });
        assert_eq!(extract_result(&resp).unwrap_err(), "whisper failed");
    }

    #[test]
    fn extract_result_protocol_error_returns_jsonrpc_message() {
        let resp = json!({ "jsonrpc": "2.0", "id": 3, "error": { "code": -32601, "message": "method not found: x" } });
        assert_eq!(extract_result(&resp).unwrap_err(), "method not found: x");
    }

    #[test]
    fn extract_result_missing_content_is_error() {
        let resp = json!({ "jsonrpc": "2.0", "id": 3, "result": {} });
        assert!(extract_result(&resp).is_err());
    }

    #[test]
    fn output_for_tts_reduces_to_path() {
        let text = r#"{"path":"tts_123.wav","duration_ms":800}"#;
        assert_eq!(output_for_tool("speech.tts", text), "tts_123.wav");
    }

    #[test]
    fn output_for_tts_falls_back_when_not_json() {
        // Pathology: a tts tool error or odd payload stays as the raw text.
        assert_eq!(output_for_tool("speech.tts", "not json"), "not json");
    }

    #[test]
    fn output_for_stt_keeps_text_result() {
        let text = r#"{"text":"привет мир","segments":[],"language":"ru"}"#;
        assert_eq!(output_for_tool("speech.stt", text), text);
        let plain = "hello world";
        assert_eq!(output_for_tool("audio.preprocess", plain), plain);
    }
}
