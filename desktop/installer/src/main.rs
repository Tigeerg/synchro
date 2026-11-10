//! Single self-extracting installer for the Synchro desktop client (Windows).
//!
//! A non-technical user double-clicks `Synchro-Setup.exe`; this program:
//!
//! 1. resolves `%LOCALAPPDATA%\Synchro` (the shared `state_dir`),
//! 2. writes `synchro-desktop.exe`, `synchro-agent.exe` and `synchro-mcp.exe`
//!    there (from a bundled payload when built by the packaging script, or
//!    from sibling files for a plain dev copy),
//! 3. seeds a default `agent-config.json` if none exists yet (never clobbers an
//!    already-logged-in config),
//! 4. creates a Desktop shortcut to `synchro-desktop.exe`,
//! 5. launches `synchro-desktop.exe`.
//!
//! Failures are shown in a friendly message box instead of a crash (no console
//! window, since the crate is `windows_subsystem`).

#![cfg_attr(windows, windows_subsystem = "windows")]

use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::Duration;

/// The payload files, as `<source-name> -> <state_dir file name>`. Only used by
/// the non-bundled build (`copy_payload_from_siblings`); a bundled install
/// embeds `BUNDLED` instead.
#[cfg(not(synchro_bundle))]
const PAYLOAD: &[(&str, &str)] = &[
    ("synchro-desktop.exe", "synchro-desktop.exe"),
    ("synchro-agent.exe", "synchro-agent.exe"),
    ("synchro-mcp.exe", "synchro-mcp.exe"),
];

// When `cargo build` ran with `SYNCHRO_BUNDLE_DIR` set (see build.rs), embed the
// release binaries so the installer is a single self-contained `.exe`.
#[cfg(synchro_bundle)]
const BUNDLED: &[(&'static [u8], &'static str)] = &[
    (
        include_bytes!(concat!(env!("SYNCHRO_BUNDLE_DIR"), "/synchro-desktop.exe")),
        "synchro-desktop.exe",
    ),
    (
        include_bytes!(concat!(env!("SYNCHRO_BUNDLE_DIR"), "/synchro-agent.exe")),
        "synchro-agent.exe",
    ),
    (
        include_bytes!(concat!(env!("SYNCHRO_BUNDLE_DIR"), "/synchro-mcp.exe")),
        "synchro-mcp.exe",
    ),
];

fn main() {
    if let Err(message) = run() {
        report_failure(&message);
        std::process::exit(1);
    }
}

fn run() -> Result<(), String> {
    let state = state_dir();
    std::fs::create_dir_all(&state)
        .map_err(|e| format!("не удалось создать папку приложения: {e}"))?;

    // A running Synchro app keeps its own exe locked (ERROR_SHARING_VIOLATION),
    // so a re-install/upgrade must stop it before overwriting the binaries.
    #[cfg(windows)]
    stop_running_processes();

    let payload = payload()?;
    for (bytes, name) in payload {
        write_with_retry(&state, &name, &bytes)?;
    }

    seed_default_config(&state);

    #[cfg(windows)]
    create_desktop_shortcut(&state)?;

    launch_desktop(&state);

    // The success box is silent under `SYNCHRO_INSTALLER_NO_PROMPT` (used by
    // automated install tests). A real user sees the confirmation.
    #[cfg(windows)]
    if std::env::var_os("SYNCHRO_INSTALLER_NO_PROMPT").is_none() {
        show_message_box(
            "Готово. Установка завершена, Synchro запускается.",
            "Synchro — установка",
            MB_ICONINFORMATION,
        );
    }
    Ok(())
}

/// Best-effort stop of any running Synchro components so their exe files are
/// not locked during overwrite. `taskkill /F /IM` never touches this installer
/// itself (we only target the three app names), and "process not found" is
/// ignored — a clean install should work whether or not the app is running.
#[cfg(windows)]
fn stop_running_processes() {
    for name in [
        "synchro-desktop.exe",
        "synchro-agent.exe",
        "synchro-mcp.exe",
    ] {
        let _ = Command::new("taskkill").args(["/F", "/IM", name]).output();
    }
    // Give the OS a moment to release the file handles before we copy.
    std::thread::sleep(Duration::from_millis(300));
}

/// Write one payload file, retrying a few times with a short backoff to absorb
/// the small delay between `taskkill` returning and the OS unlocking the file.
fn write_with_retry(state: &Path, name: &str, bytes: &[u8]) -> Result<(), String> {
    let dest = state.join(name);
    let mut last_err = None;
    for attempt in 0..5u32 {
        match std::fs::write(&dest, bytes) {
            Ok(()) => return Ok(()),
            Err(e) => {
                last_err = Some(e);
                std::thread::sleep(Duration::from_millis(150 * (attempt as u64 + 1)));
            }
        }
    }
    Err(format!(
        "не удалось записать {}: {}",
        dest.display(),
        last_err.map(|e| e.to_string()).unwrap_or_default()
    ))
}

/// Return the payload as `(bytes, filename)`, from embedded bytes or, in a
/// dev/plain build, the same-named siblings next to this executable.
fn payload() -> Result<Vec<(Vec<u8>, String)>, String> {
    #[cfg(synchro_bundle)]
    {
        Ok(BUNDLED
            .iter()
            .map(|(bytes, name)| (bytes.to_vec(), name.to_string()))
            .collect())
    }
    #[cfg(not(synchro_bundle))]
    {
        copy_payload_from_siblings()
    }
}

/// Read the three `.exe`s from the directory this installer lives in (used when
/// the payload is not embedded, e.g. running straight out of `target/release`).
#[cfg(not(synchro_bundle))]
fn copy_payload_from_siblings() -> Result<Vec<(Vec<u8>, String)>, String> {
    let dir = std::env::current_exe()
        .ok()
        .and_then(|p| p.parent().map(Path::to_path_buf))
        .ok_or_else(|| "не удалось определить папку установщика".to_string())?;
    let mut out = Vec::new();
    for (filename, target) in PAYLOAD {
        let path = dir.join(filename);
        let bytes = std::fs::read(&path)
            .map_err(|_| format!("не найден компонент {filename} рядом с установщиком"))?;
        out.push((bytes, target.to_string()));
    }
    Ok(out)
}

/// Untouched config. Wait-a-moment behavior: the desktop client overwrites this
/// on login. We only seed it when the file is absent so a logged-in user's
/// server/device settings are never wiped by reinstalling.
fn seed_default_config(state: &Path) {
    let path = state.join("agent-config.json");
    if path.exists() {
        return;
    }
    let default = serde_json::json!({
        "server_ws": "",
        "device_key": "",
        "device_id": "",
        "name": "",
        "capabilities": ["code.compile"],
    });
    if let Ok(bytes) = serde_json::to_vec_pretty(&default) {
        let _ = std::fs::write(&path, bytes);
    }
}

/// Where the desktop client and this installer both put state: on Windows
/// `%LOCALAPPDATA%\Synchro`. Mirrors `synchro-ipc::state_dir`.
fn state_dir() -> PathBuf {
    if let Some(dir) = std::env::var_os("LOCALAPPDATA") {
        return PathBuf::from(dir).join("Synchro");
    }
    std::env::temp_dir().join("synchro")
}

/// Create a Desktop shortcut to `synchro-desktop.exe` via a temporary VBScript
/// run by `wscript` (no admin, no PowerShell quoting pitfalls).
#[cfg(windows)]
fn create_desktop_shortcut(state: &Path) -> Result<(), String> {
    let desktop_exe = state
        .join("synchro-desktop.exe")
        .to_string_lossy()
        .into_owned();

    let vbs = format!(
        "Set shell = CreateObject(\"WScript.Shell\")\n\
         desktop = shell.SpecialFolders(\"Desktop\")\n\
         Set sc = shell.CreateShortcut(desktop & \"\\Synchro.lnk\")\n\
         sc.TargetPath = \"{}\"\n\
         sc.WorkingDirectory = \"{}\"\n\
         sc.Description = \"Synchro\"\n\
         sc.Save\n",
        vbs_quote(&desktop_exe),
        vbs_quote(&state.to_string_lossy())
    );
    let script = std::env::temp_dir().join("synchro-installer-shortcut.vbs");
    std::fs::write(&script, vbs).map_err(|e| format!("не удалось создать ярлык: {e}"))?;
    let status = Command::new("wscript.exe")
        .args(["/nologo", "/b"])
        .arg(&script)
        .status()
        .map_err(|e| format!("не удалось создать ярлык: {e}"))?;
    if !status.success() {
        return Err("не удалось создать ярлык на рабочем столе".to_string());
    }
    Ok(())
}

/// Escape a path for embedding into a double-quoted VBScript string literal.
#[cfg(windows)]
fn vbs_quote(value: &str) -> String {
    value.replace('"', "\"\"")
}

/// Start the desktop client so install looks "done" to the user.
fn launch_desktop(state: &Path) {
    let _ = Command::new(state.join("synchro-desktop.exe"))
        .current_dir(state)
        .spawn();
}

// Show a friendly message box (no console) via the Win32 `MessageBoxW` API.
//
// We go through `MessageBoxW` with UTF-16 strings (converted from the UTF-8
// Rust string literals in this file) instead of shelling out to PowerShell,
// which on PS 5.1 read text files as the system ANSI codepage (CP1251) and so
// garbled Cyrillic. Wide-16 is the only reliably Unicode-correct path for a
// Russian audience.
#[cfg(windows)]
#[link(name = "user32")]
extern "system" {
    fn MessageBoxW(
        hwnd: *mut core::ffi::c_void,
        lp_text: *const u16,
        lp_caption: *const u16,
        u_type: u32,
    ) -> i32;
}

/// `MB_OK` (default) combined with an icon for a light/informational dialog.
#[cfg(windows)]
const MB_ICONINFORMATION: u32 = 0x0000_0040;
/// `MB_OK` combined with a stop/error icon for a failure dialog.
#[cfg(windows)]
const MB_ICONERROR: u32 = 0x0000_0010;

/// Block on a Win32 message box with UTF-16 title and body.
#[cfg(windows)]
fn show_message_box(text: &str, caption: &str, icon: u32) {
    let text_u: Vec<u16> = text.encode_utf16().chain(Some(0)).collect();
    let caption_u: Vec<u16> = caption.encode_utf16().chain(Some(0)).collect();
    unsafe {
        MessageBoxW(
            std::ptr::null_mut(),
            text_u.as_ptr(),
            caption_u.as_ptr(),
            icon,
        );
    }
}

/// Show a friendly error message box for a failed install.
#[cfg(windows)]
fn report_failure(message: &str) {
    show_message_box(message, "Synchro — установка", MB_ICONERROR);
}

/// Non-Windows: write the failure to stderr (used when the workspace is built
/// on Linux, where there is no console subsystem and PowerShell is absent).
#[cfg(not(windows))]
fn report_failure(message: &str) {
    eprintln!("Synchro install failed: {message}");
}

#[cfg(test)]
mod tests {
    use super::*;

    #[cfg(not(synchro_bundle))]
    #[test]
    fn payload_entries_are_unique_and_named_synchro() {
        // The three components must land under well-known names.
        let names: Vec<&str> = PAYLOAD.iter().map(|(_, t)| *t).collect();
        let mut sorted = names.clone();
        sorted.sort();
        sorted.dedup();
        assert_eq!(sorted.len(), PAYLOAD.len(), "payload names must be unique");
        for name in &names {
            assert!(name.starts_with("synchro-") && name.ends_with(".exe"));
        }
    }

    #[test]
    fn vbs_quote_doubles_double_quotes() {
        #[cfg(windows)]
        {
            assert_eq!(vbs_quote(r#"C:\a"b\Synchro"#), r#"C:\a""b\Synchro"#);
        }
    }
}
