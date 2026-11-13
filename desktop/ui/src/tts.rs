//! Local speech synthesis for the desktop "voice test" panel: run Qwen3-TTS
//! (llama.cpp) or Piper, play the resulting WAV in-process, and list reference
//! voices. Playback uses Win32 `PlaySoundW` (no external player window).

use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::sync::Mutex;

use crate::auth::AgentConfig;
use crate::qwen3::{self, Qwen3Paths};

/// A selectable reference voice (name + absolute WAV path).
#[derive(Clone, Debug)]
pub struct Voice {
    pub name: String,
    pub path: String,
}

/// Discover Piper voices: every `*.onnx` in `state/piper/voices`, with the file
/// stem prettified (`ru_RU-dmitri-medium` -> `Dmitri`).
pub fn list_piper_voices(state: &Path) -> Vec<Voice> {
    let dir = state.join("piper").join("voices");
    let mut out: Vec<Voice> = Vec::new();
    if let Ok(entries) = std::fs::read_dir(&dir) {
        for entry in entries.flatten() {
            let path = entry.path();
            if !path
                .extension()
                .map(|x| x.eq_ignore_ascii_case("onnx"))
                .unwrap_or(false)
            {
                continue;
            }
            let stem = path
                .file_stem()
                .map(|s| s.to_string_lossy().into_owned())
                .unwrap_or_else(|| "Голос".to_string());
            let name = stem
                .split('-')
                .nth(1)
                .filter(|s| !s.is_empty())
                .map(|s| {
                    let mut chars = s.chars();
                    match chars.next() {
                        Some(first) => first.to_uppercase().collect::<String>() + chars.as_str(),
                        None => s.to_string(),
                    }
                })
                .unwrap_or(stem);
            out.push(Voice {
                name,
                path: path.to_string_lossy().into_owned(),
            });
        }
    }
    out.sort_by_key(|a| a.name.to_lowercase());
    out
}

/// Build a `Voice` from a model path, prettifying the file stem
/// (`ru_RU-irina-medium` -> `Irina`).
pub fn voice_from_path(path: &str) -> Voice {
    let stem = std::path::Path::new(path)
        .file_stem()
        .map(|s| s.to_string_lossy().into_owned())
        .unwrap_or_else(|| "Голос".to_string());
    let name = stem
        .split('-')
        .nth(1)
        .filter(|s| !s.is_empty())
        .map(|s| {
            let mut chars = s.chars();
            match chars.next() {
                Some(first) => first.to_uppercase().collect::<String>() + chars.as_str(),
                None => s.to_string(),
            }
        })
        .unwrap_or(stem);
    Voice {
        name,
        path: path.to_string(),
    }
}

/// Discover reference voices: the built-in one first, then every `*.wav` in
/// `state/qwen3/voices`. Deduplicated by path.
pub fn list_voices(state: &Path) -> Vec<Voice> {
    let mut out: Vec<Voice> = Vec::new();
    let builtin = state.join("qwen3").join("models").join("qwen3-ref-ru.wav");
    if builtin.is_file() {
        out.push(Voice {
            name: "Встроенный (Ирина)".to_string(),
            path: builtin.to_string_lossy().into_owned(),
        });
    }
    let dir = state.join("qwen3").join("voices");
    if let Ok(entries) = std::fs::read_dir(&dir) {
        let mut extra: Vec<Voice> = entries
            .flatten()
            .map(|e| e.path())
            .filter(|p| {
                p.extension()
                    .map(|x| x.eq_ignore_ascii_case("wav"))
                    .unwrap_or(false)
            })
            .map(|p| Voice {
                name: p
                    .file_stem()
                    .map(|s| s.to_string_lossy().into_owned())
                    .unwrap_or_else(|| "Голос".to_string()),
                path: p.to_string_lossy().into_owned(),
            })
            .collect();
        extra.sort_by_key(|a| a.name.to_lowercase());
        for v in extra {
            if !out.iter().any(|o| o.path == v.path) {
                out.push(v);
            }
        }
    }
    out
}

/// Synthesize `text` with the chosen engine into `out`.
/// `engine`: 0 = Qwen3-TTS, 1 = Piper, 2 = Silero.
pub fn synthesize(
    state: &Path,
    cfg: &AgentConfig,
    engine: i32,
    text: &str,
    speaker: Option<&str>,
    out: &Path,
) -> Result<(), String> {
    let text = text.trim();
    if text.is_empty() {
        return Err("Введите текст".to_string());
    }
    match engine {
        1 => synthesize_piper(cfg, text, out),
        2 => synthesize_silero(state, text, speaker.unwrap_or("xenia"), out),
        _ => synthesize_qwen3(cfg, text, speaker, out),
    }
}

fn synthesize_qwen3(
    cfg: &AgentConfig,
    text: &str,
    speaker: Option<&str>,
    out: &Path,
) -> Result<(), String> {
    let mut paths =
        Qwen3Paths::from_config(cfg).ok_or_else(|| "Qwen3-TTS не установлен".to_string())?;
    if let Some(sf) = speaker {
        if !sf.trim().is_empty() {
            paths.speaker_file = Some(sf.trim().to_string());
        }
    }
    qwen3::synthesize(&paths, text, out)
}

fn synthesize_piper(cfg: &AgentConfig, text: &str, out: &Path) -> Result<(), String> {
    let bin = cfg
        .piper_bin
        .clone()
        .ok_or_else(|| "Piper не установлен (включите «Голос на этом ПК»)".to_string())?;
    let voice = cfg
        .piper_voice
        .clone()
        .ok_or_else(|| "Голос Piper не настроен".to_string())?;
    let mut cmd = Command::new(&bin);
    cmd.arg("-m")
        .arg(&voice)
        .arg("--output_file")
        .arg(out)
        // VITS prosody: a bit more variability and slightly slower pacing sounds
        // more human; the sentence pause improves the semantic phrasing.
        .arg("--noise_scale")
        .arg("0.75")
        .arg("--noise_w")
        .arg("0.9")
        .arg("--length_scale")
        .arg("1.05")
        .arg("--sentence_silence")
        .arg("0.35")
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .stderr(Stdio::piped());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000);
    }
    let mut child = cmd
        .spawn()
        .map_err(|e| format!("не удалось запустить Piper: {e}"))?;
    if let Some(mut stdin) = child.stdin.take() {
        stdin
            .write_all(text.as_bytes())
            .map_err(|e| format!("не удалось передать текст в Piper: {e}"))?;
    }
    let output = child
        .wait_with_output()
        .map_err(|e| format!("ошибка ожидания Piper: {e}"))?;
    if !output.status.success() {
        let err = String::from_utf8_lossy(&output.stderr);
        return Err(format!(
            "Piper вернул ошибку: {}",
            err.chars().take(300).collect::<String>()
        ));
    }
    if !out.is_file() {
        return Err("Piper не создал аудиофайл".to_string());
    }
    Ok(())
}

/// The Python interpreter of the bundled Silero runtime (`state/silero/.venv`).
fn silero_python(state: &Path) -> PathBuf {
    #[cfg(windows)]
    {
        state
            .join("silero")
            .join(".venv")
            .join("Scripts")
            .join("python.exe")
    }
    #[cfg(not(windows))]
    {
        state
            .join("silero")
            .join(".venv")
            .join("bin")
            .join("python")
    }
}

fn silero_models(state: &Path) -> PathBuf {
    state.join("silero").join("models")
}

/// True when the bundled Silero runtime and its ONNX models are present.
pub fn is_silero_installed(state: &Path) -> bool {
    silero_python(state).is_file() && silero_models(state).join("acoustic_v5_6_ru.onnx").is_file()
}

/// Fixed Silero Russian voices (the ONNX runtime ships these five).
pub fn list_silero_voices() -> Vec<Voice> {
    ["aidar", "baya", "eugene", "kseniya", "xenia"]
        .iter()
        .map(|id| Voice {
            name: {
                let mut c = id.chars();
                match c.next() {
                    Some(f) => f.to_uppercase().collect::<String>() + c.as_str(),
                    None => id.to_string(),
                }
            },
            path: id.to_string(),
        })
        .collect()
}

/// The currently selected Silero voice id (default `xenia`).
pub fn selected_silero_voice(state: &Path) -> String {
    std::fs::read_to_string(state.join("silero").join("selected.txt"))
        .map(|s| s.trim().to_string())
        .ok()
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| "xenia".to_string())
}

/// Persist the selected Silero voice id.
pub fn save_silero_voice(state: &Path, voice: &str) -> Result<(), String> {
    let dir = state.join("silero");
    std::fs::create_dir_all(&dir).map_err(|e| format!("не удалось создать папку: {e}"))?;
    std::fs::write(dir.join("selected.txt"), voice.trim())
        .map_err(|e| format!("не удалось сохранить голос: {e}"))
}

const SILERO_WORKER_PY: &str = include_str!("../assets/silero_worker.py");

struct SileroWorker {
    child: Child,
    stdin: ChildStdin,
    stdout: BufReader<ChildStdout>,
}

/// A single long-lived Silero worker, so the ~300 MB models load once.
static SILERO_WORKER: Mutex<Option<SileroWorker>> = Mutex::new(None);

fn silero_worker_path(state: &Path) -> PathBuf {
    state.join("silero").join("worker.py")
}

/// Synthesize with the bundled Silero ONNX runtime through a persistent worker.
fn synthesize_silero(state: &Path, text: &str, voice: &str, out: &Path) -> Result<(), String> {
    let python = silero_python(state);
    if !python.is_file() {
        return Err("Silero не установлен".to_string());
    }
    let models = silero_models(state);

    let worker_py = silero_worker_path(state);
    if let Some(parent) = worker_py.parent() {
        std::fs::create_dir_all(parent).map_err(|e| format!("не удалось создать папку: {e}"))?;
    }
    std::fs::write(&worker_py, SILERO_WORKER_PY)
        .map_err(|e| format!("не удалось записать воркер Silero: {e}"))?;

    let out_str = out.to_string_lossy().into_owned();
    let safe_text: String = text.replace(&['\n', '\r', '\t'][..], " ");

    let mut guard = SILERO_WORKER
        .lock()
        .map_err(|_| "Silero: блокировка недоступна".to_string())?;

    let dead = match guard.as_mut() {
        Some(w) => matches!(w.child.try_wait(), Ok(Some(_)) | Err(_)),
        None => true,
    };
    if dead {
        if let Some(mut old) = guard.take() {
            let _ = old.child.kill();
        }
        let mut cmd = Command::new(&python);
        cmd.arg(&worker_py)
            .arg(&models)
            .env("SILERO_ONNX_MODELS", &models)
            .env("PYTHONUTF8", "1")
            .env("PYTHONIOENCODING", "utf-8")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null());
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            cmd.creation_flags(0x0800_0000);
        }
        let mut child = cmd
            .spawn()
            .map_err(|e| format!("не удалось запустить Silero: {e}"))?;
        let stdin = child.stdin.take().ok_or("Silero: нет stdin")?;
        let stdout = child.stdout.take().ok_or("Silero: нет stdout")?;
        *guard = Some(SileroWorker {
            child,
            stdin,
            stdout: BufReader::new(stdout),
        });
    }

    let result = {
        let Some(worker) = guard.as_mut() else {
            return Err("Silero не запущен".to_string());
        };
        worker_request(worker, voice, &out_str, &safe_text, out)
    };

    if result.is_err() {
        let worker_dead = match guard.as_mut() {
            Some(w) => matches!(w.child.try_wait(), Ok(Some(_)) | Err(_)),
            None => false,
        };
        if worker_dead {
            *guard = None;
        }
    }
    result
}

fn worker_request(
    worker: &mut SileroWorker,
    voice: &str,
    out_str: &str,
    text: &str,
    out: &Path,
) -> Result<(), String> {
    let request = format!("{voice}\t{out_str}\t{text}\n");
    worker
        .stdin
        .write_all(request.as_bytes())
        .map_err(|e| format!("Silero: не удалось отправить запрос: {e}"))?;
    worker
        .stdin
        .flush()
        .map_err(|e| format!("Silero: не удалось отправить запрос: {e}"))?;

    let mut line = String::new();
    loop {
        line.clear();
        let n = worker
            .stdout
            .read_line(&mut line)
            .map_err(|e| format!("Silero: ошибка чтения: {e}"))?;
        if n == 0 {
            return Err("Silero завершился без ответа".to_string());
        }
        let trimmed = line.trim();
        if trimmed.is_empty() || trimmed == "READY" {
            continue;
        }
        if trimmed == "OK" {
            if !out.is_file() {
                return Err("Silero не создал аудиофайл".to_string());
            }
            return Ok(());
        }
        if let Some(err) = trimmed.strip_prefix("ERR ") {
            return Err(format!("Silero: {err}"));
        }
    }
}

/// Stop the background Silero worker (called on app close).
pub fn shutdown_silero() {
    if let Ok(mut guard) = SILERO_WORKER.lock() {
        if let Some(mut worker) = guard.take() {
            let _ = worker.stdin.write_all(b"EXIT\n");
            let _ = worker.stdin.flush();
            std::thread::spawn(move || {
                let _ = worker.child.kill();
                let _ = worker.child.wait();
            });
        }
    }
}

/// Play a WAV file in-process (async, no external window).
pub fn play(path: &Path) {
    #[cfg(windows)]
    {
        use std::os::windows::ffi::OsStrExt;
        let wide: Vec<u16> = path.as_os_str().encode_wide().chain(Some(0)).collect();
        // SND_FILENAME | SND_ASYNC | SND_NODEFAULT
        let _ = unsafe { play_sound_w(wide.as_ptr(), std::ptr::null_mut(), 0x0002_0003) };
    }
    #[cfg(not(windows))]
    {
        let _ = Command::new("sh")
            .arg("-c")
            .arg(format!(
                "(aplay \"{}\" || paplay \"{}\") >/dev/null 2>&1 &",
                path.display(),
                path.display()
            ))
            .spawn();
    }
}

#[cfg(windows)]
#[link(name = "winmm")]
extern "system" {
    fn PlaySoundW(psz_sound: *const u16, hmod: *mut core::ffi::c_void, fdw_sound: u32) -> i32;
}

#[cfg(windows)]
unsafe fn play_sound_w(ptr: *const u16, hmod: *mut core::ffi::c_void, flags: u32) -> i32 {
    PlaySoundW(ptr, hmod, flags)
}

/// Path for the most recent test synthesis.
pub fn test_output_path(state: &Path) -> PathBuf {
    state.join("tts-test.wav")
}
