//! Synchro MCP server (Step 3) — stdio JSON-RPC 2.0.
//!
//! Exposes safe tools. Every filesystem tool is sandboxed to a single root
//! directory (env `SYNCHRO_MCP_ROOT` or the current directory): paths are
//! canonicalized and must stay inside the root.
//!
//! Voice tools (Э7a) run local subprocesses (whisper.cpp, Piper, and Qwen3-TTS
//! via llama.cpp's `llama-tts`). Binary/model
//! locations come exclusively from the environment (not from model-supplied
//! arguments) so a missing installation degrades to a clear `isError` instead
//! of crashing the server. All audio I/O stays inside the sandbox root.

use std::fs;
use std::io::{self, BufRead, Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use serde_json::{json, Value};

const PROTOCOL_VERSION: &str = "2024-11-05";
const MAX_READ_BYTES: usize = 256 * 1024;

// Voice configuration.
const DEFAULT_TARGET_RATE: u32 = 16000;
const TTS_MAX_CHARS: usize = 500;
const WHISPER_TIMEOUT: Duration = Duration::from_secs(180);
const PIPER_TIMEOUT: Duration = Duration::from_secs(90);
// The Qwen3-TTS pure-C engine memory-maps a multi-GB model and synthesizes on
// CPU, so give it a generous ceiling (model load + generation).
const QWEN3_TTS_TIMEOUT: Duration = Duration::from_secs(300);
const SUBPROCESS_OUTPUT_LIMIT: usize = 64 * 1024;
const NORMALIZE_PEAK: f32 = 0.9;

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
        json!({
            "name": "audio.preprocess",
            "description": "Decode an audio file inside the sandbox root to mono 16-bit WAV, trim leading/trailing silence, normalize loudness, optionally resample.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": { "type": "string", "description": "Audio file inside the sandbox root (WAV input)." },
                    "trim_silence": { "type": "boolean", "description": "Trim leading/trailing silence. Default true." },
                    "normalize": { "type": "boolean", "description": "Normalize loudness. Default true." },
                    "target_rate": { "type": "integer", "description": "Target sample rate. Default 16000." }
                },
                "required": ["path"],
                "additionalProperties": false
            }
        }),
        json!({
            "name": "speech.stt",
            "description": "Speech-to-text with local whisper.cpp on an audio file inside the sandbox root.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": { "type": "string", "description": "Audio file inside the sandbox root." },
                    "language": { "type": "string", "description": "Language code. Default \"ru\"." },
                    "task": { "type": "string", "description": "Only \"transcribe\" for now." },
                    "preprocess": { "type": "boolean", "description": "Run audio.preprocess first. Default true." }
                },
                "required": ["path"],
                "additionalProperties": false
            }
        }),
        json!({
            "name": "speech.tts",
            "description": "Text-to-speech with a local engine (Qwen3-TTS if configured, else Piper), writes a WAV inside the sandbox root.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "text": { "type": "string", "description": "Text to synthesize." },
                    "voice": { "type": "string", "description": "Voice name (maps to SYNCHRO_PIPER_VOICE_<name>)." },
                    "out": { "type": "string", "description": "Output WAV path inside the sandbox root (relative)." },
                    "length_scale": { "type": "number", "description": "Speed/length scale (0.1..=2.0)." }
                },
                "required": ["text"],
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

/// Resolve an output path that may not exist yet, still confined to the root.
///
/// Absolute paths and any `..` component are rejected; the parent directory is
/// created if missing. Because `root` is canonical and `rel` contains no `..`,
/// the resulting path is inside the root by construction.
fn safe_join_output(root: &Path, rel: &str) -> Result<PathBuf, String> {
    if rel.is_empty() {
        return Err("path is required".to_string());
    }
    let root = fs::canonicalize(root).map_err(|e| format!("root unavailable: {e}"))?;
    let p = Path::new(rel);
    if p.is_absolute() {
        return Err("output path must be relative".to_string());
    }
    if rel.split(['/', '\\']).any(|component| component == "..") {
        return Err("output path escapes the sandbox root".to_string());
    }
    let candidate = root.join(p);
    if let Some(parent) = candidate.parent() {
        fs::create_dir_all(parent).map_err(|e| format!("cannot create output dir: {e}"))?;
    }
    Ok(candidate)
}

fn text_result(text: String) -> Value {
    json!({ "content": [{ "type": "text", "text": text }], "isError": false })
}

fn error_result(message: String) -> Value {
    json!({ "content": [{ "type": "text", "text": message }], "isError": true })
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
        "audio.preprocess" => {
            let path = args.get("path").and_then(Value::as_str).unwrap_or("");
            let trim = args
                .get("trim_silence")
                .and_then(Value::as_bool)
                .unwrap_or(true);
            let normalize = args
                .get("normalize")
                .and_then(Value::as_bool)
                .unwrap_or(true);
            let target_rate = args
                .get("target_rate")
                .and_then(Value::as_u64)
                .map(|v| v as u32)
                .unwrap_or(DEFAULT_TARGET_RATE);
            match run_preprocess(root, path, trim, normalize, target_rate, "converted.wav") {
                Ok(value) => text_result(value.to_string()),
                Err(message) => error_result(message),
            }
        }
        "speech.stt" => {
            let path = args.get("path").and_then(Value::as_str).unwrap_or("");
            let language = args.get("language").and_then(Value::as_str).unwrap_or("ru");
            let task = args
                .get("task")
                .and_then(Value::as_str)
                .unwrap_or("transcribe");
            let preprocess = args
                .get("preprocess")
                .and_then(Value::as_bool)
                .unwrap_or(true);
            match run_stt(root, path, language, task, preprocess) {
                Ok(value) => text_result(value.to_string()),
                Err(message) => error_result(message),
            }
        }
        "speech.tts" => {
            let text = args.get("text").and_then(Value::as_str).unwrap_or("");
            let voice = args.get("voice").and_then(Value::as_str).map(String::from);
            let out = args.get("out").and_then(Value::as_str).map(String::from);
            let length_scale = args
                .get("length_scale")
                .and_then(Value::as_f64)
                .map(|v| v as f32);
            match run_tts(root, text, voice.as_deref(), out.as_deref(), length_scale) {
                Ok(value) => text_result(value.to_string()),
                Err(message) => error_result(message),
            }
        }
        other => error_result(format!("unknown tool: {other}")),
    }
}

// ---------------------------------------------------------------------------
// Subprocess handling
// ---------------------------------------------------------------------------

struct SubprocessOutput {
    stderr: String,
    status_ok: bool,
}

/// The minimal, secret-free environment for a spawned subprocess.
///
/// Only `PATH`, `HOME`/`USERPROFILE` and `LANG` are carried over, mirroring
/// `agent/src/exec.rs::sanitized_env`. No secrets or application state leak.
fn sanitized_env() -> Vec<(String, String)> {
    let mut env: Vec<(String, String)> = Vec::new();
    if let Some(path) = std::env::var_os("PATH") {
        env.push(("PATH".to_string(), path.to_string_lossy().into_owned()));
    }
    for var in ["HOME", "USERPROFILE"] {
        if let Some(value) = std::env::var_os(var) {
            env.push((var.to_string(), value.to_string_lossy().into_owned()));
        }
    }
    if let Some(lang) = std::env::var_os("LANG") {
        env.push(("LANG".to_string(), lang.to_string_lossy().into_owned()));
    }
    env
}

/// Run a subprocess with a time limit, truncated output and a secret-free env.
///
/// Optional `stdin_data` is written to the child's stdin (used by Piper).
/// Describes the sandbox root as the working directory so any auxiliary files
/// written by the process (whisper `.txt`/`.json`) land inside the root.
fn run_subprocess(
    program: &str,
    args: &[String],
    stdin_data: Option<&[u8]>,
    timeout: Duration,
    cwd: &Path,
) -> Result<SubprocessOutput, String> {
    let mut cmd = Command::new(program);
    cmd.args(args)
        .stdout(Stdio::null())
        .stderr(Stdio::piped())
        .current_dir(cwd);
    if stdin_data.is_some() {
        cmd.stdin(Stdio::piped());
    } else {
        cmd.stdin(Stdio::null());
    }
    cmd.env_clear();
    cmd.envs(sanitized_env());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        // CREATE_NO_WINDOW keeps a console window from flashing for the subprocess.
        cmd.creation_flags(0x0800_0000);
    }

    let mut child = cmd
        .spawn()
        .map_err(|e| format!("failed to start {program}: {e}"))?;

    if let Some(data) = stdin_data {
        if let Some(mut stdin) = child.stdin.take() {
            let _ = stdin.write_all(data);
        }
    }

    let start = Instant::now();
    loop {
        match child.try_wait() {
            Ok(Some(status)) => {
                let mut stderr = String::new();
                if let Some(err) = child.stderr.take() {
                    let mut buf = Vec::new();
                    let _ = err
                        .take(SUBPROCESS_OUTPUT_LIMIT as u64)
                        .read_to_end(&mut buf);
                    stderr = truncate(&buf);
                }
                return Ok(SubprocessOutput {
                    stderr,
                    status_ok: status.success(),
                });
            }
            Ok(None) => {
                if start.elapsed() > timeout {
                    let _ = child.kill();
                    let _ = child.wait();
                    return Err(format!("{program} timed out after {}s", timeout.as_secs()));
                }
                std::thread::sleep(Duration::from_millis(25));
            }
            Err(e) => return Err(format!("error waiting for {program}: {e}")),
        }
    }
}

fn truncate(bytes: &[u8]) -> String {
    let text = String::from_utf8_lossy(bytes);
    let chars: Vec<char> = text.chars().collect();
    if chars.len() > 2048 {
        let head: String = chars.iter().take(2048).collect();
        format!("{head}… (truncated)")
    } else {
        text.into_owned()
    }
}

fn nanos() -> u128 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_nanos())
        .unwrap_or(0)
}

fn env_val(key: &str) -> Option<String> {
    std::env::var(key).ok()
}

// ---------------------------------------------------------------------------
// Tool: audio.preprocess
// ---------------------------------------------------------------------------

/// Pure-Rust WAV tool: decode (16/8-bit PCM, mono/stereo), resample, trim
/// leading/trailing silence, count speech segments with an energy VAD, and
/// normalize loudness. Only WAV input is accepted for now (documented
/// limitation of the smallest-correct-solution approach).
fn run_preprocess(
    root: &Path,
    path_arg: &str,
    trim: bool,
    normalize: bool,
    target_rate: u32,
    out_name: &str,
) -> Result<Value, String> {
    if path_arg.is_empty() {
        return Err("path is required".to_string());
    }
    let input = safe_join(root, path_arg)?;
    if !(8000..=48_000).contains(&target_rate) {
        return Err("target_rate out of range (8000..=48000)".to_string());
    }
    let bytes = fs::read(&input).map_err(|e| format!("cannot read audio file: {e}"))?;
    let wav = decode_wav(&bytes)?;
    let resampled = resample(&wav.mono, wav.sample_rate, target_rate);
    let (audio, segments) = analyze_vad(&resampled, target_rate, trim);
    let audio = if normalize {
        normalize_audio(&audio, NORMALIZE_PEAK)
    } else {
        audio
    };

    let out_path = safe_join_output(root, out_name)?;
    fs::write(&out_path, write_wav_mono16(&audio, target_rate))
        .map_err(|e| format!("cannot write output wav: {e}"))?;

    let duration_ms = ((audio.len() as u64) * 1000) / (target_rate as u64);
    Ok(json!({
        "path": out_name,
        "duration_ms": duration_ms,
        "sample_rate": target_rate,
        "channels": 1,
        "segments": segments,
    }))
}

struct WavData {
    sample_rate: u32,
    mono: Vec<f32>,
}

/// Decode a small subset of WAV (RIFF) into mono float samples in [-1, 1].
///
/// Handles 8/16/32-bit PCM, mono or stereo. All other input (non-WAV, other
/// encodings) is rejected with a clear message (documented limitation).
fn decode_wav(data: &[u8]) -> Result<WavData, String> {
    if data.len() < 44 || &data[0..4] != b"RIFF" || &data[8..12] != b"WAVE" {
        return Err(
            "not a WAV file: only WAV input is supported (decode non-WAV into WAV first)"
                .to_string(),
        );
    }
    let mut channels: u16 = 0;
    let mut sample_rate: u32 = 0;
    let mut bits: u16 = 0;
    let mut data_chunk: Option<&[u8]> = None;

    let mut offset = 12usize;
    while offset + 8 <= data.len() {
        let size = u32::from_le_bytes([
            data[offset + 4],
            data[offset + 5],
            data[offset + 6],
            data[offset + 7],
        ]) as usize;
        let start = offset + 8;
        let end = (start + size).min(data.len());
        match &data[offset..offset + 4] {
            b"fmt " if size >= 16 => {
                channels = u16::from_le_bytes([data[start], data[start + 1]]);
                sample_rate = u32::from_le_bytes([
                    data[start + 4],
                    data[start + 5],
                    data[start + 6],
                    data[start + 7],
                ]);
                bits = u16::from_le_bytes([data[start + 14], data[start + 15]]);
            }
            b"data" => {
                data_chunk = Some(&data[start..end]);
            }
            _ => {}
        }
        // Chunks are word-aligned (padded to an even length).
        offset = start + size + (size & 1);
    }
    let payload = data_chunk.ok_or("WAV has no data chunk")?;
    if channels == 0 {
        return Err("WAV has no fmt chunk".to_string());
    }
    if sample_rate == 0 {
        return Err("WAV has invalid sample rate".to_string());
    }
    let ch = channels as usize;
    let samples_per_channel = match bits {
        8 => payload.len(),
        16 => payload.len() / 2,
        32 => payload.len() / 4,
        _ => return Err(format!("unsupported bit depth: {bits}")),
    };
    if samples_per_channel % ch != 0 {
        return Err("WAV sample data is not aligned to channels".to_string());
    }
    let frames = samples_per_channel / ch;
    let mut src = Vec::with_capacity(samples_per_channel);
    match bits {
        8 => {
            for &b in payload {
                src.push((b as f32 - 128.0) / 128.0);
            }
        }
        16 => {
            for pair in payload.as_chunks::<2>().0 {
                let v = i16::from_le_bytes(*pair) as f32 / 32768.0;
                src.push(v);
            }
        }
        32 => {
            for quad in payload.as_chunks::<4>().0 {
                let v = f32::from_le_bytes(*quad);
                src.push(v.clamp(-1.0, 1.0));
            }
        }
        _ => return Err(format!("unsupported bit depth: {bits}")),
    }
    // Downmix to mono by averaging channels per frame.
    let mut mono = Vec::with_capacity(frames);
    for frame in 0..frames {
        let start = frame * ch;
        let mut sum = 0.0f32;
        for &s in &src[start..start + ch] {
            sum += s;
        }
        mono.push(sum / ch as f32);
    }
    Ok(WavData { sample_rate, mono })
}

fn resample(src: &[f32], src_rate: u32, dst_rate: u32) -> Vec<f32> {
    if src_rate == dst_rate || src.is_empty() {
        return src.to_vec();
    }
    let out_len = ((src.len() as f64) * (dst_rate as f64) / (src_rate as f64)).round() as usize;
    if out_len == 0 {
        return Vec::new();
    }
    if out_len == 1 {
        return vec![src[0]];
    }
    (0..out_len)
        .map(|i| {
            let pos = (i as f64) * ((src.len() - 1) as f64) / ((out_len - 1) as f64);
            let idx = pos.floor() as usize;
            let frac = (pos - idx as f64) as f32;
            let a = src[idx];
            let b = src.get(idx + 1).copied().unwrap_or(a);
            a + (b - a) * frac
        })
        .collect()
}

fn normalize_audio(audio: &[f32], peak: f32) -> Vec<f32> {
    let max = audio.iter().fold(0.0f32, |m, &s| m.max(s.abs()));
    if max <= 0.0 {
        return audio.to_vec();
    }
    let gain = peak / max;
    audio.iter().map(|&s| (s * gain).clamp(-1.0, 1.0)).collect()
}

/// Energy-based VAD: computes per-frame RMS, marks frames above a relative
/// threshold as speech, optionally trims leading/trailing silence, and counts
/// contiguous speech runs as segments.
fn analyze_vad(audio: &[f32], sample_rate: u32, trim: bool) -> (Vec<f32>, usize) {
    let frame_size = ((sample_rate as usize) / 50).max(1); // 20 ms frames
    let n_frames = audio.len().div_ceil(frame_size);
    if n_frames == 0 {
        return (audio.to_vec(), 0);
    }
    let mut rms = vec![0.0f32; n_frames];
    for (f, cell) in rms.iter_mut().enumerate() {
        let start = f * frame_size;
        let end = ((f + 1) * frame_size).min(audio.len());
        if start >= end {
            continue;
        }
        let mut sum = 0.0f32;
        for &s in &audio[start..end] {
            sum += s * s;
        }
        *cell = (sum / (end - start) as f32).sqrt();
    }
    let max_rms = rms.iter().copied().fold(0.0f32, f32::max);
    let threshold = if max_rms > 0.0 { max_rms * 0.02 } else { 0.0 };
    let speech: Vec<bool> = rms.iter().map(|r| *r > threshold).collect();

    if !trim {
        let segments = count_runs(&speech);
        return (audio.to_vec(), segments);
    }

    let first = speech.iter().position(|&s| s);
    let last = speech.iter().rposition(|&s| s);
    let (start, end) = match (first, last) {
        (Some(f), Some(l)) => (f * frame_size, ((l + 1) * frame_size).min(audio.len())),
        _ => (0, audio.len()),
    };
    let cropped = audio[start..end].to_vec();
    let segments = count_runs(&speech[first.unwrap_or(0)..last.map(|l| l + 1).unwrap_or(n_frames)]);
    (cropped, segments)
}

fn count_runs(bits: &[bool]) -> usize {
    let mut runs = 0usize;
    let mut in_run = false;
    for &b in bits {
        if b && !in_run {
            runs += 1;
            in_run = true;
        } else if !b {
            in_run = false;
        }
    }
    runs
}

fn write_wav_mono16(samples: &[f32], sample_rate: u32) -> Vec<u8> {
    let data_len = samples.len() * 2;
    let mut w = Vec::with_capacity(44 + data_len);
    w.extend_from_slice(b"RIFF");
    w.extend_from_slice(&((36 + data_len) as u32).to_le_bytes());
    w.extend_from_slice(b"WAVE");
    w.extend_from_slice(b"fmt ");
    w.extend_from_slice(&16u32.to_le_bytes());
    w.extend_from_slice(&1u16.to_le_bytes()); // PCM
    w.extend_from_slice(&1u16.to_le_bytes()); // mono
    w.extend_from_slice(&sample_rate.to_le_bytes());
    let byte_rate = sample_rate * 2;
    w.extend_from_slice(&byte_rate.to_le_bytes());
    w.extend_from_slice(&2u16.to_le_bytes()); // block align
    w.extend_from_slice(&16u16.to_le_bytes()); // bits per sample
    w.extend_from_slice(b"data");
    w.extend_from_slice(&(data_len as u32).to_le_bytes());
    for &s in samples {
        let v = (s.clamp(-1.0, 1.0) * 32767.0).round() as i16;
        w.extend_from_slice(&v.to_le_bytes());
    }
    w
}

/// Read only the WAV header of an existing file to compute its duration in ms.
fn read_wav_duration_ms(path: &Path) -> Result<u64, String> {
    let bytes = fs::read(path).map_err(|e| format!("cannot read output wav: {e}"))?;
    let wav = decode_wav(&bytes)?;
    if wav.sample_rate == 0 {
        return Err("invalid output wav".to_string());
    }
    Ok((wav.mono.len() as u64 * 1000) / wav.sample_rate as u64)
}

// ---------------------------------------------------------------------------
// Tool: speech.stt
// ---------------------------------------------------------------------------

#[derive(Debug, PartialEq)]
struct Segment {
    start_ms: u64,
    end_ms: u64,
    text: String,
}

#[derive(Debug, PartialEq)]
struct Transcript {
    text: String,
    segments: Vec<Segment>,
}

fn run_stt(
    root: &Path,
    path_arg: &str,
    language: &str,
    task: &str,
    preprocess: bool,
) -> Result<Value, String> {
    if path_arg.is_empty() {
        return Err("path is required".to_string());
    }
    if !task.eq_ignore_ascii_case("transcribe") {
        return Err("task must be \"transcribe\"".to_string());
    }
    let bin = env_val("SYNCHRO_WHISPER_BIN")
        .ok_or_else(|| "whisper binary not configured (SYNCHRO_WHISPER_BIN)".to_string())?;
    let model = env_val("SYNCHRO_WHISPER_MODEL")
        .ok_or_else(|| "whisper model not configured (SYNCHRO_WHISPER_MODEL)".to_string())?;
    let language = if language.is_empty() { "ru" } else { language };

    // Optional preprocess through audio.preprocess.
    let input_path = if preprocess {
        let pre = run_preprocess(
            root,
            path_arg,
            true,
            true,
            DEFAULT_TARGET_RATE,
            "converted.wav",
        )?;
        let rel = pre
            .get("path")
            .and_then(Value::as_str)
            .ok_or("preprocess produced no path")?;
        safe_join_output(root, rel)?
    } else {
        safe_join(root, path_arg)?
    };

    let base = safe_join_output(root, &format!("stt_out_{}", nanos()))?;
    let base_str = base.to_string_lossy().into_owned();
    let input_str = input_path.to_string_lossy().into_owned();
    let args = build_whisper_args(&model, language, &input_str, &base_str);
    let out = run_subprocess(&bin, &args, None, WHISPER_TIMEOUT, root)?;
    if !out.status_ok {
        return Err(format!("whisper failed: {}", out.stderr));
    }

    let json_path = PathBuf::from(format!("{base_str}.json"));
    let txt_path = PathBuf::from(format!("{base_str}.txt"));

    let transcript = if json_path.exists() {
        let raw =
            fs::read_to_string(&json_path).map_err(|e| format!("cannot read whisper json: {e}"))?;
        parse_whisper_json(&raw)?
    } else if txt_path.exists() {
        // Fallback: plain text lines, no timings available.
        let raw =
            fs::read_to_string(&txt_path).map_err(|e| format!("cannot read whisper txt: {e}"))?;
        let text = raw.trim().to_string();
        Transcript {
            text,
            segments: vec![Segment {
                start_ms: 0,
                end_ms: 0,
                text: raw.trim().to_string(),
            }],
        }
    } else {
        return Err("whisper produced no output".to_string());
    };

    let segments: Vec<Value> = transcript
        .segments
        .iter()
        .map(|s| json!({ "start_ms": s.start_ms, "end_ms": s.end_ms, "text": s.text }))
        .collect();

    Ok(json!({
        "text": transcript.text,
        "segments": segments,
        "language": language,
    }))
}

/// Build whisper.cpp CLI arguments (only the part after the binary name).
fn build_whisper_args(
    model: &str,
    language: &str,
    input_path: &str,
    output_base: &str,
) -> Vec<String> {
    vec![
        "-m".to_string(),
        model.to_string(),
        "-l".to_string(),
        language.to_string(),
        "--output-file".to_string(),
        output_base.to_string(),
        "--output-txt".to_string(),
        "--output-json".to_string(),
        input_path.to_string(),
    ]
}

/// Parse whisper.cpp JSON output (txt and json forms) into a transcript.
///
/// Accepts either an array of segments or an object with a `segments` /
/// `result.segments` array. Times come from `offsets.from/to` (ms) or
/// `start`/`end` (seconds).
fn parse_whisper_json(raw: &str) -> Result<Transcript, String> {
    let value: Value =
        serde_json::from_str(raw).map_err(|e| format!("invalid whisper json: {e}"))?;
    let mut segments: Vec<Segment> = Vec::new();
    let mut full_text = String::new();

    match &value {
        Value::Array(items) => {
            for item in items {
                if let Some(seg) = segment_from_value(item) {
                    segments.push(seg);
                }
            }
        }
        Value::Object(_) => {
            if let Some(list) = value.get("segments").and_then(Value::as_array) {
                for item in list {
                    if let Some(seg) = segment_from_value(item) {
                        segments.push(seg);
                    }
                }
            } else if let Some(result) = value.get("result") {
                if let Some(list) = result.get("segments").and_then(Value::as_array) {
                    for item in list {
                        if let Some(seg) = segment_from_value(item) {
                            segments.push(seg);
                        }
                    }
                }
            } else if let Some(seg) = segment_from_value(&value) {
                segments.push(seg);
            }
            if let Some(t) = value.get("text").and_then(Value::as_str) {
                full_text = t.to_string();
            }
        }
        _ => {}
    }

    if full_text.is_empty() {
        full_text = segments
            .iter()
            .map(|s| s.text.clone())
            .collect::<Vec<_>>()
            .join(" ");
    }
    Ok(Transcript {
        text: full_text.trim().to_string(),
        segments,
    })
}

fn segment_bounds_ms(value: &Value) -> (u64, u64) {
    if let (Some(from), Some(to)) = (
        value.pointer("/offsets/from").and_then(Value::as_u64),
        value.pointer("/offsets/to").and_then(Value::as_u64),
    ) {
        return (from, to);
    }
    if let (Some(start), Some(end)) = (
        value.get("start").and_then(Value::as_f64),
        value.get("end").and_then(Value::as_f64),
    ) {
        return ((start * 1000.0) as u64, (end * 1000.0) as u64);
    }
    (0, 0)
}

fn segment_from_value(value: &Value) -> Option<Segment> {
    let text = value.get("text")?.as_str()?.trim().to_string();
    let (start_ms, end_ms) = segment_bounds_ms(value);
    Some(Segment {
        start_ms,
        end_ms,
        text,
    })
}

// ---------------------------------------------------------------------------
// Tool: speech.tts
// ---------------------------------------------------------------------------

fn run_tts(
    root: &Path,
    text: &str,
    voice: Option<&str>,
    out: Option<&str>,
    length_scale: Option<f32>,
) -> Result<Value, String> {
    if text.trim().is_empty() {
        return Err("text is required".to_string());
    }
    let char_count = text.chars().count();
    if char_count > TTS_MAX_CHARS {
        return Err(format!(
            "text too long ({char_count} chars, limit {TTS_MAX_CHARS}); please split it into shorter parts"
        ));
    }
    if let Some(ls) = length_scale {
        if !(0.1..=2.0).contains(&ls) {
            return Err("length_scale out of range (0.1..=2.0)".to_string());
        }
    }
    let out_rel = match out {
        Some(p) if !p.is_empty() => p.to_string(),
        _ => format!("tts_{}.wav", nanos()),
    };
    let out_path = safe_join_output(root, &out_rel)?;

    // Prefer the Qwen3-TTS engine (llama.cpp's `llama-tts`, GGUF) when its
    // binary, model and mmproj are all configured; otherwise Piper.
    if let (Some(bin), Some(model), Some(mmproj)) = (
        env_val("SYNCHRO_QWEN3_TTS_BIN"),
        env_val("SYNCHRO_QWEN3_TTS_MODEL"),
        env_val("SYNCHRO_QWEN3_TTS_MMPROJ"),
    ) {
        if !bin.is_empty() && !model.is_empty() && !mmproj.is_empty() {
            return run_tts_llama(root, &bin, &model, &mmproj, text, &out_rel, &out_path);
        }
    }

    let bin = env_val("SYNCHRO_PIPER_BIN")
        .ok_or_else(|| "piper binary not configured (SYNCHRO_PIPER_BIN)".to_string())?;
    let model = piper_model(voice)?;

    let out_str = out_path.to_string_lossy().into_owned();
    let args = build_piper_args(&model, &out_str, length_scale);
    let result = run_subprocess(&bin, &args, Some(text.as_bytes()), PIPER_TIMEOUT, root)?;
    if !result.status_ok {
        return Err(format!("piper failed: {}", result.stderr));
    }
    if !out_path.exists() {
        return Err(format!("piper produced no output at {out_rel}"));
    }
    let duration_ms = read_wav_duration_ms(&out_path)?;
    Ok(json!({ "path": out_rel, "duration_ms": duration_ms, "engine": "piper" }))
}

/// Synthesize with Qwen3-TTS through llama.cpp's `llama-tts` (GGUF, native on
/// Windows and Linux). CPU inference of a ~1.7B Q4 model, so a long timeout.
fn run_tts_llama(
    root: &Path,
    bin: &str,
    model: &str,
    mmproj: &str,
    text: &str,
    out_rel: &str,
    out_path: &Path,
) -> Result<Value, String> {
    let language = env_val("SYNCHRO_QWEN3_TTS_LANG").unwrap_or_else(|| "ru".to_string());
    let speaker_file = env_val("SYNCHRO_QWEN3_TTS_SPEAKER_FILE");
    let out_str = out_path.to_string_lossy().into_owned();
    let args = build_llama_tts_args(
        model,
        mmproj,
        text,
        &language,
        speaker_file.as_deref(),
        &out_str,
    );
    let result = run_subprocess(bin, &args, None, QWEN3_TTS_TIMEOUT, root)?;
    if !result.status_ok {
        return Err(format!("qwen3 tts failed: {}", result.stderr));
    }
    if !out_path.exists() {
        return Err(format!("qwen3 tts produced no output at {out_rel}"));
    }
    let duration_ms = read_wav_duration_ms(out_path)?;
    Ok(json!({ "path": out_rel, "duration_ms": duration_ms, "engine": "qwen3-llama" }))
}

/// Build `llama-tts` CLI arguments (after the binary name). A speaker reference
/// file is optional but strongly recommended for voice quality.
fn build_llama_tts_args(
    model: &str,
    mmproj: &str,
    text: &str,
    language: &str,
    speaker_file: Option<&str>,
    out_wav: &str,
) -> Vec<String> {
    let mut args = vec![
        "-m".to_string(),
        model.to_string(),
        "-mm".to_string(),
        mmproj.to_string(),
        "-p".to_string(),
        text.to_string(),
        "--tts-lang".to_string(),
        language.to_string(),
        "--output".to_string(),
        out_wav.to_string(),
    ];
    if let Some(path) = speaker_file {
        if !path.is_empty() {
            args.push("--tts-speaker-file".to_string());
            args.push(path.to_string());
        }
    }
    args
}

/// Resolve the Piper voice model path from the environment.
///
/// A `voice` name maps to `SYNCHRO_PIPER_VOICE_<name>`; without one the default
/// is `SYNCHRO_PIPER_VOICE`. Model paths never come from raw user input.
fn piper_model(voice: Option<&str>) -> Result<String, String> {
    match voice {
        None => env_val("SYNCHRO_PIPER_VOICE")
            .ok_or_else(|| "piper voice not configured (SYNCHRO_PIPER_VOICE)".to_string()),
        Some(name) => {
            if name.is_empty()
                || !name
                    .chars()
                    .all(|c| c.is_alphanumeric() || c == '_' || c == '-')
            {
                return Err("invalid voice name".to_string());
            }
            env_val(&format!("SYNCHRO_PIPER_VOICE_{name}"))
                .ok_or_else(|| format!("voice not configured (SYNCHRO_PIPER_VOICE_{name})"))
        }
    }
}

/// Build Piper CLI arguments (only the part after the binary name).
fn build_piper_args(model: &str, out_wav: &str, length_scale: Option<f32>) -> Vec<String> {
    let mut args = vec![
        "-m".to_string(),
        model.to_string(),
        "--output_file".to_string(),
        out_wav.to_string(),
    ];
    if let Some(ls) = length_scale {
        args.push("--length_scale".to_string());
        args.push(ls.to_string());
    }
    args
}

#[cfg(test)]
mod tests {
    use super::*;

    fn temp_root() -> PathBuf {
        let dir = std::env::temp_dir().join(format!("synchro-mcp-test-{}", std::process::id()));
        let _ = fs::create_dir_all(&dir);
        dir
    }

    fn make_wav(samples: &[f32], rate: u32) -> Vec<u8> {
        write_wav_mono16(samples, rate)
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
    fn safe_join_output_blocks_escape() {
        let root = temp_root();
        assert!(safe_join_output(&root, "../x.wav").is_err());
        assert!(safe_join_output(&root, r"..\x.wav").is_err());
        assert!(safe_join_output(&root, "sub/../../x.wav").is_err());
    }

    #[test]
    fn safe_join_output_allows_new_file() {
        let root = temp_root();
        let p = safe_join_output(&root, "new_dir/out.wav").unwrap();
        assert!(p.starts_with(fs::canonicalize(&root).unwrap()));
        assert!(p.ends_with("out.wav"));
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

    #[test]
    fn tool_definitions_contain_voice_tools() {
        let defs = tool_definitions();
        let names: Vec<&str> = defs.iter().map(|t| t["name"].as_str().unwrap()).collect();
        for expected in [
            "sys_info",
            "fs_list",
            "fs_read",
            "audio.preprocess",
            "speech.stt",
            "speech.tts",
        ] {
            assert!(names.contains(&expected), "missing {expected}");
        }
    }

    #[test]
    fn preprocess_trims_and_reports_meta() {
        let root = temp_root();
        let mut samples = vec![0.0f32; 8000]; // 0.5 s silence at 16 kHz
        for i in 0..8000 {
            samples.push((i as f32 * 0.05).sin() * 0.5);
        }
        samples.extend(vec![0.0f32; 8000]);
        fs::write(root.join("in.wav"), make_wav(&samples, 16000)).unwrap();

        let res = call_tool(
            &root,
            &json!({ "name": "audio.preprocess", "arguments": { "path": "in.wav" } }),
        );
        assert_eq!(res["isError"], false, "{}", res["content"][0]["text"]);
        let v: Value = serde_json::from_str(res["content"][0]["text"].as_str().unwrap()).unwrap();
        assert_eq!(v["channels"], 1);
        assert_eq!(v["sample_rate"], 16000);
        assert_eq!(v["path"], "converted.wav");
        assert!(v["segments"].as_u64().unwrap() >= 1);
        assert!(v["duration_ms"].as_u64().unwrap() > 0);
    }

    #[test]
    fn preprocess_rejects_non_wav() {
        let root = temp_root();
        fs::write(root.join("x.txt"), "hello").unwrap();
        let res = call_tool(
            &root,
            &json!({ "name": "audio.preprocess", "arguments": { "path": "x.txt" } }),
        );
        assert_eq!(res["isError"], true);
    }

    #[test]
    fn preprocess_rejects_bad_target_rate() {
        let root = temp_root();
        let res = call_tool(
            &root,
            &json!({ "name": "audio.preprocess", "arguments": { "path": "nope.wav", "target_rate": 1 } }),
        );
        assert_eq!(res["isError"], true);
    }

    #[test]
    fn stt_requires_transcribe_task() {
        let root = temp_root();
        let res = call_tool(
            &root,
            &json!({ "name": "speech.stt", "arguments": { "path": "in.wav", "task": "translate" } }),
        );
        assert_eq!(res["isError"], true);
        assert!(res["content"][0]["text"]
            .as_str()
            .unwrap()
            .contains("transcribe"));
    }

    #[test]
    fn stt_missing_whisper_binary_is_error() {
        let root = temp_root();
        let mut samples = vec![0.0f32; 4000];
        for i in 0..4000 {
            samples.push((i as f32 * 0.05).sin() * 0.5);
        }
        fs::write(root.join("in.wav"), make_wav(&samples, 16000)).unwrap();
        let res = call_tool(
            &root,
            &json!({ "name": "speech.stt", "arguments": { "path": "in.wav" } }),
        );
        assert_eq!(res["isError"], true);
        assert!(res["content"][0]["text"]
            .as_str()
            .unwrap()
            .contains("SYNCHRO_WHISPER_BIN"));
    }

    #[test]
    fn tts_missing_piper_binary_is_error() {
        let root = temp_root();
        let res = call_tool(
            &root,
            &json!({ "name": "speech.tts", "arguments": { "text": "привет" } }),
        );
        assert_eq!(res["isError"], true);
        assert!(res["content"][0]["text"]
            .as_str()
            .unwrap()
            .contains("SYNCHRO_PIPER_BIN"));
    }

    #[test]
    fn tts_rejects_long_text() {
        let root = temp_root();
        let long = "а".repeat(TTS_MAX_CHARS + 10);
        let res = call_tool(
            &root,
            &json!({ "name": "speech.tts", "arguments": { "text": long } }),
        );
        assert_eq!(res["isError"], true);
        assert!(res["content"][0]["text"]
            .as_str()
            .unwrap()
            .contains("split"));
    }

    #[test]
    fn parse_whisper_json_object_with_segments() {
        let raw = r#"{"text":"Привет мир","segments":[{"start":0.0,"end":1.2,"text":" Привет"},{"start":1.2,"end":2.0,"text":" мир"}]}"#;
        let t = parse_whisper_json(raw).unwrap();
        assert_eq!(t.text, "Привет мир");
        assert_eq!(t.segments.len(), 2);
        assert_eq!(t.segments[0].start_ms, 0);
        assert_eq!(t.segments[0].end_ms, 1200);
        assert_eq!(t.segments[1].text, "мир");
    }

    #[test]
    fn parse_whisper_json_array_with_offsets() {
        let raw = r#"[{"offsets":{"from":0,"to":500},"text":" a"},{"offsets":{"from":500,"to":900},"text":" b"}]"#;
        let t = parse_whisper_json(raw).unwrap();
        assert_eq!(t.segments.len(), 2);
        assert_eq!(t.segments[0].start_ms, 0);
        assert_eq!(t.segments[0].end_ms, 500);
        assert_eq!(t.segments[1].text, "b");
        assert_eq!(t.text, "a b");
    }

    #[test]
    fn parse_whisper_json_invalid_is_error() {
        assert!(parse_whisper_json("not json").is_err());
    }

    #[test]
    fn build_whisper_args_lists_config() {
        let args = build_whisper_args("model.bin", "ru", "/root/in.wav", "/root/out");
        assert_eq!(args[0], "-m");
        assert!(args.contains(&"ru".to_string()));
        assert!(args.contains(&"model.bin".to_string()));
        assert!(args.contains(&"/root/out".to_string()));
        assert!(args.contains(&"/root/in.wav".to_string()));
    }

    #[test]
    fn build_piper_args_includes_length_scale() {
        let plain = build_piper_args("voice.onnx", "/root/o.wav", None);
        assert!(plain.contains(&"--output_file".to_string()));
        assert!(!plain.contains(&"--length_scale".to_string()));
        let scaled = build_piper_args("voice.onnx", "/root/o.wav", Some(1.5));
        assert!(scaled.contains(&"--length_scale".to_string()));
        assert!(scaled.contains(&"1.5".to_string()));
    }

    #[test]
    fn build_llama_tts_args_includes_model_mmproj_and_output() {
        let args = build_llama_tts_args(
            "model.gguf",
            "mmproj.gguf",
            "привет мир",
            "ru",
            Some("ref.wav"),
            "/root/o.wav",
        );
        assert!(args
            .windows(2)
            .any(|w| w[0] == "-m" && w[1] == "model.gguf"));
        assert!(args
            .windows(2)
            .any(|w| w[0] == "-mm" && w[1] == "mmproj.gguf"));
        assert!(args
            .windows(2)
            .any(|w| w[0] == "-p" && w[1] == "привет мир"));
        assert!(args
            .windows(2)
            .any(|w| w[0] == "--tts-lang" && w[1] == "ru"));
        assert!(args
            .windows(2)
            .any(|w| w[0] == "--output" && w[1] == "/root/o.wav"));
        assert!(args
            .windows(2)
            .any(|w| w[0] == "--tts-speaker-file" && w[1] == "ref.wav"));
    }

    #[test]
    fn build_llama_tts_args_omits_speaker_file_when_absent() {
        let args = build_llama_tts_args("m", "mm", "t", "ru", None, "/root/o.wav");
        assert!(!args.iter().any(|a| a == "--tts-speaker-file"));
        // Empty string is treated as absent too.
        let args = build_llama_tts_args("m", "mm", "t", "ru", Some(""), "/root/o.wav");
        assert!(!args.iter().any(|a| a == "--tts-speaker-file"));
    }

    #[test]
    fn sanitized_env_only_keeps_known_vars() {
        let env = sanitized_env();
        let names: Vec<&str> = env.iter().map(|(k, _)| k.as_str()).collect();
        assert!(names.contains(&"PATH"));
        for name in names {
            assert!(["PATH", "HOME", "USERPROFILE", "LANG"].contains(&name));
        }
    }

    #[test]
    fn write_then_decode_wav_roundtrip() {
        let samples = vec![0.0f32, 0.25, -0.5, 0.75, -1.0, 1.0];
        let wav = make_wav(&samples, 22050);
        let decoded = decode_wav(&wav).unwrap();
        assert_eq!(decoded.sample_rate, 22050);
        assert!((decoded.mono[0].abs() - 0.0).abs() < 1e-6);
        assert!((decoded.mono[1] - 0.25).abs() < 0.01);
        assert!(decoded.mono[5].abs() > 0.99);
    }
}
