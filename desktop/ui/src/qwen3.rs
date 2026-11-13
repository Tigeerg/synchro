//! One-click Qwen3-TTS installation for the desktop client.
//!
//! Downloads a pinned llama.cpp Windows release (which ships `llama-tts.exe`
//! plus its DLLs), the Qwen3-TTS 1.7B GGUF model and its `mmproj`, unpacks the
//! engine into `%LOCALAPPDATA%\Synchro\qwen3\llama` and the model into
//! `...\qwen3\models`, then gives `auth::save_qwen3_paths` the four paths so
//! `synchro-agent` forwards them to `synchro-mcp` as `SYNCHRO_QWEN3_TTS_*`.
//!
//! The model is ~1.5 GB (Q4_K_M + mmproj Q8). Everything returns a friendly
//! Russian error on failure; nothing panics. Network is touched only during a
//! user-triggered install (never in unit tests).

// The download/unpack bits are Windows-only; keep other targets warning-free.
#![cfg_attr(not(windows), allow(dead_code))]

use std::io::{Read, Write};
use std::path::Path;
use std::time::Duration;

use crate::auth::AgentConfig;

/// Pinned llama.cpp release that ships `llama-tts.exe` for Windows CPUs.
pub const LLAMA_RELEASE_ZIP_URL: &str =
    "https://github.com/ggml-org/llama.cpp/releases/download/b12345/llama-b12345-bin-win-cpu-x64.zip";

pub const MODEL_URL: &str =
    "https://huggingface.co/ggml-org/Qwen3-TTS-12Hz-1.7B-Base-GGUF/resolve/main/Qwen3-TTS-12Hz-1.7B-Base-Q4_K_M.gguf";
pub const MMPROJ_URL: &str =
    "https://huggingface.co/ggml-org/Qwen3-TTS-12Hz-1.7B-Base-GGUF/resolve/main/mmproj-Qwen3-TTS-12Hz-1.7B-Base-Q8_0.gguf";

/// CUDA build of llama.cpp (NVIDIA GPUs) plus the CUDA runtime DLLs it needs.
pub const CUDA_ZIP_URL: &str = "https://github.com/ggml-org/llama.cpp/releases/download/b12345/llama-b12345-bin-win-cuda-12.4-x64.zip";
pub const CUDART_ZIP_URL: &str = "https://github.com/ggml-org/llama.cpp/releases/download/b12345/cudart-llama-bin-win-cuda-12.4-x64.zip";

pub const MODEL_FILENAME: &str = "Qwen3-TTS-12Hz-1.7B-Base-Q4_K_M.gguf";
pub const MMPROJ_FILENAME: &str = "mmproj-Qwen3-TTS-12Hz-1.7B-Base-Q8_0.gguf";
pub const REF_FILENAME: &str = "qwen3-ref-ru.wav";

/// Default Russian reference voice bundled with the app. Used so the model
/// clones a Russian speaker out of the box; can be replaced by the user later.
const REF_WAV: &[u8] = include_bytes!("../assets/qwen3-ref-ru.wav");

/// Minimum plausible sizes — a shorter file is a truncated download.
const MODEL_MIN_BYTES: u64 = 900_000_000;
const MMPROJ_MIN_BYTES: u64 = 400_000_000;

fn file_at_least(path: &Path, min: u64) -> bool {
    path.metadata()
        .map(|m| m.is_file() && m.len() >= min)
        .unwrap_or(false)
}

/// True when an NVIDIA GPU is present (so the CUDA build is worth installing).
fn has_nvidia_gpu() -> bool {
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        let output = std::process::Command::new("nvidia-smi")
            .arg("-L")
            .creation_flags(0x0800_0000)
            .output();
        matches!(output, Ok(o) if o.status.success() && !o.stdout.is_empty())
    }
    #[cfg(not(windows))]
    {
        false
    }
}

/// True when the installed engine is the CUDA build (its folder has CUDA DLLs),
/// so synthesis should offload all layers with `-ngl 99`.
fn is_cuda_build(bin: &str) -> bool {
    let Some(dir) = Path::new(bin).parent() else {
        return false;
    };
    let Ok(entries) = std::fs::read_dir(dir) else {
        return false;
    };
    entries.flatten().any(|entry| {
        let name = entry.file_name().to_string_lossy().to_lowercase();
        name.ends_with(".dll") && (name.contains("cuda") || name.starts_with("cudart"))
    })
}

#[derive(Clone, Debug, Default)]
pub struct Qwen3Paths {
    pub bin: String,
    pub model: String,
    pub mmproj: String,
    pub speaker_file: Option<String>,
}

impl Qwen3Paths {
    /// Build the paths from a saved agent config, if the engine is configured.
    pub fn from_config(cfg: &AgentConfig) -> Option<Self> {
        Some(Self {
            bin: cfg.qwen3_bin.clone()?,
            model: cfg.qwen3_model.clone()?,
            mmproj: cfg.qwen3_mmproj.clone()?,
            speaker_file: cfg.qwen3_speaker_file.clone(),
        })
    }
}

/// True when the saved config already points at an existing engine + model.
pub fn is_installed(cfg: &AgentConfig) -> bool {
    [
        cfg.qwen3_bin.as_ref(),
        cfg.qwen3_model.as_ref(),
        cfg.qwen3_mmproj.as_ref(),
    ]
    .iter()
    .all(|opt| opt.map(|p| Path::new(p).is_file()).unwrap_or(false))
}

/// Download + unpack the engine, model and mmproj, reporting progress.
pub fn install(state: &Path, mut progress: impl FnMut(&str, f32)) -> Result<Qwen3Paths, String> {
    #[cfg(not(windows))]
    {
        let _ = (state, &mut progress);
        return Err(
            "Установка Qwen3-TTS сейчас доступна на Windows; на Linux используйте системный llama.cpp."
                .to_string(),
        );
    }
    #[cfg(windows)]
    {
        let root = state.join("qwen3");
        let bin_dir = root.join("llama");
        let model_dir = root.join("models");
        std::fs::create_dir_all(&bin_dir).map_err(|e| format!("не удалось создать папку: {e}"))?;
        std::fs::create_dir_all(&model_dir)
            .map_err(|e| format!("не удалось создать папку: {e}"))?;

        let bin = bin_dir.join("llama-tts.exe");
        let model = model_dir.join(MODEL_FILENAME);
        let mmproj = model_dir.join(MMPROJ_FILENAME);
        let ref_path = model_dir.join(REF_FILENAME);

        // Idempotent: if everything is already present (and not truncated), do
        // not re-download.
        if bin.is_file()
            && file_at_least(&model, MODEL_MIN_BYTES)
            && file_at_least(&mmproj, MMPROJ_MIN_BYTES)
        {
            if !ref_path.is_file() {
                let _ = std::fs::write(&ref_path, REF_WAV);
            }
            progress("Готово", 1.0);
            return Ok(Qwen3Paths {
                bin: bin.to_string_lossy().into_owned(),
                model: model.to_string_lossy().into_owned(),
                mmproj: mmproj.to_string_lossy().into_owned(),
                speaker_file: Some(ref_path.to_string_lossy().into_owned()),
            });
        }

        let client = reqwest::blocking::Client::builder()
            .connect_timeout(Duration::from_secs(30))
            .timeout(Duration::from_secs(3600))
            .build()
            .map_err(|e| format!("не удалось настроить сеть: {e}"))?;

        if !bin.is_file() {
            let cuda = has_nvidia_gpu();
            progress(
                if cuda {
                    "Скачиваю движок llama-tts (CUDA)…"
                } else {
                    "Скачиваю движок llama-tts…"
                },
                0.02,
            );
            let zip_path = root.join("llama.zip");
            let engine_url = if cuda {
                CUDA_ZIP_URL
            } else {
                LLAMA_RELEASE_ZIP_URL
            };
            download(
                &client,
                engine_url,
                &zip_path,
                "движок",
                0.02,
                if cuda { 0.06 } else { 0.12 },
                &mut progress,
            )?;
            progress("Распаковываю движок…", 0.15);
            extract_llama(&zip_path, &bin_dir)?;
            let _ = std::fs::remove_file(&zip_path);

            if cuda {
                // The CUDA runtime DLLs (cudart) sit next to llama-tts.exe.
                progress("Скачиваю CUDA runtime…", 0.16);
                let cudart_path = root.join("cudart.zip");
                download(
                    &client,
                    CUDART_ZIP_URL,
                    &cudart_path,
                    "CUDA runtime",
                    0.16,
                    0.06,
                    &mut progress,
                )?;
                extract_llama(&cudart_path, &bin_dir)?;
                let _ = std::fs::remove_file(&cudart_path);
            }

            // Safety: if the GPU archive lacked llama-tts.exe, use the CPU
            // build so the engine still works (just without GPU offload).
            if !bin.is_file() {
                download(
                    &client,
                    LLAMA_RELEASE_ZIP_URL,
                    &zip_path,
                    "движок",
                    0.2,
                    0.1,
                    &mut progress,
                )?;
                extract_llama(&zip_path, &bin_dir)?;
                let _ = std::fs::remove_file(&zip_path);
            }
        }
        if !bin.is_file() {
            return Err("не удалось найти llama-tts.exe после распаковки".to_string());
        }

        if !file_at_least(&model, MODEL_MIN_BYTES) {
            progress("Скачиваю модель Qwen3-TTS (~1 ГБ)…", 0.2);
            download(
                &client,
                MODEL_URL,
                &model,
                "модель",
                0.2,
                0.52,
                &mut progress,
            )?;
        }
        if !file_at_least(&mmproj, MMPROJ_MIN_BYTES) {
            progress("Скачиваю mmproj…", 0.75);
            download(
                &client,
                MMPROJ_URL,
                &mmproj,
                "mmproj",
                0.75,
                0.23,
                &mut progress,
            )?;
        }

        progress("Готовлю референс голоса…", 0.99);
        std::fs::write(&ref_path, REF_WAV)
            .map_err(|e| format!("не удалось записать референс: {e}"))?;
        progress("Готово", 1.0);

        Ok(Qwen3Paths {
            bin: bin.to_string_lossy().into_owned(),
            model: model.to_string_lossy().into_owned(),
            mmproj: mmproj.to_string_lossy().into_owned(),
            speaker_file: Some(ref_path.to_string_lossy().into_owned()),
        })
    }
}

/// Synthesize `text` into `out` with the installed `llama-tts` engine. Used by
/// the "Проверить синтез" button. Runs the binary as configured and reports a
/// short error excerpt on failure.
pub fn synthesize(paths: &Qwen3Paths, text: &str, out: &Path) -> Result<(), String> {
    let mut cmd = std::process::Command::new(&paths.bin);
    cmd.arg("-m")
        .arg(&paths.model)
        .arg("-mm")
        .arg(&paths.mmproj)
        .arg("-p")
        .arg(text)
        .arg("--tts-lang")
        .arg("ru")
        .arg("--output")
        .arg(out);
    if is_cuda_build(&paths.bin) {
        // Offload all layers to the GPU (CUDA build).
        cmd.arg("-ngl").arg("99");
    }
    if let Some(sf) = &paths.speaker_file {
        if !sf.is_empty() {
            cmd.arg("--tts-speaker-file").arg(sf);
        }
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    let output = cmd
        .output()
        .map_err(|e| format!("не удалось запустить движок: {e}"))?;
    if !output.status.success() {
        let stderr = String::from_utf8_lossy(&output.stderr);
        let excerpt: String = stderr.chars().take(300).collect();
        return Err(format!("движок вернул ошибку: {excerpt}"));
    }
    if !out.is_file() {
        return Err("движок не создал аудиофайл".to_string());
    }
    Ok(())
}

/// Extract only `llama-tts.exe` and the `.dll` files from the release zip,
/// flattening paths so nothing can escape the destination directory.
#[cfg(windows)]
fn extract_llama(zip_path: &Path, dest: &Path) -> Result<(), String> {
    let file =
        std::fs::File::open(zip_path).map_err(|e| format!("не удалось открыть архив: {e}"))?;
    let mut archive = zip::ZipArchive::new(file).map_err(|e| format!("повреждённый архив: {e}"))?;
    for i in 0..archive.len() {
        let mut entry = archive
            .by_index(i)
            .map_err(|e| format!("ошибка чтения архива: {e}"))?;
        if entry.is_dir() {
            continue;
        }
        let name = entry.name().to_string();
        let keep = name.eq_ignore_ascii_case("llama-tts.exe")
            || name.to_ascii_lowercase().ends_with(".dll");
        if !keep {
            continue;
        }
        let Some(rel) = entry.enclosed_name() else {
            continue;
        };
        let Some(file_name) = rel.file_name() else {
            continue;
        };
        let out_path = dest.join(file_name);
        let mut buf = Vec::new();
        entry
            .read_to_end(&mut buf)
            .map_err(|e| format!("не удалось прочитать файл: {e}"))?;
        std::fs::write(&out_path, &buf).map_err(|e| format!("не удалось распаковать файл: {e}"))?;
    }
    Ok(())
}

/// Stream `url` to `dest`, reporting progress as `start + span * fraction`.
fn download(
    client: &reqwest::blocking::Client,
    url: &str,
    dest: &Path,
    label: &str,
    start: f32,
    span: f32,
    progress: &mut dyn FnMut(&str, f32),
) -> Result<(), String> {
    let mut resp = client
        .get(url)
        .send()
        .map_err(|e| format!("не удалось скачать {label}: сетевая ошибка ({e})"))?;
    if !resp.status().is_success() {
        return Err(format!(
            "не удалось скачать {label}: сервер ответил {}",
            resp.status()
        ));
    }
    let total = resp.content_length().unwrap_or(0);
    let mut out = std::fs::File::create(dest)
        .map_err(|e| format!("не удалось создать файл для {label}: {e}"))?;
    let mut buf = vec![0u8; 64 * 1024];
    let mut written = 0u64;
    loop {
        let n = resp
            .read(&mut buf)
            .map_err(|e| format!("ошибка при скачивании {label}: {e}"))?;
        if n == 0 {
            break;
        }
        out.write_all(&buf[..n])
            .map_err(|e| format!("не удалось записать {label}: {e}"))?;
        written += n as u64;
        if total > 0 {
            let fraction = start + span * (written as f32 / total as f32);
            progress(label, fraction.min(1.0));
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;

    fn cfg_with(qwen3: [Option<PathBuf>; 4]) -> AgentConfig {
        let s = |p: Option<PathBuf>| p.map(|p| p.to_string_lossy().into_owned());
        AgentConfig {
            server_ws: String::new(),
            device_key: String::new(),
            device_id: String::new(),
            name: String::new(),
            capabilities: Vec::new(),
            piper_bin: None,
            piper_voice: None,
            whisper_bin: None,
            whisper_model: None,
            qwen3_bin: s(qwen3[0].clone()),
            qwen3_model: s(qwen3[1].clone()),
            qwen3_mmproj: s(qwen3[2].clone()),
            qwen3_speaker_file: s(qwen3[3].clone()),
        }
    }

    #[test]
    fn model_urls_end_with_expected_filenames() {
        assert!(MODEL_URL.ends_with(MODEL_FILENAME));
        assert!(MMPROJ_URL.ends_with(MMPROJ_FILENAME));
        assert!(LLAMA_RELEASE_ZIP_URL.ends_with(".zip"));
    }

    #[test]
    fn is_installed_requires_bin_model_and_mmproj() {
        let dir = std::env::temp_dir().join(format!("synchro-qwen3-inst-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        let bin = dir.join("llama-tts.exe");
        let model = dir.join("model.gguf");
        let mmproj = dir.join("mmproj.gguf");
        std::fs::write(&bin, b"MZ").unwrap();
        std::fs::write(&model, b"m").unwrap();
        std::fs::write(&mmproj, b"p").unwrap();

        assert!(is_installed(&cfg_with([
            Some(bin.clone()),
            Some(model.clone()),
            Some(mmproj.clone()),
            None,
        ])));
        // Missing mmproj -> not installed.
        assert!(!is_installed(&cfg_with([
            Some(bin.clone()),
            Some(model.clone()),
            None,
            None,
        ])));
        // Empty config -> not installed.
        assert!(!is_installed(&cfg_with([None, None, None, None])));
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[cfg(windows)]
    #[test]
    fn extract_llama_keeps_only_exe_and_dlls() {
        use std::io::Write as _;
        let dir = std::env::temp_dir().join(format!("synchro-qwen3-zip-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        let zip_path = dir.join("payload.zip");
        {
            let f = std::fs::File::create(&zip_path).unwrap();
            let mut zw = zip::ZipWriter::new(f);
            let opts = zip::write::SimpleFileOptions::default();
            for (name, bytes) in [
                ("llama-tts.exe", b"MZ".as_slice()),
                ("llama.dll", b"DLL".as_slice()),
                ("README.txt", b"docs".as_slice()),
            ] {
                zw.start_file(name, opts).unwrap();
                zw.write_all(bytes).unwrap();
            }
            zw.finish().unwrap();
        }
        let out = dir.join("out");
        std::fs::create_dir_all(&out).unwrap();
        extract_llama(&zip_path, &out).unwrap();
        assert!(out.join("llama-tts.exe").is_file());
        assert!(out.join("llama.dll").is_file());
        assert!(!out.join("README.txt").exists());
        let _ = std::fs::remove_dir_all(&dir);
    }
}
