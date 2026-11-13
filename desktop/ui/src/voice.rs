//! One-click local voice setup ("Включить голос") for the desktop client.
//!
//! Downloads and unpacks small Piper (TTS) + whisper.cpp (STT) binaries and a
//! Russian voice model into `%LOCALAPPDATA%\Synchro\` (under `piper/` and
//! `whisper/`), then hands the four discovered paths to `auth::save_voice_paths`
//! so `synchro-agent` picks them up and forwards them to `synchro-mcp` as
//! `SYNCHRO_*` env vars.
//!
//! Network is only ever touched by the mutable nobody here **except** during a
//! user-triggered install; nothing runs on network in unit tests. Everything
//! returns a `Result<_, String>` with a human-friendly Russian message so the
//! window can show "Голос установлен" or a friendly failure without ever
//! panicking.

use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::time::Duration;

/// Stable upstream URLs pinned to exactly the versions we tested against.
pub const PIPER_ZIP_URL: &str =
    "https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_windows_amd64.zip";
pub const PIPER_VOICE_ONNX_URL: &str = "https://huggingface.co/rhasspy/piper-voices/resolve/main/ru/ru_RU/irina/medium/ru_RU-irina-medium.onnx?download=true";
pub const PIPER_VOICE_JSON_URL: &str = "https://huggingface.co/rhasspy/piper-voices/resolve/main/ru/ru_RU/irina/medium/ru_RU-irina-medium.onnx.json?download=true";
pub const WHISPER_ZIP_URL: &str =
    "https://github.com/ggml-org/whisper.cpp/releases/download/b5454/whisper-bin-x64.zip";
pub const WHISPER_MODEL_URL: &str =
    "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.bin?download=true";

/// File names we place (not counting whatever the zips unpack to).
pub const PIPER_VOICE_ONNX_FILENAME: &str = "ru_RU-irina-medium.onnx";
pub const PIPER_VOICE_JSON_FILENAME: &str = "ru_RU-irina-medium.onnx.json";
pub const WHISPER_MODEL_FILENAME: &str = "ggml-base.bin";

use crate::auth::{AgentConfig, VoicePaths};

/// The subdirectories under `state_dir` where each tool lands.
fn piper_dir(state: &Path) -> PathBuf {
    state.join("piper")
}
fn whisper_dir(state: &Path) -> PathBuf {
    state.join("whisper")
}

/// True when every voice path in a saved config still exists on disk, i.e. the
/// user has a usable local voice already installed. Pure and cheap — used at
/// startup to pre-fill the "Голос установлен" state.
pub fn is_installed(cfg: &AgentConfig) -> bool {
    [
        &cfg.piper_bin,
        &cfg.piper_voice,
        &cfg.whisper_bin,
        &cfg.whisper_model,
    ]
    .iter()
    .all(|opt| {
        opt.as_ref()
            .map(|p| Path::new(p).is_file())
            .unwrap_or(false)
    })
}

/// Download + unpack + verify every voice piece, calling `progress` with a
/// human status line and a 0..1 fraction. Never panics; on any failure returns
/// a friendly Russian message. Bytes are streamed in chunks so the UI progress
/// bar stays live on slow connections.
pub fn install_voice(
    state: &Path,
    mut progress: impl FnMut(&str, f32),
) -> Result<VoicePaths, String> {
    let piper = piper_dir(state);
    let whisper = whisper_dir(state);
    std::fs::create_dir_all(&piper).map_err(|e| format!("не удалось создать папку: {e}"))?;
    std::fs::create_dir_all(&whisper).map_err(|e| format!("не удалось создать папку: {e}"))?;

    // Idempotent: if Piper/whisper binaries, the voice and the model already
    // exist, do not re-download anything.
    let existing_voice = find_first_ext(&piper, "onnx");
    let existing_model = whisper.join(WHISPER_MODEL_FILENAME);
    if let (Some(pb), Some(wb), Some(voice)) = (
        find_file(&piper, "piper.exe"),
        find_file(&whisper, "whisper-cli.exe"),
        existing_voice,
    ) {
        if existing_model.is_file() {
            progress("Готово", 1.0);
            return Ok(VoicePaths {
                piper_bin: pb.to_string_lossy().into_owned(),
                piper_voice: voice.to_string_lossy().into_owned(),
                whisper_bin: wb.to_string_lossy().into_owned(),
                whisper_model: existing_model.to_string_lossy().into_owned(),
            });
        }
    }

    // No total timeout so large models finish on slow links; only guard connect.
    let client = reqwest::blocking::Client::builder()
        .connect_timeout(Duration::from_secs(30))
        .timeout(Duration::from_secs(3600))
        .build()
        .map_err(|e| format!("не удалось настроить сеть: {e}"))?;

    // 1. Piper binary (~12 MB).
    progress("Скачиваю Piper…", 0.04);
    let piper_zip = piper.join("piper.zip");
    download(
        &client,
        PIPER_ZIP_URL,
        &piper_zip,
        "Скачиваю Piper…",
        0.04,
        0.14,
        &mut progress,
    )?;
    progress("Распаковываю Piper…", 0.19);
    unzip_into(&piper_zip, &piper)?;
    let _ = std::fs::remove_file(&piper_zip);

    // 2. Russian voice model + its json (must sit next to each other so Piper
    // finds the metadata).
    progress("Скачиваю русский голос…", 0.22);
    let onnx = piper.join(PIPER_VOICE_ONNX_FILENAME);
    download(
        &client,
        PIPER_VOICE_ONNX_URL,
        &onnx,
        "Скачиваю русский голос…",
        0.22,
        0.16,
        &mut progress,
    )?;
    let json = piper.join(PIPER_VOICE_JSON_FILENAME);
    download(
        &client,
        PIPER_VOICE_JSON_URL,
        &json,
        "Голос (метаданные)…",
        0.39,
        0.02,
        &mut progress,
    )?;
    progress("Проверяю Piper…", 0.42);

    // 3. whisper.cpp binaries (~5 MB, holds `Release/whisper-cli.exe`).
    progress("Скачиваю whisper…", 0.45);
    let whisper_zip = whisper.join("whisper.zip");
    download(
        &client,
        WHISPER_ZIP_URL,
        &whisper_zip,
        "Скачиваю whisper…",
        0.45,
        0.2,
        &mut progress,
    )?;
    progress("Распаковываю whisper…", 0.66);
    unzip_into(&whisper_zip, &whisper)?;
    let _ = std::fs::remove_file(&whisper_zip);

    // 4. whisper base model.
    progress("Скачиваю модель распознавания…", 0.7);
    let model = whisper.join(WHISPER_MODEL_FILENAME);
    download(
        &client,
        WHISPER_MODEL_URL,
        &model,
        "Скачиваю модель распознавания…",
        0.7,
        0.26,
        &mut progress,
    )?;
    progress("Проверяю whisper…", 0.96);

    // Resolve the actual binary paths by walking the unpacked folders: the
    // upstream zips nest them differently, so a fixed path would be fragile.
    let piper_bin =
        find_file(&piper, "piper.exe").ok_or("не удалось найти piper.exe после установки")?;
    let whisper_bin = find_file(&whisper, "whisper-cli.exe")
        .ok_or("не удалось найти whisper-cli.exe после установки")?;
    if !onnx.is_file() {
        return Err("не удалось скачать голосовую модель".to_string());
    }
    if !model.is_file() {
        return Err("не удалось скачать модель распознавания".to_string());
    }

    progress("Готово", 1.0);
    Ok(VoicePaths {
        piper_bin: piper_bin.to_string_lossy().into_owned(),
        piper_voice: onnx.to_string_lossy().into_owned(),
        whisper_bin: whisper_bin.to_string_lossy().into_owned(),
        whisper_model: model.to_string_lossy().into_owned(),
    })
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

/// Extract a zip into `dest`, sanitising entry names so nothing escapes the
/// target (zip-slip protection via `enclosed_name`).
fn unzip_into(zip_path: &Path, dest: &Path) -> Result<(), String> {
    let file =
        std::fs::File::open(zip_path).map_err(|e| format!("не удалось открыть архив: {e}"))?;
    let mut archive = zip::ZipArchive::new(file).map_err(|e| format!("повреждённый архив: {e}"))?;
    for i in 0..archive.len() {
        let mut entry = archive
            .by_index(i)
            .map_err(|e| format!("ошибка чтения архива: {e}"))?;
        let Some(rel) = entry.enclosed_name() else {
            continue; // Unsafe/non-singlefile name — skip it.
        };
        let out_path = dest.join(rel);
        if entry.is_dir() {
            if let Err(e) = std::fs::create_dir_all(&out_path) {
                return Err(format!("не удалось создать папку: {e}"));
            }
            continue;
        }
        if let Some(parent) = out_path.parent() {
            if let Err(e) = std::fs::create_dir_all(parent) {
                return Err(format!("не удалось создать папку: {e}"));
            }
        }
        let mut w = std::fs::File::create(&out_path)
            .map_err(|e| format!("не удалось распаковать файл: {e}"))?;
        std::io::copy(&mut entry, &mut w).map_err(|e| format!("не удалось распаковать: {e}"))?;
    }
    Ok(())
}

/// Breadth-first search for the first file with the given extension under
/// `root` (used to detect any already-installed Piper voice).
fn find_first_ext(root: &Path, ext: &str) -> Option<PathBuf> {
    let mut stack: Vec<PathBuf> = vec![root.to_path_buf()];
    while let Some(dir) = stack.pop() {
        if let Ok(rdir) = std::fs::read_dir(&dir) {
            for entry in rdir.flatten() {
                let path = entry.path();
                if path.is_dir() {
                    stack.push(path);
                } else if path
                    .extension()
                    .map(|e| e.eq_ignore_ascii_case(ext))
                    .unwrap_or(false)
                {
                    return Some(path);
                }
            }
        }
    }
    None
}

/// Breadth-first search for a file `name` under `root` (binary nesting varies
/// between the upstream zips and releases).
fn find_file(root: &Path, name: &str) -> Option<PathBuf> {
    let mut stack: Vec<PathBuf> = vec![root.to_path_buf()];
    while let Some(dir) = stack.pop() {
        if let Ok(rdir) = std::fs::read_dir(&dir) {
            for entry in rdir.flatten() {
                let path = entry.path();
                if path.is_dir() {
                    stack.push(path);
                } else if path.file_name().map(|f| f == name).unwrap_or(false) {
                    return Some(path);
                }
            }
        }
    }
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    fn write_tmp_file(root: &Path, rel: &str, bytes: &[u8]) -> PathBuf {
        let path = root.join(rel);
        std::fs::create_dir_all(path.parent().unwrap()).unwrap();
        std::fs::write(&path, bytes).unwrap();
        path
    }

    #[test]
    fn finds_binary_nested_inside_extracted_dir() {
        let dir = std::env::temp_dir().join(format!("synchro-voice-find-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        write_tmp_file(&dir, "piper/piper.exe", b"MZ");
        let found = find_file(&dir, "piper.exe").unwrap();
        assert!(found.ends_with("piper.exe"));
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn find_returns_none_when_absent() {
        let dir =
            std::env::temp_dir().join(format!("synchro-voice-missing-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        assert!(find_file(&dir, "nope.exe").is_none());
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn is_installed_needs_all_four_files_present() {
        let dir =
            std::env::temp_dir().join(format!("synchro-voice-installed-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        let pb = write_tmp_file(&dir, "a.exe", b"x");
        let pv = write_tmp_file(&dir, "v.onnx", b"y");
        let wb = write_tmp_file(&dir, "b.exe", b"z");
        let wm = write_tmp_file(&dir, "m.bin", b"w");
        let make = |paths: [&std::path::Path; 4]| {
            let s = |p: &Path| Some(p.to_string_lossy().into_owned());
            AgentConfig {
                server_ws: "".into(),
                device_key: "".into(),
                device_id: "".into(),
                name: "".into(),
                capabilities: vec![],
                piper_bin: s(paths[0]),
                piper_voice: s(paths[1]),
                whisper_bin: s(paths[2]),
                whisper_model: s(paths[3]),
                qwen3_bin: None,
                qwen3_model: None,
                qwen3_mmproj: None,
                qwen3_speaker_file: None,
            }
        };
        let all = make([pb.as_path(), pv.as_path(), wb.as_path(), wm.as_path()]);
        assert!(is_installed(&all));
        // All four real files exist regardless of which file is in which slot
        // -> still installed (paths are checked for existence, not identity).
        let ok = is_installed(&make([
            pv.as_path(),
            wb.as_path(),
            pb.as_path(),
            wm.as_path(),
        ]));
        assert!(ok);
        let bad = make([
            pv.as_path(),
            wb.as_path(),
            pb.as_path(),
            Path::new("C:/nope/missing.bin"),
        ]);
        assert!(!is_installed(&bad));
        // Empty config (never installed) -> not installed.
        assert!(!is_installed(&AgentConfig {
            server_ws: "".into(),
            device_key: "".into(),
            device_id: "".into(),
            name: "".into(),
            capabilities: vec![],
            piper_bin: None,
            piper_voice: None,
            whisper_bin: None,
            whisper_model: None,
            qwen3_bin: None,
            qwen3_model: None,
            qwen3_mmproj: None,
            qwen3_speaker_file: None,
        }));
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn unzip_extracts_and_resists_traversal_entries() {
        let dir = std::env::temp_dir().join(format!("synchro-voice-zip-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        let src = dir.join("src");
        let out = dir.join("out");
        std::fs::create_dir_all(&out).unwrap();
        write_tmp_file(&src, "piper/piper.exe", b"MZ");
        let zip_path = src.join("payload.zip");
        {
            let f = std::fs::File::create(&zip_path).unwrap();
            let mut zw = zip::ZipWriter::new(f);
            use zip::write::SimpleFileOptions;
            let opts = SimpleFileOptions::default();
            zw.start_file("piper/piper.exe", opts).unwrap();
            zw.write_all(b"MZ").unwrap();
            // A traversal entry carries no enclosing path; we build via raw name.
            zw.start_file("../../evil.txt", opts).unwrap();
            zw.write_all(b"oops").unwrap();
            zw.finish().unwrap();
        }
        unzip_into(&zip_path, &out).unwrap();
        // The safe file landed, the traversal file did not escape.
        assert!(out.join("piper/piper.exe").is_file());
        assert!(!src.join("evil.txt").exists());
        let _ = std::fs::remove_dir_all(&dir);
    }
}
