//! Integration tests over the real stdio JSON-RPC server binary.
//!
//! These spawn the compiled `synchro-mcp` binary and drive it the way an MCP
//! client would. They guard against binary/model dependencies: none of the
//! whisper/Piper env vars are set here, so `tools/call` must degrade to a
//! clean `isError` instead of crashing the server.

use std::io::{BufRead, BufReader, Write};
use std::process::{Command, Stdio};

use serde_json::{json, Value};

/// Write a set of requests to a fresh server instance and read the responses.
fn exchange(requests: &[Value]) -> Vec<Value> {
    let root = std::env::temp_dir().join(format!("synchro-mcp-stdio-{}", std::process::id()));
    std::fs::create_dir_all(&root).unwrap();

    let mut child = Command::new(env!("CARGO_BIN_EXE_synchro-mcp"))
        .env("SYNCHRO_MCP_ROOT", &root)
        // Guard against any ambient voice configuration on developer machines.
        .env_remove("SYNCHRO_WHISPER_BIN")
        .env_remove("SYNCHRO_WHISPER_MODEL")
        .env_remove("SYNCHRO_PIPER_BIN")
        .env_remove("SYNCHRO_PIPER_VOICE")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .unwrap();

    {
        let mut stdin = child.stdin.take().unwrap();
        for request in requests {
            writeln!(stdin, "{request}").unwrap();
        }
    } // dropping stdin signals EOF so the server exits after responding

    let stdout = child.stdout.take().unwrap();
    let responses: Vec<Value> = BufReader::new(stdout)
        .lines()
        .take(requests.len())
        .map(|line| serde_json::from_str(&line.unwrap()).unwrap())
        .collect();
    child.wait().unwrap();
    responses
}

#[test]
fn tools_list_contains_voice_tools() {
    let responses = exchange(&[
        json!({ "jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {} }),
        json!({ "jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {} }),
    ]);
    let list = &responses[1]["result"]["tools"];
    let names: Vec<&str> = list
        .as_array()
        .unwrap()
        .iter()
        .map(|t| t["name"].as_str().unwrap())
        .collect();
    for expected in [
        "sys_info",
        "fs_list",
        "fs_read",
        "audio.preprocess",
        "speech.stt",
        "speech.tts",
    ] {
        assert!(names.contains(&expected), "missing {expected} in {names:?}");
    }
}

#[test]
fn tts_returns_clean_error_without_piper() {
    let responses = exchange(&[json!({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": { "name": "speech.tts", "arguments": { "text": "привет" } }
    })]);
    let call = &responses[0]["result"];
    assert_eq!(call["isError"].as_bool(), Some(true));
    let text = call["content"][0]["text"].as_str().unwrap();
    assert!(
        text.contains("SYNCHRO_PIPER_BIN"),
        "expected a clear piper error, got: {text}"
    );
}

#[test]
fn stt_returns_clean_error_without_whisper() {
    let responses = exchange(&[json!({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": { "name": "speech.stt", "arguments": { "path": "missing.wav", "preprocess": true } }
    })]);
    let call = &responses[0]["result"];
    assert_eq!(call["isError"].as_bool(), Some(true));
    // Either the missing file is reported first, or the missing whisper binary.
    let text = call["content"][0]["text"].as_str().unwrap();
    assert!(
        text.contains("SYNCHRO_WHISPER_BIN") || text.contains("path not found"),
        "expected a clean stt error, got: {text}"
    );
}
