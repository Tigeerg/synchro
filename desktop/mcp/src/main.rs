//! Synchro MCP server (Step 3) — stdio JSON-RPC 2.0.
//!
//! Exposes safe, read-only tools. Every filesystem tool is sandboxed to a single
//! root directory (env `SYNCHRO_MCP_ROOT` or the current directory): paths are
//! canonicalized and must stay inside the root. Write operations are not exposed
//! here; they would go through the agent confirmation layer.

use std::fs;
use std::io::{self, BufRead, Write};
use std::path::{Path, PathBuf};

use serde_json::{json, Value};

const PROTOCOL_VERSION: &str = "2024-11-05";
const MAX_READ_BYTES: usize = 256 * 1024;

fn main() -> anyhow::Result<()> {
    let root = root_from_env();
    let stdin = io::stdin();
    let mut stdout = io::stdout();

    for line in stdin.lock().lines() {
        let line = line?;
        if line.trim().is_empty() {
            continue;
        }
        let request: Value = match serde_json::from_str(&line) {
            Ok(value) => value,
            Err(_) => continue,
        };

        // Notifications (no `id`) get no response.
        let Some(id) = request.get("id").cloned() else {
            continue;
        };
        let method = request.get("method").and_then(Value::as_str).unwrap_or("");
        let params = request.get("params").cloned().unwrap_or(Value::Null);

        let response = match method {
            "initialize" => ok(
                id,
                json!({
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": { "tools": {} },
                    "serverInfo": { "name": "synchro-mcp", "version": env!("CARGO_PKG_VERSION") }
                }),
            ),
            "ping" => ok(id, json!({})),
            "tools/list" => ok(id, json!({ "tools": tool_definitions() })),
            "tools/call" => ok(id, call_tool(&root, &params)),
            other => err(id, -32601, format!("method not found: {other}")),
        };

        writeln!(stdout, "{response}")?;
        stdout.flush()?;
    }

    Ok(())
}

fn ok(id: Value, result: Value) -> Value {
    json!({ "jsonrpc": "2.0", "id": id, "result": result })
}

fn err(id: Value, code: i64, message: String) -> Value {
    json!({ "jsonrpc": "2.0", "id": id, "error": { "code": code, "message": message } })
}

fn root_from_env() -> PathBuf {
    std::env::var_os("SYNCHRO_MCP_ROOT")
        .map(PathBuf::from)
        .unwrap_or_else(|| std::env::current_dir().unwrap_or_else(|_| PathBuf::from(".")))
}

fn tool_definitions() -> Vec<Value> {
    vec![
        json!({
            "name": "sys_info",
            "description": "Basic OS/architecture information.",
            "inputSchema": { "type": "object", "properties": {}, "additionalProperties": false }
        }),
        json!({
            "name": "fs_list",
            "description": "List a directory inside the sandbox root (read-only).",
            "inputSchema": {
                "type": "object",
                "properties": { "path": { "type": "string", "description": "Relative path; defaults to the root" } },
                "additionalProperties": false
            }
        }),
        json!({
            "name": "fs_read",
            "description": "Read a UTF-8 text file inside the sandbox root (read-only, size-capped).",
            "inputSchema": {
                "type": "object",
                "properties": { "path": { "type": "string" } },
                "required": ["path"],
                "additionalProperties": false
            }
        }),
    ]
}

/// Resolve `path` against `root` and guarantee it stays inside the root.
fn safe_join(root: &Path, path: &str) -> Result<PathBuf, String> {
    let root = fs::canonicalize(root).map_err(|e| format!("root unavailable: {e}"))?;
    let candidate = root.join(path);
    let resolved = fs::canonicalize(&candidate).map_err(|_| format!("path not found: {path}"))?;
    if !resolved.starts_with(&root) {
        return Err("path escapes the sandbox root".to_string());
    }
    Ok(resolved)
}

fn call_tool(root: &Path, params: &Value) -> Value {
    let name = params.get("name").and_then(Value::as_str).unwrap_or("");
    let args = params.get("arguments").cloned().unwrap_or(Value::Null);

    match name {
        "sys_info" => text_result(format!(
            "os={} arch={} family={}",
            std::env::consts::OS,
            std::env::consts::ARCH,
            std::env::consts::FAMILY
        )),
        "fs_list" => {
            let rel = args.get("path").and_then(Value::as_str).unwrap_or("");
            match safe_join(root, rel) {
                Ok(dir) => match fs::read_dir(&dir) {
                    Ok(entries) => {
                        let mut items: Vec<String> = Vec::new();
                        for entry in entries.flatten() {
                            let meta = entry.metadata().ok();
                            let dir_flag = meta.as_ref().is_some_and(|m| m.is_dir());
                            let size = meta.as_ref().map(|m| m.len()).unwrap_or(0);
                            items.push(format!(
                                "{}\t{}\t{}",
                                if dir_flag { "dir" } else { "file" },
                                size,
                                entry.file_name().to_string_lossy()
                            ));
                        }
                        items.sort();
                        text_result(items.join("\n"))
                    }
                    Err(e) => error_result(format!("cannot list: {e}")),
                },
                Err(message) => error_result(message),
            }
        }
        "fs_read" => {
            let rel = args.get("path").and_then(Value::as_str).unwrap_or("");
            if rel.is_empty() {
                return error_result("path is required".to_string());
            }
            match safe_join(root, rel) {
                Ok(file) => match fs::metadata(&file) {
                    Ok(meta) if !meta.is_file() => error_result("not a file".to_string()),
                    Ok(meta) if meta.len() as usize > MAX_READ_BYTES => {
                        error_result("file too large (limit 256 KiB)".to_string())
                    }
                    Ok(_) => match fs::read_to_string(&file) {
                        Ok(text) => text_result(text),
                        Err(e) => error_result(format!("cannot read (not UTF-8?): {e}")),
                    },
                    Err(e) => error_result(format!("cannot stat: {e}")),
                },
                Err(message) => error_result(message),
            }
        }
        other => error_result(format!("unknown tool: {other}")),
    }
}

fn text_result(text: String) -> Value {
    json!({ "content": [{ "type": "text", "text": text }], "isError": false })
}

fn error_result(message: String) -> Value {
    json!({ "content": [{ "type": "text", "text": message }], "isError": true })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn temp_root() -> PathBuf {
        let dir = std::env::temp_dir().join(format!("synchro-mcp-test-{}", std::process::id()));
        let _ = fs::create_dir_all(&dir);
        dir
    }

    #[test]
    fn safe_join_blocks_escape() {
        let root = temp_root();
        assert!(safe_join(&root, "../escape").is_err());
        assert!(safe_join(&root, "/etc/passwd").is_err());
    }

    #[test]
    fn safe_join_allows_inside() {
        let root = temp_root();
        let file = root.join("ok.txt");
        fs::write(&file, "hello").unwrap();
        let resolved = safe_join(&root, "ok.txt").unwrap();
        assert_eq!(resolved, fs::canonicalize(&file).unwrap());
    }

    #[test]
    fn fs_read_returns_text_and_rejects_large() {
        let root = temp_root();
        fs::write(root.join("a.txt"), "hello").unwrap();
        let ok = call_tool(
            &root,
            &json!({ "name": "fs_read", "arguments": { "path": "a.txt" } }),
        );
        assert_eq!(ok["isError"], false);
        assert_eq!(ok["content"][0]["text"], "hello");

        fs::write(root.join("big.txt"), vec![b'a'; MAX_READ_BYTES + 1]).unwrap();
        let big = call_tool(
            &root,
            &json!({ "name": "fs_read", "arguments": { "path": "big.txt" } }),
        );
        assert_eq!(big["isError"], true);
    }

    #[test]
    fn fs_list_reports_entries() {
        let root = temp_root();
        fs::write(root.join("x.txt"), "1").unwrap();
        let listed = call_tool(
            &root,
            &json!({ "name": "fs_list", "arguments": { "path": "" } }),
        );
        assert_eq!(listed["isError"], false);
        let text = listed["content"][0]["text"].as_str().unwrap();
        assert!(text.contains("x.txt"));
    }

    #[test]
    fn unknown_tool_is_error() {
        let root = temp_root();
        let result = call_tool(&root, &json!({ "name": "nope", "arguments": {} }));
        assert_eq!(result["isError"], true);
    }
}
